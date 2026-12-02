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
else it may if the capture's account's uploads are approved as they come (server.py's gym_may_merge()). Kept apart from
library.json, which only the gyms' thread writes.

**Upright** (UPRIGHT): the types drawn with their one edge, or the one face a hand grabs, at the top (grip.upright()).
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

TYPES = ("jug", "crimp", "edge", "pinch", "sloper", "pocket", "chip", "volume", "unsorted")
PLURAL = {"jug": "Jugs", "crimp": "Crimps", "edge": "Edges", "pinch": "Pinches", "sloper": "Slopers", "pocket": "Pockets", "chip": "Chips",
          "volume": "Volumes", "unsorted": "Not sorted yet"}
STATES = ("shown", "hidden", "deleted")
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


def mark(gym_dir: Path, ids: list[str], state: str | None = None, kind: str | None = None, fixed: bool | None = None, clear_fixed: bool = False,
         merge: tuple[str, bool | None] | None = None) -> dict[str, dict]:
    """Say something of holds, all at once: state (STATES; "shown" for neither hidden nor deleted), kind (a type, or
    "auto" for classify()'s again), fixed (a volume's), merge ((project, whether its sighting may be merged; None:
    as its account's uploads are)). Returns the marks.

    Raises:
        ValueError: for a state or type that isn't one.
    """
    if state is not None and state not in STATES:
        raise ValueError("state: one of " + ", ".join(STATES))
    if kind is not None and kind != "auto" and kind not in TYPES:
        raise ValueError("type: auto, or one of " + ", ".join(TYPES))
    with _lock:
        all_marks = marks(gym_dir)
        for hid in ids:
            m = dict(all_marks.get(hid) or {})
            if state is not None:
                m.pop("state", None) if state == "shown" else m.update(state=state)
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
        return all_marks
