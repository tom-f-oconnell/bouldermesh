"""Beta's hold grouping, goes and lines (the repo's own code) on four videos' kept tracks, scored against what was seen
in them by eye: Kyle Murphy on The Falcon, George (GB_) and Taylor (TS_) on Johnny can't lead, and Elias on Big Slamm.

Run ./fetch.sh once, then `../../venv/bin/python evalbeta.py [--verbose]`; compare with expected.txt (b31cc8a). FALSE
are spans where a hand was not on a hold (hanging, chalking, clipping, hidden at the chest), REAL where it was: a
change should lower the first without losing the second. Each video's goes, start and finish holds are printed too.
"""
import sys, json, shutil, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import beta, betalines, betagoes  # noqa: E402

ROOT = Path(__file__).resolve().parent
SRC, WORK = ROOT / "out", ROOT / "out" / "work"
VERBOSE = "--verbose" in sys.argv

# (clip title, limb, t0, t1, what): contact frames here are wrong (False) / right (Real), by eye
FALSE = {
    "52bb12db4c0b": [
        ("TS_Climb_-_1.mov", "rh", 141.75, 169.75), ("TS_Climb_-_1.mov", "lh", 154.75, 167.25), ("TS_Climb_-_1.mov", "lh", 130.75, 141.25),
        ("TS_Climb_-_1.mov", "lh", 127.75, 130.25), ("TS_Climb_-_1.mov", "lh", 18.25, 19.75), ("TS_Climb_-_1.mov", "rh", 30.25, 31.25),
        ("TS_Climb_-_1.mov", "rh", 74.25, 79.25), ("TS_Climb_-_1.mov", "rh", 81.75, 85.75), ("TS_Climb_-_1.mov", "rh", 87.75, 88.75),
        ("TS_Climb_-_2.mov", "rh", 5.25, 7.75), ("TS_Climb_-_2.mov", "rh", 23.75, 30.75), ("TS_Climb_-_3.mov", "lh", 13.25, 16.75),
        ("TS_Climb_-_3.mov", "lh", 18.75, 19.25), ("TS_Climb_-_3.mov", "rh", 50.25, 56.75), ("TS_Climb_-_5.mov", "rh", 57.75, 77.25),
        ("TS_Climb_-_5.mov", "lh", 61.25, 77.25), ("TS_Climb_-_5.mov", "rh", 51.75, 52.75), ("TS_Climb_-_5.mov", "rh", 53.25, 57.25),
        ("TS_Climb_-_5.mov", "rh", 46.25, 50.25),
        ("GB_Climb_-_1.mov", "lh", 60.25, 61.75), ("GB_Climb_-_1.mov", "rh", 60.25, 61.75), ("GB_Climb_-_1.mov", "lh", 73.75, 75.25),
        ("GB_Climb_-_1.mov", "rh", 73.75, 75.25), ("GB_Climb_-_1.mov", "lh", 101, 103), ("GB_Climb_-_1.mov", "rh", 101, 103),
        ("GB_Climb_-_1.mov", "lh", 108, 110), ("GB_Climb_-_1.mov", "rh", 108, 110), ("GB_Climb_-_1.mov", "lh", 122.25, 123.75),
        ("GB_Climb_-_1.mov", "rh", 122.25, 123.75), ("GB_Climb_-_3.mov", "lh", 14.75, 21.25), ("GB_Climb_-_3.mov", "rh", 14.75, 21.25),
        ("GB_Climb_-_1.mov", "lh", 137.25, 141), ("GB_Climb_-_1.mov", "rh", 137.25, 141),
    ],
    "e971d15d7703": [("IMG_4684.mov", "rh", 10.75, 25.25)],
    "0922910a82d0": [("", "lh", 177.75, 187.25), ("", "rh", 419.25, 426.25)],
}
REAL = {
    "52bb12db4c0b": [("TS_Climb_-_5.mov", "lh", 40.25, 60.75), ("TS_Climb_-_3.mov", "lh", 27.75, 41.25), ("TS_Climb_-_3.mov", "lh", 41.75, 49.75),
                     ("TS_Climb_-_1.mov", "lh", 30, 125), ("TS_Climb_-_5.mov", "lh", 0.25, 40), ("GB_Climb_-_6.mov", "rh", 21.75, 33)],
    "e971d15d7703": [("IMG_4684.mov", "lh", 0.75, 30.25), ("IMG_4684.mov", "rh", 0.75, 10.25), ("IMG_4684.mov", "rh", 25.75, 26.75)],
    "0922910a82d0": [],
}

