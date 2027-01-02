# Sims 2 CC & Mod Library Manager

A desktop Custom Content (`.package`) manager and diagnostic tool for **The Sims 2** — built with Python's standard library and Tkinter (zero runtime dependencies, available as a standalone Windows `.exe`).

## Key Features

### 1. CC & Mod Library Manager
- **Fast scanning for large libraries (20GB+):** Parses DBPF headers/index tables in parallel, skips hashing unique-size files, pre-filters same-size files by their first 64KB, and caches hashes in `%LOCALAPPDATA%\Sims2CCManager\hash_cache.json` for fast re-scans.
- **Exact duplicate finder (SHA-256):** Groups byte-identical `.package` files and safely moves redundant copies into `_Quarantine/` while always keeping one original.
- **Similar filename detection:** Flags near-duplicate filenames (e.g., `v1`/`v2` versions or differently punctuated copies).
- **Auto-categorization:** Sorts `.package` files into customizable keyword subfolders (`Hair`, `Clothes`, `MMD`, `Mesh`, `Recolor`, `Anime`, `Makeup_Genetics`, `Accessories`, `Mods_Hacks`, `Objects_Build`) combined with DBPF structure hints.
- **Batch filename sanitizer:** Strips special characters, Unicode accents, and extra whitespace that slow down or glitch The Sims 2.
- **Safe by default:** Every rename, move, or quarantine shows a **Dry-run Preview** first, avoids filename collisions, and supports one-click **Undo**.

### 2. Mod / CC Dependency & Conflict Checker
- **Native Sims 2 DBPF v1.x binary parser:**
  - Classifies **3D Meshes** (`GMDC`, `CRES`, `SHPE`, `GMND`), **CAS / Recolors** (`GZPS`, `TXTR`, `TXMT`, `MMAT`), and **Gameplay Mods** (`BHAV`, `OBJD`, `TTAB`, `BCON`).
  - Detects corrupted/empty `.package` files, misnamed `.zip`/`.rar`/`.7z` archives, and incompatible **Sims 3 / Sims 4 (DBPF v2.x)** files dropped into Sims 2 Downloads.
- **Missing MESH warnings:** Combines DBPF inspection (CAS/Recolor packages lacking `GMDC`) with `MESH` / `M_` filename pairing to help prevent invisible or blue-flashing items in-game.
- **DBPF TGI conflict detection:** Finds distinct `.package` files overriding the same resource key (`BHAV`, `OBJD`, `TTAB`, `GZPS`, `TXTR`, etc.).
- **Leftover archive detection & safe extraction (`.zip`, `.rar`, `.7z`):**
  - `.zip`: Extracted natively with Python `zipfile` (with Zip-Slip path traversal protection).
  - `.rar` / `.7z`: Automatically uses installed `UnRAR.exe`, `WinRAR.exe`, `7z.exe`, or Windows `tar.exe`, moving processed archives into `_Extracted_Archives_Backup/`.
- **Interactive HTML & Markdown reports:** Export searchable/filterable HTML dashboards or Markdown summaries listing sizes, dates, duplicates, conflicts, and missing-mesh suspects.

## Download Windows `.exe` (No Python Required)

Download **`Sims2CCManager.exe`** from **[GitHub Releases](https://github.com/amanamikun/sims2-cc-manager/releases/latest)** and double-click to launch (windowed GUI with custom icon, crash dialog, and built-in GitHub update check).

Every push to `main` or `v*` tag triggers [`.github/workflows/build-exe.yml`](.github/workflows/build-exe.yml) on `windows-latest` to run unit tests, package `Sims2CCManager.exe` with PyInstaller, generate a `.sha256` checksum, and publish a GitHub Release on tags.

## Running from Source

### Desktop GUI
Double-click `run.bat`, or run:
```powershell
py main.py
```

### Command-Line Mode (CLI)
```powershell
py main.py "C:\Users\<User>\Documents\EA Games\The Sims 2\Downloads" --cli --html report.html --md report.md
```

## Running Tests
```powershell
py -m unittest discover -s tests -v
```
