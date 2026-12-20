"""Where the sun reaches on a mesh: for each point of its surface, which parts of the sky it can see, worked out once
(the bake), so that sun and shade at any date, time and facing are then only looked up (the viewer's Sun mode,
frontend/sun.js).

The sky is a grid of directions: AZ bearings by ALT heights above the horizon. Bearings are in the mesh's own frame
with it upright (+Y up): a bearing of 0 is its -Z axis and 90 its +X, as heading.py has it, so the sun at compass
bearing A and height h is at bearing A less the mesh's heading here, and a better heading later needs no new bake. A
point sees a direction when its surface faces it and no other part of the mesh is in the way. Nothing here knows of
what the mesh leaves out: trees, neighbouring rocks, the far horizon.

Without a ray caster in the image (no Embree), shadows are told as a renderer's shadow map tells them, in numpy: for
each direction, points sampled all over the surface are dropped into a grid of cells seen from that direction, each
cell keeping the one nearest the sun, and a point is lit if nothing in its cell is nearer the sun than it by more than
a margin. The cell is about the distance between the baked points, and SAMPLES points a cell leave few cells empty by
chance. The margin is the depth of its own surface that one cell spans: a cell and a half square-on, and more the more
glancing the sun (a cell over the tangent of its angle to the surface). So a shadow's edge is good to about a cell, and
what stands nearer a point than its margin doesn't shade it: at 30° to the surface that's within 3 cells, at 5° within
13, where the sun gives little light anyway.

Finding each cell's nearest point is most of the work: torch does it several times faster than numpy can, so it's
used where it's there (the image has it), and numpy's own way otherwise.

    sun.bin   "BMSUN1\\n", a line of JSON, then little-endian arrays in the order the JSON's "arrays" gives:
              {version, count, az, alt: degrees of each row of the grid, lo, size: the box positions are within, cell,
              seconds, arrays: [[name, dtype, length]...]}
                positions  uint16 x 3 a point: its place within the box, 0-65535 along each axis
                normals    int8 x 3 a point: which way its surface faces, x 127
                sky        uint8 a point: how much of an open sky's light reaches it, 255 for level ground in the open
                lit        one bit a point for each direction, a direction's bits together (points 0-7 in the first
                           byte, lowest bit first), directions in order of height then bearing: az * alt rows of
                           ceil(count / 8) bytes
              Points are in an order that keeps neighbours together (so the bits compress, and the file is kept
              gzipped as sun.bin.gz).

A mesh's bake is made from the lightest copy of it the viewer has (glbpack's preview, else its full copy, else the
mesh itself), less the stray pieces its cleanup hides, and kept beside those copies (packed/, which backups leave out
as they do the copies): the file, and sun.json saying what it was made from (KEY), so that it's made again when that
changes. However big the mesh, POINTS points are baked at most, so a big one costs what a small one does, and its
shadows are only coarser (a cell is the square root of its area over POINTS: 3 cm for a boulder, more for a long wall).

    python3 sunbake.py MESH_DIR FILENAME      (the server's: "progress 0.25" lines, then the record as JSON)
    python3 sunbake.py MESH.glb --out OUT.bin.gz [--points N]
"""
from __future__ import annotations

import gzip
import json
import math
import os
import time
from pathlib import Path

VERSION = 1
MAGIC = b"BMSUN1\n"
FILE = "sun.bin.gz"
RECORD = "sun.json"
DIR = "packed"            # glbpack.DIR, where a mesh's are kept
AZ, ALT = 60, 15          # bearings 6 degrees apart from 0, heights 6 apart from 3 to 87: the sun crosses a step in 24 min
POINTS = 100_000          # the most points baked: a bigger mesh's are thinned to this many (its shadows still cast by all of it)
SAMPLES = 8               # surface samples a cell, of the surface facing the sun
MOST_SAMPLES = 6_000_000
FACING = 0.035            # a surface within 2 degrees of edge-on to the sun isn't lit by it
MARGIN = 1.5              # cells of depth within which nothing counts as nearer the sun, square-on


def grid() -> tuple[list[float], list[float]]:
    """The sky's bearings and heights, in degrees."""
    return [k * 360.0 / AZ for k in range(AZ)], [(j + 0.5) * 90.0 / ALT for j in range(ALT)]


