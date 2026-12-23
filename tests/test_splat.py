#!/usr/bin/env python3
"""Splats of the scene around a mesh (backend/splat.py), the parts that run without a GPU: COLMAP's cameras and lenses,
the .splat file the viewer reads, where the rock is, what the photos give the fitter (with OpenCV), and that fitting
says why it can't run here. The fitting itself needs CUDA torch and gsplat, and is tried by hand (splat.py's docstring).

    python3 tests/test_splat.py
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import splat  # noqa: E402


def write_glb(path: Path, P, I) -> None:
    """A plain GLB of one primitive."""
    blob = bytearray()
    views = []
    for data in (P.astype("<f4"), I.astype("<u4")):
        blob += b"\0" * (-len(blob) % 4)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": data.nbytes})
        blob += data.tobytes()
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "buffers": [{"byteLength": len(blob)}], "bufferViews": views,
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3", "min": P.min(0).tolist(), "max": P.max(0).tolist()},
                       {"bufferView": 1, "componentType": 5125, "count": I.size, "type": "SCALAR"}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}]}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


# a camera's quaternion is world to camera: the identity looks down +z from the origin
R = np.array(splat.rotation([1, 0, 0, 0]))
assert np.allclose(R, np.eye(3))
half = np.sqrt(0.5)
R = np.array(splat.rotation([half, 0, half, 0]))     # 90 degrees about y
assert np.allclose(R @ R.T, np.eye(3)) and np.allclose(R @ [0, 0, 1], [1, 0, 0]), R

# lenses: SIMPLE_RADIAL's one focal length and k1; OPENCV's two and four coefficients; scaled for fitting smaller
K, dist, Ks = splat.intrinsics({"model": 2, "width": 1280, "height": 720, "params": [1000, 640, 360, -0.1]}, 0.5)
assert np.allclose(K, [[1000, 0, 640], [0, 1000, 360], [0, 0, 1]]) and np.allclose(dist, [-0.1, 0, 0, 0])
assert np.allclose(Ks, [[500, 0, 320], [0, 500, 180], [0, 0, 1]]), Ks
K, dist, _ = splat.intrinsics({"model": 4, "width": 10, "height": 10, "params": [9, 8, 5, 4, .1, .2, .3, .4]}, 1)
assert K[0, 0] == 9 and K[1, 1] == 8 and np.allclose(dist, [.1, .2, .3, .4])
try:
    splat.intrinsics({"model": 8, "params": []}, 1)
    raise AssertionError("an unknown lens")
except ValueError:
    pass
print("cameras OK")

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    # what a mesh's splat was fitted from
    src = td / "src"
    src.mkdir()
    assert splat.source(src) is None, "no splat"
    (src / splat.FILE).write_bytes(b"")
    assert splat.source(src) == "photos", "no record"
    for rec, want in (({"sources": "capture", "nudges": {"pano_x_01.jpg": []}}, "turn"), ({"nudges": {}}, "photos"),
                      ({"sources": "capture", "nudges": {"pano_x_01.jpg": [], "scn_x_001.jpg": []}}, "walk")):
        (src / splat.RECORD).write_text(json.dumps(rec))
        assert splat.source(src) == want, rec

    # the .splat rows: 32 bytes, as GaussianSplats3D reads them (rotation bytes w, x, y, z)
    means = np.array([[1, 2, 3], [-1, 0, .5]], np.float32)
    scales = np.array([[.1, .2, .3], [1, 1, 1]], np.float32)
    quats = np.array([[1, 0, 0, 0], [half, 0, 0, half]], np.float32)
    splat.write(td / "s.splat", means, scales, quats, np.array([[1, .5, 0], [0, 0, 1]], np.float32), np.array([1, .25], np.float32))
    raw = (td / "s.splat").read_bytes()
    assert len(raw) == 64 and not list(td.glob("*.partial"))
    row = struct.unpack("<3f3f4B4B", raw[32:])
    assert np.allclose(row[:3], [-1, 0, .5]) and np.allclose(row[3:6], [1, 1, 1]), row
    assert row[6:10] == (0, 0, 255, 64), row[6:10]
    w, x, y, z = ((b - 128) / 128 for b in row[10:14])
    assert abs(w - half) < .01 and abs(z - half) < .01 and abs(x) < .01 and abs(y) < .01, row[10:14]
    assert struct.unpack("<3f3f4B4B", raw[:32])[10:14] == (255, 128, 128, 128)

    # where the rock is: its vertices' 5th to 95th percentiles and a margin, so that a stray far off doesn't stretch it
    mesh = td / "mesh"
    mesh.mkdir()
    assert splat.rock_box(mesh) is None
    g = np.linspace(0, 1, 21)
    P = np.array([[x, y, 0] for x in g for y in g] + [[50, 50, 50]], float)
    write_glb(mesh / "mesh.glb", P, np.array([0, 1, 21]))
    lo, hi = splat.rock_box(mesh)
    assert np.all(lo < [0.1, 0.1, 0.01]) and np.all(hi < [1.2, 1.2, 1]) and np.all(hi > [0.9, 0.9, -0.01]), (lo, hi)     # the stray at (50, 50, 50) left out
    # read in place, not loaded whole (a mesh too big for the server's memory still has a box): all of its vertices, or
    # every k-th past `most`, from each primitive wherever in the file it is
    assert np.allclose(splat.mesh_points(mesh / "mesh.glb"), P)
    assert np.allclose(splat.mesh_points(mesh / "mesh.glb", most=100), P[::4])
    j = json.loads((mesh / "mesh.glb").read_bytes()[20:20 + struct.unpack("<I", (mesh / "mesh.glb").read_bytes()[12:16])[0]])
    j["accessors"].append({**j["accessors"][0], "count": 21, "byteOffset": 12 * 400})     # a second primitive: the last 42 vertices' last 21
    j["meshes"][0]["primitives"].append({"attributes": {"POSITION": 2}, "indices": 1})
    raw = (mesh / "mesh.glb").read_bytes()
    n = struct.unpack("<I", raw[12:16])[0]
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    two = td / "two.glb"
    two.write_bytes(struct.pack("<III", 0x46546C67, 2, len(raw) - n + len(text)) + struct.pack("<II", len(text), 0x4E4F534A) + text + raw[20 + n:])
    assert np.allclose(splat.mesh_points(two), np.concatenate([P, P[400:421]]))

    # starting points: the mesh's vertices, and a shell well outside the cameras and the rock
    cams = [{"name": "a.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 2]}, {"name": "b.jpg", "q": [1, 0, 0, 0], "t": [-1, 0, 2]}]
    pts, centre, radius = splat.starting_points(mesh, cams, n_mesh=100, n_shell=200)
    assert len(pts) == 100 + 200 and radius > 0
    far = np.linalg.norm(pts[100:] - centre, axis=1)
    assert far.min() > splat.SHELL * radius * 0.79, (far.min(), radius)

    # what the photos give the fitter: undistorted, shrunk, and where a person is, left out
    try:
        import cv2
    except ImportError:
        cv2 = None
    if cv2 is not None:
        photos, masks = td / "photos", td / "masks"
        photos.mkdir()
        masks.mkdir()
        img = np.zeros((400, 600, 3), np.uint8)
        img[:, :300] = (0, 0, 255)      # red on the left, in OpenCV's BGR
        cv2.imwrite(str(photos / "a.jpg"), img)
        cv2.imwrite(str(photos / "b.jpg"), img)
        m = np.full((400, 600), 255, np.uint8)
        m[:, 500:] = 0                  # a person on the right
        cv2.imwrite(str(masks / "a.jpg.png"), m)
        try:        # a photo whose EXIF says to show it turned: COLMAP placed it, and its lens is, in the stored pixels
            from PIL import Image
            exif = Image.Exif()
            exif[0x0112] = 6
            Image.fromarray(img[:, :, ::-1]).save(photos / "turned.jpg", exif=exif.tobytes())
        except ImportError:
            pass
        lens = {"model": 1, "width": 600, "height": 400, "params": [500, 500, 300, 200]}
        (mesh / "cameras.json").write_text(json.dumps([{**c, "lens": lens} for c in cams] + [{"name": "gone.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 0], "lens": lens}]))
        v = splat.views(mesh, photos, masks, max_side=300)
        assert [x["name"] for x in v] == ["a.jpg", "b.jpg"], "a photo that's gone is left out"
        a = v[0]
        assert a["image"].shape == (200, 300, 3) and a["image"].flags["C_CONTIGUOUS"]
        assert a["image"][100, 10, 0] > .9 and a["image"][100, 10, 2] < .1, "RGB, not OpenCV's BGR"
        assert not a["valid"][100, 290] and a["valid"][100, 10] and v[1]["valid"].all(), "the masked person"
        assert np.allclose(a["K"], [[250, 0, 150], [0, 250, 100], [0, 0, 1]]) and np.allclose(a["viewmat"][:3, 3], [0, 0, 2])
        if (photos / "turned.jpg").exists():
            (mesh / "cameras.json").write_text(json.dumps([{"name": "turned.jpg", "q": [1, 0, 0, 0], "t": [0, 0, 2], "lens": lens}]))
            t = splat.views(mesh, photos, None, max_side=300)[0]["image"]
            assert t.shape == (200, 300, 3), t.shape
            assert t[150, 10, 0] > .9 and t[50, 290, 0] < .1, "read as its EXIF Orientation turns it, not as stored (red on the left)"
        print("photos OK")
    else:
        print("OpenCV not installed: skipping the photos")

    # without CUDA torch and gsplat, fitting says why and does nothing
    why = splat.unavailable()
    if why:
        try:
            splat.fit(mesh, td, None)
            raise AssertionError("fitted without gsplat")
        except RuntimeError as e:
            assert why in str(e) and not (mesh / splat.FILE).exists(), e
    assert splat.enabled() is (os.environ.get("SPLATS") == "1")


# --- a capture's scenery: its frames placed in the mesh's coordinates by its own photos the mesh placed ----------------
def quat_of(R) -> list[float]:
    """w, x, y, z of a rotation matrix (Shepperd's way: from its largest diagonal term, so turns of half a circle work)."""
    t = R[0, 0] + R[1, 1] + R[2, 2]
    if t > 0:
        r = math.sqrt(1 + t) * 2
        q = [r / 4, (R[2, 1] - R[1, 2]) / r, (R[0, 2] - R[2, 0]) / r, (R[1, 0] - R[0, 1]) / r]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        r = math.sqrt(1 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [(R[2, 1] - R[1, 2]) / r, r / 4, (R[0, 1] + R[1, 0]) / r, (R[0, 2] + R[2, 0]) / r]
    elif R[1, 1] > R[2, 2]:
        r = math.sqrt(1 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 2] - R[2, 0]) / r, (R[0, 1] + R[1, 0]) / r, r / 4, (R[1, 2] + R[2, 1]) / r]
    else:
        r = math.sqrt(1 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[1, 0] - R[0, 1]) / r, (R[0, 2] + R[2, 0]) / r, (R[1, 2] + R[2, 1]) / r, r / 4]
    return q


