# GMicConvert

Convert community **Blue VO!CE presets made for the Yeti X** into **presets for the Logitech G Yeti 2** in Logitech G HUB.

G HUB stores Yeti X presets (`BLUE_VOICE_2_SETTINGS`) and Yeti 2 presets (`MICROPHONE_PRESET`) in two different formats, so a Yeti X preset never shows up for a Yeti 2. GMicConvert reads the Yeti X presets you already have in G HUB and builds matching Yeti 2 presets, mapping as many settings as it can. It also gives you a report of anything it had to approximate or leave out.

> Unofficial tool, not affiliated with or endorsed by Logitech. It edits G HUB's settings file, so read **Safety** first.

## Supported mics

| Convert from | Convert to |
|---|---|
| Yeti X (Blue VO!CE presets) | Yeti 2 |

Want another mic? See [CONTRIBUTING.md](CONTRIBUTING.md). Adding one means writing a single mapping function.

## Requirements

- **Windows or macOS** with Logitech G HUB installed, and a Yeti 2 that has been connected at least once. G HUB creates the Yeti 2 factory preset that GMicConvert uses as a template. On **Linux** you can convert presets from a `settings.db` copied from such a PC; see [Using your presets on Linux](#using-your-presets-on-linux).
- Python 3.9 or newer with tkinter. There are no other dependencies.
  - Windows and macOS: the installer from [python.org](https://www.python.org/downloads/) includes tkinter. With Homebrew on macOS, also run `brew install python-tk`.
  - Linux: `sudo dnf install python3-tkinter` (Fedora), `sudo apt install python3-tk` (Debian/Ubuntu) or `sudo pacman -S tk` (Arch). On immutable distros such as Bazzite or Silverblue, run it inside a distrobox or toolbox.

> **macOS support is new and not yet tested on a Mac.** G HUB's data folder there is assumed to be `~/Library/Application Support/lghub`. Please open an issue if yours is somewhere else.

## Quick start (GUI)

1. Download or clone this repo.
2. Start the app:
   - **Windows:** double-click **`GMicConvert.bat`** or `gmicconvert_gui.py`. No terminal window is left behind.
   - **macOS:** double-click **`GMicConvert.command`**. The first time, you may need to right-click it and choose **Open**.
   - **Linux:** run `./gmicconvert.sh`.
   - Anywhere: `python3 gmicconvert_gui.py`.
3. Your Yeti X presets are listed on the left. By default they're read from G HUB's own data.
4. Pick your mic under **Convert to**. Select the presets you want and click **Preview conversion** to see exactly what will change. Preview writes nothing.
5. Close G HUB **completely**, including the tray icon (Windows: right-click it, then **Quit**; macOS: menu-bar icon, then **Quit**). The status bar shows when it's closed.
6. Click **Install into G HUB**. GMicConvert backs up your current settings first, then adds the presets.
7. Click **Open G HUB**. The new presets are under your Yeti 2, named `<original name> (Yeti 2)`.

If something looks wrong, close G HUB and click **Restore a backup...**.

## Using your presets on Linux

G HUB doesn't run on Linux, but **the Yeti 2 stores the active preset on the mic itself**. So you can:

1. Install the converted presets on a Windows PC as described above.
2. In G HUB, select the preset you want for your Yeti 2.
3. Unplug the mic and plug it into your Linux machine. It keeps that preset's sound.

The GUI also runs on Linux. G HUB doesn't exist there, so **Install into G HUB** is turned off, but you can still convert: copy `settings.db` from a Windows PC, open it in GMicConvert as both the source and the target, and use **Save as new file**. Then copy the result back to the Windows PC.

You still need a Windows machine whenever you want to change presets. A Windows virtual machine with the mic passed through over USB might also work, but that's untested. Sending presets straight to the mic from Linux is being worked on: the mic's USB control protocol has been mostly decoded. Help is welcome; see the [issue tracker](https://github.com/Zatho-Volkith/GMicConvert/issues).

## Safety

- **Automatic backup.** Every install and restore first copies your current `settings.db` to `backups\settings-<date>-<time>-<reason>.db`, and checks that the copy matches the original.
- **G HUB must be closed.** Install and restore won't run while G HUB is running. G HUB rewrites the file on exit and would undo the change or corrupt it.
- **Additive only.** GMicConvert never edits or deletes your existing presets or profiles. It only adds new preset cards, and it skips a preset if one with the same name already exists.
- **Verified writes.** Each write is checked with SQLite's integrity check and re-read. If an install doesn't verify, the backup is put back.
- **Save as new file.** If you'd rather not touch G HUB at all, this writes a converted copy somewhere else, and you can swap it in by hand.

G HUB keeps its data in `%LOCALAPPDATA%\LGHUB\settings.db` on Windows, and presumably in `~/Library/Application Support/lghub/settings.db` on macOS. To try everything on a copy first, put a copy of that folder somewhere and point the app at it:

```bat
set GMIC_LGHUB_DIR=C:\path\to\copy\of\LGHUB
python gmicconvert_gui.py
```

On macOS: `GMIC_LGHUB_DIR=~/path/to/copy python3 gmicconvert_gui.py`.

The status bar then shows `[TEST FOLDER]`.

## Command line

```bat
:: list the Yeti X presets in a settings.db (or a .json export)
python convert.py --list "%LOCALAPPDATA%\LGHUB\settings.db"

:: write a NEW settings.db with converted presets (never overwrites; refuses to write inside the live G HUB folder)
python convert.py SOURCE.db TARGET.db OUT.db [--to yeti2] [--name "Preset name" ...] [--keep-auto-gain]
```

- `SOURCE` is a settings.db or a `.json` file holding Yeti X presets. The JSON can be a single card, a list of cards, or a bare `blueVoice2Settings` object.
- `TARGET` is a settings.db from the machine with the Yeti 2. It supplies the template and the base for the output.
- `OUT` is the new file to create.

## How settings are mapped

| Yeti X (Blue VO!CE) | Yeti 2 | Notes |
|---|---|---|
| High-pass filter | High-pass filter | Exact |
| De-esser, De-popper | De-esser, De-popper | `maxAttenuation` maps to `attenuation`, `width` maps to `widthQ` |
| Compressor | Compressor | Post-gain is **dropped**: the Yeti 2 has no matching field |
| Noise gate | Noise gate | Yeti X has one switch for compressor and gate together, so the gate follows the compressor switch |
| Limiter (attack, release, boost) | Limiter | |
| Noise reduction | AI noise reduction | **Approximated**: sensitivity ≤ 3 becomes LOW, anything higher becomes MEDIUM. Bias, attenuation and release are dropped |
| 3-band EQ | Parametric EQ (10 bands) | Each band goes into the nearest Yeti 2 band. Gain is fitted to ±12 dB in 0.05 dB steps; Q to 1/32 steps, max ≈7.97 (the mic stores Q in one byte) |
| Input gain | — | The Yeti 2 stores gain per profile, not per preset, so set it by hand |
| — | Polar pattern, auto gain | Polar pattern stays at the Yeti 2 default. Auto gain is turned off unless you pick *Keep Yeti 2 auto gain on* |

**Range limits.** The Yeti 2 accepts a narrower range for some settings than the Yeti X does, for example a high-pass filter of 60–300 Hz and a noise-gate threshold of −70 to −35 dB. Values outside the mic's range are clamped to the nearest allowed value, and each one is listed in the report. These ranges were read from the mic itself (firmware release/1.1).

### Known limitations

- The Yeti 2 screen in G HUB doesn't show advanced controls for attack, release, hold, ratio, width, limiter boost or EQ Q. Their values are copied over **assuming the same units** as the Yeti X; these show up as "assumed" in the report. They haven't been checked by ear or measured yet, so listen before you rely on them, and please report what you find.
- AI noise reduction level HIGH is never written, because it hasn't been confirmed to exist.
- Tested with G HUB 2026.7 on Windows. A future G HUB update could change the format.
- If G HUB cloud sync is on, it might replace local changes. Please open an issue if you see that happen.

## Development

```bat
python -m unittest -v
```

The GUI helper tests are skipped automatically if tkinter isn't installed.

The tests run on a synthetic settings.db built from `tests/fixtures/`, which holds the Yeti 2 factory preset and a made-up Yeti X preset. Real G HUB data isn't needed, and it should **never be committed**, because `settings.db` contains device serial numbers and your whole configuration. `.gitignore` excludes `*.db`, `LGHUB*/`, `backups/` and `out/`.

## License

[GPL-3.0](LICENSE). You're free to use, share and modify GMicConvert. If you distribute a modified version, it must also be open source under the GPL. Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
