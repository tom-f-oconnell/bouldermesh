"""What agents put up for the owner to look at, on the admin page's Dev tab: pictures side by side, clips, reports.

Each thing is a folder of DEBUG/dev (server.py's DEBUG: on the server's system disk), with its files and index.json:
{title, note, at, by, commit, rows: [{label, items: [{file, caption}]}]}. deploy/show.py makes them and sends them over
SSH, so nothing here takes uploads. Only the admin server serves them, each on a page of its own (page()).
"""
from __future__ import annotations

import datetime
import html
import json
import re
import shutil
import zoneinfo
from pathlib import Path
from urllib.parse import quote

INDEX = "index.json"
ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,60}")      # in the order they were made
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,120}")
KINDS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
         ".mp4": "video/mp4", ".webm": "video/webm", ".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8",
         ".md": "text/plain; charset=utf-8", ".json": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8"}
PICTURES, CLIPS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"), (".mp4", ".webm")
# an agent's report or SVG may run scripts of its own, but not as the admin page: its origin is nobody's, so the admin
# server refuses whatever it posts
FILE_CSP = "sandbox allow-scripts; default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"
PAGE_CSP = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"


def load(root: Path, id_: str) -> dict | None:
    """A thing put up, by its id, or None if there's none or its index can't be read."""
    if not ID.fullmatch(id_):
        return None
    try:
        rec = json.loads((root / id_ / INDEX).read_text())
        rows = [{"label": str(r.get("label") or ""), "items": [{"file": i["file"], "caption": str(i.get("caption") or "")} for i in r["items"]
                                                               if NAME.fullmatch(i["file"])]} for r in rec["rows"]]
        return {"id": id_, "title": str(rec["title"]), "note": str(rec.get("note") or ""), "at": float(rec["at"]),
                "by": str(rec.get("by") or ""), "commit": str(rec.get("commit") or ""), "rows": rows}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def listing(root: Path) -> list[dict]:
    """Everything put up, newest first, without its rows; `files` is how many it has, `thumb` its first picture."""
    out = []
    for d in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
        rec = load(root, d.name)
        if rec:
            names = [i["file"] for r in rec.pop("rows") for i in r["items"]]
            rec.update(files=len(names), thumb=next((n for n in names if Path(n).suffix.lower() in PICTURES), None),
                       bytes=sum(f.stat().st_size for f in d.iterdir() if f.is_file()))
            out.append(rec)
    return out


def delete(root: Path, id_: str) -> None:
    """Delete one thing put up.

    Raises:
        ValueError: there's none of that id.
    """
    if not load(root, id_):
        raise ValueError("there's nothing of that name")
    shutil.rmtree(root / id_)


def find(root: Path, id_: str, name: str) -> tuple[Path, str] | None:
    """A thing's file and the type it's sent as, or None if it isn't one that's served."""
    kind = KINDS.get(Path(name).suffix.lower())
    if not ID.fullmatch(id_) or not NAME.fullmatch(name) or name == INDEX or not kind:
        return None
    f = root / id_ / name
    return (f, kind) if f.is_file() and not f.is_symlink() and not (root / id_).is_symlink() else None


def page(rec: dict) -> str:
    """A thing's own page: each row's items side by side (a picture opens full size), one under another on a phone."""
    e = html.escape
    out = []
    for r in rec["rows"]:
        cells = []
        for i in r["items"]:
            url, ext = f"/dev/{rec['id']}/{quote(i['file'])}", Path(i["file"]).suffix.lower()
            shown = (f'<a href="{url}" target="_blank"><img loading="lazy" src="{url}" alt=""></a>' if ext in PICTURES else
                     f'<video controls preload="metadata" src="{url}"></video>' if ext in CLIPS else
                     f'<a href="{url}" target="_blank">{e(i["file"])}</a>')
            cells.append(f'<figure>{shown}<figcaption>{e(i["caption"])}</figcaption></figure>')
        out.append((f"<h2>{e(r['label'])}</h2>" if r["label"] else "") + f'<div class="row" style="--n:{max(1, len(cells))}">{"".join(cells)}</div>')
    try:
        zone = zoneinfo.ZoneInfo("America/Los_Angeles")      # the owner's: the page has no script to tell the browser's
    except zoneinfo.ZoneInfoNotFoundError:
        zone = datetime.timezone.utc
    when = f"{datetime.datetime.fromtimestamp(rec['at'], zone):%Y-%m-%d %H:%M %Z}"
    note = "".join(f"<p>{e(p)}</p>" for p in rec["note"].split("\n") if p.strip())
    by = " · ".join(e(x) for x in (rec["by"], rec["commit"]) if x)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(rec['title'])}</title><style>
body{{margin:0;padding:16px;background:#0f1115;color:#e6e8ee;font:14px/1.5 system-ui,sans-serif}} a{{color:#5cc8ff}} h1{{font-size:18px;margin:8px 0}}
h2{{font-size:14px;margin:20px 0 6px}} p{{max-width:75ch;margin:6px 0}} small,figcaption{{color:#8b93a7}}
.row{{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:8px}} figure{{margin:0}} img,video{{width:100%;height:auto;display:block}}
@media (max-width:600px){{.row{{grid-template-columns:1fr}}}}
</style><a href="/#dev">← Dev</a><h1>{e(rec['title'])}</h1><small>{when}{' · ' + by if by else ''}</small>
{note}{''.join(out)}</html>"""
