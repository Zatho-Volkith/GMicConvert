"""Convert Yeti X Blue VO!CE presets (BLUE_VOICE_2_SETTINGS cards) into
presets for other mics (MICROPHONE_PRESET cards) inside a COPY of G HUB's
settings.db. Supported target mics are listed in TARGETS near the bottom.

Safety:
  * Inputs are opened read-only (sqlite immutable mode).
  * Output is always a NEW file; existing files are never overwritten.
  * Refuses to write anywhere inside the live G HUB data folder
    (Windows: %LOCALAPPDATA%\\LGHUB, macOS: ~/Library/Application Support/lghub).

Usage:
  python convert.py --list SOURCE
  python convert.py SOURCE TARGET OUT [--to MIC] [--name NAME ...] [--keep-auto-gain]

  SOURCE  settings.db (or a .json card / list of cards) holding Yeti X presets
  TARGET  settings.db copy from the target mic's machine (used as the base + template)
  OUT     path for the new settings.db to create (must not exist)
  MIC     target mic key (default: yeti2); see --help for the list
"""
import argparse
import copy
import json
import os
import shutil
import sqlite3
import sys
import uuid
from dataclasses import dataclass, field
from typing import Callable

FACTORY_NAME = "DEFAULT_NAME_MICROPHONE_PRESET"  # name G HUB gives each mic's read-only factory preset

# Yeti 2 specifics (used by map_to_yeti2 / the "yeti2" entry in TARGETS)
YETI2_SIG = "MICROPHONE.yeti_2"
NAME_SUFFIX = " (Yeti 2)"
EQ_GAIN_LIMIT = 12.0  # the mic stores EQ gain as (dB + 12) * 20, so -12..+12 dB in 0.05 dB steps
EQ_GAIN_STEP = 0.05
EQ_Q_STEP = 1 / 32    # EQ Q travels as one byte of Q * 32 ...
EQ_Q_MAX = 255 / 32   # ... so the largest Q the mic can hold is ~7.97

# Fields whose meaning/units are carried across on assumption (not confirmed
# by probing G HUB, because the Yeti 2 UI does not expose these controls).
ASSUMED = "assumed same units (not confirmable in the Yeti 2 UI)"


# ---------------------------------------------------------------- db helpers
def open_ro(path):
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True)


def read_config(db_path):
    con = open_ro(db_path)
    try:
        row = con.execute("select file from data where _id=1").fetchone()
    finally:
        con.close()
    if row is None:
        sys.exit(f"{db_path}: no row _id=1 in table 'data' - not a G HUB settings.db?")
    return json.loads(row[0])


def serialize(cfg):
    # Verified to reproduce G HUB's stored bytes exactly on an unmodified db.
    return json.dumps(cfg, indent=2, ensure_ascii=False).encode("utf-8")


