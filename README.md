# PhotoLibre

PhotoLibre puts your photos in order. It copies them into a library tidied by date and place,
finds duplicates, blurry shots and faces, and helps you rate them and clean up. It runs on macOS,
Windows and Linux, and **everything happens on your computer**.

📖 Easy manual: [English](docs/manual.html) · [Italiano](docs/manuale.html)
(also in the app: **Help › PhotoLibre manual**)

## What it does

- **Import** photos from a folder, card or disk. Originals are never touched; identical files
  are imported once. Files are renamed and sorted into year or year/month folders.
- **Analyze** quality, find **duplicates** (identical, resized and near-identical shots) and
  photos turned the wrong way.
- **AI tags**: environment (indoor, sea, mountain…) and number of people.
- **People**: find faces, group them and give them a name.
- **Rate** photos Good / Review / Discard with the keys `B` / `V` / `S`, in a table, a mosaic or
  one photo at a time.
- **Search** in plain words: “birthday cake 2010”, “sea summer”.
- **Events and places**: name events, take them from folder names, set the town of photos
  without GPS.
- **Enhance**: straighten, fix perspective, auto enhance, reduce noise, blur or remove the
  background, AI upscaling.
- **Clean up** discarded, low-quality, duplicate or WhatsApp photos, and **undo** any removal.
- **Export** a copy of the library or of the selection, or convert photos (e.g. HEIC) to JPEG.

## Download

Ready-made packages, with Python and every library inside (nothing else to install):

| System | Installer | Portable |
|---|---|---|
| macOS (Apple Silicon) | [PhotoLibre-Mac.dmg](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest/download/PhotoLibre-Mac.dmg) | [PhotoLibre-Mac-Portable.zip](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest/download/PhotoLibre-Mac-Portable.zip) |
| Windows 10/11 (untested) | [PhotoLibre-Windows-Setup.exe](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest/download/PhotoLibre-Windows-Setup.exe) | [PhotoLibre-Windows-Portable.zip](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest/download/PhotoLibre-Windows-Portable.zip) |
| Linux x86-64 (untested) | [PhotoLibre-Linux-Installer.run](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest/download/PhotoLibre-Linux-Installer.run) | [PhotoLibre-Linux-Portable.tar.gz](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest/download/PhotoLibre-Linux-Portable.tar.gz) |

How to install each one is explained step by step in the manual and on the
[release page](https://github.com/ArtafasioPippoz/PhotoLibre/releases/latest). The portable
versions keep settings and cache in their own `data` folder, so they can live on a USB drive.
AI models are downloaded the first time they are used.

## Running from the source

Download or clone this folder and keep the launcher inside it.

| System  | How to start |
|---------|--------------|
| macOS (Apple silicon) | double-click `PhotoLibre.app` |
| Windows | double-click `PhotoLibre.exe` (or `PhotoLibre.bat`) |
| Linux   | run `./PhotoLibre.sh` |

On the first start the launcher downloads Python and the libraries into the PhotoLibre folder
(a few GB, a few minutes, internet needed).

By hand (any system, Python 3.14 or later):

```bash
python3 install.py
```

```bash
.venv/bin/python main.py
```

`install.py` creates `.venv` and installs `requirements.txt` into it. The packages are built
by `tools/build_bundle.py` (GitHub Actions: `.github/workflows/bundles.yml`, on each `v*` tag).

## First steps

1. **Library** → **New**: create the folder for your photos (next times: **Open**).
2. **Import** → **…** to choose the folder with the photos → **Import**.
3. **Analyze** → **Analyze images** (tick *Then add AI tags*), then **Find faces**.
4. **Duplicates** → **Find duplicates** → **Delete marked photos…**.
5. Rate the photos with `B` / `V` / `S`, then **Remove discarded photos…** in Analyze.
6. Changed your mind? **Undo** → **Undo last removal**.

The guide at the top of the window walks you through the same steps.

## Privacy

Analysis, tags, face recognition and search all run locally. Your photos and the face data never
leave your computer; the internet is used only to download the program, its libraries and the AI
models. Face data and tags can be deleted at any time in **Preferences › Privacy**.

## License

[MIT](LICENSE) © 2026 Artafasio Pippoz
