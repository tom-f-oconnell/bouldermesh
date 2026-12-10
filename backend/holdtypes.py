"""A gym's library holds sorted into the types climbers and setters use, and what editors have said of each.

**Types** (TYPES): jug, crimp, edge, pinch, sloper, pocket, chip (a foothold: small, with no clear edge), volume, and
"unsorted" where too little of a hold was seen to say. classify() sorts a hold from what a hand gets from its model
(`grip.summary()`: how deep and wide the best of it is, how many fingers fit, whether it's incut or slopes, whether it
can be pinched; a pocket is where under four fingers fit in something wider than they are), which is measured from the hold's shape alone, and from its size. No photo is looked at, and no hold
dataset is used: those the hold finder was trained on (experiments/holds) mark where holds are, not what sort.
Every number here is a guess from how such holds are made: none has been set against holds sorted by hand yet, so an
editor's own choice (below) always wins.

**Marks** (`<gym>/marks.json`, {hold: {state, type, fixed}}): what editors said of a library hold. state: "hidden"
(only editors see it) or "deleted" (nobody's: left out of the page, the apps' pack, the viewer and the setter; kept in
the library itself, so that the same bump found again isn't a new hold). type: one of TYPES, in place of classify()'s.
fixed: a volume that's part of the wall as far as setting goes (True), or one setters move (False). merge: {project:
true or false}: whether the hold's model may take what that capture saw of it (holdlib.merge()), where an editor said;
else it may if the capture's account's uploads are approved as they come (server.py's gym_may_merge()). bad: an
editor's say that an entry isn't a good hold, and why (BAD_REASONS, a note), with who said so and when, and what the
entry was then (bad_snapshot(): its size, how much was seen, its faces, holdlib's version, its sightings), for setting
the hold finder's rules against later. A bad hold is hidden as well (not deleted: its model's still made again, as a
hidden hold's is, to see whether a later one is better); showing it takes the label back off.
Every say of bad is also added to `<gym>/bad.jsonl`, which nothing takes back. Kept apart from library.json, which only
the gyms' thread writes. A hold's mark keeps who last set its state and when (state_by, state_at), and every say of
anything, a restore or a sort undone too, is added to `<gym>/marks.jsonl` (MARKS_LOG: {at, by, ids, said, was: each
hold's state before}), which nothing takes back either: history() reads a hold's.

**Coarse** (COARSE_PER_CM2): a hold whose model has fewer faces than this for each square centimetre of its footprint
is of a part of its mesh made too coarse to show its shape (seen from far off): hidden by hide_coarse() (state_by the
rule, coarse: its faces per cm²) once its model's made, and shown again if a later model is fine enough. An editor who
shows one keeps it shown (kept). Set from the TB1 labels of Dec 10: the 5 holds editors kept had 65 to 533, and 38 of
46 labelled rough under 60.

**Upright** (UPRIGHT): the types drawn with their one edge, or the one face a hand grabs, at the top (grip.upright()).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

TYPES = ("jug", "crimp", "edge", "pinch", "sloper", "pocket", "chip", "volume", "unsorted")
PLURAL = {"jug": "Jugs", "crimp": "Crimps", "edge": "Edges", "pinch": "Pinches", "sloper": "Slopers", "pocket": "Pockets", "chip": "Chips",
          "volume": "Volumes", "unsorted": "Not sorted yet"}
STATES = ("shown", "hidden", "deleted")
COARSE_PER_CM2 = 60.0
RULE = {"id": None, "name": "the coarse check", "role": "rule"}      # who hid a hold hide_coarse() hid
BAD_REASONS = (("wall", "Wall or floor, not a hold"), ("joined", "Two or more holds as one"), ("part", "Only part of a hold"),
               ("rough", "Model too rough or holey"), ("twice", "A hold already in the library (a doubled or offset copy)"),
               ("elsewhere", "Not of this wall or board (a mat, a person, another wall's)"), ("other", "Something else (see the note)"))
BAD_LOG = "bad.jsonl"
MARKS_LOG = "marks.jsonl"
UPRIGHT = ("jug", "crimp", "edge", "sloper", "pocket")
FILE = "marks.json"
SMALL_R_M = 0.03        # a chip's footprint is at most a circle of this radius (6 cm across),
SMALL_H_M = 0.03        # and it stands out no further than this
CHIP_LEAN_DEG = -10.0   # a small hold whose best surface slopes this much has no clear edge: a chip, not a crimp
BLOB_R_M = 0.045        # a bigger hold than this with nothing a finger holds is a sloper, not a chip
CRIMP_MM = 20.0         # an edge shallower than this is a crimp
POCKET_FINGERS = 3      # a pocket takes at most this many fingers,
POCKET_DEEP_MM = 12.0   # is at least this deep,
POCKET_SHARE = 0.5      # holds four fingers' width no better than this share of what it holds one finger's,
POCKET_RIM_MM = 40.0    # and is a hole in something bigger: the hold is this much wider than what the fingers get (else it's a small edge)
UNSEEN = 0.5            # a hold with this share of its model guessed (grip.GUESS_MOST) isn't sorted by its shape
_lock = threading.Lock()


def classify(entry: dict, summary: dict | None) -> tuple[str, str]:
    """A library hold's type, and why in a few words.

    Args:
        entry: its library entry (kind, r_m, h_m).
        summary: grip.summary() of its model's record, or None if it hasn't been measured.
    """
    if entry.get("kind") == "volume":
        return "volume", "its footprint is a volume's size"
    small = float(entry.get("r_m") or 0) <= SMALL_R_M and float(entry.get("h_m") or 0) <= SMALL_H_M
    if not summary or float(summary.get("guessed") or 0) >= UNSEEN:
        return ("chip", "small, though too little of it was seen to say more") if small else ("unsorted", "too little of it seen" if summary else "not measured yet")
    what, lean, depth = summary.get("kind"), float(summary.get("lean_deg") or 0), float(summary.get("depth_mm") or 0)
    fit = list(summary.get("fit") or [0, 0, 0, 0])
    if what == "nothing to hold":
        return ("sloper", "big, with nothing a finger gets behind") if float(entry.get("r_m") or 0) > BLOB_R_M else ("chip", "nothing a finger gets behind")
    if what == "pinch":
        return "pinch", "opposite faces a hand's span apart"
    if what == "sloper":
        return "sloper", f"deep but sloping {abs(lean):.0f}°"
    if what in ("jug", "ledge"):
        return "jug", f"{depth:.0f} mm deep, four fingers' width" + (", incut" if what == "jug" else "")
    holed = 2000 * float(entry.get("r_m") or 0) >= float(summary.get("width_mm") or 0) + POCKET_RIM_MM
    pocket = (int(summary.get("fingers") or 0) <= POCKET_FINGERS and depth >= POCKET_DEEP_MM and fit[2] < POCKET_SHARE * max(fit[1], 1e-6))
    if holed and (what == "pocket" or pocket):
        return "pocket", f"room for {max(1, int(summary.get('fingers') or 1))} finger{'s' if int(summary.get('fingers') or 1) > 1 else ''}"
    if small and lean <= CHIP_LEAN_DEG:
        return "chip", "small, with no clear edge"
    if what == "crimp" or depth < CRIMP_MM:
        return "crimp", f"an edge {depth:.0f} mm deep"
    return "edge", f"an edge {depth:.0f} mm deep"


def marks(gym_dir: Path) -> dict[str, dict]:
    """What editors said of a gym's library holds, by hold: {state, type, fixed}, each only if said."""
    try:
        got = json.loads((Path(gym_dir) / FILE).read_text())
        return {str(k): v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def gone(gym_dir: Path) -> set[str]:
    """The holds deleted (marks()): nobody's to see or use."""
    return {k for k, v in marks(gym_dir).items() if v.get("state") == "deleted"}


def bad_snapshot(entry: dict, version: int | None = None) -> dict:
    """What a library entry (holdlib's) was when an editor said it's bad: its size, how much of it was seen, its model's
    faces and version, holdlib's version (version) and its sightings (mesh, hold and project of each, 50 at most)."""
    inst = entry.get("instances") or []
    return {**{k: entry.get(k) for k in ("kind", "r_m", "h_m", "seen", "full", "count", "faces", "area_m2", "rough", "model_v") if entry.get(k) is not None},
            "colour": ((entry.get("colours") or [{}])[0] or {}).get("name"), "holdlib": version, "sightings": len(inst),
            "of": [{k: i.get(k) for k in ("mesh", "hold", "project") if i.get(k)} for i in inst[:50]]}


def _bad(old: dict | None, said: dict, who: dict | None, at: float, snapshot: dict | None, state: str | None) -> dict:
    """A hold's bad label once said again (said: {reasons?, note?}): the first say's when, who, what it was and its
    state before kept; the reasons and note as now said, with who said them and when."""
    got = dict(old or {}) or {"at": at, "by": who, "was": state or "shown", **({"snapshot": snapshot} if snapshot else {})}
    if "reasons" in said or "note" in said:
        got.update({k: said[k] for k in ("reasons", "note") if k in said}, said_by=who, said_at=at)
    return got


def mark(gym_dir: Path, ids: list[str], state: str | None = None, kind: str | None = None, fixed: bool | None = None, clear_fixed: bool = False,
         merge: tuple[str, bool | None] | None = None, bad: dict | bool | None = None, who: dict | None = None,
         snapshots: dict[str, dict] | None = None) -> dict[str, dict]:
    """Say something of holds, all at once: state (STATES; "shown" for neither hidden nor deleted, which takes a bad
    label off too), kind (a type, or "auto" for classify()'s again), fixed (a volume's), merge ((project, whether its
    sighting may be merged; None: as its account's uploads are)), bad ({reasons?: some of BAD_REASONS' keys, note?}:
    bad, and hidden unless state says otherwise; False: not bad, its state left as it is), said by who ({id, name,
    role}) with snapshots (bad_snapshot() by hold) kept of what each was. Returns the marks.

    Raises:
        ValueError: for a state, type or reason that isn't one.
    """
    if state is not None and state not in STATES:
        raise ValueError("state: one of " + ", ".join(STATES))
    if kind is not None and kind != "auto" and kind not in TYPES:
        raise ValueError("type: auto, or one of " + ", ".join(TYPES))
    if isinstance(bad, dict):
        known = {k for k, _ in BAD_REASONS}
        if "reasons" in bad and (not isinstance(bad["reasons"], list) or not set(bad["reasons"]) <= known):
            raise ValueError("bad: reasons, some of " + ", ".join(sorted(known)))
        bad = {**({"reasons": list(dict.fromkeys(bad["reasons"]))} if "reasons" in bad else {}),
               **({"note": str(bad.get("note") or "").strip()[:500] or None} if "note" in bad else {})}
    at = round(time.time(), 1)
    by = {k: who[k] for k in ("id", "name", "role") if who.get(k) is not None} if who else None
    with _lock:
        all_marks, cleared, before = marks(gym_dir), [], {}
        for hid in ids:
            m = dict(all_marks.get(hid) or {})
            was = before[hid] = m.get("state")
            if state is not None:
                m.pop("state", None) if state == "shown" else m.update(state=state)
            if isinstance(bad, dict):
                m["bad"] = _bad(m.get("bad"), bad, who, at, (snapshots or {}).get(hid), was)
                if state is None:
                    m["state"] = "hidden"
            elif (bad is False or state == "shown") and m.get("bad"):
                m.pop("bad")
                cleared.append(hid)
            if state == "shown" and was == "hidden" and (m.get("state_by") or {}).get("role") == "rule" and (by or {}).get("role") != "rule":
                m["kept"] = True        # shown by an editor: not hidden again for being coarse
            if m.get("state") != was:
                m.update(state_at=at, state_by=by)
            if not m.get("state"):
                m.pop("state_at", None), m.pop("state_by", None)
            if kind is not None:
                m.pop("type", None) if kind == "auto" else m.update(type=kind)
            if clear_fixed:
                m.pop("fixed", None)
            elif fixed is not None:
                m["fixed"] = bool(fixed)
            if merge is not None:
                said = dict(m.get("merge") or {})
                said.pop(merge[0], None) if merge[1] is None else said.update({merge[0]: bool(merge[1])})
                m.pop("merge", None) if not said else m.update(merge=said)
            if m:
                all_marks[hid] = m
            else:
                all_marks.pop(hid, None)
        path = Path(gym_dir) / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(all_marks))
        tmp.replace(path)
        if isinstance(bad, dict) or cleared:
            line = {"at": at, "by": who, **({"bad": ids, **bad} if isinstance(bad, dict) else {"cleared": cleared})}
            with open(Path(gym_dir) / BAD_LOG, "a") as f:
                f.write(json.dumps(line) + "\n")
        said = {**({"state": state} if state is not None else {}), **({"type": kind} if kind is not None else {}),
                **({"fixed": None} if clear_fixed else {"fixed": fixed} if fixed is not None else {}),
                **({"merge": {"project": merge[0], "ok": merge[1]}} if merge is not None else {}),
                **({"bad": bad} if bad is not None else {})}
        with open(Path(gym_dir) / MARKS_LOG, "a") as f:
            f.write(json.dumps({"at": at, "by": by, "ids": list(ids), "said": said, "was": before}) + "\n")
        return all_marks


