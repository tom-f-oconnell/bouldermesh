#!/usr/bin/env python3
"""A mesh's backdrop from its placed photos (bowl.py), on a made-up scene whose ground and surroundings are known: the
colours land where they are, people (the masks), an oddly lit photo, a title card and a pad are left out, a lens's
distortion doesn't fold far points into a photo, and too little to go on says so. Then the job as machines run it
(remote_job.py --task bowl) and as the server hands it out, takes it back and lists it. Offline; needs numpy, OpenCV
and Pillow.

    python3 tests/test_bowl.py
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-bowl-"))
os.environ["DATA_DIR"] = str(tmp / "data")

try:
    import cv2
    import numpy as np
    from PIL import Image
except ImportError as e:
    print(f"skipping: {e}")
    sys.exit(0)
import bowl  # noqa: E402

BROWN, GREEN, PALE, DARK, SKY, ROCK, PERSON, PAD = (135, 115, 95), (90, 125, 85), (200, 200, 220), (60, 90, 60), (180, 210, 250), (120, 120, 120), (255, 0, 255), (250, 120, 20)
W, H, F = 320, 240, 260.0


def write_glb(path: pathlib.Path) -> None:
    """A rock: a box 2 across on the ground at the origin, 2 high, of 40 by 40 squares a side."""
    n, P, I = 40, [], []
    g = np.linspace(-1, 1, n + 1)
    for axis in range(3):
        for side in (-1, 1):
            a, b = np.meshgrid(g, g, indexing="ij")
            pts = np.zeros((n + 1, n + 1, 3))
            pts[..., axis], pts[..., (axis + 1) % 3], pts[..., (axis + 2) % 3] = side, a, b
            base = len(P)
            P += (pts.reshape(-1, 3) + [0, 1, 0]).tolist()
            for i in range(n):
                for j in range(n):
                    k = base + i * (n + 1) + j
                    I += [(k, k + 1, k + n + 1), (k + 1, k + n + 2, k + n + 1)]
    P, I = np.asarray(P, "<f4"), np.asarray(I, "<u4").ravel()
    blob = P.tobytes() + I.tobytes()
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": P.nbytes, "target": 34962},
                         {"buffer": 0, "byteOffset": P.nbytes, "byteLength": I.nbytes, "target": 34963}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3", "min": P.min(0).tolist(), "max": P.max(0).tolist()},
                       {"bufferView": 1, "componentType": 5125, "count": len(I), "type": "SCALAR"}],
         "buffers": [{"byteLength": len(blob)}]}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + blob)


def quaternion(R) -> list[float]:
    """COLMAP's w, x, y, z of a rotation matrix."""
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    if w > 1e-6:
        return [w, (R[2, 1] - R[1, 2]) / (4 * w), (R[0, 2] - R[2, 0]) / (4 * w), (R[1, 0] - R[0, 1]) / (4 * w)]
    x = math.sqrt(max(0.0, 1 + R[0, 0] - R[1, 1] - R[2, 2])) / 2
    return [0.0, x, R[0, 1] / (2 * x), R[0, 2] / (2 * x)] if x > 1e-6 else [0.0, 0.0, 1.0, 0.0]


def world(o, d, pad: bool):
    """What a ray from o along d (..., 3) shows: the rock, the ground (brown where x > 0, green where it isn't, with a
    pad on it), or what's 12 off: pale to the north (z > 0), dark to the south, sky from 6 up."""
    out = np.zeros(d.shape, np.uint8)
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (np.array([-1, 0, -1]) - o) / d, (np.array([1, 2, 1]) - o) / d
        near, far = np.minimum(t1, t2).max(-1), np.maximum(t1, t2).min(-1)
        rock = (far >= np.maximum(near, 0)) & (far > 0)
        tg = np.where(d[..., 1] < -1e-9, -o[1] / d[..., 1], np.inf)
        a = d[..., 0] ** 2 + d[..., 2] ** 2
        b = 2 * (o[0] * d[..., 0] + o[2] * d[..., 2])
        tw = (-b + np.sqrt(np.maximum(b * b - 4 * a * (o[0] ** 2 + o[2] ** 2 - 144), 0))) / (2 * a)
    g = o + d * np.where(np.isfinite(tg), tg, 0)[..., None]
    wpt = o + d * tw[..., None]
    wall = np.where((wpt[..., 1] > 6)[..., None], SKY, np.where((wpt[..., 2] > 0)[..., None], PALE, DARK))
    ground = np.where((g[..., 0] > 0)[..., None], BROWN, GREEN)
    if pad:
        ground = np.where(((g[..., 0] > 2) & (g[..., 0] < 3.2) & (np.abs(g[..., 2]) < 0.7))[..., None], PAD, ground)
    out[:] = np.where((tg < tw)[..., None], ground, wall)
    out[rock] = ROCK
    return out


