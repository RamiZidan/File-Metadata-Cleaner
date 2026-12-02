#!/usr/bin/env python3
"""
Image Metadata Cleaner
- PNG: removes metadata chunks while retaining the image data and required chunks.
- JPEG: decodes and re-encodes as RGB JPEG (not YCbCr), so YCbCr Sub Sampling
  is not present. JPEG re-encoding is lossy; quality=100 minimizes the change.
- Automatically processes each image immediately when selected or dropped.
- Saves the original in a metadata_cleaner_backups subfolder before replacement.
Requires: Pillow >= 10.2.0
Optional drag-and-drop: tkinterdnd2
"""

import os
import shutil
import struct
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"sBIT"}


def clean_png(src: Path, dst: Path) -> int:
    import zlib

    removed = 0
    with src.open("rb") as f, dst.open("wb") as out:
        if f.read(8) != PNG_SIG:
            raise ValueError("Not a PNG file")
        out.write(PNG_SIG)
        saw_ihdr = saw_iend = False

        while True:
            header = f.read(8)
            if len(header) != 8:
                raise ValueError("Truncated PNG")
            length, kind = struct.unpack(">I4s", header)
            if length > 512 * 1024 * 1024:
                raise ValueError("Unreasonable PNG chunk size")

            data = f.read(length)
            crc_bytes = f.read(4)
            if len(data) != length or len(crc_bytes) != 4:
                raise ValueError("Truncated PNG chunk")

            crc = zlib.crc32(kind)
            crc = zlib.crc32(data, crc) & 0xFFFFFFFF
            if crc != struct.unpack(">I", crc_bytes)[0]:
                raise ValueError(f"Bad CRC in {kind!r} chunk")

            if kind in PNG_KEEP:
                out.write(header + data + crc_bytes)
            else:
                removed += 1

            saw_ihdr |= kind == b"IHDR"
            if kind == b"IEND":
                saw_iend = True
                break

        if not (saw_ihdr and saw_iend):
            raise ValueError("Invalid PNG structure")

    return removed



def verify_rgb_jpeg(path: Path):
    """
    Verify the JPEG SOF frame stores literal RGB components (R,G,B), each
    with 1x1 sampling. This is stronger than trusting the encoder options.
    """
    data = path.read_bytes()
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("JPEG verification failed: missing SOI marker")

    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            break

        marker = data[i]
        i += 1

        # Standalone markers have no length.
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            if marker == 0xD9:
                break
            continue

        if i + 2 > len(data):
            raise ValueError("JPEG verification failed: truncated marker")
        seglen = int.from_bytes(data[i:i + 2], "big")
        if seglen < 2 or i + seglen > len(data):
            raise ValueError("JPEG verification failed: invalid segment length")

        payload_start = i + 2
        payload_end = i + seglen

        # SOF markers that describe frame components.
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            payload = data[payload_start:payload_end]
            if len(payload) < 6:
                raise ValueError("JPEG verification failed: short SOF")
            component_count = payload[5]
            if component_count != 3 or len(payload) < 6 + 3 * component_count:
                raise ValueError("JPEG is not a three-component RGB image")

            components = []
            for n in range(component_count):
                off = 6 + 3 * n
                component_id = payload[off]
                sampling = payload[off + 1]
                components.append((component_id, sampling))

            ids = [c[0] for c in components]
            factors = [c[1] for c in components]
            if ids != [ord("R"), ord("G"), ord("B")]:
                raise ValueError(
                    "JPEG verification failed: frame is not encoded as RGB "
                    f"(component IDs: {ids!r})"
                )
            if factors != [0x11, 0x11, 0x11]:
                raise ValueError(
                    "JPEG verification failed: RGB sampling is not 1x1 "
                    f"(factors: {[hex(x) for x in factors]})"
                )
            return True

        # SOS means the frame header should already have appeared.
        if marker == 0xDA:
            break

        i += seglen

    raise ValueError("JPEG verification failed: no supported SOF frame found")

