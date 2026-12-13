#!/usr/bin/env python3
"""Holds as solids to print or machine (holdsolid.py), on made-up rock (gym_fixture.py's walls, and a ledge with a lip):
the walls a climb's holds are cut for, the solids closed and the size they should be, the bolt's hole and seat where they
say, wood with nothing a cutter can't reach and smoother than a print, a lip's hollow kept in a print, thin holds on
screws, coarse or missing mesh said. No meshing. A minute or two."""
from __future__ import annotations

import math
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tests"))

import numpy as np  # noqa: E402

import holdsolid as hs  # noqa: E402
from gym_fixture import wall  # noqa: E402

tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-holdsolid-"))


def holds_of(w, spots, out=0.01):
    fr, k = w["frame"], w["metres_per_unit"]
    return [{"id": f"h{i}", "p": [float(x) for x in (fr["o"] + s["at"][0] * fr["u"] + s["at"][1] * fr["v"] + out * fr["n"]) / k], "role": "hand"}
            for i, s in enumerate(spots)]


def heights(V, F, cell=1.0):
    """A solid's top over a grid, and how many times a line down each of the grid's columns crosses its surface."""
    n = 2 * int(np.abs(V[:, :2]).max() / cell + 3) + 1
    col, z, front = hs.columns(V + [0.137, 0.291, 0.0], F, n, cell)     # off the solid's own grid, so no line runs down one of its upright sides
    H, _ = hs.surfaces(col, z, front, n, hollows=False)
    return H, np.bincount(col, minlength=n * n).reshape(n, n), n


# ---- options -------------------------------------------------------------------------------------------------------------
assert hs.options(None)["how"] == "print" and hs.options({"how": "wood"})["tool_mm"] == 6.35 and hs.options({"how": "print", "tool_mm": 6})["tool_mm"] == 0
for bad in ({"how": "cast"}, {"smooth_mm": 99}, {"bolt": "M8"}, {"head": "hex"}, {"across_mm": 10}, {"edge_mm": "wide"}, {"plane": "floor"}, {"fixing": "glue"}):
    try:
        hs.options(bad)
        raise AssertionError(bad)
    except ValueError:
        pass

