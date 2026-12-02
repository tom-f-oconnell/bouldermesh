"""The board pilot: line up every video of a folder (video.py), tally what was seen of each hold shape (coverage.py),
and write a report to look at.

    python3 pilot.py <mirror table.json> <spray table.json> <folder of videos> <out folder> [--photos frames.json]
                     [--skip file,file] [--jobs 8]

A video already lined up (its <out>/<id>/frames.json is there) isn't done again, so this can be run as videos arrive.
<folder of videos>/<id>.json, if there, is the video's details (deploy/ask.py get writes them): its title is used.
Writes <out>/report.html, coverage.png, coverage.json and pilot.json.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

import numpy as np

import coverage
import layout as layout_mod
import photos
import video

VIDEO = (".mp4", ".webm", ".mkv", ".mov")
VIEW_M = 0.3        # frames whose cameras stood within this of each other, in metres, are one view


def views(frames: list[dict]) -> int:
    """How many different places a video's lined-up frames were taken from."""
    return len({(f["layout"], f["size"]) + tuple(int(round(c / 1000 / VIEW_M)) for c in f["C"]) for f in frames})


def closeness(frame: dict, holds: list[dict]) -> float | None:
    """A lined-up frame's millimetres a pixel at the holds in it, the middle one."""
    seen, _, mm = coverage.looks(frame, holds)
    return float(np.median(mm[seen])) if seen.any() else None


def row(rec: dict, layouts: dict, details: dict) -> dict:
    ok = [f for f in rec["frames"] if f.get("ok")]
    close = [c for c in (closeness(f, layouts[(f["layout"], f["size"])]) for f in ok) if c]
    kinds: dict[str, int] = {}
    for f in ok:
        kinds[f"{f['layout']} {f['size']}"] = kinds.get(f"{f['layout']} {f['size']}", 0) + 1
    whys: dict[str, int] = {}
    for f in rec["frames"]:
        if not f.get("ok"):
            why = (f.get("why") or "unreadable").split(":")[0]
            why = "too few of the layout's holds have a spot" if why.startswith("only ") else "spots far from their holds" if why.startswith("its holds") else why
            whys[why] = whys.get(why, 0) + 1
    return {"video": rec["video"], "title": details.get("title") or "", "uploader": details.get("uploader") or details.get("channel") or "",
            "seconds": rec.get("seconds"), "every": rec.get("every"), "size": rec.get("size"), "frames": len(rec["frames"]), "ok": len(ok),
            "followed": sum(1 for f in ok if f.get("followed")), "views": views(ok), "kinds": kinds, "whys": whys,
            "mm_median": float(np.median([f["mm_median"] for f in ok])) if ok else None,
            "assumed": sum(1 for f in ok if f.get("assumed")),
            "closest": min(close) if close else None, "close_median": float(np.median(close)) if close else None,
            "close_frames": {str(level): sum(1 for c in close if c <= level) for level in coverage.LEVELS}}


