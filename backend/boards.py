"""Training boards: the boards known, their layouts, and the jobs that look for footage of them.

A training board (the Tension Board, the MoonBoard, the Kilter Board) is the same in every gym: one flat surface, the
same holds at the same places, turned the same way. So unlike a gym it has no place, and its holds are known by where
they sit on it. A board comes in variants (a layout or setup, a size, sometimes an angle), and its hold shapes are
shared across them: every picture of any variant adds to the same shapes (design.md, "Boards").

    FAMILIES    the boards: each maker's board with its variants, as anyone can read off the maker's own pages
    variants()  every variant, flat, by id ("tb2-mirror-12x12")
    Store       what's kept of them, under <data>/boards: layouts/<variant>.json (where each hold is, which shape,
                turned how: the maker's own, so kept there and never in this repository, and sent only to the
                owner), jobs.json (the jobs), found/<job>.json (what a job found), captures.json (gym captures
                looked at for a board, and what editors said of them), holds/<project>.json (which of a confirmed
                capture's holds is which of its board's: boardholds.identify())
    tension_layouts()  the Tension Board 2's ten layouts from Tension's two public hold tables
    queries(), rank()  what a job searches for, and which of what it finds is worth fetching first

A job (Jobs > Boards) finds footage of a board: YouTube searches, through volunteers, and web photos. What it finds
is ranked by what its words say of it. Fetching, lining up with the layout and making hold models from there aren't
built into the site yet: experiments/boards does the first two by hand (design.md, "Boards: the pilot").

A board in a gym is captured with the apps as any wall is. Each gym capture's photos are lined up with the boards whose
layouts are kept (look(): a few of its photos, boardlineup.best_fit()), and one that fits is listed for editors as
looking like that board; it's a board's only once an editor says so (Store.decide(), which can also say which board a
capture is that wasn't found), whoever took it. Once it's confirmed, its holds on the board leave its gym's library for
the gym's library of that board's holds (gyms.board_dir()): a board's holds are set nowhere else in a gym, so they'd
only be wrongly matched there. Its other holds (the walls round it) stay the gym's.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Callable

PITCH_MM = 200.0        # the Tension Boards' column and row, as their installation guides drill them
DIRS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
TENSION_TABLES = {"mirror": "https://tensionclimbing.com/pages/hold-details-table-mirror-layout",
                  "spray": "https://tensionclimbing.com/pages/hold-details-table-spray-layout"}
# a MoonBoard's holds are named by where they are on its grid, as Moon's own app names them: a column letter, A to K
# from the left as you face it, and a row, 1 to 18 from the bottom (12 on a Mini). Its holes are 200 mm apart, but
# 220 between rows 6 and 7 and between 12 and 13, where the grid crosses from one sheet of plywood to the next (as
# builders of it say; Moon's own template wasn't to be had)
MOON_COLUMNS = "ABCDEFGHIJK"
MOON_PITCH_MM = 200.0
MOON_JOINTS = (6, 12)       # rows after which the next is MOON_JOINT_MM further
MOON_JOINT_MM = 20.0
# a Kilter Board Original's bolt-on holds sit on a 20 cm square grid too (Kilter's own specification, 2018), a hold
# in every hole: (columns, rows) by size, from its counts of bolt-ons (323 on a 12x12: 18 by 18 but one). Kilter's
# app names holds by its own ids, not by place, so these names are ours, in the MoonBoard's way: a column letter from
# the left and a row from the bottom, "A1"; the screw-on feet between them aren't named. The sizes nest in Kilter's
# app, but which columns of a bigger board a smaller one's are isn't known here, so a name is of its size's grid
KILTER_PITCH_MM = 200.0
KILTER_GRIDS = {"7x10": (11, 15), "8x12": (12, 18), "12x12": (18, 18), "12x14": (18, 21), "16x12": (24, 18)}
# a Tension Board 1's holds are named by place as well, as Tension's app names them: a column, A to K from the left, and a
# row, 1 to 18 from the bottom of its board (KB1 and KB2 are its kickboard's, below; not named here). Its holes are 8
# inches apart both ways (the two TB1 captures at The Post fit a square grid of 199 to 203 mm, Dec 3); a Short is
# rows 1 to 15, and a Short and narrow columns B.5 to I.5, half a column over from the others
TB1_PITCH_MM = 203.2
TB1_ROWS = {"full": 18, "half-kickboard": 18, "no-kickboard": 18, "short": 15, "short-narrow": 15}
LOOK_VERSION = 1        # captures looked at by an older look() are looked at again
LOOK_PHOTOS = 6         # a capture's photos lined up with the boards, at most: spread through it
LOOK_LEAST = 2          # it looks like a board if this many of them line up with one of its layouts,
LOOK_SHARE = 1 / 3      # and this share of those tried
DECISIONS = ("confirm", "reject", "clear")
# which crops of Tension's full table each size of the Tension Board 2 has (high x wide, in feet, as Tension names them)
TB2_CROPS = {"10x8": ("10x8",), "12x8": ("10x8", "12x8 Expansion"), "10x12": ("10x8", "10x12 Expansion"),
             "12x12": ("10x8", "12x8 Expansion", "10x12 Expansion", "12x12 Expansion"),
             "12x16": ("10x8", "12x8 Expansion", "10x12 Expansion", "12x12 Expansion", "12x16 Expansion")}
STEEP = list(range(0, 70, 5))

# The boards. `variants` are (id's end, what it's called, more of it); `aka` are other names that mean this board alone,
# `also` names it shares with another; `not` are words that mean another board when its own name isn't said.
FAMILIES = [
    {"id": "tb2", "maker": "Tension Climbing", "name": "Tension Board 2", "aka": ["TB2"], "also": ["tension board"], "not": ["tension board 1", "TB1"],
     "angles": STEEP, "sets": ["Wood", "Plastic"], "about": "Wooden and plastic holds on a black panel, in a mirrored layout or a spray one; any angle.",
     "variants": [(f"{lay.lower()}-{size}", f"{lay}, {size.replace('x', ' x ')}", {"layout": lay, "high_ft": int(size.split("x")[0]), "wide_ft": int(size.split("x")[1])})
                  for lay in ("Mirror", "Spray") for size in ("12x12", "12x16", "10x12", "12x8", "10x8")]},
    {"id": "tb1", "maker": "Tension Climbing", "name": "Tension Board 1", "aka": ["TB1"], "also": ["tension board"], "not": ["tension board 2", "TB2"],
     "angles": list(range(0, 55, 5)), "sets": ["Set A", "Set B", "Set C", "Foot Set"], "about": "The first Tension Board: wooden holds, mirrored.",
     "variants": [("full", "Full wall", {"rows": "KB1, KB2, 1-18", "columns": "A-K"}), ("half-kickboard", "Half kickboard", {"rows": "KB2, 1-18", "columns": "A-K"}),
                  ("no-kickboard", "No kickboard", {"rows": "1-18", "columns": "A-K"}), ("short", "Short", {"rows": "1-15", "columns": "A-K"}),
                  ("short-narrow", "Short and narrow", {"rows": "1-15", "columns": "B.5-I.5"})]},
    {"id": "moonboard", "maker": "Moon Climbing", "name": "MoonBoard", "aka": ["moon board"], "also": [], "not": [], "angles": [25, 40],
     "sets": ["Original School Holds", "Set A", "Set B", "Set C", "Wood A", "Wood B", "Wood C", "Set D", "Set E", "Set F"],
     "about": "An 11 by 18 grid (11 by 12 on a Mini), each year's setup with its own hold sets, at 40 degrees or 25.",
     "variants": [("2016", "2016", {"angles": [40, 25], "sets": ["Original School Holds", "Set A", "Set B"]}),
                  ("masters-2017", "Masters 2017", {"angles": [40, 25], "sets": ["Original School Holds", "Set A", "Set B", "Set C", "Wood A"]}),
                  ("masters-2019", "Masters 2019", {"angles": [40, 25], "sets": ["Original School Holds", "Set A", "Set B", "Wood A", "Wood B", "Wood C"]}),
                  ("mini-2020", "Mini 2020", {"angles": [40], "sets": ["Original School Holds", "Wood A", "Wood B", "Wood C"]}),
                  ("2024", "2024", {"angles": [40, 25], "sets": ["Set D", "Set E", "Set F", "Wood A", "Wood B", "Wood C"]}),
                  ("mini-2025", "Mini 2025", {"angles": [40], "sets": ["Original School Holds", "Set F", "Wood B", "Wood C"]})]},
    {"id": "kilter-original", "maker": "Kilter", "name": "Kilter Board, Original layout", "aka": [], "also": ["kilter board", "kilterboard"], "not": ["homewall", "home wall"],
     "angles": list(range(0, 75, 5)), "sets": ["Bolt-ons", "Screw-ons"], "about": "Bolt-on hand holds, each its own shape, and screw-on feet; any angle.",
     "variants": [(s.replace(" ", ""), s.replace("x", " x "), {}) for s in ("7x10", "8x12", "12x12", "12x14", "16x12")]},
    {"id": "kilter-homewall", "maker": "Kilter", "name": "Kilter Board, Homewall layout", "aka": ["kilter homewall", "kilter board homewall", "kilter board home wall", "kilter full ride"],
     "also": ["kilter board", "kilterboard"], "not": [], "angles": list(range(0, 75, 5)), "sets": ["Mainline", "Auxiliary"], "about": "Smaller holds than the Original's; Mainline, Auxiliary, or both (Full Ride).",
     "variants": [(f"{s}-{kit.lower().replace(' ', '-')}", f"{s.replace('x', ' x ')}, {kit}", {"kit": kit}) for s in ("7x10", "10x10", "8x12", "10x12")
                  for kit in (("Full Ride", "Mainline", "Auxiliary") if s in ("7x10", "10x10") else ("Full Ride", "Mainline"))]},
]
# what kinds of video show holds close up, or from other than a tripod at the back of the room: searched for by name
KINDS = ("installation", "hold review", "unboxing holds", "home wall build", "setting", "session")
SEARCHES_MOST = 12      # searches one job makes
FOUND_MOST = 200        # videos one job keeps of what its searches found
ID = re.compile(r"[0-9a-f]{8}")
_lock = threading.RLock()


def variants() -> dict[str, dict]:
    """Every variant by its id: {id, family, maker, board (the family's name), name (the variant's), label (both), **more}."""
    out = {}
    for f in FAMILIES:
        for end, name, more in f["variants"]:
            out[f"{f['id']}-{end}"] = {"id": f"{f['id']}-{end}", "family": f["id"], "maker": f["maker"], "board": f["name"], "name": name,
                                      "label": f"{f['name']}: {name}", **more}
    return out


def family(fid: str) -> dict | None:
    return next((f for f in FAMILIES if f["id"] == fid), None)


def shape_of(hold_id: str) -> tuple[str, bool]:
    """A Tension hold's shape, and whether this one is its mirror image: "35L" and "35R" are one shape ("35"), the R its
    mirror; so are the four lettered pairs; every other ID is a shape of its own."""
    hid = hold_id.strip().upper()
    if len(hid) > 1 and hid[-1] in "LR" and (hid[:-1].isdigit() or hid[:-1] in ("KFC", "DW", "CW", "WG")):
        return hid[:-1], hid[-1] == "R"
    return hid, False


def table_rows(page: str) -> list[dict]:
    """The rows of one of Tension's hold table pages, which carry them as JSON for their own script."""
    rows, _ = json.JSONDecoder().raw_decode(page, page.index("const tableData = ") + len("const tableData = "))
    return rows