def scene(root: pathlib.Path, n: int = 16, pad: bool = False, person: bool = True) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """A mesh's folder, its photos and their masks: n photos from a ring 5 off the rock at 1.5 up, each with a person in it."""
    mesh, photos, masks = root / "mesh", root / "photos", root / "masks"
    for d in (mesh, photos, masks):
        d.mkdir(parents=True)
    write_glb(mesh / "mesh.glb")
    ys, xs = np.mgrid[0:H, 0:W]
    cams = []
    for i in range(n):
        az = 2 * math.pi * i / n
        o = np.array([5 * math.sin(az), 1.5, 5 * math.cos(az)])
        fwd = np.array([0, 1.0, 0]) - o
        fwd /= np.linalg.norm(fwd)
        right = np.cross(fwd, [0, 1, 0])
        right /= np.linalg.norm(right)
        R = np.stack([right, np.cross(fwd, right), fwd])
        d = (xs - W / 2)[..., None] * R[0] + (ys - H / 2)[..., None] * R[1] + F * R[2]
        img = world(o, d / np.linalg.norm(d, axis=-1, keepdims=True), pad)
        mask = np.full((H, W), 255, np.uint8)
        if person:
            img[150:230, 30:70], mask[150:230, 30:70] = PERSON, 0
        name = f"yt_{i:03d}.jpg"
        Image.fromarray(img).save(photos / name, quality=95)
        Image.fromarray(mask).save(masks / f"{name}.png")
        cams.append({"name": name, "q": quaternion(R), "t": (-R @ o).tolist(), "lens": {"model": 0, "width": W, "height": H, "params": [F, W / 2, H / 2]}})
    (mesh / "cameras.json").write_text(json.dumps(cams))
    return mesh, photos, masks


def look(rec: dict, pano, point) -> np.ndarray:
    """The picture's colour where the bowl's point `point` is: along the way to it from the eye."""
    d = np.asarray(point, float) - rec["eye"]
    d /= np.linalg.norm(d)
    h, w = pano.shape[:2]
    return pano[int((math.pi / 2 - math.asin(d[1])) / math.pi * h), int((math.atan2(d[0], d[2]) + math.pi) / (2 * math.pi) * w) % w].astype(int)


near = lambda got, want, by=22: np.abs(np.asarray(got) - want).max() <= by  # noqa: E731