def _normals(V, F):
    """Each vertex's normal: its faces' normals, weighted by their areas."""
    import numpy as np
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V, dtype=np.float64)
    for k in range(3):
        np.add.at(N, F[:, k], n)
    length = np.linalg.norm(N, axis=1)
    return (N / np.maximum(length, 1e-20)[:, None]).astype(np.float32), 0.5 * np.linalg.norm(n, axis=1)


def _order(P, lo, size):
    """An order of points that keeps neighbours together: along a Morton curve through a 1024-cell grid."""
    import numpy as np
    q = np.clip(((P - lo) / size * 1023).astype(np.uint32), 0, 1023)

    def spread(v):
        v = (v | (v << 16)) & 0x030000FF
        v = (v | (v << 8)) & 0x0300F00F
        v = (v | (v << 4)) & 0x030C30C3
        return (v | (v << 2)) & 0x09249249
    return np.argsort(spread(q[:, 0]) | (spread(q[:, 1]) << 1) | (spread(q[:, 2]) << 2), kind="stable")


def _nearest(size: int, torch_too: bool = True):
    """A function giving, for cells' indices and depths, each cell's greatest depth (-inf where empty), as an array."""
    import numpy as np
    try:
        if not torch_too:
            raise ImportError
        import torch

        def nearest(cells, depths):
            out = torch.full((size,), -float("inf"), dtype=torch.float32)
            out.scatter_reduce_(0, torch.from_numpy(cells), torch.from_numpy(depths), "amax")
            return out.numpy()
    except ImportError:
        def nearest(cells, depths):
            out = np.full(size, -np.inf, np.float32)
            order = np.argsort(depths, kind="stable")
            out[cells[order]] = depths[order]       # of several written to one cell, the last stays: the greatest
            return out
    return nearest


def bake(V, F, points: int = POINTS, progress=lambda done, of: None, seed: int = 0, torch_too: bool = True) -> dict:
    """Which of the sky's directions each point of a mesh's surface sees.

    Args:
        V, F: its vertices (n x 3, +Y up, bearing 0 along -Z) and triangles (m x 3 indices).
        points: the most points to bake: with more vertices than this, every so-manyth is.
        progress: called with how many of the directions are done, and how many there are.

    Returns:
        {positions (p x 3 float32), normals (p x 3), sky (p, 0-1), lit (az * alt x p bool), cell, lo, size, seconds}.
    """
    import numpy as np
    t0 = time.time()
    V = np.asarray(V, np.float32)
    F = np.asarray(F, np.int64)
    used = np.unique(F)
    N, areas = _normals(V, F)
    lo, hi = V[used].min(0), V[used].max(0)
    size = np.maximum(hi - lo, 1e-9)
    keep = used if len(used) <= points else used[np.linspace(0, len(used) - 1, points).astype(np.int64)]
    keep = keep[_order(V[keep], lo, size)]
    P, PN = V[keep], N[keep]
    area = float(areas.sum())
    cell = float(np.sqrt(area / max(len(P), 1)))        # about the distance between baked points
    cell = max(cell, float(np.linalg.norm(size)) / 1500)

    # points all over the surface, for what's in the way: so many a triangle by its area, at random within it
    rng = np.random.default_rng(seed)
    want = min(MOST_SAMPLES, int(SAMPLES * area / cell ** 2) + 1)
    counts = rng.poisson(areas * (want / max(area, 1e-20)))
    tri = np.repeat(np.arange(len(F)), counts)
    r1, r2 = np.sqrt(rng.random(len(tri), dtype=np.float32)), rng.random(len(tri), dtype=np.float32)
    S = ((1 - r1)[:, None] * V[F[tri, 0]] + (r1 * (1 - r2))[:, None] * V[F[tri, 1]] + (r1 * r2)[:, None] * V[F[tri, 2]]).astype(np.float32)
    S = np.concatenate([S, V[used]])

    az, alt = grid()
    lit = np.zeros((AZ * ALT, len(P)), bool)
    half = float(np.linalg.norm(size)) / 2 + 2 * cell
    middle = (lo + hi) / 2
    S0, P0 = S - middle, P - middle
    W = int(np.ceil(2 * half / cell)) + 1
    nearest_in = _nearest(W * W, torch_too)
    S0, P0 = (S0 / cell).astype(np.float32), (P0 / cell).astype(np.float32)        # in cells from here on
    half /= cell
    for k, a in enumerate(az):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))       # (plain floats: numpy's own would turn float32 arrays to float64)
        toward, across = np.array([sa, 0.0, -ca], np.float32), np.array([ca, 0.0, sa], np.float32)
        sx, su, sy = S0 @ toward, S0 @ across, S0[:, 1]
        px, pu, py = P0 @ toward, P0 @ across, P0[:, 1]
        scol = (su + half).astype(np.int64)
        pcol = (pu + half).astype(np.int64)
        nx, ny = PN @ toward, PN[:, 1]
        for j, h in enumerate(alt):
            ch, sh = math.cos(math.radians(h)), math.sin(math.radians(h))
            depth = nearest_in(scol + W * (sy * ch - sx * sh + half).astype(np.int64), sx * ch + sy * sh)
            facing = nx * ch + ny * sh
            glancing = np.sqrt(np.maximum(1 - facing * facing, 0)) / np.maximum(facing, FACING)
            nearest = depth[pcol + W * (py * ch - px * sh + half).astype(np.int64)]
            lit[j * AZ + k] = (facing > FACING) & (nearest <= px * ch + py * sh + MARGIN + glancing)
        progress((k + 1) * ALT, AZ * ALT)

    # an open sky's light on each point: every direction it sees, by how squarely it's faced and how much sky it stands for
    sky = np.zeros(len(P), np.float32)
    whole = 0.0
    for j, h in enumerate(alt):
        ch, sh = math.cos(math.radians(h)), math.sin(math.radians(h))
        whole += AZ * ch * sh
        for k, a in enumerate(az):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            sky += lit[j * AZ + k] * np.maximum(PN @ np.array([sa * ch, sh, -ca * ch], np.float32), 0) * ch
    return {"positions": P, "normals": PN, "sky": np.minimum(sky / whole, 1.0), "lit": lit, "cell": cell,
            "lo": lo, "size": size, "seconds": round(time.time() - t0, 1)}


