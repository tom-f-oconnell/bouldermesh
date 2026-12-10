#!/usr/bin/env python3
"""Holds sorted into types from what a hand gets of them (holdtypes.classify()), and a gym named from OpenStreetMap's
answer (gymnames.py), with nothing asked of any server."""
from __future__ import annotations

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import gymnames  # noqa: E402
import holdtypes  # noqa: E402


def summary(kind, depth=20.0, width=60.0, fingers=3, lean=0.0, fit=(0.9, 0.8, 0.6, 0.3), guessed=0.0):
    return {"kind": kind, "depth_mm": depth, "width_mm": width, "fingers": fingers, "lean_deg": lean, "fit": list(fit), "guessed": guessed}


hold = {"kind": "hold", "r_m": 0.06, "h_m": 0.05}
small = {"kind": "hold", "r_m": 0.02, "h_m": 0.015}
kind = lambda e, s: holdtypes.classify(e, s)[0]  # noqa: E731
assert kind({"kind": "volume", "r_m": 0.3, "h_m": 0.2}, summary("jug")) == "volume", "a volume by its size, whatever a hand gets"
assert kind(hold, summary("jug", depth=40, lean=15)) == "jug" and kind(hold, summary("ledge", depth=35)) == "jug"
assert kind(hold, summary("pinch")) == "pinch" and kind(hold, summary("sloper", depth=30, lean=-30)) == "sloper"
assert kind(hold, summary("crimp", depth=9)) == "crimp" and kind(hold, summary("edge", depth=15)) == "crimp" and kind(hold, summary("edge", depth=26)) == "edge"
assert kind(hold, summary("pocket", fingers=2, width=40)) == "pocket" and kind(small, summary("pocket", fingers=2, width=30, depth=14)) == "crimp", "a pocket is a hole in something wider"
assert kind(hold, summary("edge", depth=25, fingers=3, fit=(0.9, 0.8, 0.3, 0.1))) == "pocket", "deep, three fingers, and no better for four: under four fingers fit"
assert kind(small, summary("crimp", depth=8, lean=-20)) == "chip" and kind(small, summary("crimp", depth=8, lean=5)) == "crimp", "a chip has no clear edge"
assert kind(small, summary("nothing to hold")) == "chip" and kind(hold, summary("nothing to hold")) == "sloper"
assert kind(hold, None) == "unsorted" and kind(hold, summary("jug", guessed=0.7)) == "unsorted" and kind(small, None) == "chip"
assert all(kind(e, s) in holdtypes.TYPES for e in (hold, small) for s in (None, summary("edge"), summary("jug")))
assert set(holdtypes.PLURAL) == set(holdtypes.TYPES)

# ---- marks ---------------------------------------------------------------------------------------------------------------
gym = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-holdtypes-"))
assert holdtypes.marks(gym) == {} and holdtypes.gone(gym) == set()
holdtypes.mark(gym, ["aa", "bb"], state="hidden")
holdtypes.mark(gym, ["bb"], state="deleted", kind="jug", fixed=False, who={"id": 3, "name": "Jo", "role": "editor", "email": "x"})
strip = lambda ms: {k: {x: y for x, y in v.items() if x not in ("state_at", "state_by")} for k, v in ms.items()}  # noqa: E731
assert strip(holdtypes.marks(gym)) == {"aa": {"state": "hidden"}, "bb": {"state": "deleted", "type": "jug", "fixed": False}} and holdtypes.gone(gym) == {"bb"}
assert holdtypes.marks(gym)["bb"]["state_by"] == {"id": 3, "name": "Jo", "role": "editor"} and holdtypes.marks(gym)["aa"]["state_by"] is None
assert holdtypes.marks(gym)["bb"]["state_at"] >= holdtypes.marks(gym)["aa"]["state_at"]
holdtypes.mark(gym, ["aa", "bb"], state="shown", kind="auto", clear_fixed=True)
assert holdtypes.marks(gym) == {}
entry = {"id": "aa", "kind": "hold", "r_m": 0.05, "faces": 900, "instances": [{"mesh": "m1", "hold": "h1", "project": "p1", "seen": 0.4}]}
holdtypes.mark(gym, ["aa"], state="hidden")
holdtypes.mark(gym, ["aa", "bb"], bad={}, who={"id": 1, "name": "Ed", "role": "editor"}, snapshots={"aa": holdtypes.bad_snapshot(entry, 6)})
got = holdtypes.marks(gym)
assert got["aa"]["state"] == got["bb"]["state"] == "deleted" and got["aa"]["bad"]["was"] == "hidden" and got["bb"]["bad"]["was"] == "shown"
assert got["aa"]["bad"]["snapshot"]["of"] == [{"mesh": "m1", "hold": "h1", "project": "p1"}] and "reasons" not in got["aa"]["bad"]
first = got["aa"]["bad"]["at"]
holdtypes.mark(gym, ["aa"], bad={"reasons": ["part", "part"], "note": "x"}, who={"id": 2, "name": "Al", "role": "editor"})
b = holdtypes.marks(gym)["aa"]["bad"]
assert b["reasons"] == ["part"] and b["by"]["name"] == "Ed" and b["said_by"]["name"] == "Al" and b["at"] == first and b["snapshot"]["faces"] == 900
holdtypes.mark(gym, ["bb"], bad=False)
assert "bad" not in holdtypes.marks(gym)["bb"] and holdtypes.marks(gym)["bb"]["state"] == "deleted", "not bad: still deleted"
holdtypes.mark(gym, ["aa", "bb"], state="shown")
assert holdtypes.marks(gym) == {} and len((gym / holdtypes.BAD_LOG).read_text().splitlines()) == 4, (holdtypes.marks(gym), (gym / holdtypes.BAD_LOG).read_text())
# every say kept, a restore too, by whom and what each hold was before
told = holdtypes.history(gym, "bb")
assert [(x["said"], x["was"]) for x in told] == [({"state": "hidden"}, None), ({"state": "deleted", "type": "jug", "fixed": False}, "hidden"),
                                                ({"state": "shown", "type": "auto", "fixed": None}, "deleted"), ({"bad": {}}, None),
                                                ({"bad": False}, "deleted"), ({"state": "shown"}, "deleted")], told