# --- the colours land where they are; the people in every photo don't show
mesh, photos, masks = scene(tmp / "plain")
said = []
rec = bowl.make(mesh, photos, masks, log=said.append, width=384)
pano = np.asarray(Image.open(mesh / bowl.FILE).convert("RGB"))
assert pano.shape == (192, 384, 3) and (rec["width"], rec["height"], rec["version"]) == (384, 192, bowl.VERSION), pano.shape
assert abs(rec["ground"]) < 0.05 and np.hypot(*rec["centre"]) < 0.1 and 6 < rec["radius"] < 12 and abs(rec["eye"][1] - 1.5) < 0.1, rec
assert rec["photos"] == 16 and len(rec["used"]) == 16 and not rec["left_out"] and rec["seen"] > 0.3 and "16 photo(s) used" in said[-1], (rec, said)
R = rec["radius"]
assert near(look(rec, pano, [0.6 * R, 0, 0]), BROWN) and near(look(rec, pano, [-0.6 * R, 0, 0]), GREEN), (look(rec, pano, [0.6 * R, 0, 0]), look(rec, pano, [-0.6 * R, 0, 0]))
assert near(look(rec, pano, [0, 2.5, R]), PALE, 40) and near(look(rec, pano, [0, 2.5, -R]), DARK, 40), (look(rec, pano, [0, 2.5, R]), look(rec, pano, [0, 2.5, -R]))
magenta = lambda p: int(((p[..., 0].astype(int) - p[..., 1]) > 90).sum())  # noqa: E731
assert magenta(pano) == 0, "people are left out"
assert not ((np.abs(pano.astype(int) - ROCK).max(-1) < 12).mean() > 0.2), "the rock itself isn't painted on the bowl"
shown = bowl.shown(mesh)
assert shown and set(shown) == {"centre", "ground", "radius", "eye", "top"} and shown["radius"] == rec["radius"], shown
# by the masks: one photo's own share of the bowl has its person in it without its mask, and not with it
cams = json.loads((mesh / "cameras.json").read_text())
V = bowl.mesh_points(mesh)
D, _ = bowl.directions(384)
X, on_ground = bowl.bowl_points(np.asarray(rec["eye"]), D, rec)
count = lambda got: magenta(got[0][got[1] > 0])  # noqa: E731
assert count(bowl._sample(cams[0], photos, None, V, X, D, on_ground, 0.1)) > 20
assert count(bowl._sample(cams[0], photos, masks, V, X, D, on_ground, 0.1)) == 0
print("colours OK")

# --- a photo taken at night and a title card are left out, each said why; a pad on the ground is taken out
mesh, photos, masks = scene(tmp / "odd", pad=True)
night = np.asarray(Image.open(photos / "yt_003.jpg")).astype(float) * 0.2
Image.fromarray(night.astype(np.uint8)).save(photos / "yt_003.jpg", quality=95)
card = np.full((H, W, 3), (235, 235, 245), np.uint8)
card[60:180, 40:280] = (200, 30, 60)
Image.fromarray(card).save(photos / "yt_009.jpg", quality=95)
rec = bowl.make(mesh, photos, masks, log=said.append, width=384)
assert "lit unlike the rest" in rec["left_out"].get("yt_003.jpg", "") and "yt_009.jpg" in rec["left_out"], rec["left_out"]
assert len(rec["used"]) == 14 and rec["pads"] > 0 and "taken out as pads" in said[-1], (rec["pads"], said[-1])
pano = np.asarray(Image.open(mesh / bowl.FILE).convert("RGB"))
spot = look(rec, pano, [2.6, 0, 0])
assert spot[0] - spot[2] < 110 and near(look(rec, pano, [0.6 * rec["radius"], 0, 0]), BROWN), spot
print("left out OK")

# --- a video's bars, subtitles on them, and a fisheye's corners aren't painted, and a photo without them is left whole
plain = np.full((H, W, 3), 90, np.uint8)
assert bowl.framed(plain) is None
barred = plain.copy()
barred[:40], barred[-40:] = 0, 0
barred[-25:-15, 120:200:2] = 255
shows = bowl.framed(barred)
assert not shows[:28].any() and not shows[-28:].any() and shows[40:-40].all(), shows.mean(axis=1)
sides = plain.copy()
sides[:, :60], sides[:, -60:] = 0, 0
assert not bowl.framed(sides)[:, :44].any() and bowl.framed(sides)[:, 55:-55].all()
fish = np.where((np.hypot(*(np.mgrid[0:H, 0:W] - np.array([H / 2, W / 2])[:, None, None])) < 150)[..., None], plain, 0).astype(np.uint8)
assert not bowl.framed(fish)[:8, :8].any() and bowl.framed(fish)[60:120, 60:180].all()
shadow = plain.copy()
shadow[80:160, 100:220] = 0
assert bowl.framed(shadow) is None, "dark, but not in from its edges"
mesh, photos, masks = scene(tmp / "barred")
old = {**bowl.make(mesh, photos, masks, log=said.append, width=384), "version": 1}
names = sorted(p.name for p in photos.iterdir())
assert bowl.outdated(old) and not bowl.outdated({"version": 1, "none": "too few"})
for name in names:
    img = np.asarray(Image.open(photos / name)).copy()
    img[:30], img[-60:] = 0, 0
    Image.fromarray(img).save(photos / name, quality=95)