CLIMB = {"e971d15d7703": "6dce788a63dd", "52bb12db4c0b": "91dae52bd15e", "0922910a82d0": "d05a9de4a0a3"}


def prepare(mesh: str) -> Path:
    src, dst = SRC / mesh, WORK / mesh
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    for f in src.iterdir():
        if f.is_dir():
            continue
        if f.name == "mesh.glb":
            os.symlink(f.resolve(), dst / f.name)
        else:
            shutil.copy(f, dst / f.name)
    rec = json.loads((dst / "beta.json").read_text())
    for v in rec["videos"]:
        v.pop("grouped", None)
    (dst / "beta.json").write_text(json.dumps(rec))
    return dst


def frames_in(holds, clip_limb, a, b, only_shown=True):
    n = 0
    for h in holds:
        if only_shown and h.get("off"):
            continue
        for c in h["contacts"]:
            if c["limb"] != clip_limb:
                continue
            lo, hi = max(a, c["t0"]), min(b, c["t1"])
            if hi >= lo - 1e-6:
                n += int(round((hi - lo) * 2)) + 1
    return n


def run(mesh: str) -> dict:
    d = prepare(mesh)
    mpu = json.loads((d / "scale.json").read_text())["metres_per_unit"]
    beta.regroup(d, mpu)
    server = json.loads((SRC / mesh / "lines.json").read_text())
    of = {CLIMB[mesh]: list(server["holds"].keys())}
    kept = betalines.make(d, of, metres_per_unit=mpu)
    shown = betalines.shown(beta.load(d), kept)
    vids = {v["title"]: v for v in shown["videos"]}
    out = {"zones": kept.get("zones"), "videos": {}}
    print(f"\n##### {mesh}  zones {json.dumps(kept.get('zones'))}")
    fa = fr = ra = rr = 0
    for title, v in sorted(vids.items()):
        if mesh == "e971d15d7703" and title != "IMG_4684.mov":
            continue
        att = (kept["holds"].get(v["url"]) or {}).get("goes") or []
        roles = {}
        for h in v["holds"]:
            if h.get("off"):
                continue
            if h["role"] in ("start", "finish"):
                cs = [c for c in h["contacts"] if c["limb"] in ("lh", "rh")] or h["contacts"]
                roles.setdefault(h["role"], []).append(f"{h['id']}@" + ",".join(f"{c['limb']}{c['t0']:g}-{c['t1']:g}" for c in cs[:3]))
        shown_hands = sum(1 for h in v["holds"] if not h.get("off") and h["role"] in ("hand", "start", "finish"))
        print(f"  {title[:30]:<30} holds {len(v['holds']):3d} shown-hand {shown_hands:3d}  goes " +
              "; ".join(f"{g['t0']:g}-{g['t1']:g} {g['ended']}{' SENT' if g['sent'] else ''}{' shown' if g['shown'] else ''} {g['begin']:.1f}->{g['reach']:.1f}m" for g in att))
        for r, xs in roles.items():
            print(f"      {r}: {' | '.join(xs)}")
        for (clip, limb, a, b) in FALSE.get(mesh, []):
            if clip in ("", title):
                n_all, n_sh = frames_in(v["holds"], limb, a, b, False), frames_in(v["holds"], limb, a, b, True)
                fa += n_all
                fr += n_sh
                if VERBOSE:
                    print(f"      false {limb} {a}-{b}: {n_all} frames in holds, {n_sh} shown")
        for (clip, limb, a, b) in REAL.get(mesh, []):
            if clip in ("", title):
                n_all, n_sh = frames_in(v["holds"], limb, a, b, False), frames_in(v["holds"], limb, a, b, True)
                ra += n_all
                rr += n_sh
                if VERBOSE:
                    print(f"      real  {limb} {a}-{b}: {n_all} frames in holds, {n_sh} shown")
        out["videos"][title] = {"goes": att, "roles": roles}
    print(f"  FALSE contact frames: {fa} in holds ({fr} shown);  REAL: {ra} in holds ({rr} shown)")
    out.update(false=(fa, fr), real=(ra, rr))
    return out


if __name__ == "__main__":
    res = {m: run(m) for m in ("e971d15d7703", "52bb12db4c0b", "0922910a82d0")}
    (WORK / "last.json").write_text(json.dumps(res, default=str))
