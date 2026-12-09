"""From a census (census.py), the pieces of current meshes that their cleanup rule hides and an older version showed:
the list the server shows once (backend/shown_before.json, server.show_before_existing()).

    shown.py ALL census.jsonl out.json      # census.jsonl: every part's lines together
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import lostsurface  # noqa: E402
import meshclean  # noqa: E402

HIDDEN_LEAST = 0.002    # of the older surface in the newer one but hidden, under which a pair isn't looked at
ALL = Path(sys.argv[1])
rows = [json.loads(line) for line in Path(sys.argv[2]).read_text().splitlines()]
out = {}
for r in sorted(rows, key=lambda r: (r["new"], r["old"])):
    if "lost" not in r or r["lost"] - r["absent"] < HIDDEN_LEAST or r["residual"] > lostsurface.RESIDUAL_SURE:
        continue
    found = lostsurface.compare(ALL / r["old"], ALL / r["new"], show=True)
    print(r["old"], r["new"], f"lost {r['lost']:.2%} absent {r['absent']:.2%} -> {found.get('lost', -1):.2%}", found.get("show"), flush=True)
    if found.get("show"):
        rec = meshclean.load(ALL / r["new"])
        one = out.setdefault(r["new"], {"before": r["old"], "faces": rec["faces"], "show": []})
        one["show"] = sorted(set(one["show"]) | set(found["show"]))
Path(sys.argv[3]).write_text(json.dumps(out, indent=1) + "\n")