def ghub_data_dir(platform=None, environ=None):
    """Where G HUB keeps settings.db on this OS, or None where G HUB doesn't exist (Linux)."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    if platform.startswith("win"):
        base = environ.get("LOCALAPPDATA")
        return os.path.join(base, "LGHUB") if base else None
    if platform == "darwin":
        # Not yet verified on a Mac; see instructions.md.
        home = environ.get("HOME") or os.path.expanduser("~")
        return os.path.join(home, "Library", "Application Support", "lghub")
    return None


def live_lghub_dir():
    d = ghub_data_dir()
    return os.path.normcase(os.path.realpath(d)) if d else None


def check_out_path(out, inputs):
    out_real = os.path.normcase(os.path.realpath(out))
    live = live_lghub_dir()
    if live and (out_real == live or out_real.startswith(live + os.sep)):
        sys.exit(f"Refusing to write inside the live G HUB folder: {out}")
    for p in inputs:
        if out_real == os.path.normcase(os.path.realpath(p)):
            sys.exit(f"Refusing to overwrite an input file: {out}")
    if os.path.exists(out):
        sys.exit(f"Output already exists (pick a new path): {out}")


# ------------------------------------------------------------ source presets
def load_source_cards(path):
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        items = data if isinstance(data, list) else [data]
        cards = []
        for it in items:
            if "blueVoice2Settings" in it:  # full card
                cards.append(it)
            elif "settings" in it and "description" in it:  # bare blueVoice2Settings
                cards.append({"attribute": "BLUE_VOICE_2_SETTINGS", "id": "json",
                              "name": it["description"].get("name", "Imported"),
                              "blueVoice2Settings": it})
        return cards
    cfg = read_config(path)
    return [c for c in cfg["cards"]["cards"] if c.get("attribute") == "BLUE_VOICE_2_SETTINGS"]


def dedupe(cards):
    """Collapse cards with identical name + settings (repeated imports)."""
    seen, out = {}, []
    for c in cards:
        key = (c["name"], json.dumps(c["blueVoice2Settings"]["settings"], sort_keys=True))
        if key in seen:
            seen[key]["dupes"] += 1
            continue
        entry = {"card": c, "dupes": 0}
        seen[key] = entry
        out.append(entry)
    return out


# ------------------------------------------------------------------ mapping
def state(flag):
    return "ENABLED" if flag else "DISABLED"


class Report:
    def __init__(self):
        self.lines = []

    def set(self, path, value, note=""):
        self.lines.append(("set", path, value, note))

    def drop(self, path, value, note):
        self.lines.append(("DROPPED", path, value, note))

    def warn(self, path, value, note):
        self.lines.append(("APPROX", path, value, note))

    def text(self):
        out = []
        for kind, path, value, note in self.lines:
            tail = f"   <- {note}" if note else ""
            out.append(f"    {kind:8} {path} = {value!r}{tail}")
        return "\n".join(out)

    def print(self):
        print(self.text())


def put(report, dst, key, src, skey, path, note=""):
    if skey in src:
        dst[key] = src[skey]
        report.set(path + "." + key, src[skey], note)


def map_eq(src_eq, eq, rep):
    """Place each of the 3 Blue VO!CE bands into the nearest-default band of
    the Yeti 2 PARAMETRIC slot. Untouched bands keep frequency/Q at 0 dB gain."""
    idx = next(i for i, s in enumerate(eq["settings"]) if s["displayType"] == "PARAMETRIC")
    params = {p["type"]: p for p in eq["settings"][idx]["parameters"]}
    gains, freqs, qs = params["GAINS"]["data"], params["FREQUENCIES"]["data"], params["Q_FACTORS"]["data"]
    for i in range(len(gains)):
        gains[i] = 0
    if not src_eq or not src_eq.get("enabled", True):
        rep.set("eq", "flat", "source EQ disabled/missing; PARAMETRIC slot left flat")
        eq["activeSettingIndex"] = idx
        return
    defaults = list(freqs)
    used = set()
    for band in ("lowBandFilter", "midBandFilter", "highBandFilter"):
        b = src_eq.get(band)
        if not b:
            continue
        slot = min((i for i in range(len(defaults)) if i not in used),
                   key=lambda i: abs(defaults[i] - b["frequency"]))
        used.add(slot)
        g = fit(b["gain"], -EQ_GAIN_LIMIT, EQ_GAIN_LIMIT, EQ_GAIN_STEP)
        q = fit(b["q"], EQ_Q_STEP, EQ_Q_MAX, EQ_Q_STEP)
        freqs[slot], gains[slot], qs[slot] = b["frequency"], g, q
        rep.set(f"eq.PARAMETRIC.band[{slot}]", {"freq": b["frequency"], "gain": g, "q": q},
                f"from {band}; Q scale {ASSUMED}")
        if g != b["gain"]:
            rep.warn(f"eq.band[{slot}].gain", b["gain"], f"fitted to the mic's +/-{EQ_GAIN_LIMIT:g} dB range; set to {g:g}")
        if q != b["q"]:
            rep.warn(f"eq.band[{slot}].q", b["q"], f"fitted to the mic's Q range {EQ_Q_STEP:g}..{EQ_Q_MAX:g}; set to {q:g}")
    eq["activeSettingIndex"] = idx


def map_to_yeti2(s, new, rep, keep_auto_gain):
    """Fill a copy of the Yeti 2 factory preset (`new`) from Blue VO!CE settings `s`."""
    mp = new["microphonePreset"]
    lv = mp["logivoice"]

    if (h := s.get("highPassFilter")):
        lv["hpf"]["state"] = state(h.get("enabled", True)); rep.set("hpf.state", lv["hpf"]["state"])
        put(rep, lv["hpf"], "frequency", h, "frequency", "hpf")

    if (d := s.get("deEsser")):
        t = lv["deesser"]; t["state"] = state(d.get("enabled", True)); rep.set("deesser.state", t["state"])
        put(rep, t, "threshold", d, "threshold", "deesser")
        put(rep, t, "frequency", d, "frequency", "deesser")
        put(rep, t, "attenuation", d, "maxAttenuation", "deesser")
        put(rep, t, "attack", d, "attack", "deesser", ASSUMED)
        put(rep, t, "release", d, "release", "deesser", ASSUMED)
        put(rep, t, "widthQ", d, "width", "deesser", "width -> widthQ, " + ASSUMED)

    if (d := s.get("dePopper")):
        t = lv["depopper"]; t["state"] = state(d.get("enabled", True)); rep.set("depopper.state", t["state"])
        put(rep, t, "threshold", d, "threshold", "depopper")
        put(rep, t, "frequency", d, "frequency", "depopper")
        put(rep, t, "attenuation", d, "maxAttenuation", "depopper")
        put(rep, t, "release", d, "release", "depopper", ASSUMED)
        put(rep, t, "widthQ", d, "width", "depopper", "width -> widthQ, " + ASSUMED)

    if (g := s.get("gatingCompressor")):
        on = g.get("compressorEnabled", True)
        c = lv["compressor"]; c["state"] = state(on); rep.set("compressor.state", c["state"])
        put(rep, c, "threshold", g, "compressorThreshold", "compressor")
        put(rep, c, "ratio", g, "compressorRatio", "compressor", ASSUMED)
        put(rep, c, "attack", g, "compressorAttack", "compressor", ASSUMED)
        put(rep, c, "release", g, "compressorRelease", "compressor", ASSUMED)
        if "compressorPostGain" in g:
            rep.drop("gatingCompressor.compressorPostGain", g["compressorPostGain"],
                     "no Yeti 2 field found; raise mic gain or limiter boost by ear")
        n = lv["noiseGate"]
        n["state"] = state(on)
        rep.warn("noiseGate.state", n["state"],
                 "Blue VO!CE has one switch for compressor+gate; gate follows it")
        put(rep, n, "threshold", g, "noiseGateThreshold", "noiseGate")
        put(rep, n, "attenuation", g, "noiseGateMaxAttenuation", "noiseGate")
        put(rep, n, "hold", g, "noiseGateHoldTime", "noiseGate", ASSUMED)
        put(rep, n, "release", g, "noiseGateRelease", "noiseGate", ASSUMED)

    if (l := s.get("hardLimiter")):
        t = lv["limiter"]; t["state"] = state(l.get("enabled", True)); rep.set("limiter.state", t["state"])
        put(rep, t, "attack", l, "attack", "limiter", ASSUMED)
        put(rep, t, "release", l, "release", "limiter", ASSUMED)
        put(rep, t, "boost", l, "boost", "limiter", ASSUMED)

    if (nr := s.get("noiseReduction")):
        a = lv["aiNr"]; a["state"] = state(nr.get("enabled", True))
        sens = nr.get("sensitivity", 3)
        a["level"] = "LOW" if sens <= 3 else "MEDIUM"
        rep.warn("aiNr", {"state": a["state"], "level": a["level"]},
                 f"from sensitivity={sens} (<=3 LOW, else MEDIUM; HIGH never written - unconfirmed)")
        for k in ("bias", "maxAttenuation", "release"):
            if k in nr:
                rep.drop(f"noiseReduction.{k}", nr[k], "AI noise reduction has only a level")

    map_eq(s.get("multiBandEq"), lv["eq"], rep)

    if "inputGain" in s:
        rep.drop("inputGain", s["inputGain"],
                 "stored per profile on the Yeti 2 (Microphone settings gain), not in presets; set it by hand")
    if keep_auto_gain:
        rep.set("autoGain", mp.get("autoGain"), "kept from template (--keep-auto-gain)")
    elif "autoGain" in mp:
        del mp["autoGain"]
        rep.set("autoGain", "off", "source uses manual input gain")
    rep.set("polarPattern", mp["polarPattern"]["activePattern"], "template default (Yeti X has no equivalent)")


# Value ranges the Yeti 2 itself reports (firmware release/1.1, read from its range
# table over USB). Every Yeti 2 factory preset in G HUB falls inside these.
# (min, max, step): values are clamped to the range and rounded to the step.
WQ = 0.125  # widthQ travels as 1/8 steps (1.375 -> 11)
YETI2_LIMITS = {
    "hpf":        {"frequency": (60, 300, 1)},
    "noiseGate":  {"threshold": (-70, -35, 1), "attenuation": (-50, -3, 1), "attack": (1, 200, 1),
                   "hold": (1, 1000, 1), "release": (1, 1000, 1)},
    "compressor": {"threshold": (-40, 0, 1), "attack": (1, 300, 1), "release": (50, 1000, 1),
                   "ratio": (1, 20, 1)},
    "deesser":    {"threshold": (-50, 0, 1), "frequency": (1000, 10000, 1), "widthQ": (WQ, 15, WQ),
                   "attack": (1, 200, 1), "release": (20, 1000, 1), "attenuation": (-40, 0, 1)},
    "depopper":   {"threshold": (-50, 0, 1), "frequency": (60, 500, 1), "widthQ": (WQ, 15, WQ),
                   "attack": (0, 200, 1), "release": (20, 1000, 1), "attenuation": (-40, 0, 1)},
    "limiter":    {"boost": (-12, 15, 1), "attack": (1, 10, 1), "release": (10, 500, 1)},
}


def fit(value, lo, hi, step):
    """Clamp to [lo, hi] and round to `step`; ints stay ints."""
    v = min(hi, max(lo, value))
    v = round(round(v / step) * step, 6)
    if v.is_integer() and (step >= 1 or isinstance(value, int)):
        return int(v)
    return v


def apply_limits(lv, limits, rep):
    """Clamp a preset's logivoice values to what the mic accepts, and report each change."""
    for mod, fields in limits.items():
        block = lv.get(mod)
        if not isinstance(block, dict):
            continue
        for key, (lo, hi, step) in fields.items():
            v = block.get(key)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            nv = fit(v, lo, hi, step)
            if nv != v:
                block[key] = nv
                why = "outside the mic's range" if not lo <= v <= hi else "rounded to the mic's step"
                rep.warn(f"{mod}.{key}", v, f"{why} {lo:g}..{hi:g}; set to {nv:g}")


