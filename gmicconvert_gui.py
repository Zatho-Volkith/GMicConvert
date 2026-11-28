"""GMicConvert - simple GUI for convert.py.

Converts Yeti X Blue VO!CE presets for other mics (see convert.TARGETS), and can either save the
result as a new settings.db file or install it straight into G HUB (with an
automatic backup and a Restore button).

Run:  python gmicconvert_gui.py
"""
import datetime
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import convert as cv  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(HERE, "backups")
WINDOWS = sys.platform.startswith("win")
MACOS = sys.platform == "darwin"
# GMIC_LGHUB_DIR lets you point the app at a test folder instead of the real G HUB data.
LGHUB_DIR = os.environ.get("GMIC_LGHUB_DIR") or cv.ghub_data_dir()
HAS_GHUB = bool(LGHUB_DIR)  # False on Linux: G HUB doesn't exist there
LIVE_DB = os.path.join(LGHUB_DIR, "settings.db") if HAS_GHUB else ""
GHUB_EXE = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "LGHUB", "lghub.exe")
GHUB_MAC_APP = "lghub"  # name of the app in /Applications (not yet verified on a Mac)
# Processes that can hold/write settings.db. lghub_updater is a background
# service that does not touch it, so it is ignored.
GHUB_PROCS = {"lghub", "lghub_agent", "lghub_gl", "lghub_software_manager", "lghub_system_tray"}


def proc_names_windows():
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return {line.split('","')[0].strip('"') for line in out.splitlines() if line}


def proc_names_posix():
    out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True).stdout
    return {os.path.basename(line.strip()) for line in out.splitlines() if line.strip()}


def ghub_procs(names):
    """The G HUB processes among `names` (Windows .exe names or macOS process names)."""
    found = set()
    for n in names:
        base = n.lower()
        base = base[:-4] if base.endswith(".exe") else base
        if base in GHUB_PROCS:
            found.add(n)
    return sorted(found)


def open_path(path):
    """Open a file or folder with the OS's default handler."""
    if WINDOWS:
        os.startfile(path)
    else:
        subprocess.Popen(["open" if MACOS else "xdg-open", path])


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ghub_running():
    if not HAS_GHUB or not (WINDOWS or MACOS):
        return []
    try:
        return ghub_procs(proc_names_windows() if WINDOWS else proc_names_posix())
    except OSError:
        return []


class Cancelled(Exception):
    pass