def yaw(deg: float):
    a = math.radians(deg)
    return np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])


def looking(centre, at):
    """World to camera (x right, y down, z forward), held level, at `centre` looking at `at`."""
    f = np.asarray(at, float) - centre
    f /= np.linalg.norm(f)
    r = np.cross([0, -1.0, 0], f)
    r /= np.linalg.norm(r)
    d = np.cross(f, r)
    return np.array([r, d, f])


import math  # noqa: E402
import cv2  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    mesh, proj = td / "mesh", td / "proj"
    for d in (mesh, proj / "scenery", proj / "photos"):
        d.mkdir(parents=True)
    write_glb(mesh / "mesh.glb", np.array([[-1, 0, -1], [1, 0, -1], [0, 2, 1], [1, 2, 1]], float), np.array([0, 1, 2, 1, 3, 2]))
    # the tracking's world is the mesh's turned 30 degrees about up, at 0.8 of its size, and shifted
    S, Rm, T = 1.25, yaw(30), np.array([2.0, -0.5, 1.0])      # mesh = S Rm tracking + T
    lens = {"model": 1, "params": [500.0, 500.0, 320.0, 240.0], "width": 640, "height": 480}
    cams, shots = [], []
    for k in range(8):      # the capture's photos, all round the rock, as the mesh placed them and as the tracking had them
        cm = np.array([4 * math.sin(k * math.pi / 4), 1.0 + 0.1 * k, 4 * math.cos(k * math.pi / 4)])
        Rwc = looking(cm, [0, 1, 0])
        cams.append({"name": f"cap_x_{k:03d}.jpg", "q": quat_of(Rwc), "t": list(-Rwc @ cm), "lens": lens})
        ct = Rm.T @ (cm - T) / S
        Rcw_t = Rm.T @ Rwc.T            # image axes to the tracking's world
        spell = "a" if k < 6 else "a.2"     # a second spell with only two placed: not enough to tie
        shots.append({"name": f"cap_x_{k:03d}.jpg", "kept": True, "blob": {"ar": {"s": spell, "p": list(ct), "q": quat_of(Rcw_t)}}})
    (mesh / "cameras.json").write_text(json.dumps(cams))
    scenery = []
    for k, (spell, where) in enumerate([("a", [0, 1.5, 9.0]), ("a", [6, 1.5, 6]), ("a.2", [-9, 1.5, 0])]):
        cm = np.array(where, float)
        Rwc = looking(cm, cm + (cm - [0, 1.5, 0]))      # looking out, away from the rock
        ct, Rcw_t = Rm.T @ (cm - T) / S, Rm.T @ Rwc.T
        name = f"scn_x_{k + 1:03d}.jpg"
        cv2.imwrite(str(proj / "scenery" / name), np.full((480, 640, 3), 100, np.uint8))
        scenery.append({"name": name, "kind": "walk", "t": k, "ar": {"s": spell, "p": list(ct), "q": quat_of(Rcw_t)},
                        "k": {"fx": 500.0, "fy": 500.0, "cx": 320.0, "cy": 240.0, "w": 640, "h": 480}, "turn": 90})
    (proj / "capture.json").write_text(json.dumps({"v": 4, "shots": shots, "scenery": scenery}))
    pts = [(1.0, 0.5, 2.0, 1), (3.0, 0.0, -1.0, 1), (0.0, 0.0, 0.0, 2)]
    (proj / "capture-points.bin").write_bytes(b"BMP1" + struct.pack("<I", len(pts)) + b"".join(struct.pack("<fffH", *p) for p in pts))
    task = splat.capture_task(mesh, proj)
    assert task["ties"]["a"]["status"] == "tied" and task["ties"]["a"]["shared"] == 6 and task["ties"]["a.2"]["status"] == "untied", task["ties"]
    walk = [v for v in task["views"] if v["kind"] == "walk"]
    assert [v["name"] for v in walk] == ["scn_x_001.jpg", "scn_x_002.jpg"] and task["placed"] == 2 and task["frames"] == 3, "the untied spell's frame left out"
    for v, where in zip(walk, ([0, 1.5, 9.0], [6, 1.5, 6])):
        vm = np.asarray(v["viewmat"])
        centre = -vm[:3, :3].T @ vm[:3, 3]
        assert np.allclose(centre, where, atol=1e-4) and np.allclose(vm[:3, :3] @ (np.array(where) - [0, 1.5, 0]) / np.linalg.norm(np.array(where) - [0, 1.5, 0]),
                                                                    [0, 0, 1], atol=1e-4), (centre, where)
        assert v["refine"] and v["folder"] == "scenery" and v["size"] == [640, 480]
    photos = [v for v in task["views"] if v["kind"] == "photo"]
    assert len(photos) == 8 and not any(v["refine"] for v in photos), "the capture's own photos, as the mesh placed them, fixed"
    assert len(task["points"]) == 2 and np.allclose(task["points"][0], S * Rm @ [1.0, 0.5, 2.0] + T, atol=1e-4), "the tied spell's points, in the mesh's"
    assert task["box"] is not None
    # a spell tied loosely (its tracking drifted) is left out, unless it's all there is
    import frames as frames_mod
    real_tie = frames_mod.tie

    def drifted(cs, cams):
        t = real_tie(cs, cams)
        return {**t, "rms": 100.0} if t["status"] == "tied" else t
    try:
        frames_mod.tie = drifted
        loose = splat.capture_task(mesh, proj)
        assert loose["ties"]["a"]["status"] == "loose" and "off" in loose["ties"]["a"]["why"] and loose["placed"] == 2, "all loose: kept, roughly"
    finally:
        frames_mod.tie = real_tie
    plan = splat.rock_plan(([-1.0, 0.0, -2.0], [3.0, 5.0, 1.0]))
    assert plan == {"centre": [1.0, -0.5], "radius": 2.5}, plan
    # task_views reads them as the fitter wants them, shrunk
    (proj / "task.json").write_text(json.dumps(task))
    for c in cams:
        cv2.imwrite(str(proj / "photos" / c["name"]), np.full((480, 640, 3), 50, np.uint8))
    read = splat.task_views(proj, task, max_side=320)
    assert len(read) == 10 and read[0]["image"].shape == (240, 320, 3) and np.isclose(read[0]["K"][0, 0], 250.0)
    # a walk's frames, which have no masks of their own, are masked for people as they're read; the photos keep theirs
    real_mask, asked = splat._walk_mask, []

    def half(path):
        asked.append(path.parent.name)
        m = np.full((480, 640), 255, np.uint8)
        m[:, :320] = 0
        return m
    try:
        splat._walk_mask = half
        read = splat.task_views(proj, task, max_side=320)
    finally:
        splat._walk_mask = real_mask
    walk = [v for v in read if v["kind"] != "photo"]
    assert walk and set(asked) == {"scenery"} and len(asked) == len(walk), asked
    assert all(not v["valid"][:, :150].any() and v["valid"][:, 170:].all() for v in walk)
    assert all(v["valid"].all() for v in read if v["kind"] == "photo")
    # a walk of more frames than are held in memory at once (VIEWS_MOST): spread evenly through it, with all that were
    # taken by hand and all that aren't its walk's; and said
    walked = [v for v in task["views"] if v.get("kind") == "walk"]
    longer = {**task, "views": task["views"] + [{**walked[0], "hand": True}]}
    most, splat.VIEWS_MOST, said = splat.VIEWS_MOST, 1, []
    assert len(walked) == 2
    try:
        splat._walk_mask = lambda path: None
        thinned = splat.task_views(proj, longer, max_side=320, log=said.append)
        assert len(thinned) == len(longer["views"]) - 1 and sum(v["hand"] for v in thinned) == 1, (len(thinned), len(walked))
        assert [v["name"] for v in thinned if v["kind"] == "walk" and not v["hand"]] == [walked[0]["name"]]
        assert said == ["splat: 1 of its walk's 2 frames fitted, spread evenly through it: more aren't held in memory at once"], said
        splat.VIEWS_MOST = len(walked)
        assert len(splat.task_views(proj, longer, max_side=320, log=said.append)) == len(longer["views"]) and len(said) == 1, "all of one that fits"
    finally:
        splat._walk_mask, splat.VIEWS_MOST = real_mask, most
    try:
        (proj / "capture.json").write_text(json.dumps({"v": 4, "shots": shots, "scenery": []}))
        splat.capture_task(mesh, proj)
        raise AssertionError("no scenery")
    except ValueError as e:
        assert "no frames" in str(e)
    # how much less smeared frames count, as set
    how = splat.blur_settings(None)
    assert how == splat.BLUR and all(splat.blur_weight(px, how) == 1.0 for px in (None, 8.0, 80.0)), "as every fit has it: no less"
    assert abs(splat.blur_weight(16.0, {**how, "from_px": 8.0, "power": 2.0, "least": 0.1}) - 0.25) < 1e-9
    assert splat.blur_weight(80.0, {**how, "least": 0.1}) == 0.1 and splat.blur_weight(31.0, splat.blur_settings({"drop_px": 30})) == 0.0
    assert splat.coarseness(40.0, 0.5, {**how, "coarse": False}) == 1 and splat.coarseness(40.0, 0.5, {**how, "coarse": True}) == 10
    assert splat.coarseness(5.0, 0.5, {**how, "coarse": True}) == 1
    assert read[0]["scale"] == 0.5 and all("blur_px" in v and v["hand"] is False for v in read)
