"""Tests for convert.py. Run from the repo root:  python -m unittest -v

Uses a synthetic settings.db built from tests/fixtures (no real G HUB data).
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, ROOT)
import convert as cv  # noqa: E402


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def make_db(path, cards):
    """Create a minimal G HUB-shaped settings.db holding the given cards."""
    cfg = {"cards": {"cards": cards}, "profiles": {"profiles": []}}
    con = sqlite3.connect(path)
    with con:
        con.execute("create table data (_id INTEGER PRIMARY KEY, _date_created DATETIME, file BLOB)")
        con.execute("create table snapshots (_id INTEGER PRIMARY KEY, _date_created DATETIME, file BLOB)")
        con.execute("insert into data values (1, CURRENT_TIMESTAMP, ?)", (cv.serialize(cfg),))
    con.close()
    return cfg


class ConvertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.factory = load("yeti2_factory_preset.json")
        self.sample = load("sample_yetix_preset.json")
        self.src = os.path.join(self.tmp, "source.db")
        self.tgt = os.path.join(self.tmp, "target.db")
        make_db(self.src, [self.sample, json.loads(json.dumps(self.sample)) | {"id": "dupe"}])
        make_db(self.tgt, [self.factory])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def convert_sample(self, keep_auto_gain=False):
        new, rep = cv.convert(self.sample, self.factory, keep_auto_gain)
        return new, new["microphonePreset"]["logivoice"], rep

    def test_envelope(self):
        new, _, _ = self.convert_sample()
        self.assertEqual(new["attribute"], "MICROPHONE_PRESET")
        self.assertEqual(new["deviceSignature"], "MICROPHONE.yeti_2")
        self.assertEqual(new["category"], "custom")
        self.assertEqual(new["name"], "Sample Warm Voice (Yeti 2)")
        self.assertNotIn("readOnly", new)
        self.assertNotEqual(new["id"], self.factory["id"])
        self.assertIn("readOnly", self.factory, "template must not be mutated")

    def test_module_mapping(self):
        _, lv, _ = self.convert_sample()
        self.assertEqual(lv["hpf"], lv["hpf"] | {"state": "ENABLED", "frequency": 70})
        self.assertEqual(lv["deesser"]["state"], "ENABLED")
        self.assertEqual(lv["deesser"]["attenuation"], -18)
        self.assertEqual(lv["deesser"]["widthQ"], 1.5)
        self.assertEqual(lv["depopper"]["state"], "DISABLED")
        self.assertEqual(lv["compressor"]["ratio"], 4)
        self.assertEqual(lv["compressor"]["threshold"], -15)
        self.assertEqual(lv["noiseGate"]["state"], "ENABLED")
        self.assertEqual(lv["noiseGate"]["hold"], 40)
        self.assertEqual(lv["limiter"]["boost"], 1)
        self.assertEqual(lv["aiNr"], lv["aiNr"] | {"state": "ENABLED", "level": "MEDIUM"})

    def test_eq(self):
        _, lv, rep = self.convert_sample()
        eq = lv["eq"]
        self.assertEqual(eq["settings"][eq["activeSettingIndex"]]["displayType"], "PARAMETRIC")
        p = {x["type"]: x["data"] for x in eq["settings"][eq["activeSettingIndex"]]["parameters"]}
        bands = sorted((f, g, q) for f, g, q in zip(p["FREQUENCIES"], p["GAINS"], p["Q_FACTORS"]) if g)
        # +15 dB clamped to +12; Q rounded to the mic's 1/32 steps (1.2 -> 1.1875, 0.8 -> 0.8125)
        self.assertEqual(bands, [(120, 4, 1.1875), (2500, -2.5, 2), (8000, 12.0, 0.8125)])
        self.assertIn("APPROX", rep.text())

    def test_auto_gain(self):
        new, _, _ = self.convert_sample()
        self.assertNotIn("autoGain", new["microphonePreset"])
        new, _, _ = self.convert_sample(keep_auto_gain=True)
        self.assertEqual(new["microphonePreset"]["autoGain"], self.factory["microphonePreset"]["autoGain"])

    def test_dropped_fields_reported(self):
        text = self.convert_sample()[2].text()
        for field in ("compressorPostGain", "inputGain", "noiseReduction.bias"):
            self.assertIn(field, text)

    def test_in_range_values_untouched(self):
        text = self.convert_sample()[2].text()
        self.assertNotIn("outside the mic's range", text)
        self.assertNotIn("rounded to the mic's step", text)

    def test_out_of_range_values_clamped(self):
        s = self.sample["blueVoice2Settings"]["settings"]
        s["highPassFilter"]["frequency"] = 40           # Yeti 2 hpf is 60..300 Hz
        s["gatingCompressor"]["noiseGateThreshold"] = -21  # Yeti 2 gate threshold is -70..-35 dB
        s["deEsser"]["width"] = 1.3                     # widthQ travels in 1/8 steps
        s["deEsser"]["frequency"] = 6000.4
        _, lv, rep = self.convert_sample()
        self.assertEqual(lv["hpf"]["frequency"], 60)
        self.assertEqual(lv["noiseGate"]["threshold"], -35)
        self.assertEqual(lv["deesser"]["widthQ"], 1.25)
        self.assertEqual(lv["deesser"]["frequency"], 6000)
        self.assertIsInstance(lv["deesser"]["frequency"], int)
        text = rep.text()
        self.assertIn("hpf.frequency = 40", text)
        self.assertIn("set to 60", text)
        self.assertIn("noiseGate.threshold = -21", text)

    def test_eq_q_and_gain_fit_the_mic(self):
        eq = self.sample["blueVoice2Settings"]["settings"]["multiBandEq"]
        eq["lowBandFilter"]["q"] = 8        # > 255/32: does not fit the mic's Q byte
        eq["midBandFilter"]["gain"] = -2.53  # gain moves in 0.05 dB steps
        _, lv, rep = self.convert_sample()
        p = {x["type"]: x["data"] for x in lv["eq"]["settings"][lv["eq"]["activeSettingIndex"]]["parameters"]}
        bands = {f: (g, q) for f, g, q in zip(p["FREQUENCIES"], p["GAINS"], p["Q_FACTORS"]) if g}
        self.assertEqual(bands[120], (4, 255 / 32))
        self.assertEqual(bands[2500], (-2.55, 2))
        self.assertIn("eq.band", rep.text())

    def test_factory_presets_fit_limits(self):
        """The Yeti 2 limits must accept G HUB's own factory values (cross-check of the decode)."""
        for mod, fields in cv.YETI2_LIMITS.items():
            for key, (lo, hi, step) in fields.items():
                v = self.factory["microphonePreset"]["logivoice"].get(mod, {}).get(key)
                if v is not None:
                    self.assertTrue(lo <= v <= hi, f"{mod}.{key}={v} outside {lo}..{hi}")
                    self.assertEqual(cv.fit(v, lo, hi, step), v)

    def test_ghub_data_dir_per_os(self):
        win = cv.ghub_data_dir("win32", {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"})
        self.assertEqual(win, os.path.join(r"C:\Users\x\AppData\Local", "LGHUB"))
        self.assertIsNone(cv.ghub_data_dir("win32", {}))
        mac = cv.ghub_data_dir("darwin", {"HOME": "/Users/x"})
        self.assertEqual(mac, os.path.join("/Users/x", "Library", "Application Support", "lghub"))
        self.assertIsNone(cv.ghub_data_dir("linux", {"HOME": "/home/x"}))

    def test_dedupe(self):
        entries = cv.dedupe(cv.load_source_cards(self.src))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["dupes"], 1)

    def test_json_source(self):
        cards = cv.load_source_cards(os.path.join(FIX, "sample_yetix_preset.json"))
        self.assertEqual([c["name"] for c in cards], ["Sample Warm Voice"])

    def test_write_new_db_and_skip_existing(self):
        cfg = cv.read_config(self.tgt)
        results = cv.convert_into(cfg, cv.dedupe(cv.load_source_cards(self.src)))
        added = [r[1] for r in results if r[1]]
        out = os.path.join(self.tmp, "out.db")
        self.assertEqual(cv.write_new_db(self.tgt, out, cfg, added), 2)
        back = cv.read_config(out)
        self.assertEqual(back["cards"]["cards"][0], self.factory)
        # converting again into the output skips the existing name
        again = cv.convert_into(back, cv.dedupe(cv.load_source_cards(self.src)))
        self.assertIsNone(again[0][1])
        self.assertIn("already has", again[0][3])

    def test_serialize_round_trip(self):
        con = sqlite3.connect(self.tgt)
        raw = con.execute("select file from data where _id=1").fetchone()[0]
        con.close()
        self.assertEqual(cv.serialize(json.loads(raw)), raw)

    def test_cli_refuses_existing_output_and_inputs(self):
        def run(*args):
            return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "convert.py"), *args],
                                  capture_output=True, text=True)
        self.assertNotEqual(run(self.src, self.tgt, self.tgt).returncode, 0)
        out = os.path.join(self.tmp, "cli.db")
        self.assertEqual(run(self.src, self.tgt, out).returncode, 0)
        self.assertNotEqual(run(self.src, self.tgt, out).returncode, 0)  # exists now

    def test_registry_with_another_mic(self):
        """A new TargetMic works end to end without touching the generic code."""
        seen = []
        fake = cv.TargetMic("fake", "Fake Mic", "MICROPHONE.fake", " (Fake)",
                            lambda s, new, rep, keep: seen.append(s) or rep.set("x", 1))
        template = dict(self.factory, deviceSignature="MICROPHONE.fake")
        cfg = {"cards": {"cards": [template]}}
        results = cv.convert_into(cfg, cv.dedupe(cv.load_source_cards(self.src)), mic=fake)
        new = results[0][1]
        self.assertEqual((new["name"], new["deviceSignature"]), ("Sample Warm Voice (Fake)", "MICROPHONE.fake"))
        self.assertEqual(seen, [self.sample["blueVoice2Settings"]["settings"]])
        with self.assertRaises(SystemExit) as e:
            cv.find_template({"cards": {"cards": [self.factory]}}, fake)
        self.assertIn("Fake Mic", str(e.exception.code))

    def test_every_target_is_well_formed(self):
        for key, t in cv.TARGETS.items():
            self.assertEqual(key, t.key)
            self.assertTrue(t.device_signature.startswith("MICROPHONE."), key)
            self.assertTrue(callable(t.mapper), key)
        self.assertIn(cv.DEFAULT_TARGET, cv.TARGETS)

    def test_cli_refuses_live_folder(self):
        fake_local = os.path.join(self.tmp, "local")
        os.makedirs(os.path.join(fake_local, "LGHUB"))
        env = dict(os.environ, LOCALAPPDATA=fake_local)
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "convert.py"), self.src, self.tgt,
                            os.path.join(fake_local, "LGHUB", "x.db")], capture_output=True, text=True, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("live G HUB folder", r.stderr)


if __name__ == "__main__":
    unittest.main()
