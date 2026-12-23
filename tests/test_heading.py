#!/usr/bin/env python3
"""Which way meshes face (heading.py), on a small scene built here with a known answer: photos placed north of a rock
looking south, one with its compass reading, and Mountain Project's text naming the face. Offline."""
from __future__ import annotations

import json
import math
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import heading  # noqa: E402

try:
    import numpy as np
    from PIL import Image
except ImportError:
    print("numpy or Pillow not installed: skipping")
    sys.exit(0)

# --- reading a face from text
for text, want in (("The majority of climbs here are on the east face. This one is in its center.", 90),
                   ("Descend off the north side. Climb the west face.", 270), ("Faces northwest, so it's shady.", 315),
                   ("On the N face of the boulder.", 0), ("A tall north-east arete.", 45), ("In Manx Boulders - Southeast Face.", 135),
                   ("Start on the boulder's south-west side.", 225), ("Facing the south, sit start.", 180)):
    got = heading.face_named(text)
    assert got and got[0] == want, (text, got)
for text in ("Hike up the trail to the east face.", "A N start.", "Nothing about it.", "", "Park at the east lot."):
    assert heading.face_named(text) is None, text
print("text OK")


def quaternion(R):
    """w, x, y, z of a rotation matrix."""
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    x = math.copysign(math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2, R[2, 1] - R[1, 2])
    y = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] + R[1, 1] - R[2, 2])) / 2, R[0, 2] - R[2, 0])
    z = math.copysign(math.sqrt(max(0.0, 1 - R[0, 0] - R[1, 1] + R[2, 2])) / 2, R[1, 0] - R[0, 1])
    return [w, x, y, z]


def camera_at(name, centre, look):
    """A COLMAP camera (world to camera: q, t) at centre, looking along look, upright (+Y up in the mesh)."""
    z = np.asarray(look, float) / np.linalg.norm(look)
    down = np.array([0.0, -1.0, 0.0])
    y = down - z * (down @ z)     # its down, as near the mesh's down as its view allows
    y /= np.linalg.norm(y)
    x = np.cross(y, z)
    R = np.array([x, y, z])
    return {"name": name, "q": quaternion(R), "t": (-R @ np.asarray(centre, float)).tolist()}