def history(gym_dir: Path, hid: str) -> list[dict]:
    """What editors said of a hold, oldest first (MARKS_LOG's lines naming it): each {at, by, said, was (its state
    before: None for shown)}."""
    out = []
    try:
        with open(Path(gym_dir) / MARKS_LOG) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if hid in (r.get("ids") or []):
                    out.append({"at": r.get("at"), "by": r.get("by"), "said": r.get("said"), "was": (r.get("was") or {}).get(hid)})
    except OSError:
        pass
    return out


def per_cm2(entry: dict) -> float | None:
    """A library entry's model's faces for each square centimetre of its footprint; None with no model."""
    faces, area = entry.get("faces"), entry.get("area_m2")
    return faces / (area * 1e4) if faces and area else None


def hide_coarse(gym_dir: Path, entries: list[dict]) -> dict[str, list[str]]:
    """Hide the entries whose models are coarse (COARSE_PER_CM2), as the coarse check (RULE), and show again those it hid
    whose models are fine now. Each entry is looked at once per model (its coarse_v, set here: the caller saves the
    library). Not one an editor hid, deleted or kept shown. Returns {hidden: ids, shown: ids}."""
    todo = [e for e in entries if e.get("model_v") and e.get("coarse_v") != e["model_v"]]
    out = {"hidden": [], "shown": []}
    if not todo:
        return out
    said = marks(gym_dir)
    for e in todo:
        e["coarse_v"] = e["model_v"]
        d, m = per_cm2(e), said.get(e["id"]) or {}
        if d is None:
            continue
        ruled = m.get("state") == "hidden" and (m.get("state_by") or {}).get("role") == "rule"
        if d < COARSE_PER_CM2 and not m.get("state") and not m.get("kept"):
            out["hidden"].append(e["id"])
        elif d >= COARSE_PER_CM2 and ruled:
            out["shown"].append(e["id"])
        if d < COARSE_PER_CM2:
            e["coarse"] = round(d, 1)
        else:
            e.pop("coarse", None)
    if out["hidden"]:
        mark(gym_dir, out["hidden"], state="hidden", who=RULE)
    if out["shown"]:
        mark(gym_dir, out["shown"], state="shown", who=RULE)
    return out