# ------------------------------------------------------------- target mics
@dataclass(frozen=True)
class TargetMic:
    """One mic GMicConvert can convert presets *to*. See CONTRIBUTING.md."""
    key: str               # short id for the command line (--to)
    label: str             # human name, shown in the GUI and messages
    device_signature: str  # deviceSignature on the mic's MICROPHONE_PRESET cards
    name_suffix: str       # appended to converted preset names
    mapper: Callable       # mapper(bv2_settings, new_card, report, keep_auto_gain) fills new_card in place
    factory_name: str = FACTORY_NAME  # read-only factory preset used as the template
    limits: dict = field(default_factory=dict)  # {module: {field: (min, max, step)}} in logivoice


TARGETS = {t.key: t for t in [
    TargetMic("yeti2", "Yeti 2", YETI2_SIG, NAME_SUFFIX, map_to_yeti2, limits=YETI2_LIMITS),
]}
DEFAULT_TARGET = "yeti2"


def get_target(mic):
    return mic if isinstance(mic, TargetMic) else TARGETS[mic or DEFAULT_TARGET]


def convert(card, template, keep_auto_gain=False, mic=None):
    """Build a new preset card for `mic` from Blue VO!CE `card`, starting from `template`."""
    mic = get_target(mic)
    rep = Report()
    new = copy.deepcopy(template)
    new.pop("readOnly", None)
    new["id"] = str(uuid.uuid4())
    new["name"] = card["name"] + mic.name_suffix
    new["category"] = "custom"
    new["deviceSignature"] = mic.device_signature
    mic.mapper(card["blueVoice2Settings"]["settings"], new, rep, keep_auto_gain)
    if mic.limits:
        apply_limits(new["microphonePreset"]["logivoice"], mic.limits, rep)
    return new, rep