def clean_jpeg(src: Path, dst: Path) -> int:
    """Re-encode JPEG as RGB to eliminate YCbCr/subsampling, and omit metadata."""
    try:
        from PIL import Image
        from PIL import __version__ as pillow_version
    except ImportError as exc:
        raise RuntimeError(
            "JPEG cleaning requires Pillow >= 10.2.0. "
            "Install it with: python -m pip install --upgrade Pillow"
        ) from exc

    def version_tuple(value):
        parts = []
        for part in value.split("."):
            digits = "".join(ch for ch in part if ch.isdigit())
            if not digits:
                break
            parts.append(int(digits))
        return tuple(parts)

    if version_tuple(pillow_version) < (10, 2, 0):
        raise RuntimeError(
            f"Pillow {pillow_version} is too old. "
            "Run: python -m pip install --upgrade Pillow"
        )

    with Image.open(src) as im:
        if im.format != "JPEG":
            raise ValueError("Not a JPEG file")
        im.load()

        # Convert to RGB. keep_rgb=True prevents Pillow/libjpeg from converting
        # the image to YCbCr, which is what creates the YCbCr Sub Sampling field.
        rgb = im.convert("RGB")
        rgb.save(
            dst,
            format="JPEG",
            quality=100,
            subsampling=0,
            optimize=True,
            progressive=False,
            keep_rgb=True,
        )
        rgb.close()

    # Do not trust encoder flags alone: inspect the written JPEG frame itself.
    verify_rgb_jpeg(dst)

    # JPEG is fully decoded and re-encoded, so source metadata is not copied.
    return 1


def make_backup(path: Path) -> Path:
    """Store a copy of the original beside the image before replacing it."""
    backup_dir = path.parent / "metadata_cleaner_backups"
    backup_dir.mkdir(exist_ok=True)
    candidate = backup_dir / path.name
    index = 1
    while candidate.exists():
        candidate = backup_dir / f"{path.stem}.original_{index}{path.suffix}"
        index += 1
    shutil.copy2(path, candidate)
    return candidate


def clean_in_place(path: Path):
    path = path.resolve()
    ext = path.suffix.lower()

    if ext == ".png":
        cleaner = clean_png
    elif ext in (".jpg", ".jpeg"):
        cleaner = clean_jpeg
    else:
        raise ValueError("Supported formats: PNG, JPG, JPEG")

    old = path.stat()
    backup_path = make_backup(path)
    fd, temp_name = tempfile.mkstemp(
        prefix=".metadata-clean-", suffix=path.suffix, dir=path.parent
    )
    os.close(fd)
    temp = Path(temp_name)

    try:
        removed = cleaner(path, temp)

        # Verify the output can be opened before replacing the original.
        if ext == ".png":
            with temp.open("rb") as f:
                if f.read(8) != PNG_SIG:
                    raise ValueError("Output PNG verification failed")
        else:
            from PIL import Image
            with Image.open(temp) as check:
                check.verify()

        os.chmod(temp, old.st_mode)
        os.utime(temp, ns=(old.st_atime_ns, old.st_mtime_ns))
        os.replace(temp, path)
        return removed, backup_path
    except Exception:
        temp.unlink(missing_ok=True)
        # The original is never replaced unless cleaning and verification pass.
        # Keep the backup only when the replacement actually changed the file.
        # Leave the backup in place on error so the user always has a recovery copy.
        raise