def tension_layout(rows: list[dict], size: str) -> list[dict]:
    """A Tension Board 2 layout's holds on a board of one size, from its table's rows: [{id (Tension's), shape,
    mirrored, x, y (mm: x from the board's middle, to the right as you face it; y up from half a row below the lowest
    row), col, row (Tension's), turn (degrees clockwise from N), wood (or plastic), crop}], lowest row first."""
    out = []
    for r in rows:
        if r["Crop Size"] not in TB2_CROPS[size]:
            continue
        col, row = float(r["Hold Coordinate Location (Column)"]), float(r["Hold Coordinate Location (Row)"])
        shape, mirrored = shape_of(r["Hold Identification"])
        out.append({"id": r["Hold Identification"].strip().upper(), "shape": shape, "mirrored": mirrored, "col": col, "row": row,
                    "x": col * PITCH_MM, "y": (row - 0.5) * PITCH_MM, "turn": DIRS.index(r["Hold Directionality"]) * 22.5,
                    "wood": r["Material"] == "Wood", "crop": r["Crop Size"]})
    return sorted(out, key=lambda h: (h["row"], h["col"]))


def tension_layouts(tables: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Every Tension Board 2 variant's layout, by variant id, from the two tables' rows ({"mirror": rows, "spray": rows})."""
    return {f"tb2-{name}-{size}": tension_layout(rows, size) for name, rows in tables.items() for size in TB2_CROPS}


def queries(fam: dict | None, variant: dict | None, name: str) -> list[str]:
    """What a job searches YouTube for: the board by name with each kind of video that shows holds close up, its
    variant by name, and the series known to film it. A board typed in by name is searched as typed."""
    base = fam["name"].split(",")[0] if fam else name.strip()
    out = [f"{base} {kind}" for kind in KINDS]
    if variant:
        out.append(f"{base} {variant['name'].replace(',', '')}")
    if fam and fam["id"] == "tb2":
        out += ["board lords tension board", "wheel rock tension board 2"]
    return list(dict.fromkeys(q.lower() for q in out))[:SEARCHES_MOST]


CLOSE_WORDS = re.compile(r"\b(install\w*|unbox\w*|review\w*|setting|set|build\w*|holds?|assembl\w*|time ?lapse|tour|first impressions?)\b", re.I)


def rank(results: list[dict], fam: dict | None, name: str) -> list[dict]:
    """What searches found, the likeliest to show the board's holds well first: each result with `score` and `why`.

    A video counts for more if its title names the board (5; 2 for a name it shares with another board), for words of
    the kinds that show holds close (2), and for being long enough to have more than one view and short enough to be
    about the board (5 to 45 minutes: 1). It counts for less if it's under a minute (-2), over an hour and a half
    (-1), or names another board and not this one (-3). This is only what words say: what a video shows is known once
    it's lined up with the layout.
    """
    names = [fam["name"].split(",")[0].lower()] + [a.lower() for a in fam["aka"]] if fam else [name.strip().lower()]
    if fam and fam["also"] and names[0] in [a.lower() for a in fam["also"]]:
        names = names[1:]       # its own name is one it shares (the Kilter Board's two layouts)
    also = [a.lower() for a in (fam or {}).get("also", [])]
    others = [n.lower() for n in (fam or {}).get("not", [])]
    out, seen = [], set()
    for r in results:
        if not r.get("id") or r["id"] in seen:
            continue
        seen.add(r["id"])
        title, why, score = (r.get("title") or "").lower(), [], 0
        if any(re.search(rf"\b{re.escape(n)}\b", title) for n in names):
            score, why = score + 5, why + ["its title names the board"]
        elif any(re.search(rf"\b{re.escape(a)}\b", title) for a in also):
            score, why = score + 2, why + ["its title names a board of this name"]
        if any(o in title for o in others) and not any(re.search(rf"\b{re.escape(n)}\b", title) for n in names):
            score, why = score - 3, why + ["its title names another board"]
        if CLOSE_WORDS.search(title):
            score, why = score + 2, why + ["a kind of video that shows holds close"]
        d = r.get("duration")
        if d is not None:
            if d < 60:
                score, why = score - 2, why + ["under a minute"]
            elif 300 <= d <= 2700:
                score += 1
            elif d > 5400:
                score, why = score - 1, why + ["over an hour and a half"]
        out.append({**r, "score": score, "why": "; ".join(why) or "found by a search for the board"})
    return sorted(out, key=lambda r: -r["score"])[:FOUND_MOST]


class Store:
    """What's kept of boards under a folder: layouts, jobs and what they found."""

    def __init__(self, root: Path):
        self.root = Path(root)

    # -- layouts: the makers' own, kept here and sent only to the owner
    def layout(self, vid: str) -> list[dict] | None:
        try:
            return json.loads((self.root / "layouts" / f"{vid}.json").read_text())["holds"] if vid in variants() else None
        except (OSError, ValueError, KeyError):
            return None

    def keep_layouts(self, layouts: dict[str, list[dict]], source: str) -> int:
        (self.root / "layouts").mkdir(parents=True, exist_ok=True)
        for vid, holds in layouts.items():
            if vid in variants():
                tmp = self.root / "layouts" / f"{vid}.tmp"
                tmp.write_text(json.dumps({"holds": holds, "source": source, "made": time.time()}))
                tmp.replace(self.root / "layouts" / f"{vid}.json")
        return len(layouts)

    def known(self, vid: str) -> dict | None:
        """What a variant's layout holds, in numbers: {holds, shapes (mirror images counted once)}; None with none."""
        holds = self.layout(vid)
        return {"holds": len(holds), "shapes": len({h["shape"] for h in holds})} if holds else None

    # -- jobs
    def jobs(self) -> list[dict]:
        try:
            got = json.loads((self.root / "jobs.json").read_text())
            return got if isinstance(got, list) else []
        except (OSError, ValueError):
            return []

    def _save(self, jobs: list[dict]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / "jobs.tmp"
        tmp.write_text(json.dumps(jobs))
        tmp.replace(self.root / "jobs.json")

    def start(self, board: str | None, name: str | None, sources: list[str], now: float | None = None) -> dict:
        """A new job for a board: a family ("tb2": any layout and size), a variant ("tb2-mirror-12x12"), or a board typed
        in by name. Raises ValueError for neither, or for no source."""
        fam, var = family(board or ""), variants().get(board or "")
        name = re.sub(r"\s+", " ", name or "").strip()[:80]
        if not (fam or var) and len(name) < 3:
            raise ValueError("choose a board, or type one's name")
        sources = [s for s in ("youtube", "web") if s in (sources or [])]
        if not sources:
            raise ValueError("choose where to look: YouTube, web photos, or both")
        fam = fam or (family(var["family"]) if var else None)
        job = {"id": secrets.token_hex(4), "board": board if (var or fam) else None, "family": fam["id"] if fam else None,
               "label": var["label"] if var else fam["name"] if fam else name, "typed": None if fam else name, "sources": sources,
               "queries": queries(fam, var, name), "status": "finding", "created": now or time.time(), "note": None}
        with _lock:
            self._save(self.jobs() + [job])
        return job

    def change(self, jid: str, **fields) -> dict | None:
        with _lock:
            jobs = self.jobs()
            job = next((j for j in jobs if j["id"] == jid), None)
            if job:
                job.update(fields)
                self._save(jobs)
        return job

    def remove(self, jid: str) -> bool:
        with _lock:
            jobs = self.jobs()
            left = [j for j in jobs if j["id"] != jid]
            if len(left) == len(jobs):
                return False
            self._save(left)
        if ID.fullmatch(jid):
            (self.root / "found" / f"{jid}.json").unlink(missing_ok=True)
        return True

    # -- gym captures, looked at for a board: {project: {project, gym, looked: look()'s, with v and at; state: None,
    # "confirmed" or "rejected"; variant (which board it is, once confirmed); by, decided (who said so, and when)}}
    def captures(self) -> dict[str, dict]:
        try:
            got = json.loads((self.root / "captures.json").read_text())
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_captures(self, caps: dict[str, dict]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / "captures.tmp"
        tmp.write_text(json.dumps(caps))
        tmp.replace(self.root / "captures.json")

    def looked(self, project: str, gym: str | None, found: dict, now: float | None = None) -> dict:
        """What look() made of a capture, kept with anything already said of it."""
        with _lock:
            caps = self.captures()
            rec = caps.get(project) or {"project": project, "state": None, "variant": None, "by": None, "decided": None}
            rec.update(gym=gym, looked={**found, "v": LOOK_VERSION, "at": now or time.time()})
            caps[project] = rec
            self._save_captures(caps)
        return rec

    def needs_look(self, project: str) -> bool:
        rec = self.captures().get(project)
        return not rec or (rec.get("looked") or {}).get("v") != LOOK_VERSION

    def decide(self, project: str, decision: str, variant: str | None = None, by: str | None = None, gym: str | None = None,
               now: float | None = None) -> dict:
        """An editor's word on a capture: "confirm" it's a board (the variant given, else the one it was found to look
        like), "reject" (it isn't one), or "clear" what was said. Raises ValueError for anything else, or a confirm with
        no board to be."""
        if decision not in DECISIONS:
            raise ValueError("decision: one of " + ", ".join(DECISIONS))
        if variant and variant not in variants():
            raise ValueError("no such board")
        with _lock:
            caps = self.captures()
            rec = caps.get(project) or {"project": project, "gym": gym, "looked": None}
            if decision == "confirm":
                variant = variant or (rec.get("looked") or {}).get("variant")
                if not variant:
                    raise ValueError("say which board it is: it wasn't found to look like one")
                rec.update(state="confirmed", variant=variant)
            else:
                rec.update(state="rejected" if decision == "reject" else None, variant=None)
            rec.update(by=by if decision != "clear" else None, decided=(now or time.time()) if decision != "clear" else None)
            if gym and not rec.get("gym"):
                rec["gym"] = gym
            caps[project] = rec
            self._save_captures(caps)
        return rec

    def keep_holds(self, project: str, got: dict) -> None:
        """What boardholds.identify() made of a confirmed capture's holds, with its project, gym, mesh and variant."""
        (self.root / "holds").mkdir(parents=True, exist_ok=True)
        tmp = self.root / "holds" / f"{project}.tmp"
        tmp.write_text(json.dumps(got))
        tmp.replace(self.root / "holds" / f"{project}.json")

    def holds_of(self, project: str) -> dict | None:
        try:
            return json.loads((self.root / "holds" / f"{project}.json").read_text())
        except (OSError, ValueError):
            return None

    def drop_holds(self, project: str) -> None:
        (self.root / "holds" / f"{project}.json").unlink(missing_ok=True)

    def identified(self) -> list[dict]:
        """Every confirmed capture's identify(), as kept."""
        out = []
        for f in sorted((self.root / "holds").glob("*.json")) if (self.root / "holds").is_dir() else []:
            try:
                out.append(json.loads(f.read_text()))
            except (OSError, ValueError):
                continue
        return out

    def forget_capture(self, project: str) -> None:
        with _lock:
            caps = self.captures()
            if caps.pop(project, None) is not None:
                self._save_captures(caps)

    def found(self, jid: str) -> dict:
        try:
            return json.loads((self.root / "found" / f"{jid}.json").read_text()) if ID.fullmatch(jid) else {}
        except (OSError, ValueError):
            return {}

    def step(self, job: dict, searched: Callable[[str], list[dict] | None], ask: Callable[[str, str], bool],
             photos: Callable[[list[str]], list[dict]] | None = None, tables: Callable[[], dict[str, list[dict]]] | None = None,
             now: float | None = None) -> dict:
        """Take a job that's finding a step on: its board's layout fetched if it can be and isn't here, its searches
        asked for, and, once each has come or been given up, what they found ranked and kept.

        Args:
            job: the job.
            searched: a search's results by its words, or None if it hasn't been made.
            ask: called with (words, the job's id) to have a search made; whether it's coming.
            photos: web photos for a list of searches, as [{url, page, title, width, height}], if the job looks for them.
            tables: the Tension Board 2's two tables' rows, fetched ({"mirror": rows, "spray": rows}).
            now: the time, for tests.

        Returns:
            The job as it is now.
        """
        if job["status"] != "finding":
            return job
        now = now or time.time()
        fam = family(job.get("family") or "")
        if fam and fam["id"] == "tb2" and tables and not self.known("tb2-mirror-12x12") and not job.get("layout_tried"):
            try:
                self.keep_layouts(tension_layouts(tables()), "Tension Climbing's hold details tables")
                job = self.change(job["id"], layout_tried=now)
            except Exception as e:  # noqa: BLE001 - the job goes on without it, and says so
                job = self.change(job["id"], layout_tried=now, layout_note=f"its layout couldn't be fetched: {type(e).__name__}: {e}"[:300])
        results, waiting = [], 0
        if "youtube" in job["sources"]:
            asked = dict(job.get("asked") or {})
            for q in job["queries"]:
                got = searched(q)
                if got is not None:
                    results += got
                elif q not in asked:
                    asked[q] = now if ask(q, job["id"]) else 0
                    waiting += bool(asked[q])
                elif asked[q] and now - asked[q] < 6 * 3600:
                    waiting += 1
            if asked != (job.get("asked") or {}):
                job = self.change(job["id"], asked=asked)
            if waiting:
                return self.change(job["id"], note=f"{waiting} of {len(job['queries'])} YouTube searches still to come from volunteers")
        pictures = photos(job["queries"][:4]) if photos and "web" in job["sources"] else []
        ranked = rank(results, fam, job.get("typed") or "")
        (self.root / "found").mkdir(parents=True, exist_ok=True)
        (self.root / "found" / f"{job['id']}.json").write_text(json.dumps({"videos": ranked, "photos": pictures[:FOUND_MOST], "at": now}))
        return self.change(job["id"], status="found", note=None, videos=len(ranked), photos=len(pictures),
                           likely=sum(1 for r in ranked if r["score"] >= 5), finished=now)


def grid(vid: str) -> list[dict] | None:
    """A board's sites named by its grid, for a board whose holds are known by where they are (the MoonBoard, the
    Kilter Board Original, the Tension Board 1), not by a layout kept here: [{id ("F7"), col, row, x, y (mm: x from the middle column, to
    the right as you face it; y up from the bottom row)}]; None for any other board."""
    v = variants().get(vid)
    if not v:
        return None
    if v["family"] == "moonboard":
        letters, rows, pitch, joints = MOON_COLUMNS, 12 if "mini" in vid else 18, MOON_PITCH_MM, MOON_JOINTS
    elif v["family"] == "kilter-original" and vid.rsplit("-", 1)[1] in KILTER_GRIDS:
        cols, rows = KILTER_GRIDS[vid.rsplit("-", 1)[1]]
        letters, pitch, joints = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:cols], KILTER_PITCH_MM, ()
    elif v["family"] == "tb1":
        end = vid[len("tb1-"):]
        letters = [f"{c}.5" for c in "BCDEFGHI"] if end == "short-narrow" else list(MOON_COLUMNS)
        rows, pitch, joints = TB1_ROWS[end], TB1_PITCH_MM, ()
    else:
        return None
    mid = (len(letters) - 1) / 2
    return [{"id": f"{c}{r}" if len(c) == 1 else f"{c} {r}", "col": i, "row": r, "x": (i - mid) * pitch, "y": (r - 1) * pitch + MOON_JOINT_MM * sum(r > j for j in joints)}
            for r in range(1, rows + 1) for i, c in enumerate(letters)]


def has_kickboard(vid: str) -> bool:
    """Whether a board's grid starts at a kickboard: its bottom row is where the kickboard meets it (boardholds.identify_grid())."""
    return vid in ("tb1-full", "tb1-half-kickboard")


MIRRORED = ("tb1-", "tb2-mirror-")     # boards whose layout is the same, mirrored, either side of their middle (the TB1's, and
                                        # the TB2's mirror layout: its table pairs every hold with its mirror image across
                                        # the middle, 498 of 498; its spray layout 58). Not the MoonBoard's (only its wood
                                        # sets come in mirror pairs) nor the Kilter Board's


def mirrored_board(vid: str) -> bool:
    return bool(vid) and vid.startswith(MIRRORED)


def mirror_site(vid: str, site: str | None) -> str | None:
    """The site across a mirrored board's middle from a site of its grid (or one between its sites), where the same
    shape is set mirrored: the site itself in the middle column; None on a board that isn't mirrored, or no such site."""
    if not site or not mirrored_board(vid):
        return None
    every = {s["id"]: (round(s["x"], 1), round(s["y"], 1)) for s in grid(vid) + grid_between(vid)}
    if site not in every:
        return None
    x, y = every[site]
    return next((k for k, at in every.items() if at == (round(-x, 1) or 0.0, y)), None)


def grid_between(vid: str) -> list[dict]:
    """A board's sites between its grid's, as grid()'s: [{id ("F.5 7.5"), col, row (each a half more than the site's
    below it to the left), x, y}]. A Tension Board 1 has a second set in the middle of each four sites, 14 cm from each,
    its rows printed down the board's side as halves (10, 9.5, 9 ...: The Post's, Dec 9, 2026, with holds at about 60
    of the 102 its photos see squarely); its columns are named the same way here. No other board's are known. A fit
    of the grid is to grid()'s sites alone (boardholds.identify_grid()): these are a half pitch off them both ways."""
    sites = grid(vid) if vid.startswith("tb1-") else None
    if not sites:
        return []
    at = {(s["col"], s["row"]): s for s in sites}
    out = []
    for (c, r), s in at.items():
        o = at.get((c + 1, r + 1))
        if o:
            left = s["id"][:-len(str(r))].strip()      # "A" → "A.5"; the narrow board's "B.5" → "C"
            col = f"{left}.5" if len(left) == 1 else chr(ord(left[0]) + 1)
            out.append({"id": f"{col}{r}.5" if len(col) == 1 else f"{col} {r}.5", "col": c + 0.5, "row": r + 0.5,
                        "x": (s["x"] + o["x"]) / 2, "y": (s["y"] + o["y"]) / 2})
    return out


def grid_pitch(vid: str) -> float:
    return KILTER_PITCH_MM if vid.startswith("kilter-") else TB1_PITCH_MM if vid.startswith("tb1-") else MOON_PITCH_MM


def board_of(rec: dict | None) -> str | None:
    """The board a capture is, once confirmed: its variant's id."""
    return rec.get("variant") if rec and rec.get("state") == "confirmed" else None


def look(photos: list[Path], layouts: dict[str, list[dict]], most: int = LOOK_PHOTOS) -> dict:
    """Whether a capture's photos are of a board whose layout is kept (layouts: by variant id; only the Tension Board
    2's can be lined up yet, boardlineup.py), from `most` of them spread through it. A photo of part of a board fits
    a smaller size of it as well, so the board is the layout most of them fit, at the biggest size any of them saw.

    Returns:
        {tried, lined (photos that fit a layout), variant (the board it looks like, or None), votes ({variant: photos}),
        mm (how far the holds' spots were from where the fit put them, at the median of the photos that fit)}
    """
    import cv2      # only here: the server's other work has no use for it

    import boardlineup
    keys = {}
    for vid, holds in layouts.items():
        parts = vid.split("-")
        if parts[0] == "tb2" and len(parts) == 3 and parts[2] in boardlineup.SIZES and holds:
            keys[(parts[1], parts[2])] = holds
    photos = sorted(photos)
    if len(photos) > most:
        photos = [photos[round(i * (len(photos) - 1) / (most - 1))] for i in range(most)] if most > 1 else photos[:1]
    tried, fits = 0, []
    for p in photos:
        im = cv2.imread(str(p))
        if im is None:
            continue
        tried += 1
        if not keys:
            continue
        key, r = boardlineup.best_fit(im, keys)
        if key and r.get("ok"):
            fits.append((key, float(r.get("mm_median") or 0.0)))
    votes: dict[str, int] = {}
    for (name, size), _ in fits:
        votes[f"tb2-{name}-{size}"] = votes.get(f"tb2-{name}-{size}", 0) + 1
    variant = None
    by_name: dict[str, list[str]] = {}
    for (name, size), _ in fits:
        by_name.setdefault(name, []).append(size)
    if by_name:
        name = max(by_name, key=lambda n: len(by_name[n]))
        if len(by_name[name]) >= LOOK_LEAST and len(by_name[name]) >= LOOK_SHARE * tried:
            order = list(boardlineup.SIZES)
            variant = f"tb2-{name}-{max(by_name[name], key=lambda s: len(boardlineup.SIZES[s]) * 10 + order.index(s))}"
    mm = sorted(m for _, m in fits)
    return {"tried": tried, "lined": len(fits), "variant": variant, "votes": votes, "mm": round(mm[len(mm) // 2], 1) if mm else None}


def catalog(store: Store | None = None, private: bool = False, editor: bool = False, models: dict[str, int] | None = None) -> list[dict]:
    """The boards for the page: each family with its variants. With private (the owner's), each variant says what's
    known of its layout; for everyone else only what the makers' own pages say. With editor, each says how many gym
    captures editors have said are of it (captures). models: how many of each family's hold shapes have a model."""
    out = []
    confirmed: dict[str, int] = {}
    if editor and store:
        for rec in store.captures().values():
            if board_of(rec):
                confirmed[board_of(rec)] = confirmed.get(board_of(rec), 0) + 1
    for f in FAMILIES:
        vs = []
        for end, name, more in f["variants"]:
            vid = f"{f['id']}-{end}"
            vs.append({"id": vid, "name": name, **({"known": store.known(vid)} if private and store else {}),
                       **({"captures": confirmed.get(vid, 0)} if editor else {})})
        out.append({"id": f["id"], "maker": f["maker"], "name": f["name"], "about": f["about"], "sets": f["sets"],
                    "angles": [min(f["angles"]), max(f["angles"])] if len(f["angles"]) > 2 else f["angles"],
                    "adjustable": len(f["angles"]) > 2, "variants": vs, "models": (models or {}).get(f["id"], 0)})
    return out