print("a capture's scenery placed OK")

# --- the turn's frames, stitched into a panorama of what's far off -----------------------------------------------------
def far(d):
    """What's far off, by which way: a colour from the direction's longitude, darker towards the sky."""
    lon = np.arctan2(d[..., 0], d[..., 2])
    return np.stack([127 + 120 * np.sin(lon), 127 + 120 * np.cos(lon), 200 - 100 * np.clip(d[..., 1], 0, 1)], axis=-1)


with tempfile.TemporaryDirectory() as td:
    job = Path(td)
    (job / "scenery").mkdir()
    K = np.array([[300.0, 0, 120], [0, 300.0, 160], [0, 0, 1]])
    views = []
    for k in range(24):
        R = looking(np.zeros(3), yaw(k * 15) @ [0, 0, 1.0])
        u, v = np.meshgrid(np.arange(240) + 0.5, np.arange(320) + 0.5)
        rays = np.stack([(u - K[0, 2]) / K[0, 0], (v - K[1, 2]) / K[1, 1], np.ones_like(u)], axis=-1) @ R      # camera to world
        rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
        cv2.imwrite(str(job / "scenery" / f"pano_x_{k:02d}.jpg"), far(rays)[..., ::-1].astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 98])
        vm = np.eye(4)
        vm[:3, :3] = R
        views.append({"name": f"pano_x_{k:02d}.jpg", "folder": "scenery", "kind": "pano", "K": K.tolist(), "size": [240, 320], "viewmat": vm.tolist()})
    # the rock: a box straight ahead along +Z, 3 m off, which is left out (it's near, and the mesh shows it)
    got = splat.panorama(job, {"views": views, "box": [[-0.5, -0.5, 2.5], [0.5, 1.0, 3.5]]}, job / splat.PANO_FILE, width=512)
    assert got["frames"] == 24 and 0.15 < got["covered"] < 0.6 and -9 < got["lat_deg"][0] < -6 and got["lat_deg"][1] > 20, got
    from PIL import Image
    pic = np.asarray(Image.open(job / splat.PANO_FILE)).astype(float)
    assert pic.shape == (256, 512, 4)
    lon = (np.arange(512) + 0.5) / 512 * 2 * np.pi - np.pi
    lat = np.pi / 2 - (np.arange(256) + 0.5) / 256 * np.pi
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    want = far(np.stack([np.cos(la) * np.sin(lo), np.sin(la), np.cos(la) * np.cos(lo)], axis=-1))
    solid = pic[..., 3] > 250
    err = np.abs(pic[..., :3] - want)[solid].mean()
    assert solid.mean() > 0.1 and err < 6, (solid.mean(), err)
    assert (pic[:20, :, 3] == 0).all() and (pic[-20:, :, 3] == 0).all(), "the sky and ground nobody looked at, left clear"
    assert (pic[lat < math.radians(-9)][..., 3] == 0).all(), "and the ground near by"
    ahead = (np.abs(lo) < 0.1) & (la > math.radians(-5)) & (la < math.radians(5))
    assert (pic[ahead][:, 3] == 0).all() and (pic[(np.abs(np.abs(lo) - math.pi) < 0.1) & (np.abs(la) < 0.08)][:, 3] > 200).all(), "the rock left out, what's behind kept"
    # two turns either side of the rock, one darker (taken a moment later, the light changed): where they hand over, at
    # the rock's outline as each saw it, no step in brightness, but evened out and blended
    for k, v in enumerate(views):
        if k % 2:
            f = job / "scenery" / v["name"]
            cv2.imwrite(str(f), (cv2.imread(str(f)).astype(float) * 0.7).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 98])
    turns = [{**v, "viewmat": (np.asarray(v["viewmat"]) @ np.array([[1, 0, 0, -0.6 if k % 2 else 0.6], [0, 1, 0, 0], [0, 0, 1, 0],
                                                                       [0, 0, 0, 1.0]])).tolist()} for k, v in enumerate(views)]
    got = splat.panorama(job, {"views": turns, "box": [[-0.4, -0.5, 1.0], [0.4, 1.0, 3.5]]}, job / splat.PANO_FILE, width=512)
    assert got["version"] == splat.PANO_VERSION and min(got["gains"]) > 1.1 * max(g for g in got["gains"] if g < 1.05) or \
        max(got["gains"]) / min(got["gains"]) > 1.3, got["gains"]
    pic = np.asarray(Image.open(job / splat.PANO_FILE)).astype(float)
    band = (np.abs(lat - 0.1) < 0.05)
    lum = pic[band][..., :3].mean(axis=-1)
    solid = (pic[band][..., 3] > 250).all(axis=0)
    cols = lum.mean(axis=0)
    jumps = np.abs(np.diff(cols))[solid[1:] & solid[:-1]]
    wants = np.abs(np.diff(want[band].mean(axis=-1).mean(axis=0)))
    assert jumps.max() < 8 + 3 * wants.max(), (jumps.max(), wants.max())      # 42 when stitched by weights alone (before Dec 5)