rec = bowl.make(mesh, photos, masks, log=said.append, width=384)
pano = np.asarray(Image.open(mesh / bowl.FILE).convert("RGB"))
assert pano.max(axis=2).min() > 40, "no black anywhere"
# where no photo looked: one colour above the horizon, one below, whatever each latitude's own scraps were
rgb, seen_at = np.zeros((90, 180, 3), np.float32), np.zeros((90, 180), np.float32)
at = math.pi / 2 - (np.arange(90) + 0.5) / 90 * math.pi
rgb[30:45:2], rgb[31:45:2], rgb[45:70] = 180, 220, 60
seen_at[30:70, :20] = 1
rings = bowl._rings(rgb, seen_at, at)
assert abs(rings[:30] - 200).max() < 8 and abs(rings[60:] - 60).max() < 8 and (np.diff(rings[:, 0]) <= 0).all(), "no stripes"
seen_at[45:] = 0
assert bowl._rings(rgb, seen_at, at).min() > 190, "a side nothing was seen on takes the other's"
assert (bowl._rings(rgb, seen_at * 0, at) == 128).all()
bowl.keep(mesh, old)
assert bowl.load(mesh) == {**old, "version": bowl.VERSION}
print("black round photos OK")

# --- a lens's radial term doesn't fold what's far off its axis back into the photo
lens = {"model": 2, "width": 320, "height": 240, "params": [260.0, 160.0, 120.0, -0.25]}
pts = np.array([[0.1, 0.0, 1.0], [2.0, 0.0, 1.0], [0.0, 0.0, -1.0]])
u, v, z, can = bowl.pixels(lens, pts)
assert can.tolist() == [True, False, False] and 0 <= u[1] < 320, (u, can)        # the second lands in the photo, wrongly
print("lenses OK")

# --- too little to go on says so, and leaves nothing behind; where the ground is when the mesh is only a rock's top
few, fphotos, fmasks = scene(tmp / "few", n=3)
try:
    bowl.make(few, fphotos, fmasks, width=256)
    raise AssertionError("made from 3 photos")
except bowl.Unusable as e:
    assert "only 3" in str(e), e
assert not (few / bowl.FILE).exists() and bowl.load(few) is None and bowl.shown(few) is None
none = bowl.none(few, "too few")
assert bowl.load(few) == none and none["none"] == "too few" and none["version"] == bowl.VERSION and bowl.shown(few) is None
(few / "cameras.json").unlink()
try:
    bowl.make(few, fphotos, fmasks)
    raise AssertionError("made without cameras")
except bowl.Unusable:
    pass
V = np.random.default_rng(0).uniform([-1, 5, -1], [1, 7, 1], (2000, 3))
cams = np.array([[4.0, 1.5, 0.0], [-4.0, 1.6, 0.0], [0.0, 1.4, 4.0], [0.0, 1.5, -4.0]])
high = bowl.shape(V, cams, 1.0)
assert abs(high["ground"] - 0.0) < 0.2 and high["eye"][1] > high["ground"], high        # 1.4 m under the cameras, not the mesh's lowest
assert abs(bowl.shape(V - [0, 5, 0], cams + [0, 0.5, 0], None)["ground"]) < 0.1                 # the mesh's lowest, where the cameras stand above it
for bad in ({**shown, "radius": 0}, {**shown, "eye": [0, float("nan"), 0]}, {**shown, "centre": [0]}):
    (few / bowl.RECORD).write_text(json.dumps({"version": bowl.VERSION, **bad}))
    (few / bowl.FILE).write_bytes(b"x")
    assert bowl.shown(few) is None, bad
print("too little OK")