# --------------------------------------------------------------------- main
def find_template(cfg, mic=None):
    mic = get_target(mic)
    for c in cfg["cards"]["cards"]:
        if (c.get("attribute") == "MICROPHONE_PRESET" and c.get("deviceSignature") == mic.device_signature
                and c.get("name") == mic.factory_name):
            return c
    sys.exit(f"TARGET has no factory {mic.label} preset ({mic.factory_name}); "
             f"is this a settings.db from a machine with the {mic.label} connected?")


def convert_into(cfg, entries, keep_auto_gain=False, mic=None):
    """Append converted cards to cfg (in memory). Returns a list of
    (source_card, new_card_or_None, Report_or_None, skip_reason_or_None)."""
    mic = get_target(mic)
    template = find_template(cfg, mic)
    existing = {c["name"] for c in cfg["cards"]["cards"]}
    results = []
    for e in entries:
        card = e["card"]
        new, rep = convert(card, template, keep_auto_gain, mic)
        if new["name"] in existing:
            results.append((card, None, None, f"already has a preset named {new['name']!r}"))
            continue
        cfg["cards"]["cards"].append(new)
        existing.add(new["name"])
        results.append((card, new, rep, None))
    return results


def write_new_db(base_db, out, cfg, added):
    """Create OUT as a copy of base_db with cfg as its config, then verify."""
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    shutil.copyfile(base_db, out)
    con = sqlite3.connect(out)
    try:
        with con:
            con.execute("update data set file=? where _id=1", (serialize(cfg),))
        ok = con.execute("pragma integrity_check").fetchone()[0]
    finally:
        con.close()
    back = read_config(out)
    ids = {c["id"] for c in back["cards"]["cards"]}
    if ok != "ok" or not all(n["id"] in ids for n in added):
        raise RuntimeError(f"verification failed for {out} (integrity: {ok})")
    return len(back["cards"]["cards"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("target", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--list", action="store_true", help="list Yeti X presets in SOURCE and exit")
    ap.add_argument("--name", action="append", help="only convert presets with this exact name (repeatable)")
    ap.add_argument("--to", choices=sorted(TARGETS), default=DEFAULT_TARGET,
                    help="target mic: " + ", ".join(f"{k} = {t.label}" for k, t in sorted(TARGETS.items())))
    ap.add_argument("--keep-auto-gain", action="store_true", help="leave the target mic's auto gain as the template has it")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    entries = dedupe(load_source_cards(a.source))
    if a.list or not (a.target and a.out):
        if not a.list:
            ap.error("TARGET and OUT are required unless --list is given")
        for e in entries:
            c = e["card"]
            print(f"  {c['name']!r}  slotPrefix={c['blueVoice2Settings']['description'].get('slotPrefix')}"
                  f"  id={c['id']}" + (f"  (+{e['dupes']} identical copies)" if e["dupes"] else ""))
        return

    check_out_path(a.out, [a.source, a.target])
    if a.name:
        entries = [e for e in entries if e["card"]["name"] in a.name]
        missing = set(a.name) - {e["card"]["name"] for e in entries}
        if missing:
            sys.exit(f"Not found in SOURCE: {sorted(missing)}")
    if not entries:
        sys.exit("No Yeti X (BLUE_VOICE_2_SETTINGS) presets found in SOURCE.")

    cfg = read_config(a.target)
    added = []
    for card, new, rep, skip in convert_into(cfg, entries, a.keep_auto_gain, a.to):
        if skip:
            print(f"SKIP {card['name']!r}: TARGET {skip}")
            continue
        added.append(new)
        print(f"\n== {card['name']!r} -> {new['name']!r}  id={new['id']}")
        rep.print()
    if not added:
        sys.exit("\nNothing to write.")

    total = write_new_db(a.target, a.out, cfg, added)
    print(f"\nWrote {len(added)} preset(s) to {a.out}  (sqlite integrity: ok, "
          f"cards {total - len(added)} -> {total})")


if __name__ == "__main__":
    main()