print("the panorama OK")

# ---- a walk's own fit (fit_walk()): which blobs were only ever seen from one side, as the file says it and the page's
# shader reads it; and which are specks alone in the air
import torch  # noqa: E402

g = torch.Generator().manual_seed(1)
d = torch.nn.functional.normalize(torch.randn((5000, 3), generator=g), dim=1)
code = splat.octa(d)
assert int(code.min()) >= 0 and int(code.max()) <= 63 and len(torch.unique(code)) == 64
back = splat.unocta(code)
assert float((back * d).sum(dim=1).min()) > math.cos(math.radians(30)), "a code's direction is its cell's middle: never far from what it stands for"
assert torch.equal(splat.octa(back), code), "and a cell's middle is in that cell"
for axis, want in (([0, 1.0, 0], [0, 1, 0]), ([0, -1.0, 0], [0, -1, 0]), ([1.0, 0, 0], [1, 0, 0]), ([0, 0, -1.0], [0, 0, -1])):
    got = splat.unocta(splat.octa(torch.tensor([axis])))[0]
    assert float(got @ torch.tensor(want, dtype=torch.float32)) > 0.85, (axis, got)

# three blobs: a wall's (flat, its thin axis along x, seen only from +x), a post's (round, seen from all round), a
# cushion's (round, seen from one side), and one too few frames saw
quats = torch.tensor([[1.0, 0, 0, 0]] * 4)
scales = torch.tensor([[0.002, 0.2, 0.2], [0.05, 0.05, 0.05], [0.05, 0.05, 0.05], [0.002, 0.2, 0.2]])
thin, flat = splat.thin_axes(quats, scales)
assert flat.tolist() == [True, False, False, True] and torch.allclose(thin[0], torch.tensor([1.0, 0, 0]))
half = math.sqrt(0.5)
turned = splat.thin_axes(torch.tensor([[half, 0, half, 0]]), scales[:1])[0][0]        # a quarter turn about y takes x to -z
assert torch.allclose(turned, torch.tensor([0.0, 0, -1.0]), atol=1e-6), turned
seen = torch.tensor([20, 20, 20, 2], dtype=torch.int32)
dirs = torch.tensor([[14.0, 3.0, 2.0], [0.5, 1.0, -0.5], [2.0, 15.0, 3.0], [2.0, 0, 0]])
front = torch.tensor([20, 11, 17, 2], dtype=torch.int32)
facing = splat.sides(seen, dirs, front, quats, scales)
assert facing[1] == -1 and facing[3] == -1 and facing[0] >= 0 and facing[2] >= 0, facing
assert float(splat.unocta(facing[:1])[0] @ torch.tensor([1.0, 0, 0])) > 0.85, "a flat blob's side is its own thin axis, not where the frames happened to be"
assert float(splat.unocta(facing[2:3])[0] @ torch.nn.functional.normalize(dirs[2], dim=0)) > 0.85
assert splat.sides(seen, dirs, torch.tensor([18, 11, 17, 2], dtype=torch.int32), quats, scales)[0] == -1, "seen from behind by a tenth of its frames: two-sided"
assert float(splat.unocta(splat.sides(seen, -dirs, torch.tensor([0, 11, 17, 2], dtype=torch.int32), quats, scales)[:1])[0] @ torch.tensor([-1.0, 0, 0])) > 0.85
means = torch.zeros((4, 3))
see = lambda eye: splat.shown(means, quats, scales, facing, torch.tensor(eye)).tolist()  # noqa: E731
assert see([3.0, 0.5, 0.2]) == [1, 1, 1, 1]
assert see([-3.0, 0.5, 0.2])[0] == 0 and see([-3.0, 0.5, 0.2])[1:] == [1, 1, 1], "the wall from behind: gone; the rest as they were"
assert see([-0.2, -3.0, -0.5])[2] == 0 and 0 < see([-0.3, 0.0, 3.0])[0] < 1, "the cushion from below: gone; the wall edge on: fading"