# ---- a wall leaning 20 degrees over, with three holds: one wall, as it leans ---------------------------------------------
spots = [{"seed": s, "at": at, "turn_deg": 40.0 * s} for s, at in zip(range(3), ((0.5, 0.5), (1.0, 0.9), (1.5, 1.4)))]
w = wall(spots, size=(2.0, 1.9), seed=1, noise_m=0.0005, step=0.003, overhang_deg=20, floor=False)
holds, k = holds_of(w, spots), w["metres_per_unit"]
seen = []
made = hs.make(w["V"], w["F"], holds, k, hs.options({}), progress=lambda a, b: seen.append((a, b)), where=tmp)
assert seen == [(1, 3), (2, 3), (3, 3)], seen
assert len(made["walls"]) == 1 and abs(made["walls"][0]["overhang_deg"] - 20) < 1.5 and made["walls"][0]["holds"] == 3, made["walls"]
bolt = hs.BOLTS["3/8"]
for h, s in zip(made["holds"], spots):
    V, F = h["V"], h["F"]
    assert h["watertight"] and hs.closed(F) and "error" not in h, h.get("notes")
    assert abs(V[:, 2].min()) < 0.05 and abs(h["mm"][0] - 150) < 1.5 and abs(h["mm"][1] - 150) < 1.5, h["mm"]
    assert 60 < h["volume_cm3"] < 0.001 * math.pi * 75 ** 2 * (h["mm"][2] + 1), (h["volume_cm3"], h["mm"])
    assert h["tilt"]["tilt_deg"] < 6 and not h["tilt"]["limited"] and abs(h["overhang_deg"] - 20) < 1.5, h["tilt"]
    assert h["look"]["grade"] in ("fine", "soft") and h["look"]["edge_mm"] < 6 and h["look"]["relief_mm"] > 8, h["look"]
    assert len(F) < 80000, len(F)       # its flat parts made of few triangles
    # written and read back: still closed, the same size
    hs.write_stl(tmp / f"{h['id']}.stl", V, F, h["id"])
    V2, F2 = hs.read_stl(tmp / f"{h['id']}.stl")
    assert hs.closed(F2) and abs(hs.volume_mm3(V2, F2) / 1000 - h["volume_cm3"]) < 0.5
    # its bolt: nothing in its hole from back to front, its head's seat flat where it says, as wide as a washer
    fix = h["fix"]
    # 150 mm across: two screws, one each side of its bolt
    assert fix["kind"] == "bolt" and len(fix["screws"]) == 2 and math.hypot(*fix["bolt"]["at"]) <= hs.LEVER * 75 + 1, fix
    H, crossings, n = heights(V, F)
    bx, by = (int(round(c)) + n // 2 for c in fix["bolt"]["at"])
    ring = [(bx + int(round(r * math.cos(a))), by + int(round(r * math.sin(a)))) for a in np.linspace(0, 2 * math.pi, 12, endpoint=False) for r in (0, 2, 3.5)]
    assert all(crossings[i, j] == 0 for i, j in ring), "the bolt's hole is open right through"
    seat = [H[bx + int(round(8 * math.cos(a))), by + int(round(8 * math.sin(a)))] for a in np.linspace(0, 2 * math.pi, 12, endpoint=False)]
    assert max(abs(z - fix["bolt"]["seat_mm"]) for z in seat) < 0.6 and fix["bolt"]["seat_mm"] >= hs.SEAT_MM, (seat, fix)
    turns = []
    for sc in fix["screws"]:
        sx, sy = (int(round(c)) + n // 2 for c in sc["at"])
        dx, dy = sc["at"][0] - fix["bolt"]["at"][0], sc["at"][1] - fix["bolt"]["at"][1]
        assert crossings[sx, sy] == 0 and math.hypot(dx, dy) > 20, sc
        turns.append(math.atan2(dy, dx))
    assert abs((turns[1] - turns[0] + math.pi) % (2 * math.pi) - math.pi) >= math.radians(100) - 0.01, turns
# where they are on the wall: as far apart as the holds are
P = np.array([h["at_mm"] for h in made["holds"]])
for i in range(3):
    for j in range(i):
        want = 1000 * math.hypot(spots[i]["at"][0] - spots[j]["at"][0], spots[i]["at"][1] - spots[j]["at"][1])
        assert abs(np.linalg.norm(P[i] - P[j]) - want) < 15, (i, j, np.linalg.norm(P[i] - P[j]), want)
# only some made: the same solids, numbered as in the climb
some = hs.make(w["V"], w["F"], holds, k, hs.options({}), chosen=["h2"], where=tmp)
assert [h["n"] for h in some["holds"]] == [3] and abs(some["holds"][0]["volume_cm3"] - made["holds"][2]["volume_cm3"]) < 0.5
# only looked at: no solids
looked = hs.make(w["V"], w["F"], holds, k, hs.options({}), solids=False)
assert all("V" not in h and h["look"]["grade"] != "none" for h in looked["holds"])

# ---- wood: nothing a cutter from above can't reach, smoother than the print, every part as thick as the floor --------------
wood = hs.make(w["V"], w["F"], holds, k, hs.options({"how": "wood"}), where=tmp)


def rough(H):       # how sharply the surface bends, over its middle
    m = H.shape[0] // 2
    part = H[m - 45:m + 45, m - 45:m + 45]
    lap = part[:-2, 1:-1] + part[2:, 1:-1] + part[1:-1, :-2] + part[1:-1, 2:] - 4 * part[1:-1, 1:-1]
    return float(np.nanmedian(np.abs(lap)))


for hp, hw in zip(made["holds"], wood["holds"]):
    assert hw["watertight"] and abs(hw["mm"][0] - 150) < 1.5
    Hw, crossings, n = heights(hw["V"], hw["F"])
    Hp, _, _ = heights(hp["V"], hp["F"])
    # a line down crosses a machined hold's top and its back, no more (but where making its upright sides of fewer
    # triangles leant one a few hundredths of a millimetre)
    assert (crossings > 2).mean() < 0.001, (crossings > 2).sum()
    assert rough(Hw) < 0.6 * rough(Hp), (rough(Hw), rough(Hp))
    assert abs(hw["volume_cm3"] - hp["volume_cm3"]) < 0.08 * hp["volume_cm3"], (hw["volume_cm3"], hp["volume_cm3"])
# a countersunk bolt: its seat a cone, from the hole's width to the head's
csk = hs.make(w["V"], w["F"], holds, k, hs.options({"how": "wood", "head": "countersunk", "bolt": "M10"}), chosen=["h0"], where=tmp)["holds"][0]
H, crossings, n = heights(csk["V"], csk["F"])
bx, by = (int(round(c)) + n // 2 for c in csk["fix"]["bolt"]["at"])
wide, stand = hs.seat_of(hs.BOLTS["M10"], "countersunk")
at = lambda r: float(np.mean([H[bx + int(round(r * math.cos(a))), by + int(round(r * math.sin(a)))] for a in np.linspace(0, 2 * math.pi, 16, endpoint=False)]))  # noqa: E731
assert crossings[bx, by] == 0 and abs(at(8) - (csk["fix"]["bolt"]["seat_mm"] + 2.5)) < 1.0 and abs(stand - 5.0) < 0.01, (at(8), csk["fix"])

# ---- cut for a wall of another angle, or each hold for its own rock ------------------------------------------------------
steep = hs.make(w["V"], w["F"], holds, k, hs.options({"wall_deg": 35}), solids=False)
assert all(abs(h["overhang_deg"] - 35) < 0.2 and abs(h["tilt"]["tilt_deg"] - 15) < 4 for h in steep["holds"]), [(h["overhang_deg"], h["tilt"]) for h in steep["holds"]]
far = hs.make(w["V"], w["F"], holds, k, hs.options({"wall_deg": 60}), solids=False)       # further than a hold may be cut off its rock
assert all(h["tilt"]["limited"] and abs(h["tilt"]["tilt_deg"] - 20) < 0.1 and 35 < h["overhang_deg"] < 45 for h in far["holds"]), [(h["overhang_deg"], h["tilt"]) for h in far["holds"]]
own = hs.make(w["V"], w["F"], holds, k, hs.options({"plane": "own"}), solids=False)
assert len(own["walls"]) == 3 and all(h["tilt"]["tilt_deg"] == 0 for h in own["holds"])
small = hs.make(w["V"], w["F"], holds, k, hs.options({"across_mm": 80}), chosen=["h0"], where=tmp)["holds"][0]
assert abs(small["mm"][0] - 80) < 1.5 and small["watertight"]
# a small hold with its bolt near its middle: one screw is enough
assert small["fix"]["kind"] != "bolt" or len(small["fix"]["screws"]) == (1 if 40 + math.hypot(*small["fix"]["bolt"]["at"]) < hs.SCREW_TWO_MM else 2), small["fix"]
flat = np.full((121, 121), 30.0)
assert len(hs.fixings(flat, 40.0, 1.0, bolt)["screws"]) == 1 and len(hs.fixings(flat, 70.0, 1.0, bolt)["screws"]) == 2

# ---- a climb round a corner: two walls ---------------------------------------------------------------------------------
a = wall(spots[:2], size=(2.0, 1.9), seed=2, noise_m=0.0005, step=0.004, overhang_deg=10, yaw_deg=0, metres_per_unit=0.5, floor=False, shift=(0, 0, 0))
b = wall(spots[:2], size=(2.0, 1.9), seed=3, noise_m=0.0005, step=0.004, overhang_deg=30, yaw_deg=80, metres_per_unit=0.5, floor=False, shift=(6.0, 0, 0))
V2 = np.vstack([a["V"], b["V"]])
F2 = np.vstack([a["F"], b["F"] + len(a["V"])])
both = [*holds_of(a, spots[:2]), *[{**h, "id": h["id"] + "b"} for h in holds_of(b, spots[:2])]]
corner = hs.make(V2, F2, both, 0.5, hs.options({}), solids=False)
assert len(corner["walls"]) == 2 and sorted(round(x["overhang_deg"] / 10) for x in corner["walls"]) == [1, 3], corner["walls"]
assert [h["wall"] for h in corner["holds"]][:2] == [corner["holds"][0]["wall"]] * 2 and corner["holds"][0]["wall"] != corner["holds"][2]["wall"]
assert all(h["tilt"]["tilt_deg"] < 8 for h in corner["holds"])

# ---- a ledge with a lip that overhangs: its hollow is in the print, not in the wood --------------------------------------
profile = [(-400, 0), (-10, 0), (-30, 30), (0, 40), (10, 40), (20, 0), (400, 0)]     # (up the wall, out of it), mm
pts = []
for (y0, z0), (y1, z1) in zip(profile, profile[1:]):
    m = max(1, int(math.hypot(y1 - y0, z1 - z0) / 4))
    pts += [(y0 + (y1 - y0) * i / m, z0 + (z1 - z0) * i / m) for i in range(m)]
pts.append(profile[-1])
xs = np.arange(-400, 401, 4.0)
LV = np.array([[x, y, z] for (y, z) in pts for x in xs])
idx = np.arange(len(LV)).reshape(len(pts), len(xs))
p00, p01, p10, p11 = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
LF = np.concatenate([np.stack([p00, p01, p11], 1), np.stack([p00, p11, p10], 1)])
lip = [{"id": "lip", "p": [0.0, -5.0, 20.0], "role": "hand", "r_m": 0.06}]
pr = hs.make(LV, LF, lip, 0.001, hs.options({}), where=tmp)["holds"][0]
wd = hs.make(LV, LF, lip, 0.001, hs.options({"how": "wood", "smooth_mm": 0}), where=tmp)["holds"][0]
assert pr["watertight"] and wd["watertight"] and abs(pr["mm"][0] - 120) < 1.5
_, cp, n = heights(pr["V"], pr["F"])
_, cw, _ = heights(wd["V"], wd["F"])
under = (slice(n // 2 - 30, n // 2 + 30), slice(n // 2 - 22, n // 2 - 8))      # across the ledge, under its lip (the hold's middle is 5 mm below the wall's)
assert (cp[under] == 4).mean() > 0.8 and (cw[under] > 2).mean() < 0.01, ((cp[under] == 4).mean(), (cw[under] > 2).sum())
assert 12 < wd["volume_cm3"] - pr["volume_cm3"] < 45, (wd["volume_cm3"], pr["volume_cm3"])

# ---- thin holds: screws alone, or a bolt where one's asked for whatever --------------------------------------------------
bare = wall([], size=(1.2, 1.2), seed=4, noise_m=0.0003, step=0.004, overhang_deg=0, floor=False)
one = holds_of(bare, [{"at": (0.6, 0.6)}], out=0.0)
thin = hs.make(bare["V"], bare["F"], one, bare["metres_per_unit"], hs.options({}), where=tmp)["holds"][0]
assert thin["fix"]["kind"] == "screws" and len(thin["fix"]["screws"]) == 3 and thin["mm"][2] < 12 and thin["watertight"], thin["fix"]
assert any("screws alone" in x for x in thin["notes"]) and any("little to hold" in x for x in thin["look"]["notes"]), (thin["notes"], thin["look"])
apart = [math.hypot(p["at"][0] - q["at"][0], p["at"][1] - q["at"][1]) for i, p in enumerate(thin["fix"]["screws"]) for q in thin["fix"]["screws"][:i]]
assert min(apart) > 40, apart
forced = hs.make(bare["V"], bare["F"], one, bare["metres_per_unit"], hs.options({"fixing": "bolt"}), where=tmp)["holds"][0]
assert forced["fix"]["kind"] == "bolt" and any("thinner than a bolt" in x for x in forced["notes"]), forced["notes"]
screwed = hs.make(w["V"], w["F"], holds, k, hs.options({"fixing": "screws"}), chosen=["h0"], where=tmp)["holds"][0]
assert screwed["fix"]["kind"] == "screws" and screwed["fix"]["bolt"] is None and len(screwed["fix"]["screws"]) == 3

# ---- a coarse mesh is said, and still made; no mesh is said, and the rest still made --------------------------------------
c = wall(spots, size=(2.0, 1.9), seed=1, noise_m=0.0005, step=0.02, overhang_deg=20, floor=False)
coarse = hs.make(c["V"], c["F"], [*holds_of(c, spots), {"id": "air", "p": [99.0, 99.0, 99.0], "role": "foot"}], c["metres_per_unit"], hs.options({}), where=tmp)
assert [h["look"]["grade"] for h in coarse["holds"]] == ["coarse"] * 3 + ["none"], [h["look"] for h in coarse["holds"]]
assert all(h["watertight"] and "bulge" in h["look"]["notes"][0] for h in coarse["holds"][:3])
assert "error" in coarse["holds"][3] and "V" not in coarse["holds"][3] and "nothing here" in coarse["holds"][3]["error"]
try:
    hs.make(c["V"], c["F"], [{"id": "air", "p": [99.0, 99.0, 99.0]}], c["metres_per_unit"], hs.options({}))
    raise AssertionError("a climb with no mesh near any hold")
except ValueError:
    pass

print("ok")
