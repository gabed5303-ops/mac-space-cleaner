# Mac Space Cleaner

A Python desktop app for macOS that finds large files you haven't opened in a long time, so you can free up disk space.

It moves the files you pick to the Trash. It never deletes anything permanently, so you can still restore a file with **Put Back** until you empty the Trash.

## Screenshots
Scan results on a real Mac:

![Mac Space Cleaner window after a scan](screenshots/results-window.png)

![Full-screen view of the scan results](screenshots/scan-results.png)

## Features
- Scans Downloads, Desktop, and Documents by default. You can add or remove folders.
- Finds files not opened in the last 30, 90, 180, or 365 days, above a minimum size (1–500 MB).
- Uses the Spotlight "last used" date when macOS has one, otherwise the file's access or modified time.
- Skips hidden files, symlinks, app bundles (`.app`), Photos and Music libraries, `Library`, `.git`, and `node_modules`.
- Scans in the background with a Stop button, so the window doesn't freeze.
- Sortable results table with checkboxes, plus a running total of the space you'd free.
- **Show in Finder** lets you check a file before removing it.
- Asks for confirmation before moving files, and keeps a log at `~/Library/Logs/MacSpaceCleaner.log`.

## Requirements
- macOS with Python 3 (tkinter included). No extra packages are needed.

## How to Run
```bash
python3 mac_space_cleaner.py
```

1. Pick the folders, the "not opened in" time, and the minimum file size.
2. Press **Scan**.
3. Check the files you want to remove, then press **Move to Trash**.
4. Empty the Trash to get the space back.

The first time you move files, macOS may ask whether Python can control Finder. Allow it so files go to the Trash normally.

## Note
The colored buttons are built from `tk.Label` widgets because macOS ignores background colors on native `tk.Button` widgets.