# as the file keeps it: in the lowest bits of each blob's colour, which then reads back; without it, the bytes of before
out = Path(tempfile.mkdtemp(prefix="bouldermesh-splat-facing-"))
colors = np.array([[0.2, 0.4, 0.6], [1.0, 0.0, 0.5], [0.3, 0.3, 0.3], [0.9, 0.8, 0.7]])
opacity = np.array([0.9, 0.5, 0.004, 1.0])
args = (means.numpy(), scales.numpy(), quats.numpy(), colors, opacity)
codes = np.array([37, -1, 63, 0])
splat.write(out / "a.splat", *args, codes)
assert (out / "a.splat").stat().st_size == 4 * 32 and splat.read_facing(out / "a.splat").tolist() == codes.tolist()
rows = np.fromfile(out / "a.splat", dtype=splat.ROW)
splat.write(out / "b.splat", *args)
plain = np.fromfile(out / "b.splat", dtype=splat.ROW)
assert np.abs(rows["rgba"].astype(int) - plain["rgba"].astype(int)).max() <= 7 and (rows["rgba"][[0, 3], :3].astype(int) - plain["rgba"][[0, 3], :3]).__abs__().max() <= 3
assert rows["rgba"][2, 3] == 7, "one with a side is never so faint that a viewer drops it"
assert (rows["rgba"][1] == plain["rgba"][1] & [255, 255, 255, 254]).all() and all(rows[k].tobytes() == plain[k].tobytes() for k in ("pos", "scale", "rot"))
# and which blobs are of a room's outskirts, in opacity's next bit: read back, the sides with it, the colours as they were
far = np.array([False, True, True, False])
splat.write(out / "c.splat", *args, codes, far)
marked = np.fromfile(out / "c.splat", dtype=splat.ROW)
assert splat.read_far(out / "c.splat").tolist() == far.tolist() and splat.read_facing(out / "c.splat").tolist() == codes.tolist()
assert (marked["rgba"][:, :3] == rows["rgba"][:, :3]).all() and np.abs(marked["rgba"][:, 3].astype(int) - plain["rgba"][:, 3].astype(int)).max() <= 10
assert marked["rgba"][:, 3].min() >= 8, "none so faint that a viewer drops it"
splat.write(out / "d.splat", *args, None, far)
assert splat.read_far(out / "d.splat").tolist() == far.tolist() and (np.fromfile(out / "d.splat", dtype=splat.ROW)["rgba"][:, :3] == plain["rgba"][:, :3]).all()
# as the viewer shows them: from within the walk all there, from outside it the outskirts gone, the rest as they were
means = torch.zeros((4, 3))
in_view = splat.shown(means, quats, scales, facing, torch.tensor([3.0, 0.5, 0.2]), torch.tensor(far), 0.0).tolist()
out_view = splat.shown(means, quats, scales, facing, torch.tensor([3.0, 0.5, 0.2]), torch.tensor(far), 1.0).tolist()
half_way = splat.shown(means, quats, scales, facing, torch.tensor([3.0, 0.5, 0.2]), torch.tensor(far), 0.5).tolist()
assert in_view == [1, 1, 1, 1] and out_view == [1, 0, 0, 1] and half_way == [1, 0.5, 0.5, 1], (in_view, out_view, half_way)
# and what's right by the view fades out, within a bubble that's small on the walk and wider off it
assert splat.bubble() == splat.NEAR[0] == splat.bubble(splat.OFF_WALK[0]) and splat.bubble(splat.OFF_WALK[1]) == splat.NEAR[1] == splat.bubble(50.0)
mid_way = splat.bubble(sum(splat.OFF_WALK) / 2)
assert all(abs(m - (a + b) / 2) < 1e-9 for m, a, b in zip(mid_way, *splat.NEAR)), mid_way
lined = torch.tensor([[0.0, 0.0, 0.1], [0.0, 0.0, 0.25], [0.0, 0.0, 0.35], [0.0, 0.0, 3.0]])
no_side = torch.full((4,), -1)
by_eye = splat.shown(lined, quats, scales, no_side, torch.zeros(3), near=splat.bubble()).tolist()
assert by_eye[0] == 0 and abs(by_eye[1] - 0.5) < 1e-6 and by_eye[2:] == [1, 1], by_eye
off_it = splat.shown(lined, quats, scales, no_side, torch.zeros(3), near=splat.bubble(2.0)).tolist()
assert off_it[:2] == [0, 0] and 0 < off_it[2] < 0.1 and off_it[3] == 1, off_it
assert splat.shown(lined, quats, scales, no_side, torch.zeros(3)).tolist() == [1, 1, 1, 1], "none unless asked"
# and as its record tells the viewer
(out / "scene.json").write_text(json.dumps({"facing": {"one_sided": 3, "far": 2}, "view": {"eye": [0, 1, 2], "target": [1, 1, 1]}, "quality": {"psnr": 26.5}}))
told = splat.quality(out)
assert told["facing"] is True and told["far"] is True and told["psnr"] == 26.5 and told["view"] == {"eye": [0, 1, 2], "target": [1, 1, 1]}, told
(out / "scene.json").write_text(json.dumps({"facing": {"one_sided": 3, "far": 0}}))
assert splat.quality(out)["far"] is False and splat.quality(out / "nowhere")["far"] is False

