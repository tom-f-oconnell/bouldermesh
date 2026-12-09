"""For each (older version -> current mesh) pair: how much of the older one's shown surface the current one lacks, as
the server judges it (backend/lostsurface.py). One JSON line a pair.

    census.py ALL pairs.json out.jsonl part parts      # ALL/<mesh>/{mesh.glb, cameras.json, cleanup.json, cleanup_faces.bin}
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import lostsurface  # noqa: E402

ALL = Path(sys.argv[1])
pairs = json.loads(Path(sys.argv[2]).read_text())
part, parts = int(sys.argv[4]), int(sys.argv[5])
done = set()
for k in range(parts):
    f = Path(f"{sys.argv[3]}.{k}")
    if f.exists():
        done |= {(r["old"], r["new"]) for r in map(json.loads, f.read_text().splitlines())}
with open(f"{sys.argv[3]}.{part}", "a") as out:
    for n, r in enumerate(sorted(pairs, key=lambda r: (r["new"], r["old"]))):
        if n % parts != part or (r["old"], r["new"]) in done:
            continue
        try:
            found = lostsurface.compare(ALL / r["old"], ALL / r["new"])
        except Exception as e:  # noqa: BLE001 - one pair's
            found = {"unknown": f"{type(e).__name__}: {e}"}
        out.write(json.dumps({"old": r["old"], "new": r["new"], **found}) + "\n")
        out.flush()
