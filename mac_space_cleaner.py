"""
Mac Space Cleaner
Finds big files you haven't opened in a long time and moves them to the Trash.
Nothing is deleted forever: you can restore files from the Trash with "Put Back".

Run:  python3 mac_space_cleaner.py
Only uses Python's standard library.
"""

import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ---------- Colors ----------
BG = "#1f1f1f"
PANEL = "#2b2b2b"
TEXT = "#f2f2f2"
SUBTEXT = "#a0a0a0"
ACCENT = "#0a84ff"
ACCENT_HOVER = "#3a9bff"
DANGER = "#d9534f"
DANGER_HOVER = "#e57373"
BTN = "#3a3a3a"
BTN_HOVER = "#4a4a4a"

HOME = os.path.expanduser("~")
DEFAULT_FOLDERS = [os.path.join(HOME, f) for f in ("Downloads", "Desktop", "Documents")]

# Folders and file types we never touch
SKIP_DIR_NAMES = {"Library", "Applications", "System", ".git", "node_modules",
                  "__pycache__", ".Trash"}
SKIP_SUFFIXES = (".app", ".photoslibrary", ".musiclibrary", ".fcpbundle")

IS_MAC = sys.platform == "darwin"
LOG_FILE = (os.path.join(HOME, "Library", "Logs", "MacSpaceCleaner.log")
            if IS_MAC else os.path.join(HOME, ".mac_space_cleaner.log"))