# ---- what a closed-in walk glimpsed beyond its own room: how loosely each blob is held, the room on the plan, the pieces
# beyond it, and each piece's number in the file, for the viewer to leave out the ones its owner hides
slack = splat.coverage(np.array([100, 10, 0]), np.array([[50.0, 0, 0], [0, 9.95, 0], [0, 0, 0]]), np.array([2.0, 4.0, np.inf]), 1000.0)
assert abs(slack[0] - 0.2) < 1e-9 and abs(slack[1] - 4.0) < 1e-6 and np.isinf(slack[2]), slack
# a room 4 m by 5 m, a doorway in one wall, walked round; next door through the doorway, a mirror's reflection behind the
# far wall, a sheet of that wall's own blobs just outside it, and a few strays
rng = np.random.default_rng(3)
along = np.arange(0, 5.001, 0.02)
walls = np.concatenate([np.stack([np.full_like(along, -2.0), along], 1), np.stack([np.full_like(along, 2.0), along], 1)[(along < 2) | (along > 3)],
                        np.stack([np.arange(-2, 2.001, 0.02), np.zeros(201)], 1), np.stack([np.arange(-2, 2.001, 0.02), np.full(201, 5.0)], 1)])
walls = np.repeat(walls, 3, axis=0)
turn = np.linspace(0, 2 * np.pi, 60, endpoint=False)
walked = np.stack([np.cos(turn), 2.5 + 1.4 * np.sin(turn)], 1)
next_door = np.stack([rng.uniform(2.6, 5.0, 700), rng.uniform(1.0, 4.0, 700)], 1)
mirror = np.stack([rng.uniform(-3.7, -3.3, 60), rng.uniform(2.3, 2.7, 60)], 1)
sheet = np.stack([np.full(80, -2.25), np.linspace(1, 4, 80)], 1)
strays = np.array([[8.0, 8.0], [8.05, 8.0], [-9.0, -9.0]])
plan = np.concatenate([walls, next_door, mirror, sheet, strays, [[0.0, 2.5], [1.9, 2.5], [3.5, 2.5], [-3.5, 2.5]]])
good = np.zeros(len(plan), bool)
good[:len(walls)] = True
inside, beyond = splat.room(plan, good, walked)
a, b, c, d, e = np.cumsum([len(walls), len(next_door), len(mirror), len(sheet), len(strays)])
middle, doorway, through, behind = e, e + 1, e + 2, e + 3
assert inside[:a].all() and inside[middle] and inside[doorway], "its walls, its middle and its doorway are of the room"
assert not inside[a:b].any() and not inside[b:c].any() and not inside[through] and not inside[behind], "next door and behind the wall aren't"
assert 1.1 < beyond[through] < 1.5 and 1.1 < beyond[behind] < 1.5 and (beyond[inside] == 0).all(), beyond[[through, behind]]
assert beyond[c:d].max() < 0.2, "the sheet by the wall: hardly beyond it"
# in pieces: next door one, the mirror's reflection another, each told apart; the sheet by the wall none (the room's own,
# where its edge fell short); strays pieces too small to tell apart; a faint blob of the piece it's within, or of none
pos = np.concatenate([np.insert(plan, 1, rng.uniform(0.3, 2.3, len(plan)), axis=1), [[4.0, 1.0, 2.5], [0.0, 1.0, 12.0]]])
pos[d:e, 1] = [1.0, 1.05, 1.0]
beyond3 = np.concatenate([beyond, [1.8, 6.8]])
solid = np.ones(len(pos), bool)
solid[-2:] = False
weight = np.ones(len(pos))
weight[d:e] = 1e-6
label, told = splat.glimpsed(pos, weight, solid, beyond3)
assert told == 2 and set(label[a:b]) == {1} and set(label[b:c]) == {2}, (told, set(label[a:b]), set(label[b:c]))
assert not label[:a].any() and not label[c:d].any() and label[middle] == 0 and label[doorway] == 0, "the room's own, and the sheet by its wall"
assert label[through] == 1 and label[behind] == 2 and label[-2] == 1 and label[-1] == 0, "a faint blob: of the piece it's within; alone, of none"
assert label[d] == label[d + 1] > 2 and label[d + 2] > 2 and label[d + 2] != label[d] and label.max() == 4, label[d:e]
assert splat.glimpsed(pos, weight, solid, beyond3, (*splat.PIECE[:-1], 1))[1] == 1, "no more told apart than the file has numbers for"
assert splat.glimpsed(pos, weight, solid, np.zeros(len(pos)))[1] == 0 and not splat.glimpsed(pos, weight, solid, np.zeros(len(pos)))[0].any()
# a piece's number, where a side's would be: only of a blob of the outskirts with no side; the rest as they were
five = [np.concatenate([x, x[:1]]) for x in args]
codes5, far5, piece5 = np.array([37, -1, -1, -1, 12]), np.array([True, True, True, False, False]), np.array([5, 5, 0, 9, 3])
splat.write(out / "e.splat", *five, codes5, far5, piece5)
assert splat.read_piece(out / "e.splat").tolist() == [0, 5, 0, 0, 0] and splat.read_facing(out / "e.splat").tolist() == codes5.tolist()
assert splat.read_far(out / "e.splat").tolist() == far5.tolist()
splat.write(out / "f.splat", *five, codes5, far5)
with_, without = (np.fromfile(out / n, dtype=splat.ROW)["rgba"].astype(int) for n in ("e.splat", "f.splat"))
assert (with_[[0, 3, 4]] == without[[0, 3, 4]]).all() and np.abs(with_ - without).max() <= 3 and (with_[:, 3] == without[:, 3]).all()
splat.write(out / "g.splat", *five, codes5, far5, np.array([0, 63, 200, 0, 0]))
assert splat.read_piece(out / "g.splat").tolist() == [0, 63, 63, 0, 0]
# as the viewer shows them: a hidden piece's blobs not at all
pieces_t = torch.tensor([0, 1, 2, 2])
assert splat.shown(lined, quats, scales, no_side, torch.zeros(3), piece=pieces_t, hidden=(2,)).tolist() == [1, 1, 0, 0]
assert splat.shown(lined, quats, scales, no_side, torch.zeros(3), piece=pieces_t).tolist() == [1, 1, 1, 1]
assert splat.shown(lined, quats, scales, no_side, torch.zeros(3), torch.tensor([False, True, False, True]), 0.5, piece=pieces_t, hidden=(1, 7)).tolist() == [1, 0, 1, 0.5]
# where a backdrop is drawn from: places spread out, from the one nearest the middle; and where a view of a piece starts:
# the frame with the most of it in view from about where it was seen
line = torch.tensor([[0.0, 0, 0], [1.0, 0, 0], [2.0, 0, 0], [3.0, 0, 0], [10.0, 0, 0]])
assert splat.spread_out(line, 1).tolist() == [2] and splat.spread_out(line, 3).tolist() == [2, 4, 0] and sorted(splat.spread_out(line, 9).tolist()) == [0, 1, 2, 3, 4]
facing_back = torch.eye(4)
facing_back[:3, :3] = torch.tensor([[-1.0, 0, 0], [0, 1, 0], [0, 0, -1]])     # at z = 10, looking back along z
facing_back[:3, 3] = -facing_back[:3, :3] @ torch.tensor([0.0, 0, 10])
some = torch.tensor([[0.0, 0, 3], [0.1, 0.1, 3.2], [-0.1, 0, 2.9]])
Kt = torch.tensor([[500.0, 0, 320], [0, 500, 240], [0, 0, 1]])
towards = torch.tensor([[0.0, 0, -1]]).repeat(3, 1)
assert splat.seen_from(some, towards, torch.stack([facing_back, torch.eye(4)]), Kt, (640, 480)) == 1, "both have them in view: only one from where they were seen"
assert splat.seen_from(some, -towards, torch.stack([facing_back, torch.eye(4)]), Kt, (640, 480)) == 0
# and as its record tells the viewer: the pieces that read right, and its backdrop only where the file is there too
piece = {"n": 1, "blobs": 700, "share": 0.04, "middle": [3.8, 1.3, 2.5], "box": [[2.6, 0.3, 1.0], [5.0, 2.3, 4.0]], "eye": [0.5, 1.6, 2.5]}
(out / "scene.json").write_text(json.dumps({"facing": {"one_sided": 3, "far": 2}, "pieces": [piece, {"n": 0, "middle": [0, 0, 0], "eye": [0, 0, 0]}, {"n": 2, "middle": [1, 2]}, "x"],
                                            "back": {"eyes": 12, "size": [256, 128], "blur_deg": 9.0}}))
