# MangaChunker

A standalone terminal tool for turning folders of images into PDF chunks.

MangaChunker is built for readers who want to move manga onto an e-reader without fighting the device's file browser. Many manga downloads are stored as hundreds or thousands of individual images spread across chapter folders; on an e-reader that often means opening folders manually and stepping through loose image files one by one. MangaChunker turns those pages into ordered PDF chunks instead, so you can copy a smaller set of readable files to the device.

The chunking is intentional: one giant PDF can be slow or heavy on many readers, while one PDF per tiny chapter can still be annoying to manage. By grouping chapters or images into moderately sized chunks, MangaChunker keeps files easier for e-readers to open, transfer, index, and resume.

It is designed for manga/comic archives in two common shapes:

- chapter folders inside a manga folder;
- one flat folder containing all chapter/page images.

You choose how many folders or images belong in each chunk, and the tool writes one PDF per chunk.

## Features

- Natural sorting for folders and pages, so `Chapter 2` comes before `Chapter 10`.
- Supports `.jpg`, `.jpeg`, `.png`, `.webp`, and `.gif` images.
- Converts images to RGB before PDF writing.
- Converts multiple PDF chunks in parallel with `--workers`.
- Writes PDFs to a custom output folder with `--output-folder`.
- Supports flat image folders with `--single-folder-grouping-size`.
- Shows a Rich-powered in-place terminal dashboard with:
  - overall progress;
  - active worker count;
  - a polished chunk table;
  - start and end folder for each chunk;
  - shortened output paths that keep the important range visible.
- Uses a fully custom Rich `-h` / `--help` screen with usage, arguments, options, and examples.
- Includes `--preview` for testing the UI without creating files.

## Install

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
python MangaChunker.py
python MangaChunker.py <root_folder> <group_size>
```

Calling `python MangaChunker.py` without arguments shows the same Rich help screen as `-h` / `--help`.

Arguments:

- `<root_folder>`: input folder.
- `<group_size>`: folder mode only; number of direct subfolders to include in each PDF.

Options:

- `-w`, `--workers`: number of PDF chunks to convert in parallel. Default: `2`.
- `-o`, `--output-folder`: folder where PDFs are written. Default: `<root_folder>`.
- `-s`, `--single-folder-grouping-size`: treat `<root_folder>` as one flat image folder and put this many images in each PDF.
- `--preview`: show the dashboard with simulated chunk names and no file output.
- `--no-color`: disable ANSI colors.

## Examples

Folder mode, grouping chapter folders:

```bash
python MangaChunker.py "C:/Downloads/Goodnight Punpun" 3
```

Folder mode with a custom output folder:

```bash
python MangaChunker.py "D:/Manga/Berserk" 10 --output-folder "D:/PDF/Berserk" --workers 3
```

Single-folder mode, grouping images directly:

```bash
python MangaChunker.py "C:/Scans/OneShot" -s 80
```

Preview the dashboard:

```bash
python MangaChunker.py --preview
```

PowerShell paths with spaces or special characters are easiest with single quotes:

```powershell
python MangaChunker.py 'C:\Users\batik\AppData\Local\Tachidesk\downloads\mangas\Mangabat (EN)\Shangri-La Frontier ~ Kusoge Hunter, Kamige Ni Idoman To Su~' 3
```

## Output

PDFs are written into `--output-folder`, or `<root_folder>` when no output folder is specified.

Folder mode uses this naming pattern:

```text
<root_name>_<first_folder>-<last_folder>.pdf
```

Example with `group_size = 3`:

```text
Manga_Chapter 001-Chapter 003.pdf
Manga_Chapter 004-Chapter 006.pdf
```

Single-folder mode uses the first and last image names in each chunk:

```text
OneShot_001-080.pdf
OneShot_081-160.pdf
```

## Ordering

Folder mode conversion order:

1. Sort direct subfolders inside `<root_folder>` naturally.
2. Split the folders into chunks of `<group_size>`.
3. Recursively collect supported images inside each chunk.
4. Sort images naturally within each source folder.
5. Convert every image to RGB.
6. Write one PDF per chunk.

Single-folder mode conversion order:

1. Sort supported image files directly inside `<root_folder>` naturally.
2. Split those images into chunks of `--single-folder-grouping-size`.
3. Convert every image to RGB.
4. Write one PDF per chunk.

## Notes

Higher `--workers` values can be faster, but PDF conversion holds images in memory while writing. Start with `2` or `3` for large manga folders.