def pack(baked: dict) -> bytes:
    """A bake as sun.bin's bytes (not yet gzipped)."""
    import numpy as np
    az, alt = grid()
    n = len(baked["positions"])
    arrays = [("positions", np.round((baked["positions"] - baked["lo"]) / baked["size"] * 65535).astype("<u2")),
              ("normals", np.round(baked["normals"] * 127).astype("i1")),
              ("sky", np.round(baked["sky"] * 255).astype("u1")),
              ("lit", np.packbits(baked["lit"], axis=1, bitorder="little"))]
    head = {"version": VERSION, "count": n, "az": az, "alt": alt, "lo": [float(v) for v in baked["lo"]],
            "size": [float(v) for v in baked["size"]], "cell": baked["cell"], "seconds": baked["seconds"],
            "arrays": [[name, a.dtype.str.lstrip("<|"), int(a.size)] for name, a in arrays]}
    return MAGIC + json.dumps(head).encode() + b"\n" + b"".join(a.tobytes() for _, a in arrays)


def unpack(data: bytes) -> dict:
    """sun.bin's bytes back as a bake's arrays (positions as kept: to a 65535th of the box), with its header."""
    import numpy as np
    if not data.startswith(MAGIC):
        raise ValueError("not a sun bake")
    end = data.index(b"\n", len(MAGIC))
    head = json.loads(data[len(MAGIC):end])
    out, at = {"head": head}, end + 1
    for name, dtype, length in head["arrays"]:
        a = np.frombuffer(data, np.dtype(dtype).newbyteorder("<"), length, at)
        at += a.nbytes
        out[name] = a
    n = head["count"]
    out["positions"] = out["positions"].reshape(n, 3) / 65535.0 * np.array(head["size"]) + np.array(head["lo"])
    out["normals"] = out["normals"].reshape(n, 3) / 127.0
    out["sky"] = out["sky"] / 255.0
    out["lit"] = np.unpackbits(out["lit"].reshape(len(head["az"]) * len(head["alt"]), -1), axis=1, count=n, bitorder="little").astype(bool)
    return out