assert told[1]["by"]["name"] == "Jo" and told[3]["by"]["name"] == "Ed" and len((gym / holdtypes.MARKS_LOG).read_text().splitlines()) == 8
# coarse models: hidden by the rule once per model, shown again when fine, never against an editor's say
cg = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-coarse-"))
ents = [{"id": "c1", "model_v": 1, "faces": 100, "area_m2": 4e-4}, {"id": "f1", "model_v": 1, "faces": 900, "area_m2": 4e-4},
        {"id": "d1", "model_v": 1, "faces": 50, "area_m2": 4e-4}, {"id": "nm"}]
holdtypes.mark(cg, ["d1"], state="deleted")
assert holdtypes.hide_coarse(cg, ents) == {"hidden": ["c1"], "shown": []} and ents[0]["coarse"] == 25.0 and "coarse" not in ents[1] and ents[2]["coarse"] == 12.5
got = holdtypes.marks(cg)
assert got["c1"]["state"] == "hidden" and got["c1"]["state_by"]["role"] == "rule" and got["d1"]["state"] == "deleted"
assert holdtypes.hide_coarse(cg, ents) == {"hidden": [], "shown": []}, "once per model"
ents[0].update(model_v=2, faces=3000)
assert holdtypes.hide_coarse(cg, ents) == {"hidden": [], "shown": ["c1"]} and "c1" not in holdtypes.marks(cg) and "coarse" not in ents[0]
ents[0].update(model_v=3, faces=100)
assert holdtypes.hide_coarse(cg, ents)["hidden"] == ["c1"]
holdtypes.mark(cg, ["c1"], state="shown", who={"id": 1, "name": "Ed", "role": "editor"})
assert holdtypes.marks(cg)["c1"] == {"kept": True}, holdtypes.marks(cg)
ents[0].update(model_v=4)
assert holdtypes.hide_coarse(cg, ents)["hidden"] == [], "an editor showed it: kept shown"
for wrong in ({"state": "gone"}, {"kind": "bucket"}, {"bad": {"reasons": ["meh"]}}, {"bad": {"reasons": "wall"}}):
    try:
        holdtypes.mark(gym, ["aa"], **wrong)
        raise AssertionError(wrong)
    except ValueError:
        pass

# ---- a gym's name from OpenStreetMap -------------------------------------------------------------------------------------
here = (34.1601, -118.1353)
s, w, n, e = gymnames.box(*here)
assert s < here[0] - 0.02 and n > here[0] + 0.02 and w < here[1] - 0.02 and e > here[1] + 0.02, "the place is well inside its box"
assert gymnames.box(here[0] + 0.01, here[1] - 0.01) == (s, w, n, e), "and places near it ask about the same one: the server isn't told which"
assert str(s) in gymnames.query(*here) and "climbing|bouldering" in gymnames.query(*here)
north = lambda m: here[0] + m / 111_195.0  # noqa: E731
found = [
    {"type": "node", "id": 1, "lat": north(40), "lon": here[1], "tags": {"name": "The Crag Boulders", "sport": "climbing", "natural": "cliff"}},
    {"type": "way", "id": 2, "center": {"lat": north(90), "lon": here[1]}, "tags": {"name": "  The   Arch ", "sport": "climbing;fitness", "leisure": "sports_centre"}},
    {"type": "way", "id": 3, "center": {"lat": north(120), "lon": here[1]}, "tags": {"name": "Further Gym", "sport": "bouldering", "building": "yes"}},
    {"type": "node", "id": 4, "lat": north(10), "lon": here[1], "tags": {"sport": "climbing", "leisure": "sports_centre"}},
    {"type": "node", "id": 5, "lat": north(20), "lon": here[1], "tags": {"name": "A route", "sport": "climbing", "climbing": "route_bottom"}},
]
got = gymnames.nearest(found, *here)
assert got["name"] == "The Arch" and got["osm"] == "way/2" and 85 <= got["m"] <= 95, got
assert gymnames.nearest(found, north(-100), here[1]) is None, "nothing within 150 m"
assert gymnames.nearest([], *here) is None
# with no Overpass server answering, the one Nominatim's search names; its finding none isn't an answer
assert gymnames.lookup(*here, urls=(), named=lambda lat, lng, agent: got) == got
try:
    gymnames.lookup(*here, urls=(), named=lambda lat, lng, agent: None)
    raise AssertionError("none found by name taken as none there")
except OSError:
    pass
print("ok")
