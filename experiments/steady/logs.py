"""What captures' own logs say of photos not kept for the phone's moving: logs.py <folder of projects>

Each project folder has a capture-log.jsonl (app/FORMAT.md, "How it went"). For every photo: the smear expected as it
was asked for (the shoot line's blur_px), whether it was kept and why not, and how sharp its pixels were (the shot
line's sharp) against the middle sharpness of its capture's kept photos. Prints, by the smear expected, how sharp the
photos came out; smear.py's sensitivity.py says what a real smear of each size does to that measure.
"""
import json
import statistics as st
import sys
from pathlib import Path

rows = []
for log in sorted(Path(sys.argv[1]).glob("*/capture-log.jsonl")):
    lines = [json.loads(x) for x in log.read_text().splitlines() if x.strip()]
    device = next(e for e in lines if e["e"] == "camera")["device"]
    shoots = [e for e in lines if e["e"] == "shoot"]
    shots = [e for e in lines if e["e"] == "shot"]
    usual = st.median([s["sharp"] for s in shots if s["kept"] and s.get("sharp")] or [0]) or None
    moving = sum("moving" in (s.get("why") or "") for s in shots)
    bright = sum("too bright" in (s.get("why") or "") for s in shots)
    print(f"{log.parent.name} {device:16} {len(shots):4} photos, {sum(s['kept'] for s in shots):3} kept; not kept for moving {moving}, too bright {bright}")
    for a, s in zip(shoots, shots):
        if usual and s.get("sharp"):
            rows.append({"device": device, "asked": a.get("blur_px"), "why": s.get("why") or "", "kept": s["kept"], "rel": s["sharp"] / usual})
print()
for name, lo, hi in (("up to 0.5", 0, 0.5), ("0.5 to 1", 0.5, 1), ("1 to 1.5", 1, 1.5), ("1.5 to 2.5", 1.5, 2.5), ("2.5 to 4", 2.5, 4), ("over 4", 4, 1e9)):
    g = sorted(r["rel"] for r in rows if r["asked"] is not None and (lo < r["asked"] <= hi or (lo == 0 and r["asked"] == 0)))
    if g:
        print(f"expected {name:10} px as asked for: {len(g):3} photos, sharpness of usual: median {st.median(g):.2f}, tenth lowest {g[len(g) // 10]:.2f}, lowest {g[0]:.2f}")
late = sorted(r["rel"] for r in rows if "moving" in r["why"] and r["asked"] is not None and r["asked"] <= 1)
if late:
    print(f"still as asked for (1 px or less) and not kept for moving: {len(late)} photos, sharpness of usual: median {st.median(late):.2f}, lowest {late[0]:.2f}")