class App:
    def __init__(self, root):
        self.root = root
        root.title("Image Metadata Cleaner — automatic on upload")
        root.geometry("760x500")
        root.minsize(600, 400)

        self.pending = []
        self.seen = set()
        self.lock = threading.Lock()
        self.worker_running = False

        frame = ttk.Frame(root, padding=16)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame, text="Image Metadata Cleaner",
            font=("TkDefaultFont", 17, "bold")
        ).pack(anchor="w")

        ttk.Label(
            frame,
            text=(
                "AUTOMATIC MODE: as soon as you add/select or drop an image, "
                "cleaning starts automatically. There is no separate Clean button. "
                "The original is replaced only after the cleaned output passes validation."
            ),
            wraplength=700,
        ).pack(anchor="w", pady=(6, 8))

        warning = (
            "Safety: an original backup is saved in a 'metadata_cleaner_backups' "
            "folder beside each image. JPEG cleaning re-encodes as RGB at quality 100; "
            "this is still lossy and may make a very small image-quality change."
        )
        ttk.Label(frame, text=warning, wraplength=700).pack(anchor="w", pady=(0, 10))

        self.drop = tk.Label(
            frame,
            text="DROP IMAGE FILES HERE\n\nOr click 'Add images' — cleaning starts immediately",
            relief="groove",
            bd=2,
            height=6,
            bg="#f1f1f1",
            font=("TkDefaultFont", 12),
        )
        self.drop.pack(fill="x", pady=(0, 10))
        self.drop.bind("<Button-1>", lambda _e: self.add_files())

        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Add images (auto-clean)", command=self.add_files).pack(side="left")

        area = ttk.Frame(frame)
        area.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(area, selectmode=tk.BROWSE)
        scroll = ttk.Scrollbar(area, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.status = tk.StringVar(value="Ready. Add or drop an image; it will be cleaned automatically.")
        ttk.Label(frame, textvariable=self.status, wraplength=700).pack(
            anchor="w", pady=(8, 0)
        )

        self.enable_drop()

    def enable_drop(self):
        try:
            from tkinterdnd2 import DND_FILES
            self.drop.drop_target_register(DND_FILES)
            self.drop.dnd_bind("<<Drop>>", self.on_drop)
        except Exception:
            self.drop.configure(
                text="Drag-and-drop needs tkinterdnd2.\n\n"
                     "Use Add images, or install it with:\n"
                     "python -m pip install tkinterdnd2"
            )

    def on_drop(self, event):
        try:
            self.add_paths([Path(x) for x in self.root.tk.splitlist(event.data)])
        except Exception as exc:
            messagebox.showerror("Drop error", str(exc))

    def add_files(self):
        names = filedialog.askopenfilenames(
            filetypes=[("Images", "*.png *.jpg *.jpeg"), ("All files", "*.*")]
        )
        self.add_paths([Path(x) for x in names])

    def add_paths(self, paths):
        accepted = []
        ignored = 0
        for path in paths:
            try:
                path = path.expanduser().resolve()
                key = str(path)
                if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                    ignored += 1
                    continue
                if key in self.seen:
                    ignored += 1
                    continue
                self.seen.add(key)
                accepted.append(path)
                self.listbox.insert("end", f"QUEUED  |  {path}")
            except OSError:
                ignored += 1

        if not accepted:
            self.status.set("No new supported image files were added.")
            return

        with self.lock:
            self.pending.extend(accepted)
            if not self.worker_running:
                self.worker_running = True
                threading.Thread(target=self.worker_loop, daemon=True).start()

        self.status.set(f"{len(accepted)} image(s) added — automatic cleaning started.")

    def set_row_status(self, path: Path, label: str, detail: str = ""):
        text = f"{label:<10} |  {path}"
        if detail:
            text += f"  —  {detail}"
        # Locate the matching path row. Paths are unique in self.seen.
        for index in range(self.listbox.size()):
            row = self.listbox.get(index)
            if str(path) in row:
                self.listbox.delete(index)
                self.listbox.insert(index, text)
                self.listbox.see(index)
                break

    def worker_loop(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.worker_running = False
                    break
                path = self.pending.pop(0)

            self.root.after(0, self.set_row_status, path, "PROCESSING", "cleaning now")
            try:
                _removed, backup_path = clean_in_place(path)
                detail = f"cleaned; original backup: {backup_path}"
                self.root.after(0, self.set_row_status, path, "SUCCESS", detail)
                self.root.after(0, self.status.set, f"Cleaned successfully: {path.name}")
            except Exception as exc:
                self.root.after(0, self.set_row_status, path, "FAILED", str(exc))
                self.root.after(0, self.status.set, f"Could not clean {path.name}: {exc}")

        self.root.after(0, self.status.set, "Finished processing all uploaded images.")

def main():
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except ImportError:
        root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