told = splat.quality(out)
assert told["pieces"] == [piece] and told["back"] is False, told
(out / splat.BACK_FILE).write_bytes(b"RIFF")
assert splat.quality(out)["back"] is True
(out / "scene.json").write_text(json.dumps({"facing": {"one_sided": 3, "far": 2}, "pieces": None, "back": None}))
assert splat.quality(out)["pieces"] == [] and splat.quality(out)["back"] is False and splat.quality(out / "nowhere")["pieces"] == []
# loosely held blobs: those over LOOSE's first in cm a pixel, and over its second times the median of the rest that
# aren't of the outskirts already; so where every blob is loose (a walk of few frames) most of them are kept
slack_ = np.array([0.1, 0.1, 0.11, 0.12, 0.12, 0.29, 0.31, 2.0, np.inf, 5.0])
far_ = np.array([False] * 9 + [True])
assert splat.loosely_held(slack_, far_).tolist() == [False] * 6 + [True] * 4, "the median 0.12: over 0.3"
assert splat.loosely_held(slack_ * 4, far_).tolist() == [False] * 6 + [True] * 4, "the median 0.48: over 1.2, of 1.16 and 1.24"
assert splat.loosely_held(slack_ * 8, far_).tolist() == [False] * 6 + [True] * 4 and splat.loosely_held(slack_ * 8, far_, (0.3, 4.0)).tolist() == [False] * 7 + [True] * 3
far_[:5] = True      # the median is of those not of the outskirts already
assert splat.loosely_held(slack_, far_).tolist() == [False] * 7 + [True] * 3, "of 0.29, 0.31, 2.0: over 0.775"
assert splat.loosely_held(np.array([np.inf, np.inf]), np.array([False, False])).tolist() == [True, True]
assert splat.loosely_held(np.zeros(0), np.zeros(0, bool)).tolist() == []
print("a walk's room, the pieces beyond it and their numbers in the file OK")

# specks: small, with next to nothing round them
cluster = torch.tensor([[0.0, 1.0, 0.0]]) + 0.01 * torch.randn((30, 3), generator=g)
means = torch.cat([cluster, torch.tensor([[2.0, 1.5, 0.3], [-3.0, 2.0, 1.0], [5.0, 0.0, 5.0], [5.02, 0.0, 5.0]])])
widest = torch.cat([torch.full((30,), 0.01), torch.tensor([0.01, 0.3, 0.01, 0.01])])
counted = torch.ones(34, dtype=torch.bool)
alone = splat.specks(means, widest, counted)
assert not alone[:30].any() and alone[30] and not alone[31] and alone[32] and alone[33], alone.tolist()
counted[:28] = False        # what's dropped anyway isn't company
assert splat.specks(means, widest, counted)[28:30].all()
print("a walk's blobs' sides and specks OK")

# ---- where a walk's frames are (walk_placing()): placed now and the placing kept to go back with the fit; or, given a fit
# before's of these very frames in its job's folder, that, with nothing placed again; one of other frames isn't taken
import walksfm  # noqa: E402

job, out = Path(tempfile.mkdtemp(prefix="bouldermesh-walk-")), Path(tempfile.mkdtemp(prefix="bouldermesh-walk-out-")) / "out"
wviews = [{"name": f"w{k}.jpg", "folder": "scenery", "viewmat": np.eye(4).tolist(), "K": [[900.0, 0, 540.0], [0, 900.0, 960.0], [0, 0, 1]], "size": [1080, 1920]}
          for k in range(6)]
calls, said = [], []
real_place = walksfm.place


def placing(images, views, work, log=print, progress=None, **kw):
    calls.append((images, [v["name"] for v in views]))
    if progress:        # as walksfm.place() says how far it's got
        progress(0.4, "finding what each frame shows: frame 6/6")
    return {"placed": {v["name"]: np.eye(4).tolist() for v in views[:-1]}, "K": views[0]["K"], "dist": [0.07, -0.07, 0.0, 0.0],
            "points": np.ones((40, 3), np.float32), "colours": np.full((40, 3), 0.5, np.float32), "left": [views[-1]["name"]],
            "stats": {"frames": len(views), "placed": len(views) - 1, "points": 40, "seconds": 3.0}, "made": 1798000000.0 + len(calls)}


walksfm.place = placing
try:
    told = []
    first, reused = splat.walk_placing(job, wviews, out, said.append, lambda *a: told.append(a))
    assert not reused and calls == [(job / "scenery", [v["name"] for v in wviews])] and (out / splat.PLACING_FILE).is_file(), (reused, calls)
    assert told == [(0.4, "finding what each frame shows: frame 6/6")], "how far the placing has got is passed on"
    (job / splat.PLACING_SENT).parent.mkdir()
    shutil.copy(out / splat.PLACING_FILE, job / splat.PLACING_SENT)       # as the server sends it with the next fit of them
    out2 = out.parent / "out2"
    again, reused = splat.walk_placing(job, wviews, out2, said.append, lambda *a: told.append(a))
    assert reused and len(calls) == 1 and not out2.exists(), "not placed again, and nothing to send back"
    assert len(told) == 1, "nor anything said of placing them"
    assert again["placed"] == first["placed"] and again["left"] == first["left"] and again["made"] == first["made"] == 1798000001.0
    assert np.array_equal(again["points"], first["points"]) and again["stats"]["seconds"] == 3.0
    assert "not placed again" in said[-1] and "5 of 6" in said[-1], said
    fewer, reused = splat.walk_placing(job, wviews[:-1], out2, said.append)     # a frame fewer to fit (left out by a rule since): placed afresh
    assert not reused and len(calls) == 2 and "isn't used (it's of other frames (6 then, 5 now))" in said[-1], said
    assert walksfm.load(out2 / splat.PLACING_FILE, wviews[:-1])["made"] == fewer["made"] == 1798000002.0
    (job / splat.PLACING_SENT).write_bytes(b"cut short")
    _, reused = splat.walk_placing(job, wviews, out2, said.append)
    assert not reused and len(calls) == 3 and "can't be read" in said[-1], said

    def cannot(*a, **kw):
        raise RuntimeError("the frames share only 3 points: too few to place them by")
    walksfm.place = cannot
    try:
        splat.walk_placing(job, wviews, out2, said.append)
        raise AssertionError("placed by nothing")
    except splat.Unplaced as e:
        assert "too few" in str(e)
