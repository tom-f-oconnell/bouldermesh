#!/usr/bin/env python3
"""Where the sun reaches on a mesh (sunbake.py), on a made-up scene whose shadows are known: level ground with a wall
standing on it. The bake's shadows against the exact ones, with torch and without; what its file holds; the sun's
place in the sky against known values; a mesh's bake as the server keeps it (its light copy or the mesh itself, less
the stray pieces its cleanup hides, made again when either changes), in a process of its own, and as the viewer is
told of it; and the viewer's own reading of the file and sun's place (frontend/sun.js, with node if it's there) against
this side's. Offline; needs numpy.

    python3 tests/test_sunbake.py
"""
from __future__ import annotations

import calendar
import gzip
import json
import math
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
tmp = pathlib.Path(tempfile.mkdtemp(prefix="bouldermesh-sun-"))
os.environ["DATA_DIR"] = str(tmp / "data")

try:
    import numpy as np
except ImportError:
    print("SKIPPED: needs numpy")
    sys.exit(0)

import heading  # noqa: E402
import sunbake  # noqa: E402

AZ, ALT = sunbake.AZ, sunbake.ALT


def sheet(origin, u, v, nu, nv):
    a, b = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv), indexing="ij")
    V = np.array(origin, float) + a[..., None] * np.array(u, float) + b[..., None] * np.array(v, float)
    idx = np.arange(nu * nv).reshape(nu, nv)
    F = np.concatenate([np.stack([idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:]], -1).reshape(-1, 3),
                        np.stack([idx[:-1, :-1], idx[1:, 1:], idx[:-1, 1:]], -1).reshape(-1, 3)])
    return V.reshape(-1, 3), F


