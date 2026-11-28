# Contributing to GMicConvert

Thanks for helping! The most useful contribution is **support for another microphone**. This guide walks you through adding one safely. Bug reports, by-ear test results and fixes are welcome too.

By contributing, you agree that your contribution is licensed under the project's [GPL-3.0 license](LICENSE).

## Ground rules

1. **Never commit your real `settings.db`, or anything from your `LGHUB` folder.** It contains your device serial numbers and your whole G HUB configuration. `.gitignore` blocks `*.db`, but double-check `git status` before each commit anyway. If you need to share preset data in an issue, paste **only the preset card's JSON**, and remove serials or anything personal first.
2. **Work on copies.** Close G HUB completely (tray icon → **Quit**), copy `%LOCALAPPDATA%\LGHUB` somewhere else, and point the tools at that copy. Don't experiment on the live folder.
3. **Be honest in the report.** If you can't confirm how a field maps, mark it `ASSUMED`, or use `rep.warn(...)` / `rep.drop(...)`, rather than presenting a guess as fact.

## How it works (2-minute version)

- G HUB stores its whole configuration as **one JSON document** in `settings.db`, an SQLite file. The JSON is in table `data`, row `_id = 1`.
- Presets are **cards** in `cards.cards[]`.
  - Yeti X (Blue VO!CE) presets: `"attribute": "BLUE_VOICE_2_SETTINGS"`, with settings in `blueVoice2Settings.settings`.
  - Newer Logitech mics: `"attribute": "MICROPHONE_PRESET"` and a `deviceSignature` such as `"MICROPHONE.yeti_2"`, with settings in `microphonePreset`.
- Every mic of this kind has a read-only **factory preset** named `DEFAULT_NAME_MICROPHONE_PRESET`. GMicConvert copies it as a template, so every field the mic expects is present. It then overwrites only the fields it can map.
- In `convert.py`:
  - **`TARGETS`** lists the supported target mics.
  - Each entry is a **`TargetMic`** with a mapper function that fills in the template copy from the Blue VO!CE settings.
  - Everything else is shared by all mics: the preset card's outer fields (new id, name, `category`, `deviceSignature`), finding the template, writing, verification and the safety checks.

## Adding a new target mic

### 1. Find the mic's preset format

1. Connect the mic, open G HUB, and create a custom preset named `ZZtest`.
2. Close G HUB fully and copy the `LGHUB` folder.
3. Find the factory card and your `ZZtest` card in the copy:

   ```bat
   python -I -c "import sqlite3,json;c=sqlite3.connect('file:COPY/settings.db?mode=ro&immutable=1',uri=True);cfg=json.loads(c.execute('select file from data where _id=1').fetchone()[0]);[print(x['name'],x.get('deviceSignature'),x['id']) for x in cfg['cards']['cards'] if x['attribute']=='MICROPHONE_PRESET']"
   ```

4. **Probe the units.** Change `ZZtest` to distinctive values: turn every module on, set the de-esser to 5500 Hz, the threshold to −35, an EQ band to 150 Hz +5 dB, and so on. Then save, close G HUB, copy again, and diff the old `ZZtest` card against the new one. This shows which JSON field each control writes to, and in what units (dB, Hz, ms). Write down anything G HUB doesn't let you change. Those fields have to be assumed.

### 2. Add it to `convert.py`

1. Write a mapper next to `map_to_yeti2`. It receives `(bv2_settings, new_card, report, keep_auto_gain)` and edits `new_card` **in place**:

   ```python
   def map_to_mymic(s, new, rep, keep_auto_gain):
       mp = new["microphonePreset"]
       if (h := s.get("highPassFilter")):
           mp["..."]["state"] = state(h.get("enabled", True))
           put(rep, mp["..."], "frequency", h, "frequency", "hpf")
       ...
   ```

   Use the existing helpers:
   - `put(...)` copies a value and logs it in the report.
   - `state(bool)` gives `"ENABLED"` / `"DISABLED"`.
   - `rep.warn(...)` logs an approximation.
   - `rep.drop(...)` logs a setting that has no equivalent.
   - The `ASSUMED` note marks units you couldn't confirm.

   If your mic uses the same `logivoice` block as the Yeti 2, you may be able to reuse `map_to_yeti2` or parts of it.

2. Register it in `TARGETS`:

   ```python
   TargetMic("mymic", "My Mic", "MICROPHONE.my_mic", " (My Mic)", map_to_mymic),
   ```

   It appears automatically in the GUI's **Convert to** list and in `convert.py --to`.

3. Optional but recommended: pass `limits={module: {field: (min, max, step)}}` with the ranges the mic accepts (see `YETI2_LIMITS`). Converted values are then clamped and rounded to fit, and each change is reported. Probe the ranges by dragging each slider to its ends in G HUB.

### 3. Add tests

- Put the mic's **factory preset** card in `tests/fixtures/<mic>_factory_preset.json`. Check it first: factory presets are generic, but strip anything that looks like a serial number or a personal name.
- Add tests to `tests/test_convert.py` that convert `sample_yetix_preset.json` and check the important fields. `test_module_mapping` and `test_eq` are good models.
- Run `python -m unittest -v` and make sure everything passes.

### 4. Try it for real, on a backup

Use **Install into G HUB**, which backs up your settings automatically. Check that the preset appears under the mic and sounds right. If not, use **Restore a backup...**. Say in your pull request what you tested by ear.

## Pull request checklist

- [ ] No `settings.db`, `LGHUB` data or personal info in the diff
- [ ] New mic registered in `TARGETS`, with a mapper and a factory-preset fixture
- [ ] `python -m unittest -v` passes
- [ ] README's mapping table / supported-mics list updated
- [ ] PR says which G HUB version you used and what you confirmed by ear vs. assumed

## Other contributions

- **By-ear reports** for the assumed Yeti 2 values (attack, release, hold, ratio, width, limiter boost, EQ Q) are very welcome. Open an issue with what you heard.
- **Other source formats** (presets from mics other than the Yeti X): open an issue first with an example card, with personal info removed.
- **Bugs:** include your G HUB version, Windows version, and the conversion report text.