# ---------- Helpers (no UI here) ----------
def human_size(num_bytes):
    """Turn bytes into something like 12.3 MB."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024


def spotlight_last_used(path):
    """Ask macOS Spotlight when the file was last opened. Returns a timestamp or None."""
    if not IS_MAC:
        return None
    try:
        out = subprocess.run(["mdls", "-name", "kMDItemLastUsedDate", "-raw", path],
                             capture_output=True, text=True, timeout=3).stdout.strip()
        if out and out != "(null)":
            # Looks like: 2025-03-14 18:22:05 +0000
            return datetime.strptime(out, "%Y-%m-%d %H:%M:%S %z").timestamp()
    except Exception:
        pass
    return None


def last_used_time(path, stat_result):
    """Best guess of when a file was last used."""
    spot = spotlight_last_used(path)
    if spot:
        return spot
    return max(stat_result.st_atime, stat_result.st_mtime)


def scan_folders(folders, days, min_mb, stop_event, progress=None):
    """
    Walk the folders and return files that are bigger than min_mb
    and haven't been used in `days` days.
    Each result is a dict: path, name, folder, size, last_used, type.
    """
    cutoff = time.time() - days * 86400
    min_bytes = min_mb * 1024 * 1024
    results, checked, skipped = [], 0, 0
    stack = [f for f in folders if os.path.isdir(f)]

    while stack and not stop_event.is_set():
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except (PermissionError, OSError):
            skipped += 1
            continue
        for entry in entries:
            if stop_event.is_set():
                break
            name = entry.name
            if name.startswith("."):
                continue
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if name in SKIP_DIR_NAMES or name.endswith(SKIP_SUFFIXES):
                        continue
                    stack.append(entry.path)
                    continue
                st = entry.stat(follow_symlinks=False)
            except (PermissionError, OSError):
                skipped += 1
                continue
            checked += 1
            if progress and checked % 200 == 0:
                progress(checked)
            if st.st_size < min_bytes:
                continue
            # Quick check first, then ask Spotlight only for big candidates
            if max(st.st_atime, st.st_mtime) > cutoff and not IS_MAC:
                continue
            used = last_used_time(entry.path, st)
            if used > cutoff:
                continue
            ext = os.path.splitext(name)[1].lower().lstrip(".") or "file"
            results.append({"path": entry.path, "name": name,
                            "folder": os.path.dirname(entry.path),
                            "size": st.st_size, "last_used": used, "type": ext})
    return results, checked, skipped


def move_to_trash(path):
    """Move a file to the Trash. Never deletes it for good."""
    if IS_MAC:
        # Finder's delete = move to Trash (you can "Put Back" later)
        safe = path.replace("\\", "\\\\").replace('"', '\\"')
        result = subprocess.run(
            ["osascript", "-e", f'tell application "Finder" to delete POSIX file "{safe}"'],
            capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            return
    # Fallback: move into ~/.Trash with a name that doesn't clash
    trash = os.path.join(HOME, ".Trash")
    os.makedirs(trash, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(path))
    target = os.path.join(trash, base + ext)
    n = 1
    while os.path.exists(target):
        target = os.path.join(trash, f"{base} {n}{ext}")
        n += 1
    shutil.move(path, target)


def write_log(lines):
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, "a") as f:
            for line in lines:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {line}\n")
    except OSError:
        pass


# ---------- UI ----------
def make_button(parent, text, command, color=BTN, hover=BTN_HOVER):
    """A colored button made from a Label (real buttons ignore colors on macOS)."""
    btn = tk.Label(parent, text=text, bg=color, fg=TEXT, padx=14, pady=7,
                   font=("Helvetica", 12), cursor="hand2")
    btn.bind("<Button-1>", lambda e: command())
    btn.bind("<Enter>", lambda e: btn.config(bg=hover))
    btn.bind("<Leave>", lambda e: btn.config(bg=color))
    return btn


class CleanerApp:
    def __init__(self, root):
        self.root = root
        root.title("Mac Space Cleaner")
        root.geometry("1050x680")
        root.configure(bg=BG)

        self.folders = [f for f in DEFAULT_FOLDERS if os.path.isdir(f)]
        self.results = {}          # tree row id -> file info
        self.selected = set()      # row ids that are checked
        self.stop_event = threading.Event()
        self.scanning = False
        self.sort_reverse = {}

        self.setup_style()
        self.build_ui()

    def setup_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=26, borderwidth=0)
        style.configure("Treeview.Heading", background=BTN, foreground=TEXT,
                        relief="flat", font=("Helvetica", 11, "bold"))
        style.map("Treeview", background=[("selected", "#264f78")])
        style.map("Treeview.Heading", background=[("active", BTN_HOVER)])
        style.configure("TCombobox", fieldbackground=PANEL, background=BTN,
                        foreground=TEXT, arrowcolor=TEXT)

    def build_ui(self):
        # Left panel: settings
        side = tk.Frame(self.root, bg=PANEL, width=290)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="Space Cleaner", bg=PANEL, fg=TEXT,
                 font=("Helvetica", 18, "bold")).pack(anchor="w", padx=16, pady=(18, 4))
        tk.Label(side, text="Find big files you haven't used", bg=PANEL, fg=SUBTEXT,
                 font=("Helvetica", 11)).pack(anchor="w", padx=16, pady=(0, 14))

        tk.Label(side, text="Folders to scan", bg=PANEL, fg=TEXT,
                 font=("Helvetica", 12, "bold")).pack(anchor="w", padx=16)
        self.folder_list = tk.Listbox(side, bg=BG, fg=TEXT, height=6, borderwidth=0,
                                      highlightthickness=0, selectbackground="#264f78")
        self.folder_list.pack(fill="x", padx=16, pady=6)
        self.refresh_folder_list()

        row = tk.Frame(side, bg=PANEL)
        row.pack(fill="x", padx=16)
        make_button(row, "+ Add", self.add_folder).pack(side="left")
        make_button(row, "− Remove", self.remove_folder).pack(side="left", padx=8)

        tk.Label(side, text="Not opened in the last", bg=PANEL, fg=TEXT,
                 font=("Helvetica", 12, "bold")).pack(anchor="w", padx=16, pady=(18, 4))
        self.days_var = tk.StringVar(value="180 days")
        ttk.Combobox(side, textvariable=self.days_var, state="readonly",
                     values=["30 days", "90 days", "180 days", "365 days"]
                     ).pack(fill="x", padx=16)

        tk.Label(side, text="Minimum file size", bg=PANEL, fg=TEXT,
                 font=("Helvetica", 12, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        self.size_var = tk.StringVar(value="10 MB")
        ttk.Combobox(side, textvariable=self.size_var, state="readonly",
                     values=["1 MB", "10 MB", "50 MB", "100 MB", "500 MB"]
                     ).pack(fill="x", padx=16)

        self.scan_btn = make_button(side, "Scan", self.start_scan, ACCENT, ACCENT_HOVER)
        self.scan_btn.pack(fill="x", padx=16, pady=(22, 6))
        make_button(side, "Stop", self.stop_scan).pack(fill="x", padx=16)

        self.status = tk.Label(side, text="Ready", bg=PANEL, fg=SUBTEXT,
                               font=("Helvetica", 11), wraplength=250, justify="left")
        self.status.pack(anchor="w", padx=16, pady=16)

        # Right side: results
        main = tk.Frame(self.root, bg=BG)
        main.pack(side="left", fill="both", expand=True)

        top = tk.Frame(main, bg=BG)
        top.pack(fill="x", padx=16, pady=(16, 8))
        tk.Label(top, text="Results", bg=BG, fg=TEXT,
                 font=("Helvetica", 16, "bold")).pack(side="left")
        make_button(top, "Select none", self.select_none).pack(side="right")
        make_button(top, "Select all", self.select_all).pack(side="right", padx=8)

        cols = ("check", "name", "size", "last_used", "type", "folder")
        self.tree = ttk.Treeview(main, columns=cols, show="headings", selectmode="browse")
        headings = {"check": "✓", "name": "Name", "size": "Size",
                    "last_used": "Last used", "type": "Type", "folder": "Folder"}
        widths = {"check": 40, "name": 230, "size": 90, "last_used": 110,
                  "type": 60, "folder": 260}
        for c in cols:
            self.tree.heading(c, text=headings[c], command=lambda c=c: self.sort_by(c))
            self.tree.column(c, width=widths[c], anchor="center" if c in ("check", "type") else "w")
        self.tree.pack(fill="both", expand=True, padx=16)
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<Double-1>", lambda e: self.show_in_finder())

        bottom = tk.Frame(main, bg=BG)
        bottom.pack(fill="x", padx=16, pady=12)
        self.summary = tk.Label(bottom, text="0 files selected", bg=BG, fg=TEXT,
                                font=("Helvetica", 12))
        self.summary.pack(side="left")
        make_button(bottom, "Move to Trash", self.trash_selected,
                    DANGER, DANGER_HOVER).pack(side="right")
        make_button(bottom, "Show in Finder", self.show_in_finder).pack(side="right", padx=8)

    # ----- folders -----
    def refresh_folder_list(self):
        self.folder_list.delete(0, "end")
        for f in self.folders:
            self.folder_list.insert("end", f.replace(HOME, "~"))

    def add_folder(self):
        folder = filedialog.askdirectory(initialdir=HOME)
        if folder and folder not in self.folders:
            self.folders.append(folder)
            self.refresh_folder_list()

    def remove_folder(self):
        sel = self.folder_list.curselection()
        if sel:
            del self.folders[sel[0]]
            self.refresh_folder_list()

    # ----- scanning -----
    def start_scan(self):
        if self.scanning:
            return
        if not self.folders:
            messagebox.showinfo("No folders", "Add at least one folder to scan.")
            return
        days = int(self.days_var.get().split()[0])
        min_mb = int(self.size_var.get().split()[0])
        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        self.selected.clear()
        self.update_summary()
        self.stop_event.clear()
        self.scanning = True
        self.status.config(text="Scanning…")

        def progress(n):
            self.root.after(0, lambda: self.status.config(text=f"Scanning… {n:,} files checked"))

        def work():
            results, checked, skipped = scan_folders(self.folders, days, min_mb,
                                                     self.stop_event, progress)
            self.root.after(0, lambda: self.show_results(results, checked, skipped))

        threading.Thread(target=work, daemon=True).start()

    def stop_scan(self):
        self.stop_event.set()

    def show_results(self, results, checked, skipped):
        self.scanning = False
        results.sort(key=lambda r: r["size"], reverse=True)
        for r in results:
            row = self.tree.insert("", "end", values=(
                "☐", r["name"], human_size(r["size"]),
                datetime.fromtimestamp(r["last_used"]).strftime("%b %d, %Y"),
                r["type"], r["folder"].replace(HOME, "~")))
            self.results[row] = r
        total = sum(r["size"] for r in results)
        word = "Stopped" if self.stop_event.is_set() else "Done"
        self.status.config(text=f"{word}. Checked {checked:,} files and found "
                                f"{len(results)} unused files ({human_size(total)}). "
                                f"Couldn't open {skipped} items.")

    # ----- selecting -----
    def on_click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        row = self.tree.identify_row(event.y)
        if row:
            self.toggle(row)

    def toggle(self, row):
        if row in self.selected:
            self.selected.discard(row)
            self.tree.set(row, "check", "☐")
        else:
            self.selected.add(row)
            self.tree.set(row, "check", "☑")
        self.update_summary()

    def select_all(self):
        for row in self.tree.get_children():
            self.selected.add(row)
            self.tree.set(row, "check", "☑")
        self.update_summary()

    def select_none(self):
        for row in self.tree.get_children():
            self.tree.set(row, "check", "☐")
        self.selected.clear()
        self.update_summary()

    def update_summary(self):
        total = sum(self.results[r]["size"] for r in self.selected)
        self.summary.config(text=f"{len(self.selected)} files selected · "
                                 f"{human_size(total)} will be freed")

    def sort_by(self, col):
        if col == "check":
            return
        reverse = self.sort_reverse.get(col, False)
        key_map = {"size": "size", "last_used": "last_used"}
        rows = list(self.tree.get_children())
        if col in key_map:
            rows.sort(key=lambda r: self.results[r][key_map[col]], reverse=reverse)
        else:
            rows.sort(key=lambda r: str(self.tree.set(r, col)).lower(), reverse=reverse)
        for i, r in enumerate(rows):
            self.tree.move(r, "", i)
        self.sort_reverse[col] = not reverse

    # ----- actions -----
    def show_in_finder(self):
        row = self.tree.focus()
        if not row:
            messagebox.showinfo("Pick a file", "Click a file in the list first.")
            return
        path = self.results[row]["path"]
        if IS_MAC:
            subprocess.run(["open", "-R", path])
        else:
            messagebox.showinfo("File location", path)

    def trash_selected(self):
        if not self.selected:
            messagebox.showinfo("Nothing selected", "Check the files you want to remove first.")
            return
        total = sum(self.results[r]["size"] for r in self.selected)
        if not messagebox.askyesno(
                "Move to Trash?",
                f"Move {len(self.selected)} files ({human_size(total)}) to the Trash?\n\n"
                "You can get them back from the Trash with 'Put Back' until you empty it."):
            return
        moved, freed, failed, log = 0, 0, [], []
        for row in list(self.selected):
            info = self.results[row]
            try:
                move_to_trash(info["path"])
                moved += 1
                freed += info["size"]
                log.append(f"TRASHED {info['path']}")
                self.tree.delete(row)
                del self.results[row]
                self.selected.discard(row)
            except Exception as err:
                failed.append(f"{info['name']}: {err}")
                log.append(f"FAILED {info['path']} ({err})")
        write_log(log)
        self.update_summary()
        msg = f"Moved {moved} files to the Trash.\nSpace you'll free after emptying the Trash: {human_size(freed)}"
        if failed:
            msg += f"\n\nCouldn't move {len(failed)} files:\n" + "\n".join(failed[:5])
        messagebox.showinfo("Done", msg)


if __name__ == "__main__":
    root = tk.Tk()
    CleanerApp(root)
    root.mainloop()