def report(rows: list[dict], shapes: dict, all_shapes: list[str], path: Path, note: str) -> None:
    def td(x) -> str:
        return f"<td>{html.escape(str(x))}</td>"
    lines = []
    for r in rows:
        kinds = ", ".join(f"{k} ({n})" for k, n in sorted(r["kinds"].items(), key=lambda kv: -kv[1])) or "none"
        size = f"{r['size'][0]}x{r['size'][1]}" if r.get("size") else ""
        lines.append("<tr>" + td(r["title"] or r["video"]) + td(r["uploader"]) + td(f"{(r['seconds'] or 0) / 60:.0f} min, {size}") + td(r["frames"])
                     + td(f"{r['ok']} ({100 * r['ok'] / max(1, r['frames']):.0f}%)") + td(kinds) + td(r["views"])
                     + td("" if r["mm_median"] is None else f"{r['mm_median']:.0f}")
                     + td("" if r["closest"] is None else f"{r['closest']:.1f} / {r['close_median']:.1f}")
                     + td(", ".join(f"{n} at {level}" for level, n in r["close_frames"].items() if n and float(level) <= 2) or "none") + "</tr>")
    cover = []
    for level in coverage.LEVELS + (None,):
        n = [sum(1 for b in (shapes.get(s) or {"best": []})["best"] if b is not None and (level is None or b <= level)) for s in all_shapes]
        cover.append("<tr>" + td(f"{level:g} mm a pixel or closer" if level else "at any distance") + td(int(np.median(n))) + td(min(n)) + td(max(n))
                     + td(sum(1 for x in n if x == 0)) + td(sum(1 for x in n if x >= 9)) + "</tr>")
    total, ok = sum(r["frames"] for r in rows), sum(r["ok"] for r in rows)
    path.write_text(f"""<!doctype html><meta charset="utf-8"><title>Boards pilot</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 12px;color:#222}}
table{{border-collapse:collapse;margin:10px 0}}td,th{{border-bottom:1px solid #ddd;padding:4px 8px;text-align:left;vertical-align:top}}
th{{font-weight:600}}p{{max-width:760px}}</style>
<h1>Boards pilot: Tension Board 2</h1>
{note}
<h2>The videos</h2>
<p>{ok} of {total} frames looked at were lined up with a layout ({100 * ok / max(1, total):.0f}%). A frame is one every couple of seconds;
a view is a place the camera stood, to 30 cm.</p>
<table><tr><th>Video</th><th>By</th><th>Length, size</th><th>Frames looked at</th><th>Lined up</th><th>As (frames)</th><th>Views</th>
<th title="How far the wooden holds' spots were from where the layout has them, on the board, at the median">Off, mm</th>
<th title="Millimetres of board a pixel, at the middle hold in view: the closest frame, and the median frame">Closest / usual, mm a pixel</th>
<th>Frames at 2 mm a pixel or closer</th></tr>
{''.join(lines)}</table>
<h2>What was seen of each shape</h2>
<p>The 12 x 12 has {len(all_shapes)} hold shapes, mirror images counted once. Each is looked for from 25 directions: square on, and
three rings of eight further round. A row is how many of a shape's 25 directions were looked from, at a closeness or closer.
Nothing here knows what stood in front of a hold, so these are upper bounds.</p>
<table><tr><th>Closeness</th><th>Median shape</th><th>Worst shape</th><th>Best shape</th><th>Shapes never seen so</th><th>Shapes with 9 or more directions</th></tr>
{''.join(cover)}</table>
""")


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and not sys.argv[i - 1].startswith("--")]
    opt = {sys.argv[i][2:]: sys.argv[i + 1] for i, a in enumerate(sys.argv) if a.startswith("--")}
    tables = {"mirror": args[0], "spray": args[1]}
    folder, out = Path(args[2]), Path(args[3])
    layouts = {(name, size): layout_mod.load(Path(t), size) for name, t in tables.items() for size in photos.SIZES}
    records, rows = [], []
    for v in sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO):
        done = out / v.stem / "frames.json"
        if not done.exists():
            print(f"lining up {v.name}", flush=True)
            video.run(v, out / v.stem, tables, jobs=int(opt.get("jobs", 8)))
        rec = json.loads(done.read_text())
        details = json.loads((folder / f"{v.stem}.json").read_text()) if (folder / f"{v.stem}.json").exists() else {}
        records.append(rec)
        rows.append(row(rec, layouts, details))
        r = rows[-1]
        print(f"{v.stem}: {r['ok']} of {r['frames']} frames lined up, {r['views']} views, as {r['kinds']}; closest {r['closest'] and round(r['closest'], 1)} mm a pixel", flush=True)
    skip = set(opt.get("skip", "").split(","))
    extra = [json.loads(Path(opt["photos"]).read_text())] if opt.get("photos") else []
    for rec in extra:
        rec["frames"] = [f for f in rec["frames"] if f.get("file") not in skip]
    shapes = coverage.gather(records + extra, layouts)
    board = layouts[("mirror", "12x12")]
    all_shapes = sorted({h["shape"] for h in board}, key=lambda s: (not s[:1].isdigit(), int("".join(c for c in s if c.isdigit()) or 0), s))
    coverage.picture(shapes, all_shapes, out / "coverage.png")
    (out / "coverage.json").write_text(json.dumps({"shapes": shapes}))
    (out / "pilot.json").write_text(json.dumps(rows, indent=1))
    photo_ok = sum(1 for rec in extra for f in rec["frames"] if f.get("ok"))
    note = (f"<p>{len(rows)} videos fetched by the site's volunteers" + (f", and {photo_ok} web photos that lined up" if extra else "") + ".</p>")
    report(rows, shapes, all_shapes, out / "report.html", note)
    print(f"report: {out / 'report.html'}")