def scene(n=90):
    """Ground 10 x 10 at y = 0, facing up, and on it a wall 4 wide and 2 high in the plane z = 0, facing +Z (bearing
    180): vertices, faces, and how many of the faces are the ground's."""
    gV, gF = sheet([-5, 0, -5], [0, 0, 10], [10, 0, 0], n, n)
    wV, wF = sheet([-2, 0, 0], [4, 0, 0], [0, 2, 0], n // 2, n // 4)
    return np.concatenate([gV, wV]), np.concatenate([gF, wF + len(gV)]), len(gF)


def write_glb(path, P, I):
    blob, views = bytearray(), []
    for data in (np.asarray(P, "<f4"), np.asarray(I, "<u4")):
        blob += b"\0" * (-len(blob) % 4)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": data.nbytes})
        blob += data.tobytes()
    blob += b"\0" * (-len(blob) % 4)
    j = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "buffers": [{"byteLength": len(blob)}],
         "bufferViews": views,
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(P), "type": "VEC3", "min": np.min(P, 0).tolist(), "max": np.max(P, 0).tolist()},
                       {"bufferView": 1, "componentType": 5125, "count": int(np.size(I)), "type": "SCALAR"}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}]}
    text = json.dumps(j).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob)))
        f.write(struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


def wrong(baked):
    """The share of ground points a bake has wrong, away from the shadow's edges, for each direction of the sky."""
    P, lit, cell = baked["positions"], baked["lit"], baked["cell"]
    az, alt = sunbake.grid()
    ground = np.abs(P[:, 1]) < 1e-6
    out = []
    for j, h in enumerate(alt):
        for k, a in enumerate(az):
            L = [math.sin(math.radians(a)) * math.cos(math.radians(h)), math.sin(math.radians(h)), -math.cos(math.radians(a)) * math.cos(math.radians(h))]
            if abs(L[2]) < 1e-9:
                continue
            t = -P[:, 2] / L[2]        # where a point's ray to the sun crosses the wall's plane
            shaded = (t > 0) & (np.abs(P[:, 0] + t * L[0]) <= 2) & (t * L[1] <= 2)
            near = (np.abs(np.abs(P[:, 0] + t * L[0]) - 2) < 3 * cell) | (np.abs(t * L[1] - 2) < 3 * cell) | (np.abs(P[:, 2]) < 3 * cell)
            sel = ground & ~near
            out.append(float(np.mean(lit[j * AZ + k][sel] == shaded[sel])))
    return np.array(out)


V, F, ground_faces = scene()
baked = sunbake.bake(V, F, points=6000)
P, lit = baked["positions"], baked["lit"]
assert len(P) == 6000 and lit.shape == (AZ * ALT, 6000), (len(P), lit.shape)
errors = wrong(baked)
assert errors.mean() < 0.01 and errors.max() < 0.12, f"ground wrong in {100 * errors.mean():.2f}% of points, {100 * errors.max():.1f}% in the worst direction"
ground, wall = np.abs(P[:, 1]) < 1e-6, np.abs(P[:, 1]) > 0.2
assert lit[5 * AZ + 30][wall].mean() > 0.99, "the wall faces bearing 180: lit from there"
assert lit[5 * AZ + 0][wall].mean() < 0.01, "... and not from behind"
assert lit[:, ground].mean(0).min() > 0.3, "no ground point is dark from most of the sky"
assert not lit[3 * AZ + 30][ground & (P[:, 2] < -1.2) & (P[:, 2] > -3) & (np.abs(P[:, 0]) < 1)].any(), "the sun 21 degrees up in the south: the wall's shadow lies north of it"
assert lit[3 * AZ + 30][ground & (P[:, 2] > 0.5) & (np.abs(P[:, 0]) < 1)].all(), "... and not south"
open_ground = ground & (np.abs(P[:, 2]) > 4)
assert np.median(baked["sky"][open_ground]) > 0.95 and 0.4 < np.median(baked["sky"][wall]) < 0.6, "open ground sees the whole sky, a wall half"
print(f"shadows OK ({100 * errors.mean():.2f}% of ground points wrong, {100 * errors.max():.1f}% in the worst direction, {baked['seconds']} s)")

plain = sunbake.bake(V, F, points=6000, torch_too=False)
assert (plain["lit"] == lit).mean() > 0.9999, "numpy's own way gives what torch's does"
print("without torch OK")

raw = sunbake.pack(baked)
back = sunbake.unpack(raw)
assert raw.startswith(sunbake.MAGIC) and back["head"]["count"] == 6000 and back["head"]["version"] == sunbake.VERSION
assert (back["lit"] == lit).all() and np.abs(back["positions"] - P).max() < 1e-3 and np.abs(back["sky"] - baked["sky"]).max() < 0.003
assert len(back["head"]["az"]) == AZ and back["head"]["alt"][0] == 3.0 and back["head"]["alt"][-1] == 87.0
assert len(gzip.compress(raw, 6)) < len(raw) / 5, "neighbours kept together: the bits compress"
print("file OK")

# the sun's place, by what's known of it without a table: at Bishop on a solstice it's highest at 90 less the latitude,
# give or take the earth's tilt, due south, at noon by the sun (12:00 UTC less the longitude's 4 minutes a degree, and
# the couple of minutes sundials run fast or slow by then), and as far below the horizon at midnight; at an equinox on
# the equator it rises due east and passes overhead
when = lambda *a: calendar.timegm((*a, 0, 0, 0))  # noqa: E731
LAT, LNG, TILT = 37.33, -118.58, 23.44
for day, top, fast in (((2026, 12, 21), 90 - LAT - TILT, 1.9), ((2026, 6, 21), 90 - LAT + TILT, -1.8)):
    start = when(*day, 12, 0, 0)
    sky = [sunbake.sun_at(LAT, LNG, start + 60 * m) for m in range(1440)]
    high = max(range(1440), key=lambda m: sky[m][1])
    assert abs(sky[high][1] - top) < 0.15 and abs(sky[high][0] - 180) < 1.5, (day, sky[high], top)
    assert abs(high - (-LNG * 4 - fast)) < 3, f"{day}: highest {high} min after 12:00 UTC, not {-LNG * 4 - fast:.0f}"
    low = min(range(1440), key=lambda m: sky[m][1])
    assert abs(sky[low][1] - (LAT - 90 + (TILT if day[1] == 6 else -TILT))) < 0.15, (day, sky[low])
    assert all(90 < b < 270 for b, h in sky[high - 240:high + 240] if h > 0) or day[1] == 6, "a winter's sun stays in the south"
    assert sky[high - 200][0] < 180 < sky[high + 200][0], "east before noon, west after"
sky = [sunbake.sun_at(0.0, 0.0, when(2026, 3, 20, 0, 0, 0) + 60 * m) for m in range(1440)]
rise = next(m for m in range(1, 1440) if sky[m - 1][1] < 0 <= sky[m][1])
assert abs(sky[rise][0] - 90) < 0.6 and max(h for _, h in sky) > 89.3, (sky[rise], max(h for _, h in sky))
got = sunbake.sun_at(LAT, LNG, 1797883200)       # 20:00 UTC on December 21, 2026: 8 minutes past its noon
assert abs(got[0] - 181.9) < 0.1 and abs(got[1] - 29.2) < 0.1, got
print("sun's place OK")

# between the grid's directions: the four around it, by how near each is; nothing with the sun down
az, alt = sunbake.grid()
assert (sunbake.lookup(baked, az[30], alt[5]) == lit[5 * AZ + 30]).all()
mid = sunbake.lookup(baked, az[30] + 3.0, alt[5] + 3.0)
want = (lit[5 * AZ + 30].astype(float) + lit[5 * AZ + 31] + lit[6 * AZ + 30] + lit[6 * AZ + 31]) / 4
assert np.abs(mid - want).max() < 1e-6 and not sunbake.lookup(baked, 180, -1).any()
assert (sunbake.lookup(baked, -3.0, alt[0]) == sunbake.lookup(baked, 357.0, alt[0])).all()
print("lookup OK")

# a mesh's folder: baked from the mesh itself where it has no copies, kept beside them with what it was made from
mesh = tmp / "mesh"
mesh.mkdir()
write_glb(mesh / "mesh.glb", V, F)
assert sunbake.record(mesh) is None and sunbake.source(mesh, "mesh.glb")["lod"] is None
assert "why" in sunbake.source(mesh, "mesh.ply")
rec = sunbake.make(mesh, "mesh.glb", points=3000)
assert rec["key"] == sunbake.source(mesh, "mesh.glb")["key"] and rec["points"] == 3000 and rec["faces"] == len(F), rec
assert sunbake.record(mesh) == rec and (mesh / "packed" / sunbake.FILE).stat().st_size == rec["bytes"]
kept = sunbake.unpack(gzip.decompress((mesh / "packed" / sunbake.FILE).read_bytes()))
shadow = lambda b: 1 - b["lit"][3 * AZ + 30][(np.abs(b["positions"][:, 1]) < 1e-6) & (b["positions"][:, 2] < -1.2) & (b["positions"][:, 2] > -3)
                                                 & (np.abs(b["positions"][:, 0]) < 1)].mean()  # noqa: E731
assert shadow(kept) == 1.0, "the wall's shadow"
# its cleanup hides the wall as a stray piece: no longer in the way, and the bake is one of something else
labels = np.zeros(len(F), "<u2")
labels[ground_faces:] = 1
(mesh / "cleanup_faces.bin").write_bytes(labels.tobytes())
(mesh / "cleanup.json").write_text(json.dumps({"label_bytes": 2, "removed": [1], "faces": len(F)}))
assert sunbake.source(mesh, "mesh.glb")["key"] != rec["key"], "a changed cleanup: to be made again"
again = sunbake.run(mesh, "mesh.glb")        # as the server makes it: a process of its own
assert again["faces"] == ground_faces and again["key"] == sunbake.source(mesh, "mesh.glb")["key"], again
kept = sunbake.unpack(gzip.decompress((mesh / "packed" / sunbake.FILE).read_bytes()))
assert shadow(kept) == 0.0 and np.abs(kept["positions"][:, 1]).max() < 1e-6, "the hidden wall casts no shadow and isn't baked"
(mesh / "mesh.glb").rename(mesh / "gone.glb")
try:
    sunbake.run(mesh, "mesh.glb")
    raise AssertionError("a mesh that isn't there")
except RuntimeError as e:
    assert "isn't here" in str(e), e
(mesh / "gone.glb").rename(mesh / "mesh.glb")
print("a mesh's bake OK")

# how far off a heading may be, by what it's from
assert heading.sd(None) is None and heading.sd({"text": {"deg": 10}}) == 50.0 and heading.sd({"edited": {"deg": 10}, "text": {"deg": 99}}) == 5.0
assert heading.sd({"compass": {"deg": 10, "photos": 1, "spread_deg": 0}}) == 25.0
assert heading.sd({"compass": {"deg": 10, "photos": 2, "spread_deg": 4}}) == 12.0
assert heading.sd({"compass": {"deg": 10, "photos": 100, "spread_deg": 16}}) == 5.0
assert heading.sd({"compass": {"deg": 10, "photos": 9, "spread_deg": 30}}) == 10.0
assert heading.sd({"compass": {"deg": 10, "photos": 9, "spread_deg": 60}, "text": {"deg": 5}}) == 50.0, "unclear compasses: the text's"
print("heading's sd OK")

# the server: none for uploads and gyms, worked out when first asked for, then told of with the mesh's place and facing
import server  # noqa: E402

server.init_db()
q = server.q
for mid, source in (("aaaa00000001", "project:p1"), ("aaaa00000002", "upload"), ("aaaa00000003", "project:p3"), ("aaaa00000004", "project:p4")):
    shutil.copytree(mesh, server.MESHES / mid, ignore=shutil.ignore_patterns("packed", "cleanup*"))
    q("INSERT INTO meshes(id,name,filename,source,created,rules,lat,lng) VALUES(?,?,?,?,?,?,?,?)", mid, mid, "mesh.glb", source, 1.0, server.MESH_RULES,
      37.33, -118.58, write=True)
heading.set_edited(server.MESHES / "aaaa00000001", 200.0)
gyms = server.is_gym_mesh
server.is_gym_mesh = lambda mid, source: mid == "aaaa00000003" or gyms(mid, source)
assert server.sun_state("aaaa00000002") == {"state": "none", "why": "which way is down isn't known for an uploaded mesh"}
assert server.sun_state("aaaa00000003")["why"] == "it's a gym's, inside" and server.sun_state("ffff")["state"] == "none"
assert server.sun_state("aaaa00000001", ask=False)["state"] == "none" and not server._sun_queued, "a probe starts nothing"
first = server.sun_state("aaaa00000001")
assert first == {"state": "baking", "progress": None, "ahead": 0} and server._sun_queued == ["aaaa00000001"], first
assert server.sun_state("aaaa00000001")["state"] == "baking" and server._suns.qsize() == 1, "asked for twice: queued once"
most, server.SUN_MOST_WAITING = server.SUN_MOST_WAITING, 1
assert "too many" in server.sun_state("aaaa00000004")["why"] and server._sun_queued == ["aaaa00000001"], "no more than so many wait"
server.SUN_MOST_WAITING = most
import threading  # noqa: E402

threading.Thread(target=server.sun_worker, daemon=True).start()
for _ in range(600):
    state = server.sun_state("aaaa00000001")
    if state["state"] != "baking":
        break
    time.sleep(0.2)
assert state["state"] == "ready" and state["points"] == len(np.unique(F)) and (state["lat"], state["lng"]) == (37.33, -118.58), state
assert state["heading"]["deg"] == 200.0 and state["heading"]["source"] == "edited" and state["heading"]["sd_deg"] == 5.0, state
assert state["url"] == f"/api/meshes/aaaa00000001/sun.bin?s={sunbake.record(server.MESHES / 'aaaa00000001')['made']}"
for _ in range(50):        # (its record is there a moment before its process has gone)
    if not server._sun_now:
        break
    time.sleep(0.1)
assert not server._sun_queued and not server._sun_now
# a bake that fails is said to have, and isn't tried over and over
(server.MESHES / "aaaa00000001" / "mesh.glb").write_bytes(b"not a mesh")
assert server.sun_state("aaaa00000001")["state"] == "baking"
for _ in range(300):
    state = server.sun_state("aaaa00000001")
    if state["state"] != "baking":
        break
    time.sleep(0.2)
assert state["state"] == "failed" and state["why"] and server._suns.qsize() == 0, state
print("server OK")

# the viewer's side (frontend/sun.js) reads the file and places the sun as this side does
node = shutil.which("node")
if not node:
    print("SKIPPED the viewer's side: needs node")
else:
    shutil.copy(ROOT / "frontend" / "sun.js", tmp / "sun.mjs")
    (tmp / "bake.bin").write_bytes(raw)
    cases = [[az[30], alt[5], 0], [az[30] + 3.0, alt[5] + 3.0, 0], [200.5, 41.0, 0], [200.5, 41.0, 12], [10.0, -2.0, 0], [-3.0, 1.0, 0]]
    times = [[37.33, -118.58, when(2026, 12, 21, 20, 0, 0)], [48.4, 2.7, when(2026, 6, 21, 15, 30, 0)], [-32.3, 19.0, when(2027, 1, 5, 5, 0, 0)]]
    script = f"""
import {{ readFileSync }} from 'node:fs';
import {{ parseBake, indexGrid, sunlight, sunAt, VERSION }} from '{tmp / "sun.mjs"}';
const data = readFileSync('{tmp / "bake.bin"}'), bake = parseBake(data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength));
const out = {{ version: VERSION, count: bake.count, light: [], sun: [] }};
for (const [b, h, sd] of {json.dumps(cases)}) out.light.push(Array.from(sunlight(bake, b, h, sd, new Uint8Array(2 * bake.count))).filter((v, i) => i % 2 === 0));
for (const [lat, lng, t] of {json.dumps(times)}) out.sun.push(sunAt(lat, lng, 1000 * t));
const grid = indexGrid(bake), named = new Set();
for (let c = 0; c < grid.data.length; c += 4) if (grid.data[c + 3]) named.add(grid.data[c] + 256 * grid.data[c + 1] + 65536 * grid.data[c + 2]);
out.grid = {{ dims: grid.dims, named: named.size, cells: grid.data.length / 4 }};
console.log(JSON.stringify(out));
"""
    (tmp / "check.mjs").write_text(script)
    got = json.loads(subprocess.run([node, str(tmp / "check.mjs")], capture_output=True, text=True, check=True, timeout=120).stdout)
    assert got["count"] == 6000 and got["version"] == sunbake.VERSION, "sun.js's VERSION is sunbake.py's: raise both for a new layout"
    for (b, h, sd), light in zip(cases, got["light"]):
        if not sd:
            assert np.abs(np.array(light) / 255 - sunbake.lookup(baked, b, h)).max() < 0.003, (b, h)
    sharp, blurred = np.array(got["light"][2]) / 255, np.array(got["light"][3]) / 255
    assert abs(sharp.mean() - blurred.mean()) < 0.02 and ((blurred > 0.02) & (blurred < 0.98)).sum() > ((sharp > 0.02) & (sharp < 0.98)).sum(), \
        "a facing that may be off: the shadow's edge spread out, the same light in all"
    for (lat, lng, t), s in zip(times, got["sun"]):
        mine = sunbake.sun_at(lat, lng, t)
        assert abs((s["bearing"] - mine[0] + 180) % 360 - 180) < 1e-6 and abs(s["height"] - mine[1]) < 1e-6, (s, mine)
    assert max(got["grid"]["dims"]) == 128 and got["grid"]["named"] > 3000 and got["grid"]["cells"] < 128 ** 3, got["grid"]
    print("the viewer's side OK")

shutil.rmtree(tmp, ignore_errors=True)
print("ALL SUN TESTS PASSED")