def guarded(fn):
    """Show errors (including convert.py's sys.exit messages) as dialogs."""
    def wrapper(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except Cancelled:
            pass
        except SystemExit as e:
            messagebox.showerror("GMicConvert", str(e.code))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("GMicConvert", f"{type(e).__name__}: {e}")
    return wrapper


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("GMicConvert - convert Yeti X Blue VO!CE presets")
        self.geometry("900x640")
        self.minsize(720, 480)
        self.entries = []
        self.src = tk.StringVar(value=LIVE_DB)
        self.tgt = tk.StringVar(value=LIVE_DB)
        self.keep_auto = tk.BooleanVar(value=False)
        self.labels = {t.label: t for t in cv.TARGETS.values()}
        self.mic_label = tk.StringVar(value=cv.TARGETS[cv.DEFAULT_TARGET].label)
        self.status = tk.StringVar()
        self._build()
        self.poll_ghub()
        self.after(100, self.load_presets_quiet)

    # ------------------------------------------------------------------ ui
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self)
        top.pack(fill="x", **pad)
        self._path_row(top, 0, "Yeti X presets from:", self.src, [("settings.db / .json", "*.db *.json"), ("All", "*.*")])
        self._path_row(top, 1, "Target mic G HUB data:", self.tgt, [("settings.db", "*.db"), ("All", "*.*")])
        ttk.Label(top, text="Convert to:").grid(row=2, column=0, sticky="w")
        ttk.Combobox(top, textvariable=self.mic_label, values=sorted(self.labels), state="readonly",
                     width=24).grid(row=2, column=1, sticky="w", padx=4, pady=(4, 0))
        top.columnconfigure(1, weight=1)

        mid = ttk.Panedwindow(self, orient="horizontal")
        mid.pack(fill="both", expand=True, **pad)

        left = ttk.Labelframe(mid, text="Yeti X presets (select one or more)")
        self.listbox = tk.Listbox(left, selectmode="extended", exportselection=False, height=12)
        self.listbox.pack(fill="both", expand=True, padx=4, pady=4)
        ttk.Button(left, text="Reload presets", command=self.load_presets).pack(fill="x", padx=4)
        ttk.Checkbutton(left, text="Keep target mic's auto gain on", variable=self.keep_auto).pack(anchor="w", padx=4, pady=4)
        ttk.Button(left, text="Preview conversion", command=self.preview).pack(fill="x", padx=4, pady=(0, 4))
        mid.add(left, weight=1)

        right = ttk.Labelframe(mid, text="Conversion report")
        self.report = tk.Text(right, wrap="none", font="TkFixedFont")
        ys = ttk.Scrollbar(right, orient="vertical", command=self.report.yview)
        xs = ttk.Scrollbar(right, orient="horizontal", command=self.report.xview)
        self.report.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.report.pack(fill="both", expand=True)
        mid.add(right, weight=3)

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", **pad)
        ttk.Button(bottom, text="Save as new file...", command=self.save_as).pack(side="left")
        ghub_only = {} if HAS_GHUB else {"state": "disabled"}
        self.install_btn = ttk.Button(bottom, text="Install into G HUB", command=self.install, **ghub_only)
        self.install_btn.pack(side="left", padx=6)
        ttk.Button(bottom, text="Restore a backup...", command=self.restore, **ghub_only).pack(side="left")
        ttk.Button(bottom, text="Open G HUB", command=self.open_ghub, **ghub_only).pack(side="right")
        ttk.Button(bottom, text="Open backups folder", command=self.open_backups).pack(side="right", padx=6)

        ttk.Label(self, textvariable=self.status, relief="sunken", anchor="w").pack(fill="x", side="bottom")

    def _path_row(self, parent, row, label, var, types):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w")
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", padx=4)

        def browse():
            p = filedialog.askopenfilename(filetypes=types,
                                           initialdir=os.path.dirname(var.get()) or os.path.expanduser("~"))
            if p:
                var.set(os.path.normpath(p))
                if var is self.src:
                    self.load_presets()
        ttk.Button(parent, text="Browse...", command=browse).grid(row=row, column=2)
        if HAS_GHUB:
            ttk.Button(parent, text="Use G HUB", command=lambda: (var.set(LIVE_DB),
                       self.load_presets() if var is self.src else None)).grid(row=row, column=3, padx=(4, 0))

    def show(self, text):
        self.report.delete("1.0", "end")
        self.report.insert("1.0", text)

    # --------------------------------------------------------- g hub state
    def poll_ghub(self):
        if not HAS_GHUB:
            self.status.set("G HUB doesn't run on this OS. Browse to a settings.db (or .json) copied from a "
                            "Windows or Mac PC, convert, then 'Save as new file'.")
            return
        running = ghub_running()
        where = "G HUB data: " + LGHUB_DIR + ("  [TEST FOLDER]" if os.environ.get("GMIC_LGHUB_DIR") else "")
        if running:
            quit_hint = "menu-bar icon > Quit" if MACOS else "tray icon too"
            self.status.set(f"G HUB is RUNNING ({', '.join(running)}) - close it fully ({quit_hint}) to install.   {where}")
        else:
            self.status.set(f"G HUB is closed - ready to install.   {where}")
        self.after(2000, self.poll_ghub)

    def require_closed(self, action):
        running = ghub_running()
        if running:
            messagebox.showwarning("G HUB is running",
                                   f"Close G HUB completely before you {action} "
                                   f"({'menu-bar icon' if MACOS else 'right-click the tray icon'} > Quit)."
                                   f"\n\nStill running: {', '.join(running)}")
            raise Cancelled

    # ------------------------------------------------------------- actions
    def load_presets_quiet(self):
        try:
            self.load_presets(silent=True)
        except Exception:  # noqa: BLE001
            pass

    @guarded
    def load_presets(self, silent=False):
        src = self.src.get()
        if not os.path.exists(src):
            if not silent:
                messagebox.showerror("GMicConvert", f"File not found:\n{src}")
            return
        self.entries = cv.dedupe(cv.load_source_cards(src))
        self.listbox.delete(0, "end")
        for e in self.entries:
            c = e["card"]
            extra = f"   (+{e['dupes']} duplicates)" if e["dupes"] else ""
            self.listbox.insert("end", c["name"] + extra)
        if self.entries:
            self.listbox.selection_set(0, "end")
        self.show(f"Found {len(self.entries)} Yeti X preset(s) in:\n{src}\n\n"
                  "Select presets on the left, then Preview, Save, or Install.")

    def mic(self):
        return self.labels[self.mic_label.get()]

    def selected(self):
        idx = self.listbox.curselection()
        if not idx:
            messagebox.showinfo("GMicConvert", "Select at least one preset on the left.")
            raise Cancelled
        return [self.entries[i] for i in idx]

    def build(self, target_db):
        if not target_db:
            if self.src.get().lower().endswith(".db"):
                target_db = self.src.get()  # one settings.db copied from another PC can be both
                self.tgt.set(target_db)
            else:
                raise SystemExit("Pick the target mic's settings.db (copied from the PC where G HUB "
                                 "knows the mic) under 'Target mic G HUB data'.")
        if not os.path.exists(target_db):
            raise SystemExit(f"File not found:\n{target_db}")
        cfg = cv.read_config(target_db)
        mic = self.mic()
        results = cv.convert_into(cfg, self.selected(), self.keep_auto.get(), mic)
        lines, added = [], []
        for card, new, rep, skip in results:
            if skip:
                lines.append(f"SKIP {card['name']!r}: target {skip}\n")
            else:
                added.append(new)
                lines.append(f"== {card['name']!r} -> {new['name']!r}\n{rep.text()}\n")
        lines.append(f"Legend: set = copied, APPROX = approximated, DROPPED = no {mic.label} equivalent.\n"
                     f"'assumed same units' = G HUB does not show this control for the {mic.label}; check by ear.")
        return cfg, added, "\n".join(lines)

    @guarded
    def preview(self):
        _, added, text = self.build(self.tgt.get())
        self.show(f"PREVIEW ONLY - nothing written. {len(added)} preset(s) would be added.\n\n{text}")

    @guarded
    def save_as(self):
        cfg, added, text = self.build(self.tgt.get())
        tgt = self.tgt.get()  # build() may have filled it in
        if not added:
            self.show("Nothing to write.\n\n" + text)
            return
        os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
        out = filedialog.asksaveasfilename(defaultextension=".db", initialdir=os.path.join(HERE, "out"),
                                           initialfile="settings_converted.db", filetypes=[("settings.db", "*.db")])
        if not out:
            return
        out = os.path.normpath(out)
        out_real = os.path.normcase(os.path.realpath(out))
        mine = os.path.normcase(os.path.realpath(LGHUB_DIR)) if HAS_GHUB else None
        for protected in filter(None, (cv.live_lghub_dir(), mine)):
            if out_real == protected or out_real.startswith(protected + os.sep):
                raise SystemExit("Save somewhere outside G HUB's folder - use 'Install into G HUB' to install.")
        if same_path(out, tgt) or same_path(out, self.src.get()):
            raise SystemExit("Pick a different file - that one is an input.")
        if os.path.exists(out):  # the save dialog already confirmed overwriting
            os.remove(out)
        cv.check_out_path(out, [self.src.get(), tgt])
        total = cv.write_new_db(tgt, out, cfg, added)
        self.show(f"Saved {len(added)} preset(s) to:\n{out}\n(cards {total - len(added)} -> {total})\n\n{text}")

    @guarded
    def install(self):
        if not HAS_GHUB:
            raise SystemExit("G HUB isn't available on this OS. Use 'Save as new file' instead.")
        if not same_path(self.tgt.get(), LIVE_DB):
            if not messagebox.askyesno("GMicConvert", "Install uses G HUB's own data as the base.\n"
                                       "Switch 'Target mic G HUB data' to G HUB and continue?"):
                return
            self.tgt.set(LIVE_DB)
        if not os.path.exists(LIVE_DB):
            raise SystemExit(f"G HUB data not found:\n{LIVE_DB}")
        self.require_closed("install presets")
        cfg, added, text = self.build(LIVE_DB)  # fresh read now that G HUB is closed
        if not added:
            self.show("Nothing to install.\n\n" + text)
            return
        names = "\n".join("  - " + n["name"] for n in added)
        if not messagebox.askyesno("Install into G HUB?",
                                   f"Add {len(added)} preset(s) to G HUB:\n{names}\n\n"
                                   f"Your current settings.db is backed up first to:\n{BACKUP_DIR}\n\nContinue?"):
            return
        before = sha256(LIVE_DB)
        backup = self.backup_live("before-install")
        pending = os.path.join(BACKUP_DIR, "pending-install.db")
        if os.path.exists(pending):
            os.remove(pending)
        cv.write_new_db(LIVE_DB, pending, cfg, added)
        self.require_closed("install presets")
        if sha256(LIVE_DB) != before:
            os.remove(pending)
            raise SystemExit("G HUB's settings changed while preparing the install. Nothing was changed - try again.")
        shutil.copyfile(pending, LIVE_DB)
        os.remove(pending)
        back = cv.read_config(LIVE_DB)
        ids = {c["id"] for c in back["cards"]["cards"]}
        if not all(n["id"] in ids for n in added):
            shutil.copyfile(backup, LIVE_DB)
            raise SystemExit("Install verification failed - the backup was put back.")
        self.show(f"Installed {len(added)} preset(s) into G HUB.\nBackup: {backup}\n\n{text}")
        if messagebox.askyesno("Installed", "Presets installed. Open G HUB now?\n\n"
                               f"Look for them under your {self.mic().label}'s presets.\n"
                               "If anything looks wrong, close G HUB and use 'Restore a backup...'."):
            self.open_ghub()

    def backup_live(self, tag):
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        dst = os.path.join(BACKUP_DIR, f"settings-{stamp}-{tag}.db")
        shutil.copyfile(LIVE_DB, dst)
        if sha256(dst) != sha256(LIVE_DB):
            raise SystemExit("Backup copy did not match - nothing was changed.")
        return dst

    @guarded
    def restore(self):
        backups = sorted(glob.glob(os.path.join(BACKUP_DIR, "settings-*.db")))
        if not backups:
            messagebox.showinfo("GMicConvert", f"No backups yet in:\n{BACKUP_DIR}")
            return
        pick = filedialog.askopenfilename(initialdir=BACKUP_DIR, initialfile=os.path.basename(backups[-1]),
                                          filetypes=[("settings backup", "settings-*.db")])
        if not pick:
            return
        cv.read_config(pick)  # sanity check: it is a readable G HUB settings.db
        self.require_closed("restore a backup")
        if not messagebox.askyesno("Restore backup?", f"Replace G HUB's settings.db with:\n{pick}\n\n"
                                   "Your current settings.db is backed up first."):
            return
        current = self.backup_live("before-restore")
        shutil.copyfile(pick, LIVE_DB)
        self.show(f"Restored:\n{pick}\n\nPrevious settings saved as:\n{current}")
        self.load_presets(silent=True)

    @guarded
    def open_ghub(self):
        if MACOS:
            if subprocess.run(["open", "-a", GHUB_MAC_APP]).returncode != 0:
                raise SystemExit(f"Couldn't open the '{GHUB_MAC_APP}' app. Open G HUB from Applications.")
            return
        if not os.path.exists(GHUB_EXE):
            raise SystemExit(f"G HUB not found at:\n{GHUB_EXE}")
        os.startfile(GHUB_EXE)

    @guarded
    def open_backups(self):
        os.makedirs(BACKUP_DIR, exist_ok=True)
        open_path(BACKUP_DIR)