# The truth: the mesh's own -Z axis points east (heading 90), so its own -X points north. The climb's face faces north:
# its photos stand north of the rock (own -X), looking south (own +X).
with tempfile.TemporaryDirectory() as td:
    d = pathlib.Path(td)
    mesh, photos = d / "mesh", d / "photos"
    mesh.mkdir(), photos.mkdir()
    cams = [camera_at(f"p{i}.jpg", (-6.0, 1.0, z), (6.0, -0.5, -z * 0.8)) for i, z in enumerate((-2.0, -0.5, 0.5, 2.0))]
    (mesh / "cameras.json").write_text(json.dumps(cams))
    for i in range(4):
        Image.new("RGB", (32, 24), (90, 90, 90)).save(photos / f"p{i}.jpg")
    exif = Image.Exif()
    exif[heading.GPS_IFD] = {heading.IMG_DIRECTION_REF: "T", heading.IMG_DIRECTION: 180.0}    # pointing south
    Image.new("RGB", (32, 24), (90, 90, 90)).save(photos / "p1.jpg", exif=exif.tobytes())

    near = lambda a, b, tol: abs((a - b + 180) % 360 - 180) <= tol    # noqa: E731
    compass = heading.from_compass(mesh, photos)
    assert compass and compass["photos"] == 1 and near(compass["deg"], 90, 6) and not compass["magnetic"], compass
    climbs = [{"id": "c1", "name": "Slab", "text": "Climb the north face, left of the crack.", "own": True}]
    text = heading.from_text(mesh, climbs)
    assert text and near(text["deg"], 90, 3) and text["climbs"][0]["words"] == "north face", text
    assert heading.from_text(mesh, [{**climbs[0], "own": False}]) is None, "a pooled mesh needs where that climb's seen from"
    print("compass and text OK")

    # Photos that don't close on a point of the rock still stand where they stand. A camera turned where it's held
    # (its views all pass through the wrist behind it), and one that walks in along its own view (they all pass
    # through a point it walks past): the point nearest all their views is behind most of them, and going by it had
    # the rock faced the other way (Pillbox's 75 frames, 53 of them ahead of that point, Dec 23, 2026).
    def faced(name, cams):
        there = d / name
        there.mkdir()
        (there / "cameras.json").write_text(json.dumps(cams))
        return heading.from_text(there, climbs)

    wrist = np.array([-6.3, 1.0, 0.0])
    looks = [np.array([math.cos(math.radians(a)), -0.05, math.sin(math.radians(a))]) for a in range(-24, 25, 6)]
    turned = faced("turned", [camera_at(f"t{i}.jpg", wrist + 0.3 * look / np.linalg.norm(look), look) for i, look in enumerate(looks)])
    assert turned and near(turned["deg"], 90, 3), turned
    passed = np.array([-7.0, 0.9, 0.0])     # two photos short of it, looking at it; five past it, looking on from it
    stood = [(-9.0, 1.0, 0.3), (-8.0, 0.95, -0.2), (-6.0, 0.85, 0.15), (-5.0, 0.8, -0.2), (-4.0, 0.75, 0.25), (-3.5, 0.7, -0.1), (-3.0, 0.7, 0.2)]
    walked = faced("walked", [camera_at(f"w{i}.jpg", c, (passed - c) * (1 if c[0] < passed[0] else -1)) for i, c in enumerate(stood)])
    assert walked and near(walked["deg"], 90, 6), walked
    one = faced("one", [camera_at("o.jpg", (-6.0, 1.0, 0.0), (6.0, -0.5, 0.0))])
    assert one and near(one["deg"], 90, 1), one
    print("photos that don't close on the rock OK")

    # a reading from magnetic north is turned to true north by the declination where the mesh is, or where the photo's
    # own fix says it was; without either it's used as it is, and said so. In the Buttermilks a needle points 12° east
    def tagged(direction, ref="M", fix=None, taken=None):
        gps = {heading.IMG_DIRECTION_REF: ref, heading.IMG_DIRECTION: direction}
        if fix:
            gps.update({heading.GPS_LAT_REF: "N" if fix[0] >= 0 else "S", heading.GPS_LAT: (abs(fix[0]), 0.0, 0.0),
                        heading.GPS_LNG_REF: "E" if fix[1] >= 0 else "W", heading.GPS_LNG: (abs(fix[1]), 0.0, 0.0)})
        e = Image.Exif()
        e[heading.GPS_IFD] = gps
        if taken:
            e[heading.CHANGED] = taken
        Image.new("RGB", (32, 24), (90, 90, 90)).save(photos / "p1.jpg", exif=e.tobytes())

    buttermilks, gunks = (37.33, -118.58), (41.74, -74.19)
    tagged(168.0)       # magnetic: 180 from true north there
    plain = heading.from_compass(mesh, photos)
    assert plain["magnetic"] and plain["corrected"] == 0 and plain["declination_deg"] is None and near(plain["deg"], 78, 6), plain
    assert plain["detail"] == "the compass readings of 1 of its photo (from magnetic north, as where it is isn't known)", plain["detail"]
    turned = heading.from_compass(mesh, photos, buttermilks)
    assert not turned["magnetic"] and turned["corrected"] == 1 and near(turned["declination_deg"], 12, 0.5), turned
    assert near((turned["deg"] - plain["deg"]) % 360, turned["declination_deg"], 0.1) and near(turned["deg"], 90, 6), turned
    assert turned["detail"] == "the compass readings of 1 of its photo (read from magnetic north, 12° east of true north there)", turned["detail"]
    tagged(168.0, fix=gunks, taken="2019:06:01 10:00:00")       # its own fix comes before the mesh's place
    there = heading.from_compass(mesh, photos, buttermilks)
    assert near(there["declination_deg"], -12.7, 0.6) and "13° west of true north" in there["detail"], there
    tagged(180.0, ref="T", fix=gunks)
    true = heading.from_compass(mesh, photos, buttermilks)
    assert true["corrected"] == 0 and not true["magnetic"] and near(true["deg"], compass["deg"], 0.01), true
    assert true["detail"] == "the compass readings of 1 of its photo", true["detail"]
    tagged(0.0)         # what a phone that doesn't know writes: not a reading
    assert heading.from_compass(mesh, photos, buttermilks) is None
    # its photos away (offloaded): the compass heading from before is kept, one photo's magnetic reading turned to true
    tagged(168.0)
    heading.compute(mesh, photos, [])
    record = json.loads((mesh / heading.FILE).read_text())
    record["compass"] = {k: v for k, v in plain.items() if k not in ("corrected", "declination_deg")}      # as before this was kept
    (mesh / heading.FILE).write_text(json.dumps(record))
    away = d / "away"
    away.mkdir()
    kept = heading.compute(mesh, away, [], buttermilks)["compass"]
    assert kept["corrected"] == 1 and not kept["magnetic"] and near(kept["deg"], turned["deg"], 0.3), kept
    assert heading.compute(mesh, away, [], buttermilks)["compass"] == kept, "not turned twice"
    several = {**record["compass"], "photos": 2}
    (mesh / heading.FILE).write_text(json.dumps({**record, "compass": several}))
    kept = heading.compute(mesh, away, [], buttermilks)["compass"]
    assert kept["magnetic"] and kept["corrected"] == 0 and kept["deg"] == several["deg"], kept
    assert heading.compute(mesh, None, [])["compass"] == kept and heading.compute(mesh, photos, [])["compass"]["photos"] == 1
    Image.new("RGB", (32, 24), (90, 90, 90)).save(photos / "p1.jpg")
    assert heading.compute(mesh, photos, [])["compass"] is None, "its photos are there, and none has a reading now"
    Image.new("RGB", (32, 24), (90, 90, 90)).save(photos / "p1.jpg", exif=exif.tobytes())
    (mesh / heading.FILE).unlink()
    print("magnetic north OK")

    # a camera that keeps where the phone's top edge pointed (a Pixel's own): looking up, that's behind the photographer.
    # Read by the lens its photos are all over the compass; read by the top of the picture they agree, and are read so
    edge, shots = d / "edge", d / "edge-photos"
    edge.mkdir(), shots.mkdir()
    looks = [(6.0, up, z) for up in (-4.0, -2.5, 2.5, 4.0) for z in (-1.0, 0.0, 1.0)]     # from the north, looking down and up
    cams = [camera_at(f"e{i}.jpg", (-6.0, 1.0, 0.0), look) for i, look in enumerate(looks)]
    (edge / "cameras.json").write_text(json.dumps(cams))

    def shoot(folder, readings, camera="Pixel 6", size=(24, 32)):
        for i, reading in enumerate(readings):
            e = Image.Exif()
            e[heading.GPS_IFD] = {heading.IMG_DIRECTION_REF: "T", heading.IMG_DIRECTION: reading % 360 or 360.0}
            e[heading.MAKE], e[heading.MODEL] = "Google", camera
            Image.new("RGB", size, (90, 90, 90)).save(folder / f"e{i}.jpg", exif=e.tobytes())

    poses = heading._poses(edge)
    lens_true = [(heading._bearing(p["axis"][0], p["axis"][2]) + 90) % 360 for p in poses]      # the mesh's -Z is east
    top_true = [(heading._bearing(p["top"][0], p["top"][2]) + 90) % 360 for p in poses]
    shoot(shots, top_true)
    got = heading.from_compass(edge, shots)
    assert got["top_edge"] == 12 and got["photos"] == 12 and near(got["deg"], 90, 1) and got["spread_deg"] < 1, got
    assert got["detail"] == "the compass readings of 12 of its photos, within 0° (kept as where the phone's top edge pointed)", got["detail"]
    shoot(shots, top_true, size=(32, 24))       # stored on their sides: which side was the phone's top isn't known
    sideways = heading.from_compass(edge, shots)
    assert sideways["top_edge"] == 0 and sideways["spread_deg"] > 60 and heading.best({"compass": sideways}) is None, sideways
    shoot(shots, lens_true)                     # a camera that keeps where its lens pointed: as before
    got = heading.from_compass(edge, shots)
    assert got["top_edge"] == 0 and got["photos"] == 12 and near(got["deg"], 90, 1), got
    for i in range(12):                         # the apps' photos are of the lens, whatever they'd look like otherwise
        (shots / f"e{i}.jpg").rename(shots / f"cap_x_{i:03d}.jpg")
    (edge / "cameras.json").write_text(json.dumps([{**c, "name": f"cap_x_{i:03d}.jpg"} for i, c in enumerate(cams)]))
    shoot(shots, top_true)
    for i in range(12):
        (shots / f"e{i}.jpg").replace(shots / f"cap_x_{i:03d}.jpg")
    assert heading.from_compass(edge, shots)["top_edge"] == 0
    # photos that disagree by more than UNCLEAR aren't a compass at all: the text, or nothing, instead
    wild = {"deg": 79.0, "photos": 355, "spread_deg": 112.5}
    assert heading.best({"compass": wild}) is None and heading.best({"compass": wild, "text": text})["source"] == "text"
    assert heading.best({"compass": {**wild, "spread_deg": 45.0}})["source"] == "compass"
    assert heading.best({"compass": {"deg": 79.0, "photos": 1, "spread_deg": -0.0}})["source"] == "compass"
    print("top edge and unclear OK")

    # a boulder's mesh: each climb by where it's seen from (views.json); two climbs on two faces agree
    (mesh / "views.json").write_text(json.dumps({"climbs": {"a": {"eye": [-5, 1, 0], "target": [0, 1, 0]},
                                                            "b": {"eye": [0, 1, -5], "target": [0, 1, 0]}}}))
    both = heading.from_text(mesh, [{"id": "a", "name": "A", "text": "North face.", "own": False},
                                    {"id": "b", "name": "B", "text": "On the east side.", "own": False}])
    assert both and near(both["deg"], 90, 1) and both["spread_deg"] < 1 and "A (North face), B (east side)" in both["detail"], both

    # the best there is: an edit, then the compass, then the text
    rec = heading.compute(mesh, photos, climbs)
    assert heading.current(mesh) and heading.best(rec)["source"] == "compass", rec
    assert heading.best({"text": text})["source"] == "text" and heading.best(None) is None
    rec = heading.set_edited(mesh, 450)
    assert heading.best(rec) == {"deg": 90.0, "source": "edited", "detail": "turned by hand"}, heading.best(rec)
    rec = heading.compute(mesh, photos, climbs)
    assert heading.best(rec)["source"] == "edited", "working it out again keeps an edit"
    assert heading.best(heading.set_edited(mesh, None))["source"] == "compass"
    for bad in ("east", float("nan"), True):
        try:
            heading.set_edited(mesh, bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    # the skyline's (skyline.py): before one photo's compass, kept when the rest is worked out again, after an edit,
    # and after the compass when several photos' agree
    sky = {"deg": 92.5, "photos": 7, "detail": "the skyline in 7 of its photos"}
    rec = heading.set_skyline(mesh, sky, {"version": 1, "why": None})
    assert heading.best(rec) == {"deg": 92.5, "source": "skyline", "detail": "the skyline in 7 of its photos"}, heading.best(rec)
    rec = heading.compute(mesh, photos, climbs)
    assert rec["skyline"] == sky and rec["skyline_note"]["why"] is None and heading.best(rec)["source"] == "skyline", rec
    assert heading.best(heading.set_edited(mesh, 10))["source"] == "edited"
    heading.set_edited(mesh, None)
    strong = {"deg": 95.0, "photos": 3, "spread_deg": 8.0}
    assert heading.best({"skyline": sky, "compass": strong})["source"] == "compass"
    assert heading.best({"skyline": sky, "compass": {**strong, "spread_deg": 30.0}})["source"] == "skyline", "three that disagree"
    heading.set_skyline(mesh, None, {"version": 1, "why": "its horizon is mostly near"})
    (photos / "p1.jpg").unlink()
    assert heading.best(heading.compute(mesh, photos, climbs))["source"] == "text", "without its compass reading"
    print("best OK")
print("ALL HEADING TESTS PASSED")