finally:
    walksfm.place = real_place
assert [splat._ago(x) for x in (0, 90, 7100, 7300, 86400 * 1.5, 86400 * 12)] == ["0 minutes", "2 minutes", "118 minutes", "2 hours", "36 hours", "12 days"]

# ---- a walk's frames as its fit reads them (walk_frames()): straightened, shrunk, with its people masked; it says how far
# it's got; and a long walk's are kept in a file in its job's folder, not in memory, the same bytes
fjob = Path(tempfile.mkdtemp(prefix="bouldermesh-frames-"))
(fjob / "scenery").mkdir()
(fjob / "masks").mkdir()
fviews = [{"name": f"f{k}.jpg", "folder": "scenery", "size": [108, 192]} for k in range(5)]
rng = np.random.default_rng(3)
for k, v in enumerate(fviews):
    cv2.imwrite(str(fjob / "scenery" / v["name"]), cv2.resize(rng.integers(0, 255, (12, 7, 3), dtype=np.uint8), (108, 192), interpolation=cv2.INTER_CUBIC))
someone = np.full((192, 108), 255, np.uint8)
someone[60:120, 30:70] = 0
cv2.imwrite(str(fjob / "masks" / "f1.jpg.png"), someone)                             # a person in the second frame,
cv2.imwrite(str(fjob / "masks" / "f2.jpg.png"), np.full((192, 108), 255, np.uint8))    # none in the third; the rest have no mask (no masker here)
fplaced = {"placed": {v["name"]: np.eye(4).tolist() for v in fviews[:4]}, "K": [[90.0, 0, 54.0], [0, 90.0, 96.0], [0, 0, 1]], "dist": [0.05, -0.02, 0.0, 0.0]}
real_mask = splat._walk_mask
splat._walk_mask = lambda path: None
try:
    told = []
    got = splat.walk_frames(fjob, fviews, fplaced, 96, lambda *a: told.append(a))
    assert [v["name"] for v in got["views"]] == ["f0.jpg", "f1.jpg", "f2.jpg", "f3.jpg"], "only the frames placed"
    assert got["frames"].shape == (4, 96, 54, 4) and not isinstance(got["frames"], np.memmap) and got["viewmats"].shape == (4, 4, 4)
    assert np.allclose(got["K"], np.diag([0.5, 0.5, 1.0]) @ np.array(fplaced["K"]))
    valid = got["frames"][..., 3]
    assert (valid[1, 35:55, 20:30] == 0).all() and (valid[0, 35:55, 20:30] == 255).all(), "the person masked, in that frame alone"
    assert np.array_equal(valid[0], valid[2]) and np.array_equal(valid[0], valid[3]), "a mask with nobody in it is as no mask"
    fracs = [a[0] for a in told]
    assert fracs == sorted(fracs) and fracs[0] > 0 and fracs[-1] == 1.0 and len(told) == 8, told
    assert told[3] == (splat.MASKS_SHARE, "finding the people in its frames: frame 4/4") and told[-1][1] == "reading its frames: frame 4/4", told
    # too many for memory (FRAMES_IN_MEMORY_MB): in the job's folder, the very same
    in_memory, splat.FRAMES_IN_MEMORY_MB = splat.FRAMES_IN_MEMORY_MB, 0
    filed = splat.walk_frames(fjob, fviews, fplaced, 96)
    assert isinstance(filed["frames"], np.memmap) and np.array_equal(filed["frames"], got["frames"])
    assert not (fjob / splat.FRAMES_FILE).exists(), "not left behind: it goes when the fit does"
    import torch  # noqa: E402
    assert torch.equal(torch.from_numpy(filed["frames"])[1], torch.from_numpy(got["frames"])[1]), "read by the fit as those in memory are"
    real_usage, shutil.disk_usage = shutil.disk_usage, lambda path: type("Usage", (), {"free": 500 * 2 ** 20})()
    try:
        splat.walk_frames(fjob, fviews, fplaced, 96)
        raise AssertionError("kept on a disk with no room for them")
    except RuntimeError as e:
        assert "on this machine's disk" in str(e) and "4 frames" in str(e), e
    finally:
        shutil.disk_usage, splat.FRAMES_IN_MEMORY_MB = real_usage, in_memory
finally:
    splat._walk_mask = real_mask
    shutil.rmtree(fjob, ignore_errors=True)
# its fit's steps, as its project's card shows them, and a first guess of how long each takes: by its frames, the fit's by
# its steps (30 a frame fitted, up to WALK_STEPS' most)
assert [k for k, _, _ in splat.walk_parts()] == ["splat_place", "splat_read", "splat"] and splat.WALK_PARTS["fit"][0] == "splat"
few, room, long_walk, longest = (splat.walk_guess(n) for n in (100, 993, 3000, 20000))
assert room == {"splat_place": 993, "splat_read": 119, "splat": round(0.06 * 30 * (993 * 7 // 8))}, room
assert few["splat"] == round(0.06 * splat.WALK_STEPS[0]) and longest["splat"] == round(0.06 * splat.WALK_STEPS[1]) and long_walk["splat"] > 2.9 * room["splat"]
assert splat.WALK_STEPS[1] >= 30 * 3000, "a walk of 3,000 frames has each looked at as often as one of 1,000"
print("a walk's frames read, and its steps OK")
# and how its smeared frames count, unless its task says: over 3 px less by the square of how smeared, down to a tenth,
# compared only as finely as they show; which a task changes one setting at a time
walk = splat.blur_settings(splat.WALK_BLUR)
assert walk == {"from_px": 3.0, "power": 2.0, "least": 0.1, "drop_px": None, "coarse": True}, walk
assert [round(splat.blur_weight(px, walk), 4) for px in (None, 3.0, 6.0, 9.0, 46.0)] == [1.0, 1.0, 0.25, 0.1111, 0.1]
asked = splat.blur_settings({**splat.WALK_BLUR, **{"least": 1.0}})
assert asked == {**walk, "least": 1.0} and splat.blur_weight(46.0, asked) == 1.0
print("a walk's placing kept and used again OK")
print("ALL SPLAT TESTS PASSED")