def source(mesh_dir: Path, filename: str) -> dict:
    """What a mesh's bake is made from: {src (its GLB), lod ("preview", "full", or None for the GLB itself), copy (the
    file read), key (what the bake is of: made again when this changes)}, or {why} if it can't be made."""
    import glbpack
    import meshclean
    src = mesh_dir / filename
    if src.suffix.lower() != ".glb" or not src.is_file():
        return {"why": "its mesh isn't here to work from"}
    for lod in ("preview", "full"):
        copy = glbpack.path(src, lod)
        if copy:
            break
    else:
        lod, copy = None, src
    try:
        cleaned = (mesh_dir / meshclean.JSON_FILE).stat().st_mtime_ns
    except OSError:
        cleaned = 0
    return {"src": src, "lod": lod, "copy": copy, "key": [VERSION, lod or "", *glbpack.stamp(copy), cleaned]}


def record(mesh_dir: Path) -> dict | None:
    """What a mesh's kept bake was made from and when ({key, made, points, seconds, bytes}), if it has one."""
    try:
        rec = json.loads((mesh_dir / DIR / RECORD).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return rec if (mesh_dir / DIR / FILE).is_file() else None


def _hidden(mesh_dir: Path, found: dict, faces: int):
    """Which of the faces read are of stray pieces its cleanup hides (a bool each), or None if none are."""
    import numpy as np
    import glbpack
    import meshclean
    rec = meshclean.load(mesh_dir)
    labels = mesh_dir / meshclean.FACES_FILE
    if not rec or rec.get("deleted") or not rec.get("removed") or not labels.is_file():
        return None
    data = glbpack.labels(found["src"], found["lod"], labels, rec["label_bytes"]) if found["lod"] else labels.read_bytes()
    if data is None or len(data) != faces * rec["label_bytes"]:
        return None
    return np.isin(np.frombuffer(data, {2: "<u2", 4: "<u4"}[rec["label_bytes"]]), rec["removed"])


def make(mesh_dir: Path, filename: str, points: int = POINTS, progress=lambda done, of: None) -> dict:
    """Bake a mesh and keep it (packed/sun.bin.gz and sun.json); its record. Raises ValueError if it can't be."""
    import numpy as np
    import glbpack
    import meshclean
    found = source(mesh_dir, filename)
    if "why" in found:
        raise ValueError(found["why"])
    if found["lod"]:
        V, F = glbpack.decoded(found["copy"])
    else:
        V, F = meshclean._geometry(*meshclean._read_glb(found["copy"]))[:2]
    F = np.asarray(F, np.int64).reshape(-1, 3)
    hidden = _hidden(mesh_dir, found, len(F))
    if hidden is not None and not hidden.all():
        F = F[~hidden]
    if not len(F):
        raise ValueError("its mesh has no faces")
    baked = bake(V, F, points, progress)
    (mesh_dir / DIR).mkdir(exist_ok=True)
    size = save(mesh_dir / DIR / FILE, baked)
    rec = {"key": found["key"], "made": time.time_ns() // 1_000_000, "points": len(baked["positions"]), "faces": len(F),
           "cell": baked["cell"], "seconds": baked["seconds"], "bytes": size}
    tmp = mesh_dir / DIR / (RECORD + ".partial")
    tmp.write_text(json.dumps(rec))
    os.replace(tmp, mesh_dir / DIR / RECORD)
    return rec


def run(mesh_dir: Path, filename: str, progress=lambda frac: None, most_seconds: float = 1200) -> dict:
    """make(), in a process of its own at the lowest CPU priority (its memory and torch are gone with it, and the
    caller's other threads aren't held up); its record. Raises RuntimeError with why if it fails or takes too long."""
    import subprocess
    import sys
    import threading
    proc = subprocess.Popen(["nice", "-n", "19", sys.executable, str(Path(__file__).resolve()), str(mesh_dir), filename],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    stop = threading.Timer(most_seconds, proc.kill)
    stop.start()
    last = ""
    try:
        for line in proc.stdout:
            if line.startswith("progress "):
                progress(float(line.split()[1]))
            elif line.strip():
                last = line.strip()
        code = proc.wait()
    finally:
        stop.cancel()
    if code:
        raise RuntimeError(last[-300:] or f"it stopped with {code}")
    return json.loads(last)


def save(path: Path, baked: dict) -> int:
    """Write a bake where the viewer fetches it, gzipped; its size in bytes."""
    tmp = path.with_name(path.name + ".partial")
    with gzip.GzipFile(tmp, "wb", compresslevel=6, mtime=0) as f:
        f.write(pack(baked))
    tmp.replace(path)
    return path.stat().st_size


def sun_at(lat: float, lng: float, t: float) -> tuple[float, float]:
    """Where the sun is from a place at a time (Unix seconds): its compass bearing and its height above the horizon,
    in degrees, to about a tenth of one (the short formulas; no refraction). The viewer's sun.js has the same."""
    day = t / 86400.0 + 2440587.5 - 2451545.0        # days from noon on January 1, 2000
    mean = math.radians((357.5291 + 0.98560028 * day) % 360)
    centre = 1.9148 * math.sin(mean) + 0.02 * math.sin(2 * mean) + 0.0003 * math.sin(3 * mean)
    along = math.radians((math.degrees(mean) + centre + 180 + 102.9372) % 360)       # its place along the ecliptic
    tilt = math.radians(23.4397)
    dec = math.asin(math.sin(along) * math.sin(tilt))
    ra = math.atan2(math.sin(along) * math.cos(tilt), math.cos(along))
    hour = math.radians((280.16 + 360.9856235 * day) % 360 + lng) - ra
    la = math.radians(lat)
    up = math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(hour))
    bearing = math.atan2(math.sin(hour), math.cos(hour) * math.sin(la) - math.tan(dec) * math.cos(la)) + math.pi
    return math.degrees(bearing) % 360, math.degrees(up)


def lookup(baked: dict, bearing: float, height: float):
    """How much of the sun each point gets with it at a bearing (in the mesh's frame) and height, 0-1: between the four
    directions of the grid around it; nothing with the sun below the horizon."""
    import numpy as np
    n = baked["lit"].shape[1]
    if height <= 0:
        return np.zeros(n, np.float32)
    a = (bearing % 360) / (360.0 / AZ)
    k0, fa = int(a) % AZ, a - int(a)
    h = min(max(height / (90.0 / ALT) - 0.5, 0.0), ALT - 1.0)
    j0 = min(int(h), ALT - 2) if ALT > 1 else 0
    fh = h - j0
    out = np.zeros(n, np.float32)
    for j, wj in ((j0, 1 - fh), (j0 + 1, fh)):
        for k, wk in ((k0, 1 - fa), ((k0 + 1) % AZ, fa)):
            out += wj * wk * baked["lit"][j * AZ + k]
    return out


if __name__ == "__main__":
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="Bake where the sun reaches on a mesh (+Y up): a mesh's folder and its GLB's name, "
                                             "kept beside its copies; or any GLB, with --out.")
    ap.add_argument("mesh", help="a mesh's folder, or with --out a GLB")
    ap.add_argument("filename", nargs="?", help="its GLB's name in the folder")
    ap.add_argument("--out", help="where to write a lone GLB's bake (sun.bin.gz)")
    ap.add_argument("--points", type=int, default=POINTS)
    args = ap.parse_args()
    if args.out:
        import meshclean
        V, F = meshclean._geometry(*meshclean._read_glb(Path(args.mesh)))[:2]
        done = bake(V, F, args.points, lambda d, of: print(f"\r{d}/{of}", end="", file=sys.stderr))
        print(f"\n{len(done['positions'])} points in {done['seconds']} s, {save(Path(args.out), done)} bytes", file=sys.stderr)
    elif args.filename:
        try:
            print(json.dumps(make(Path(args.mesh), args.filename, args.points, lambda d, of: print(f"progress {d / of:.3f}", flush=True))))
        except ValueError as e:
            sys.exit(f"sun: {e}")
    else:
        ap.error("a mesh's folder needs its GLB's name; a lone GLB needs --out")
