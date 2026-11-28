# GMicConvert: macOS port handoff

Paste this file into Claude Code on the Mac, or say: "read instructions.md and follow it".

## What this project is

GMicConvert (https://github.com/Zatho-Volkith/GMicConvert) converts community **Blue VO!CE presets made for the Yeti X** into **Logitech G Yeti 2** presets inside Logitech G HUB's `settings.db`. It's plain Python 3.9+, stdlib only, and works on Windows. **Goal of this session: make it work on macOS too.**

Read `README.md` and `CONTRIBUTING.md` in the repo first.

## Rules (important)

- **Work on copies only.** Never write to the live G HUB data folder unless I explicitly say so in this session.
- **Quit G HUB fully before copying or installing.** That means the menu-bar icon → Quit, and also check `pgrep -il lghub`. G HUB rewrites `settings.db` when it exits.
- **Never commit `settings.db` or anything from the G HUB data folder.** It contains device serial numbers and my whole config. `.gitignore` already blocks `*.db`.
- Report findings before writing code when something about the format is uncertain.

## What's already known (from Windows, G HUB 2026.7)

- `settings.db` is SQLite with tables `data(_id, _date_created, file BLOB)` and `snapshots` (empty). **Row `_id = 1` holds the entire config as UTF-8 JSON.** `json.dumps(cfg, indent=2, ensure_ascii=False).encode()` reproduces G HUB's bytes exactly.
- Open it read-only with `sqlite3.connect("file:PATH?mode=ro&immutable=1", uri=True)`.
- Presets are in `cards.cards[]`.
  - **Yeti X** presets: `attribute: "BLUE_VOICE_2_SETTINGS"`, settings in `blueVoice2Settings.settings`.
  - **Yeti 2** presets: `attribute: "MICROPHONE_PRESET"`, `deviceSignature: "MICROPHONE.yeti_2"`, `category: "custom"`, settings in `microphonePreset.logivoice`.
  - The factory template is the read-only card named `DEFAULT_NAME_MICROPHONE_PRESET`.
- Converted presets are stored **on the mic itself** once G HUB applies them. Confirmed: a preset applied on Windows keeps working when the mic is plugged into Linux.

## Tasks for the Mac

1. **Find G HUB's data folder on macOS.** It's probably `~/Library/Application Support/lghub/`; also check `~/Library/Application Support/LGHUB/` and search for `settings.db`. Report the path to me.
2. **Quit G HUB, then copy that folder** somewhere like `~/GMicConvert-data/`, outside the repo.
3. **Confirm the format matches** on the copy: the `data` table, row 1 as JSON, and the Yeti 2 factory card present with the same `deviceSignature`. Run `python3 convert.py --list COPY/settings.db`. Report any differences before changing code.
4. **Verify the macOS code paths. They were written on Windows and never run on a Mac.**
   - `convert.py` → `ghub_data_dir()` assumes `~/Library/Application Support/lghub`. Fix it if step 1 found something else.
   - `gmicconvert_gui.py`:
     - `GHUB_PROCS`: run `ps -axo comm=` while G HUB is running and check that the real process names are listed. Note that `lghub_updater` is deliberately ignored.
     - `GHUB_MAC_APP = "lghub"`: check the app's real name in `/Applications`, since **Open G HUB** uses `open -a`.
     - `open_path()` uses `open`; check that **Open backups folder** works.
   - `GMicConvert.command`: check that double-clicking it in Finder starts the GUI. It may need right-click → Open the first time, and `chmod +x` if the executable bit was lost.
   - tkinter: python.org Python includes it. Homebrew Python needs `brew install python-tk`.
5. **Tests:** `python3 -m unittest -v` must pass on the Mac. Add a test for anything you change.
6. **Test the GUI against the copy** using the `GMIC_LGHUB_DIR` environment variable, which points the app at a test folder: preview, save as, install, restore.
7. **Ask me before** doing a real install into the live G HUB folder on the Mac.
8. Update the README (requirements, quick start per OS, data paths), commit, and push. Ask me before making a new release.