# --- as a machine runs it
job = tmp / "job"
mesh, photos, masks = scene(job)
r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(job), "--task", "bowl"], capture_output=True, text=True)
assert r.returncode == 0 and "@@result" in r.stdout, r.stdout + r.stderr
result = json.loads(r.stdout.split("@@result ", 1)[1].splitlines()[0])
assert result["files"] == [bowl.RECORD, bowl.FILE] and result["none"] is None and result["seen"] > 0.3, result
with Image.open(job / "out" / bowl.FILE) as im:
    assert im.format == "WEBP" and im.size == (bowl.WIDTH, bowl.WIDTH // 2), im.size
assert not (mesh / bowl.FILE).exists(), "into out/, not the mesh's folder"
empty = tmp / "job2"
scene(empty, n=2)
r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(empty), "--task", "bowl"], capture_output=True, text=True)
result = json.loads(r.stdout.split("@@result ", 1)[1].splitlines()[0])
assert r.returncode == 0 and result["files"] == [bowl.RECORD] and "only 2" in result["none"], r.stdout
print("machine's job OK")

# --- as the server hands it out: to a machine when it meshes nothing itself, the photos the mesh placed and their masks
# only; what comes back checked; listed for the viewer where textures are shown; not asked again
import compute  # noqa: E402
import pullwork  # noqa: E402
import server  # noqa: E402

server.init_db()
q = server.q


def mesh_of(mid: str, pid: str, n: int = 16) -> pathlib.Path:
    m, p, k = scene(tmp / f"s-{mid}", n=n)
    shutil.copytree(m, server.MESHES / mid)
    (server.PROJECTS / pid).mkdir(parents=True)
    shutil.copytree(p, server.PROJECTS / pid / "photos")
    shutil.copytree(k, server.PROJECTS / pid / "masks")
    Image.new("RGB", (8, 8)).save(server.PROJECTS / pid / "photos" / "unplaced.jpg")
    q("INSERT INTO meshes(id,name,filename,source,created,rules) VALUES(?,?,?,?,?,?)", mid, f"Mesh {mid[0]}", "mesh.glb", f"project:{pid}", 1.0, server.MESH_RULES, write=True)
    return server.MESHES / mid


sent, mode = [], {"do": "work"}


