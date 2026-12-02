# Image Metadata Cleaner

A desktop application that automatically removes most embedded metadata from PNG and JPEG images when you add them to the application or drop them into its window.

**Important:** The application replaces the original image after cleaning. Before doing so, it saves a backup in a `metadata_cleaner_backups` folder next to the image.

## Features

- Automatically processes images as soon as they are selected with **Add images** or dropped into the window.
- Supports `.png`, `.jpg`, and `.jpeg` files.
- Processes multiple images in one batch.
- Saves a backup of each original before attempting to replace it.
- Validates the cleaned output before replacing the original.
- Shows `PROCESSING`, `SUCCESS`, or `FAILED` beside each image.
- Does not require a separate Clean button.

## What it changes

### PNG

The cleaner retains these PNG chunks:

- `IHDR` — image dimensions and core format information.
- `PLTE` — palette data, when present.
- `IDAT` — compressed image pixels.
- `IEND` — end-of-image marker.
- `tRNS` — transparency information, when present.
- `sBIT` — significant-bit information, when present.

Other PNG chunks are removed. The pixel data is not decoded and re-encoded by this PNG-cleaning process.

### JPEG

The cleaner converts the image to RGB and saves a new JPEG at quality 100. It does not copy the source image's EXIF, XMP, IPTC, or comment metadata into the new file.

The output JPEG is checked at the frame-header level. It must contain three components identified as `R`, `G`, and `B`, each with 1×1 sampling. This is intended to prevent a `YCbCr Sub Sampling` value such as `YCbCr4:2:0` from appearing in the output.

**JPEG processing is lossy.** Quality 100 minimizes the change but does not make JPEG re-encoding lossless.

## Backup and replacement

For every image, the application creates a folder beside it:

`metadata_cleaner_backups/`

The original is copied there before cleaning starts. The application writes the cleaned image to a temporary file, validates it, and replaces the original only if cleaning and validation succeed.

Existing backups are not overwritten. New backups receive numbered filenames when necessary.

Backups are not automatically deleted. Keep them until you have checked the cleaned images.

## Requirements

- Python with Tkinter available.
- Pillow 10.2.0 or newer for JPEG processing.
- `tkinterdnd2` for drag-and-drop support. This package is optional; without it, use the **Add images** button.

## Run from Python

Install the dependencies:

```bash
python -m pip install --upgrade Pillow tkinterdnd2
```

Start the application:

```bash
python image_metadata_cleaner_auto.py
```

On Windows, you can use `py` instead of `python`:

```bat
py -m pip install --upgrade Pillow tkinterdnd2
py image_metadata_cleaner_auto.py
```

## Build a standalone Windows executable

Build the executable on a Windows computer. Open Command Prompt in the folder containing `image_metadata_cleaner_auto.py`.

Install the build dependencies:

```bat
py -m pip install --upgrade Pillow tkinterdnd2 pyinstaller
```

Build the application:

```bat
py -m PyInstaller --noconfirm --clean --onefile --windowed --name ImageMetadataCleaner --collect-all tkinterdnd2