LAUNCHERS = {"py.exe", "pyw.exe", "python.exe", "python3.exe"}


def owns_console():
    """True if the console window exists only for this program (e.g. the .py was
    double-clicked), rather than being a terminal the user already had open."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    if not k32.GetConsoleWindow():
        return False
    pids = (wintypes.DWORD * 16)()
    n = k32.GetConsoleProcessList(pids, 16)
    if not 1 <= n <= 16:
        return False
    for pid in pids[:n]:
        if pid == os.getpid():
            continue
        # Other attached processes are fine only if they are Python launchers (py.exe -> python.exe).
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            buf, size = ctypes.create_unicode_buffer(512), wintypes.DWORD(512)
            if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return False
            if os.path.basename(buf.value).lower() not in LAUNCHERS:
                return False
        finally:
            k32.CloseHandle(h)
    return True


def relaunch_without_console():
    """If started with a console window of its own, restart under pythonw so no
    terminal window stays open. Returns True if this process should just exit."""
    if os.name != "nt" or "--smoke-test" in sys.argv or os.path.basename(sys.executable).lower() != "python.exe":
        return False
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    try:
        if not os.path.exists(pythonw) or not owns_console():
            return False
        subprocess.Popen([pythonw, "-I", os.path.abspath(__file__), *sys.argv[1:]], close_fds=True,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    if relaunch_without_console():
        sys.exit(0)
    app = App()
    if "--smoke-test" in sys.argv:  # build the window, then close it (used for testing)
        app.after(1500, app.destroy)
    app.mainloop()