def task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None):
    sent.append((kind, sorted(files), args, label, version, getattr(pullwork._prio, "value", None)))
    if mode["do"] == "away":
        raise pullwork.NotTaken("no machine took it")
    back = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    for n, f in files.items():
        (back / n).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, back / n)
    r = subprocess.run([sys.executable, str(ROOT / "backend" / "remote_job.py"), str(back), "--task", kind], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    if mode["do"] == "jpeg":
        Image.new("RGB", (768, 384)).save(back / "out" / bowl.FILE, "JPEG")
    if mode["do"] == "old":
        (back / "out" / bowl.RECORD).write_text(json.dumps({**json.loads((back / "out" / bowl.RECORD).read_text()), "version": bowl.VERSION - 1}))
    return {}, back


server.MACHINES.task, server.offloading = task, (lambda: True)
d = mesh_of("aaaaaaaaaaaa", "p1")
assert server.bowl_wanted("aaaaaaaaaaaa") and server.queue_bowl("aaaaaaaaaaaa", soon=True) and not server.queue_bowl("aaaaaaaaaaaa")
assert server._bowls.get_nowait()[0] == 0 and server.run_bowl("aaaaaaaaaaaa") is False
kind, files, args, label, version, prio = sent[-1]
assert (kind, label, version, prio) == ("bowl", "backdrop: aaaaaaaaaaaa", server.BOWL_SCRIPT, pullwork.PRIO_BACKFILL) and args == {"version": bowl.VERSION}
assert files[:2] == ["masks/yt_000.jpg.png", "masks/yt_001.jpg.png"] and "mesh/mesh.glb" in files and "mesh/cameras.json" in files and len(files) == 34, files
assert "photos/unplaced.jpg" not in files
shown = server.bowl_shown("aaaaaaaaaaaa")
assert shown and shown["v"] and (d / bowl.FILE).is_file() and "made:" in (d / "bowl.log").read_text() and not server.bowl_wanted("aaaaaaaaaaaa")
n = len(sent)
assert server.run_bowl("aaaaaaaaaaaa") is False and len(sent) == n, "not made twice"
row = dict(q("SELECT * FROM meshes WHERE id=?", "aaaaaaaaaaaa", one=True))
server.mesh_files_fields(row)
assert row["texture"] == "full" and row["bowl"] == shown, row["bowl"]         # listed where textures are shown, and only there
server.settings().update({"site.textures": "none"})
row = dict(q("SELECT * FROM meshes WHERE id=?", "aaaaaaaaaaaa", one=True))
server.mesh_files_fields(row)
assert row["texture"] == "hidden" and row["bowl"] is None, row
server.settings().update({"site.textures": "all"})
assert server.describe_job("bowl", "backdrop: aaaaaaaaaaaa")["what"] == "painting the backdrop of Mesh a"
# of an older version's, one that would come out otherwise is made again, and a note that there can't be one is kept
was = bowl.load(d)
(d / bowl.RECORD).write_text(json.dumps({**was, "version": 1}))
server.bowl_current("aaaaaaaaaaaa")
assert server.bowl_wanted("aaaaaaaaaaaa")
(d / bowl.RECORD).write_text(json.dumps({"version": 1, "none": "too few"}))
server.bowl_current("aaaaaaaaaaaa")
assert not server.bowl_wanted("aaaaaaaaaaaa") and bowl.load(d) == {"version": bowl.VERSION, "none": "too few"}
bowl.keep(d, was)
# one thinned to fewer photos than it would be now is made again; one of fewer than that, or thinned as now, isn't
assert not bowl.thinned_more({"photos": 285, "most": bowl.MAX_PHOTOS}) and not bowl.thinned_more({"photos": 120})
assert bowl.thinned_more({"photos": 285}) and bowl.thinned_more({"photos": 285, "most": 160}) and was["most"] == bowl.MAX_PHOTOS
(d / bowl.RECORD).write_text(json.dumps({**was, "photos": 285, "most": 160}))
assert server.bowl_wanted("aaaaaaaaaaaa")
bowl.keep(d, was)
assert not server.bowl_wanted("aaaaaaaaaaaa")
# no machine takes it: again later, nothing noted; what comes back that isn't a backdrop isn't kept, nor asked again until a restart
mode["do"] = "away"
e = mesh_of("bbbbbbbbbbbb", "p2")
assert server.run_bowl("bbbbbbbbbbbb") is True and bowl.load(e) is None and server.bowl_wanted("bbbbbbbbbbbb")
for do in ("jpeg", "old"):
    mode["do"] = do
    server._bowl_failed.clear()
    assert server.run_bowl("bbbbbbbbbbbb") is False and bowl.load(e) is None and not (e / bowl.FILE).exists(), do
    assert "bbbbbbbbbbbb" in server._bowl_failed and not server.bowl_wanted("bbbbbbbbbbbb") and "FAILED" in (e / "bowl.log").read_text(), do
server._bowl_failed.clear()
# too few photos to make one of: the machine says so, and it's noted, not asked again
mode["do"] = "work"
f = mesh_of("cccccccccccc", "p3", n=5)
for name in ("yt_000.jpg", "yt_001.jpg"):
    (server.PROJECTS / "p3" / "photos" / name).unlink()
assert not server.bowl_wanted("cccccccccccc"), "most of its photos aren't here (in the backup): not made, and not noted"
assert server.run_bowl("cccccccccccc") is False and bowl.load(f) is None
g = mesh_of("dddddddddddd", "p4", n=5)
card = Image.new("RGB", (W, H), (10, 10, 10))
for name in ("yt_000.jpg", "yt_001.jpg", "yt_002.jpg", "yt_003.jpg"):
    card.save(server.PROJECTS / "p4" / "photos" / name)
assert server.run_bowl("dddddddddddd") is False and bowl.load(g)["none"] and server.bowl_shown("dddddddddddd") is None and not server.bowl_wanted("dddddddddddd")
assert "none:" in (g / "bowl.log").read_text()
# here, when this server meshes too
server.offloading = lambda: False
n = len(sent)
h = mesh_of("eeeeeeeeeeee", "p5")
assert server.run_bowl("eeeeeeeeeeee") is False and len(sent) == n and server.bowl_shown("eeeeeeeeeeee")
# an upload has none to make; one made from another's cameras takes its backdrop over
q("INSERT INTO meshes(id,name,filename,source,created) VALUES(?,?,?,?,?)", "ffffffffffff", "Upload", "x.glb", "upload", 1.0, write=True)
assert not server.bowl_wanted("ffffffffffff") and not server.queue_bowl("ffffffffffff")
assert bowl.FILE in server.KEPT_CARRIED and bowl.RECORD in server.KEPT_CARRIED
# an upload's own mesh has a splat fitted from its own photos on a machine (splat.own_task()), once: not a harvest's,
# nor a gym capture's, nor one whose capture sent its scenery
import splat  # noqa: E402
u = mesh_of("aaaaaaaaaaab", "pu")
photos = sorted(f.name for f in (server.PROJECTS / "pu" / "photos").glob("yt_*.jpg"))
(server.PROJECTS / "pu" / "sources.json").write_text(json.dumps({"files": [{"file": n, "source": "upload"} for n in photos[:6]] +
                                                                  [{"file": n, "source": "mountainproject"} for n in photos[12:]]}))     # 6-11 uploaded as photos: unlisted
q("INSERT INTO projects(id,name,created,kind,status) VALUES(?,?,?,?,?)", "pu", "Mine", 1.0, "user", "done", write=True)
assert server.own_scenery("aaaaaaaaaaab") == photos[:12] and server.own_scenery("aaaaaaaaaaaa") is None, "a harvest's: not"
q("UPDATE projects SET mesh_id=? WHERE id=?", "aaaaaaaaaaab", "pu", write=True)
splats = []


def splat_task(kind, files, args, label, log, tracker=None, version=None, take_within=None, same=None):
    splats.append((kind, sorted(files), args, version))
    back = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (back / "out").mkdir()
    (back / "out" / splat.FILE).write_bytes(b"\0" * 32)
    (back / "out" / splat.RECORD).write_text(json.dumps({"sources": args["sources"], "photos": args["photos"]}))
    return {}, back


server.MACHINES.task = splat_task
assert server.run_scenery("pu") is False and not splats, "its photos all look at the rock: none"
assert "away from the rock" in json.loads((u / splat.RECORD).read_text())["none"] and server.own_scenery("aaaaaaaaaaab") is None
(u / splat.RECORD).unlink()
splat.OWN_AWAY_MIN, splat.OWN_AWAY_SHARE = 0, 0.0
assert server.run_scenery("pu") is False
kind, files, args, version = splats[-1]
assert kind == "splat" and version == server.OWN_SCENERY_VERSION and args["photos"] == 12 and args["sources"] == "own photos"
assert [f for f in files if f.startswith("photos/")] == [f"photos/{n}" for n in photos[:12]] and "mesh/cameras.json" in files
assert splat.source(u) == "own" and server.own_scenery("aaaaaaaaaaab") is None, "fitted once"
row = dict(q("SELECT * FROM meshes WHERE id=?", "aaaaaaaaaaab", one=True))
server.mesh_files_fields(row)
assert row["splat"], "shown, as a walk's is"
for f in (splat.FILE, splat.RECORD):
    (u / f).unlink()
(server.PROJECTS / "pu" / "sources.json").write_text(json.dumps({"files": [{"file": n, "source": "harvest"} for n in photos[9:]]}))
assert server.own_scenery("aaaaaaaaaaab") is None and server.run_scenery("pu") is False and len(splats) == 1, "too few: none"
(server.PROJECTS / "pu" / "sources.json").write_text(json.dumps({"files": [{"file": n, "source": "upload"} for n in photos]}))
(server.PROJECTS / "pu" / "capture.json").write_text(json.dumps({"mode": "holds"}))
assert server.own_scenery("aaaaaaaaaaab") is None, "a gym's"
print("server OK")
print("ALL BOWL TESTS PASSED")
