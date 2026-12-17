"""Detail meshes of a beta set's holds, for printed replicas: each hold's region meshed from its close-ups at the
photos' full resolution, its accuracy measured, tied to the rock's mesh and checked, and a solid to print.

A hold is {id, p, r_m} (betasets.json's, or a capture record's detail.holds): p in the rock mesh's frame (the state's
model's), r_m the region's radius in metres (default 0.075, 0.03 to 0.15). For each:

  photos     the state's registered photos that see p in frame, from near enough and square enough to it
  dense      OpenMVS on those photos alone at resolution level 0 (full size), the cloud kept to 1.5 r about p
  mesh       ReconstructMesh, no decimation, cut to the sphere of radius r about p
  accuracy   split_half_mm: the median distance between two meshes made from disjoint halves of the photos;
             reprojection: the sparse model's error for those photos
  tie        point-to-plane ICP of the detail surface against the rock mesh: the rigid correction it would want and
             the RMS left (tie_rms_mm); a region whose correction or RMS is too large is "untied" and not shipped
  scale      metres a unit from the capture's fit (the phone's tracking, about 2%), and from a bank card where a
             close-up has one (card.py), whichever is surer
  solid      the cut mesh closed into a watertight solid with a flat base, in millimetres, for a printer: STL and 3MF

    holddetail.py solid <mesh.ply> <p x,y,z> <r units> <mm a unit> <out stem>    the printable solid alone
    (run() does the rest on a machine, from a mesh's kept reconstruction: it needs pycolmap and OpenMVS; the
    experiment's core.py detail step is the same on its own states)

Writes details/<hold id>.ply (metres, in the mesh's frame), .stl and .3mf (millimetres), and details.json
{v, holds: [{id, p, r_m, faces, gsd_mm, views, tie_rms_mm, split_half_mm, scale, scale_err, scale_from, status, why}]}.
"""
from __future__ import annotations

import json
import math
import sys
import time
import zipfile
from pathlib import Path

import numpy as np

VERSION = 1
MIRROR_PHOTOS = False   # a mirrored board's hold meshed with its mirror image's photos too, flipped (add_mirrored()):
                        # off, as on the TB1 (Dec 11) it changed a hold's mesh by under 2% where used at all, and pooling the
                        # two holds' models in the library (holdlib) does what it would
try:        # the server's own limits on a hold's reach (beta.py)
    import beta as _beta
    R_DEFAULT, R_MIN, R_MAX = _beta.HOLD_R_M, _beta.HOLD_R_LEAST, _beta.HOLD_R_MOST
except Exception:       # where beta.py can't be imported: the same numbers
    R_DEFAULT, R_MIN, R_MAX = 0.075, 0.03, 0.15
MAX_TIE_SHIFT_MM, MAX_TIE_TURN_DEG, MAX_TIE_RMS_MM = 5.0, 2.0, 6.0
TRACKING_SCALE_ERR = 0.02           # the phone's tracking's scale floor (the coordinator's 2%)
TIE_POINTS = 20000      # of a detail mesh's vertices, at most, laid on the rock mesh to check it (tie_check())


def radius(hold: dict) -> float:
    return float(min(max(hold.get("r_m") or R_DEFAULT, R_MIN), R_MAX))


# ---------------------------------------------------------------- near neighbours, without scipy

class Grid:
    """Points hashed into cubes of side `cell`, for the nearest of them to a query (within a cube's reach)."""

    def __init__(self, P: np.ndarray, cell: float):
        self.P, self.cell = P, cell
        keys = np.floor(P / cell).astype(np.int64)
        self.cells: dict = {}
        for i, k in enumerate(map(tuple, keys)):
            self.cells.setdefault(k, []).append(i)

    def nearest(self, Q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Each query's nearest point (index, -1 if none within the next cube) and distance."""
        idx, dist = np.full(len(Q), -1), np.full(len(Q), np.inf)
        for j, q in enumerate(Q):
            k = np.floor(q / self.cell).astype(np.int64)
            cand = [i for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                    for i in self.cells.get((k[0] + dx, k[1] + dy, k[2] + dz), ())]
            if cand:
                d = np.linalg.norm(self.P[cand] - q, axis=1)
                m = int(np.argmin(d))
                idx[j], dist[j] = cand[m], d[m]
        return idx, dist


def vertex_normals(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    n = np.zeros_like(V)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    for k in range(3):
        np.add.at(n, F[:, k], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


# ---------------------------------------------------------------- cutting, comparing, tying

def cut(V: np.ndarray, F: np.ndarray, p, r: float) -> tuple[np.ndarray, np.ndarray]:
    """The faces whose three corners lie within r of p, with their vertices renumbered."""
    inside = np.linalg.norm(V - np.asarray(p, float), axis=1) <= r
    keep = inside[F].all(axis=1)
    used, back = np.unique(F[keep], return_inverse=True)
    return V[used], back.reshape(-1, 3)


def surface_distance(A: np.ndarray, V: np.ndarray, F: np.ndarray, reach: float) -> np.ndarray:
    """Each point of A's distance from mesh (V, F), along the nearest vertex's normal (point to plane), NaN where no
    vertex is within reach."""
    g = Grid(V, reach)
    i, _ = g.nearest(A)
    N = vertex_normals(V, F)
    out = np.full(len(A), np.nan)
    ok = i >= 0
    out[ok] = np.einsum("ij,ij->i", A[ok] - V[i[ok]], N[i[ok]])
    return out


def split_half(Va, Fa, Vb, Fb, reach: float) -> float:
    """The median distance between two meshes of a region (each from half its photos), both ways."""
    d = np.concatenate([surface_distance(Va, Vb, Fb, reach), surface_distance(Vb, Va, Fa, reach)])
    d = np.abs(d[np.isfinite(d)])
    return float(np.median(d)) if len(d) else float("nan")


def icp_point_to_plane(A: np.ndarray, V: np.ndarray, F: np.ndarray, reach: float, rounds: int = 10):
    """The small rigid motion laying points A onto mesh (V, F), point to plane, linearised: (R, t, rms before, rms
    after, points used). Used to check a detail region against the rock mesh, not to move it."""
    N = vertex_normals(V, F)
    g = Grid(V, reach)
    R, t = np.eye(3), np.zeros(3)
    rms0 = None
    used = 0
    for _ in range(rounds):
        X = A @ R.T + t
        i, _ = g.nearest(X)
        ok = i >= 0
        if ok.sum() < 6:
            break
        x, q, n = X[ok], V[i[ok]], N[i[ok]]
        r = np.einsum("ij,ij->i", x - q, n)
        keep = np.abs(r) <= max(3 * 1.4826 * np.median(np.abs(r)), 1e-12)
        x, n, r = x[keep], n[keep], r[keep]
        used = len(r)
        if rms0 is None:
            rms0 = float(np.sqrt(np.mean(r ** 2)))
        J = np.c_[np.cross(x, n), n]
        delta = np.linalg.lstsq(J, -r, rcond=None)[0]
        w, dt = delta[:3], delta[3:]
        a = float(np.linalg.norm(w))
        if a > 1e-12:
            k = w / a
            Kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
            dR = np.eye(3) + math.sin(a) * Kx + (1 - math.cos(a)) * Kx @ Kx
        else:
            dR = np.eye(3)
        R, t = dR @ R, dR @ t + dt
        if a < 1e-7 and np.linalg.norm(dt) < 1e-9:
            break
    X = A @ R.T + t
    i, _ = g.nearest(X)
    ok = i >= 0
    r = np.einsum("ij,ij->i", X[ok] - V[i[ok]], N[i[ok]]) if ok.any() else np.array([np.nan])
    r = r[np.abs(r) <= max(3 * 1.4826 * np.median(np.abs(r)), 1e-12)]
    return R, t, rms0, float(np.sqrt(np.mean(r ** 2))), used


def tie_check(R, t, rms_after: float, centre, mm: float) -> tuple[str, str]:
    """Whether a region is tied to the rock mesh well enough to ship: the correction ICP wanted (its shift at the
    region's middle and its turn) and what it left, against MAX_TIE_*."""
    shift_mm = float(np.linalg.norm(R @ np.asarray(centre) + t - np.asarray(centre))) * mm
    turn = math.degrees(math.acos(np.clip((np.trace(R) - 1) / 2, -1, 1)))
    if shift_mm > MAX_TIE_SHIFT_MM or turn > MAX_TIE_TURN_DEG:
        return "untied", f"against the rock mesh it would want moving {shift_mm:.1f} mm and turning {turn:.1f} deg"
    if rms_after * mm > MAX_TIE_RMS_MM:
        return "untied", f"it lies {rms_after * mm:.1f} mm (RMS) off the rock mesh"
    return "tied", f"{shift_mm:.1f} mm, {turn:.2f} deg off the rock mesh; {rms_after * mm:.1f} mm RMS"


# ---------------------------------------------------------------- the printable solid

def boundary_loops(F: np.ndarray) -> list[list[int]]:
    """The mesh's open edges chained into loops of vertex indices."""
    count = {}
    for tri in F:
        for i in range(3):
            a, b = tri[i], tri[(i + 1) % 3]
            count[(a, b)] = count.get((a, b), 0) + 1
    nxt = {a: b for (a, b) in count if (b, a) not in count}
    loops, seen = [], set()
    for start in list(nxt):
        if start in seen:
            continue
        loop, v = [], start
        while v in nxt and v not in seen:
            seen.add(v)
            loop.append(v)
            v = nxt[v]
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def solid(V: np.ndarray, F: np.ndarray, base_mm: float = 3.0, mm: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """A cut surface closed into a solid with a flat base: the surface, walls from its outer boundary down to a plane
    across its mean normal base_mm beyond its lowest point, and that plane filled. In millimetres (mm a unit).
    Holes inside the surface other than its outer boundary are closed with fans, flat."""
    V = np.asarray(V, float) * mm
    F = np.asarray(F, np.int64)
    n = vertex_normals(V, F).mean(axis=0)
    n /= np.linalg.norm(n)
    loops = sorted(boundary_loops(F), key=len, reverse=True)
    if not loops:
        return V, F
    outer, holes = loops[0], loops[1:]
    depth = float((V @ n).min()) - base_mm
    W = list(V)
    out_f = [list(f) for f in F]
    base_idx = []
    for v in outer:     # each boundary vertex dropped onto the base plane
        x = V[v]
        W.append(x - n * (x @ n - depth))
        base_idx.append(len(W) - 1)
    m = len(outer)
    for i in range(m):      # walls; the surface's boundary runs one way round, the walls go the other
        a, b = outer[i], outer[(i + 1) % m]
        a2, b2 = base_idx[i], base_idx[(i + 1) % m]
        out_f += [[b, a, a2], [b, a2, b2]]
    centre = np.mean([W[i] for i in base_idx], axis=0)
    W.append(centre)
    c = len(W) - 1
    for i in range(m):      # the base: a fan from its middle, facing out (down)
        out_f.append([base_idx[i], c, base_idx[(i + 1) % m]])
    for loop in holes:      # holes inside the surface: a fan each
        W.append(np.mean(V[loop], axis=0))
        h = len(W) - 1
        for i in range(len(loop)):
            out_f.append([loop[(i + 1) % len(loop)], loop[i], h])
    return np.array(W), np.array(out_f, np.int64)


def is_watertight(F: np.ndarray) -> bool:
    """Every edge in exactly two faces, once each way."""
    count = {}
    for tri in F:
        for i in range(3):
            e = (int(tri[i]), int(tri[(i + 1) % 3]))
            count[e] = count.get(e, 0) + 1
    return all(c == 1 and count.get((b, a)) == 1 for (a, b), c in count.items())


def write_stl(path: Path, V: np.ndarray, F: np.ndarray) -> None:
    import struct
    with open(path, "wb") as f:
        f.write(b"bouldermesh holddetail.py, millimetres".ljust(80, b" "))
        f.write(struct.pack("<I", len(F)))
        for tri in F:
            a, b, c = V[tri]
            nrm = np.cross(b - a, c - a)
            nrm = nrm / (np.linalg.norm(nrm) or 1)
            f.write(struct.pack("<12fH", *nrm, *a, *b, *c, 0))


def write_3mf(path: Path, V: np.ndarray, F: np.ndarray, name: str) -> None:
    """A 3MF (a zip of the core spec's XML): units declared as millimetres, one object, single colour."""
    verts = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in V)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F)
    model = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             f'<metadata name="Title">{name}</metadata><resources><object id="1" type="model"><mesh>'
             f'<vertices>{verts}</vertices><triangles>{tris}</triangles></mesh></object></resources>'
             '<build><item objectid="1"/></build></model>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", model)


def write_ply(path: Path, V: np.ndarray, F: np.ndarray) -> None:
    import textureagain
    textureagain.write_ply(path, V, F)


def printable(V, F, p, r: float, mm: float, stem: Path, base_mm: float = 3.0) -> dict:
    """A region's surface cut to radius r about p, closed into a solid in millimetres, as stem.stl and stem.3mf; and
    the surface itself in metres as stem.ply (mm / 1000 a unit)."""
    Vc, Fc = cut(V, F, p, r)
    write_ply(stem.with_suffix(".ply"), (Vc - np.asarray(p, float)) * mm / 1000 + np.asarray(p, float) * mm / 1000, Fc)
    S, T = solid(Vc - np.asarray(p, float), Fc, base_mm=base_mm, mm=mm)
    write_stl(stem.with_suffix(".stl"), S, T)
    write_3mf(stem.with_suffix(".3mf"), S, T, stem.name)
    return {"faces": int(len(Fc)), "solid_faces": int(len(T)), "watertight": is_watertight(T)}



# ---------------------------------------------------------------- the pass, on a machine

NEAR_M = 2.0            # a photo is a hold's if it sees the hold in frame from this near, at most
NEAR_FAR_M = 6.0        # and, for a hold no photo is that near to (a rock's own photos, no close-ups), this
LEAST_PHOTOS = 3
MOST_PHOTOS = 40        # the nearest, most different in direction first: a dense cloud's time grows with them
APART_DEG = 20          # photos looking from within this of each other count as one view


def photos_of(rec, p, mpu: float, skip=()) -> tuple[list[str], int, float | None]:
    """The placed photos (a pycolmap Reconstruction's) that see point p in frame, near enough: within NEAR_M, else
    NEAR_FAR_M where none is; at most MOST_PHOTOS, nearest first but a new view before another of one already had.
    (names, views, the nearest's mm a pixel there)."""
    found = []
    for i in rec.reg_image_ids():
        im = rec.image(i)
        if im.name in skip:
            continue
        cam = rec.camera(im.camera_id)
        T = im.cam_from_world()
        x = T.rotation.matrix() @ p + T.translation
        if x[2] <= 0:
            continue
        u, v = cam.img_from_cam(x)[:2] if hasattr(cam, "img_from_cam") else (cam.mean_focal_length() * x[0] / x[2] + cam.principal_point_x,
                                                                             cam.mean_focal_length() * x[1] / x[2] + cam.principal_point_y)
        if not (0 <= u < cam.width and 0 <= v < cam.height):
            continue
        dist = float(np.linalg.norm(x)) * mpu
        c = np.asarray(im.projection_center())
        found.append((dist, im.name, (c - p) / (np.linalg.norm(c - p) or 1), dist / cam.mean_focal_length() * 1000))
    found.sort(key=lambda f: f[0])
    near = [f for f in found if f[0] <= NEAR_M] or [f for f in found if f[0] <= NEAR_FAR_M]
    kept, views, others = [], [], []
    for f in near:
        (kept if all(float(f[2] @ d) < math.cos(math.radians(APART_DEG)) for d in views) else others).append(f)
        if kept and kept[-1] is f:
            views.append(f[2])
    chosen = (kept + others)[:MOST_PHOTOS]
    return [f[1] for f in chosen], len(views), (round(min(f[3] for f in chosen), 3) if chosen else None)


# ---------------------------------------------------------------- a mirrored board's other side, as more views

MIRROR_MOST = 24        # photos of the hold across a mirrored board's middle added, mirrored, as views of this one
MIRROR_RMS_MM = 3.0     # what's left between the two, laid on each other (mirror_fit()), for its photos to be used
MIRROR_ON = 0.7         # and the share of the other's surface that has to be within that of this one's
MIRROR_MOVE_MM = 30.0   # and how far the fit may move it from where the board's middle puts it (their places, from the
                        # look over, may each be a centimetre or two off a hold seen in part)
PROUD_MM = 3.0          # a hold's surface stands out this far from the wall round it, for mirror_fit()


def _proud(A: np.ndarray, mpu: float) -> np.ndarray:
    """Which of points A round a hold stand out from the wall there (PROUD_MM): the wall's plane fitted to them, then
    again to those nearest it, so that the hold doesn't tilt it."""
    keep = np.ones(len(A), bool)
    for _ in range(4):
        c = A[keep].mean(axis=0)
        n = np.linalg.svd(A[keep] - c, full_matrices=False)[2][2]
        off = np.abs((A - c) @ n)
        keep = off <= np.quantile(off, 0.6)
    return off > PROUD_MM / 1000 / mpu


def mirror_fit(T0: np.ndarray, rock: tuple, p, q, r: float, mpu: float) -> tuple[np.ndarray | None, str]:
    """The reflection laying the hold across a mirrored board's middle (about q) onto this one (about p), closed in on
    from T0 (the board's middle's, slid to put q on p) by ICP of the rock mesh round them: that hold's own surface
    (what stands out from the wall, _proud()) laid on this one's place, so that the wall's plane can't slide it off
    along the wall. (The 4x4, mesh units; None if they don't lie on each other closely enough: MIRROR_RMS_MM,
    MIRROR_ON, MIRROR_MOVE_MM), and what was found."""
    Vr, Fr = rock
    q, p = np.asarray(q, float), np.asarray(p, float)
    rng = np.random.default_rng(0)
    A = Vr[np.linalg.norm(Vr - q, axis=1) <= r * 1.2]
    if len(A) > 20000:
        A = A[rng.choice(len(A), 20000, replace=False)]
    near = np.linalg.norm(Vr - p, axis=1) <= r * 1.5
    if len(A) < 30 or near.sum() < 30:
        return None, "too little of the mesh round them"
    A = A[_proud(A, mpu)]
    if len(A) < 30:
        return None, "no hold stands out from the wall there"
    if len(A) > 3000:       # enough to lay one on the other; ICP here goes a point at a time
        A = A[rng.choice(len(A), 3000, replace=False)]
    used = np.unique(Fr[near[Fr].all(axis=1)])
    remap = np.full(len(Vr), -1)
    remap[used] = np.arange(len(used))
    V, F = Vr[used], remap[Fr[near[Fr].all(axis=1)]]
    T = np.array(T0, float)
    X = A @ T[:3, :3].T + T[:3, 3]
    rms = float("nan")
    for reach in (0.02 / mpu, 0.006 / mpu, 0.003 / mpu):
        R, t, _, rms, used_n = icp_point_to_plane(X, V, F, reach, rounds=15)
        if used_n < 30:
            return None, "the two didn't meet"
        T = np.r_[np.c_[R, t], [[0, 0, 0, 1]]] @ T
        X = A @ T[:3, :3].T + T[:3, 3]
    moved = float(np.linalg.norm(T[:3, :3] @ q + T[:3, 3] - (np.asarray(T0)[:3, :3] @ q + np.asarray(T0)[:3, 3]))) * mpu * 1000
    d = np.abs(surface_distance(X, V, F, 0.006 / mpu)) * mpu * 1000
    on = float(np.mean(np.nan_to_num(d, nan=1e9) <= MIRROR_RMS_MM))
    said = f"{rms * mpu * 1000:.1f} mm RMS apart, {on:.0%} of the hold within {MIRROR_RMS_MM:g} mm of the other, moved {moved:.0f} mm"
    if rms * mpu * 1000 > MIRROR_RMS_MM or moved > MIRROR_MOVE_MM or on < MIRROR_ON:
        return None, said
    return T, said


def _quat(R: np.ndarray) -> list[float]:
    """A rotation matrix's quaternion (w, x, y, z), as COLMAP's text model has them (Shepperd's: from the largest of
    the four, so a half turn is right too)."""
    tr = float(np.trace(R))
    k = int(np.argmax([tr, R[0, 0], R[1, 1], R[2, 2]]))
    if k == 0:
        s = math.sqrt(1 + tr) * 2
        q = [s / 4, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s]
    elif k == 1:
        s = math.sqrt(1 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [(R[2, 1] - R[1, 2]) / s, s / 4, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s]
    elif k == 2:
        s = math.sqrt(1 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, s / 4, (R[1, 2] + R[2, 1]) / s]
    else:
        s = math.sqrt(1 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, s / 4]
    return [float(x) for x in q]


def _rot(qw, qx, qy, qz) -> np.ndarray:
    return np.array([[1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                     [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                     [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])


def read_text_model(d: Path) -> tuple[dict, dict, dict]:
    """A COLMAP text model's cameras {id: [model, w, h, params]}, images {id: {q, t, cam, name, xy [n, 2], ids [n]}}
    and points {id: {xyz, rgb, err, track [(image, point2D)]}}."""
    cams, ims, pts = {}, {}, {}
    for line in (d / "cameras.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            f = line.split()
            cams[int(f[0])] = [f[1], int(f[2]), int(f[3]), [float(x) for x in f[4:]]]
    lines = [x for x in (d / "images.txt").read_text().splitlines() if not x.startswith("#")]
    for head, obs in zip(lines[0::2], lines[1::2]):
        f = head.split()
        o = obs.split()
        ims[int(f[0])] = {"q": [float(x) for x in f[1:5]], "t": np.array([float(x) for x in f[5:8]]), "cam": int(f[8]), "name": " ".join(f[9:]),
                          "xy": np.array([[float(o[k]), float(o[k + 1])] for k in range(0, len(o), 3)]).reshape(-1, 2),
                          "ids": np.array([int(o[k + 2]) for k in range(0, len(o), 3)], np.int64)}
    for line in (d / "points3D.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            f = line.split()
            tr = [int(x) for x in f[8:]]
            pts[int(f[0])] = {"xyz": np.array([float(x) for x in f[1:4]]), "rgb": f[4:7], "err": f[7], "track": list(zip(tr[0::2], tr[1::2]))}
    return cams, ims, pts


def write_text_model(d: Path, cams: dict, ims: dict, pts: dict) -> None:
    """read_text_model()'s three, back as COLMAP's text model (the binary one, if any, taken away: OpenMVS reads either)."""
    for f in ("cameras.bin", "images.bin", "points3D.bin", "rigs.bin", "frames.bin", "rigs.txt", "frames.txt"):
        (d / f).unlink(missing_ok=True)
    (d / "cameras.txt").write_text("".join(f"{k} {c[0]} {c[1]} {c[2]} {' '.join(repr(float(x)) for x in c[3])}\n" for k, c in cams.items()))
    out, kept = [], {k for k, pt in pts.items() if len(pt["track"]) >= 2}
    for k, im in ims.items():
        out.append(f"{k} {' '.join(repr(float(x)) for x in im['q'])} {' '.join(repr(float(x)) for x in im['t'])} {im['cam']} {im['name']}")
        out.append(" ".join(f"{x:.3f} {y:.3f} {int(i) if int(i) in kept else -1}" for (x, y), i in zip(im["xy"], im["ids"])))
    (d / "images.txt").write_text("\n".join(out) + "\n")
    (d / "points3D.txt").write_text("".join(f"{k} {' '.join(repr(float(x)) for x in pt['xyz'])} {' '.join(pt['rgb'])} {pt['err']} "
                                            f"{' '.join(f'{a} {b}' for a, b in pt['track'])}\n" for k, pt in pts.items() if len(pt["track"]) >= 2))


def add_mirrored(dense: Path, names: list[str], keep: set[str], T: np.ndarray, near: float) -> list[str]:
    """Add the photos named, each flipped left for right, as photos of their mirror image (T: the reflection, 4x4,
    taking what they see onto where it's set mirrored), to an undistorted COLMAP model (dense/sparse, its images in
    dense/images): camera i's mirror sees T X as it saw X, its picture flipped (cx -> width - cx), its pose
    (F R L^-1, F (t - R L^-1 b)) with F = diag(-1, 1, 1), so it stays a camera (det +1). Each point it saw, put by T within
    `near` of one of the model's, is seen by it too, so that OpenMVS finds it neighbours. The photos themselves, but
    for those in keep, are taken out. Returns the new photos' names."""
    import cv2
    sp = dense / "sparse"
    if not (sp / "images.txt").is_file():
        import pycolmap
        pycolmap.Reconstruction(str(sp)).write_text(str(sp))
    cams, ims, pts = read_text_model(sp)
    by_name = {im["name"]: k for k, im in ims.items()}
    L, b = T[:3, :3], T[:3, 3]
    Li = np.linalg.inv(L)
    Fl = np.diag([-1.0, 1.0, 1.0])
    real = [k for k in pts]
    g = Grid(np.array([pts[k]["xyz"] for k in real]), near) if real else None
    new_cam, new_im, made = max(cams) + 1, max(ims) + 1, []
    for n in names:
        k = by_name.get(n)
        if k is None:
            continue
        im, cam = ims[k], cams[ims[k]["cam"]]
        if cam[0] != "PINHOLE":
            continue
        pic = cv2.imread(str(dense / "images" / n))
        if pic is None:
            continue
        name = f"mirror-{n.replace('/', '_')}"
        cv2.imwrite(str(dense / "images" / name), cv2.flip(pic, 1))
        w = cam[1]
        fx, fy, cx, cy = cam[3]
        cams[new_cam] = ["PINHOLE", w, cam[2], [fx, fy, w - cx, cy]]
        R = _rot(*im["q"])
        R2 = Fl @ R @ Li
        t2 = Fl @ (im["t"] - R @ Li @ b)
        xy = im["xy"].copy()
        xy[:, 0] = w - xy[:, 0]
        ids = np.full(len(xy), -1, np.int64)
        seen = np.flatnonzero([int(i) in pts for i in im["ids"]]) if len(im["ids"]) else np.zeros(0, np.int64)
        if g is not None and len(seen):
            X = np.array([pts[int(i)]["xyz"] for i in im["ids"][seen]]) @ L.T + b
            j, dist = g.nearest(X)
            for s_, jj, dd in zip(seen, j, dist):
                if jj >= 0 and dd <= near:
                    ids[s_] = real[jj]
                    pts[real[jj]]["track"].append((new_im, int(s_)))
        ims[new_im] = {"q": _quat(R2), "t": t2, "cam": new_cam, "name": name, "xy": xy, "ids": ids}
        made.append(name)
        new_cam, new_im = new_cam + 1, new_im + 1
    for k in [k for k, im in ims.items() if im["name"] in set(names) - keep]:    # those that see only the other side
        for pt in pts.values():
            pt["track"] = [(a, b_) for a, b_ in pt["track"] if a != k]
        del ims[k]
    write_text_model(sp, cams, ims, pts)
    return made


def masks(images: Path, names: list[str], log, gpu: bool = True) -> dict[str, float]:
    """run()'s mask: people (occlusion.write_masks()) and hands close up (beta.close_hands(), grown by beta.hand_mask())
    left out of each undistorted photo, as <stem>.mask.png beside it. Returns the share of each left out, by name.
    Hands matter most here: a hold's nearest photos are its close-ups, with a hand on it in many."""
    import cv2

    import beta
    import occlusion
    name_for = lambda f: f"{f.stem}.mask.png"  # noqa: E731
    occlusion.write_masks(images, images, name_for, log, gpu=gpu)
    model = beta._hand_model(log)
    out = {}
    for n in names:
        f = images / n
        im = cv2.imread(str(f))
        m = cv2.imread(str(images / name_for(f)), cv2.IMREAD_GRAYSCALE)
        if im is None:
            continue
        if m is None:
            m = np.full(im.shape[:2], 255, np.uint8)
        hands = beta.close_hands(model, im)
        if hands:
            m[beta.hand_mask([h["hull"] for h in hands], (im.shape[1], im.shape[0]), boxes=[h["box"] for h in hands if h.get("box")])] = 0
            cv2.imwrite(str(images / name_for(f)), m)
        out[n] = round(float((m == 0).mean()), 4)
    log(f"detail masks: {sum(v > 0 for v in out.values())} of {len(out)} photos with people or hands left out")
    return out


def run(model: Path, photos: Path, rock: tuple, holds: list[dict], out_dir: Path, work: Path, mpu: float, log,
        tool, threads: int = 0, split: bool = True, skip=(), mask=None, solid: bool = True) -> dict:
    """Detail meshes of holds on a mesh, each from the photos that see it nearest, at their full size: for each hold
    {id, p, r_m} (p in the mesh's frame, which is its kept model's), its photos' dense cloud and mesh alone, cut to
    r_m about p, measured (split-half), checked against the rock's mesh (tie_check()), textured, and a solid to print.

    Args:
        model: the mesh's placed photos (its kept reconstruction's model/, with any close-ups added to it).
        photos: their files.
        rock: the mesh's (vertices, faces).
        mpu: metres a unit (scale.json's).
        tool: runs [a tool's name in OpenMVS or "colmap", args...] in a folder: tool(cmd, cwd).
        skip: photo names to leave out (a card's, a person's).
        mask: called with a folder of undistorted photos and their names, writes <stem>.mask.png beside each (0 where
            the dense steps and texturing leave it out: people, hands close up; masks()), or None for no masks.
        solid: whether to make the solid to print and the textured GLB too; else only the .ply (a gym's board's
            holds, for their library models: gyms.run()'s details).

    Returns:
        details.json's record, {v, holds: [...]}, and in out_dir for each hold that was tied: <id>.glb (textured, in
        the mesh's frame), .ply, .stl and .3mf (millimetres).
    """
    import shutil

    import pycolmap
    rec = pycolmap.Reconstruction(str(model))
    Vr, Fr = rock
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for h in holds:
        hid, p = str(h["id"]), np.asarray(h["p"], float)
        r = radius(h) / mpu
        names, views, gsd = photos_of(rec, p, mpu, skip)
        res = {"id": hid, "p": [float(x) for x in p], "r_m": radius(h), "photos": len(names), "views": views, "gsd_mm": gsd}
        mirror, mirror_names = None, []
        if h.get("mirror"):     # a mirrored board's: the hold across its middle, its photos flipped, as more views of this one
            q = np.asarray(h["mirror"]["p"], float)
            mirror, said = mirror_fit(np.array(h["mirror"]["T"], float).reshape(4, 4), rock, p, q, r, mpu)
            if mirror is not None:
                mirror_names = photos_of(rec, q, mpu, skip)[0][:MIRROR_MOST]
            res["mirror"] = {"site": h["mirror"].get("site"), "fit": said, "photos": len(mirror_names)}
        if len(names) + len(mirror_names) < LEAST_PHOTOS:
            res.update(status="untied", why=f"{len(names)} photo(s) see it near enough")
            results.append(res)
            log(f"detail {hid}: {res['why']}")
            continue

        def mesh_from(chosen, tag, texture=False, flipped=()):
            d = work / f"{hid}-{tag}"
            shutil.rmtree(d, ignore_errors=True)
            (d / "model").mkdir(parents=True)
            sub = pycolmap.Reconstruction(str(model))
            keep = set(chosen) | set(flipped)
            for i in list(sub.reg_image_ids()):     # OpenMVS loads every photo the model has
                im = sub.image(i)
                if im.name not in keep:
                    sub.deregister_frame(im.frame_id)
            sub.write(str(d / "model"))
            pycolmap.undistort_images(str(d / "dense"), str(d / "model"), str(photos), image_names=sorted(keep),
                                      output_type="COLMAP", num_threads=threads or -1)
            made = add_mirrored(d / "dense", list(flipped), set(chosen), mirror, 0.004 / mpu) if flipped else []
            if flipped:
                log(f"mirrored {hid}: {len(made)} photos of {h['mirror'].get('site') or 'its mirror image'} added flipped")
            if mask:
                mask(d / "dense" / "images", list(chosen) + made)
            t = ["--max-threads", str(threads)] if threads > 0 else []
            masked = ["--ignore-mask-label", "0", "--mask-path", str(d / "dense" / "images")] if mask else []
            tool(["InterfaceCOLMAP", "-i", "dense", "-o", "scene.mvs", "--image-folder", str(d / "dense" / "images"), "-w", str(d)], d)
            tool(["DensifyPointCloud", "scene.mvs", "-w", str(d), "--resolution-level", "0", "--max-resolution", "8192",
                  "--remove-dmaps", "1", *masked, *t, *_mvs_args("MVS24_DENSIFY")], d)
            tool(["ReconstructMesh", "scene_dense.mvs", "-w", str(d), *t, *_mvs_args("MVS24_MESH")], d)
            V, F = read_ply(d / "scene_dense_mesh.ply")
            return cut(V, F, p, r * 1.2), d
        t0 = time.time()
        try:
            (V, F), d = mesh_from(names, "all", flipped=mirror_names)
            Vc, Fc = cut(V, F, p, r)
            res["faces"] = int(len(Fc))
            if not len(Fc):
                raise RuntimeError("the dense mesh has nothing within the hold's reach")
            if split and len(names) >= 6:
                (Va, Fa), _ = mesh_from(names[0::2], "a")
                (Vb, Fb), _ = mesh_from(names[1::2], "b")
                res["split_half_mm"] = round(split_half(Va, Fa, Vb, Fb, r * 0.05) * mpu * 1000, 3)
            near = np.linalg.norm(Vr - p, axis=1) <= r * 2
            used = np.unique(Fr[near[Fr].any(axis=1)])
            remap = np.full(len(Vr), -1)
            remap[used] = np.arange(len(used))
            # only what's near the rock mesh's piece can be laid on it (the rest finds nothing within reach): the same
            # answer, without going through every vertex of the dense mesh, which is of all its photos see
            A = V[np.linalg.norm(V - p, axis=1) <= r * 2.4]
            if len(A) > TIE_POINTS:     # ICP here goes a point at a time: a full-size mesh's hold has 100,000 or more
                A = A[np.random.default_rng(0).choice(len(A), TIE_POINTS, replace=False)]
            Rt, tt, rms0, rms1, _ = icp_point_to_plane(A, Vr[used], remap[Fr[near[Fr].all(axis=1)]], reach=r * 0.1)
            res["status"], res["why"] = tie_check(Rt, tt, rms1, p, mpu * 1000)
            res["tie_rms_mm"] = round(rms1 * mpu * 1000, 3)
            if not solid:
                write_ply((out_dir / hid).with_suffix(".ply"), Vc * mpu, Fc)
                raise _Done
            res.update(printable(V, F, p, r, mpu * 1000, out_dir / hid))
            write_ply(d / "cut.ply", Vc, Fc)
            tool(["TextureMesh", "scene_dense.mvs", "-m", "cut.ply", "-o", "detail.mvs", "-w", str(d), "--export-type", "glb",
                  "--empty-color", str(0x808080), *(["--max-threads", str(threads)] if threads > 0 else []),
                  *(["--ignore-mask-label", "0"] if mask else [])], d)
            if (d / "detail.glb").exists():
                import pipeline
                pipeline.plain_glb(d / "detail.glb")
                embedded(d / "detail.glb", out_dir / f"{hid}.glb")
        except _Done:
            pass
        except Exception as e:      # noqa: BLE001 - one hold failing doesn't stop the others
            res.update(status="untied", why=f"{type(e).__name__}: {e}")
        res["seconds"] = round(time.time() - t0, 1)
        for tag in ("a", "b") if solid else ("a", "b", "all"):
            shutil.rmtree(work / f"{hid}-{tag}", ignore_errors=True)
        if res.get("status") == "untied":       # never shipped misaligned
            for ext in (".ply", ".stl", ".3mf", ".glb"):
                (out_dir / f"{hid}{ext}").unlink(missing_ok=True)
        results.append(res)
        log(f"detail {hid}: {res.get('status')} ({res.get('why')}); {res.get('faces')} faces from {len(names)} photos, "
            f"split-half {res.get('split_half_mm')} mm, {res['seconds']} s")
    record = {"v": VERSION, "made": time.time(), "holds": results}
    (out_dir / "details.json").write_text(json.dumps(record, indent=1))
    return record


def _mvs_args(name: str) -> list[str]:
    """The app's own arguments to OpenMVS's dense and mesh steps (pipeline.py's), as its meshes are made: OpenMVS 2.4's
    defaults otherwise guess a region of interest and crop to it (roicrop.py)."""
    try:
        import pipeline
        dev = {"MVS24_DENSIFY": pipeline.MVS_DEV_DENSIFY, "MVS24_MESH": pipeline.MVS_DEV_MESH}.get(name, [])
        return pipeline._mvs24(getattr(pipeline, name)) + (dev if pipeline.mvs_develop() else [])
    except Exception:   # noqa: BLE001 - where pipeline.py can't be imported: OpenMVS's defaults
        return []


class _Done(Exception):
    """A hold's work is done early (run()'s solid=False)."""


def embedded(glb: Path, out: Path) -> None:
    """A GLB TextureMesh wrote, its textures (image files beside it) put in its BIN chunk: one file for the viewer."""
    import struct
    with open(glb, "rb") as f:
        f.read(12)
        n, _ = struct.unpack("<II", f.read(8))
        j = json.loads(f.read(n))
        head = f.read(8)
        bin_ = bytearray(f.read(struct.unpack("<II", head)[0]) if len(head) == 8 else b"")
    for img in j.get("images") or []:
        uri = img.pop("uri", None)
        if not uri or uri.startswith("data:"):
            continue
        data = (glb.parent / uri).read_bytes()
        bin_ += b"\0" * (-len(bin_) % 4)
        j.setdefault("bufferViews", []).append({"buffer": 0, "byteOffset": len(bin_), "byteLength": len(data)})
        bin_ += data
        img.update(bufferView=len(j["bufferViews"]) - 1, mimeType="image/png" if uri.lower().endswith(".png") else "image/jpeg")
        img.pop("name", None)
    bin_ += b"\0" * (-len(bin_) % 4)
    j["buffers"] = [{"byteLength": len(bin_)}]
    js = json.dumps(j, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    with open(out, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(bin_)))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        f.write(struct.pack("<II", len(bin_), 0x004E4942) + bytes(bin_))


def read_ply(path: Path):
    import beta
    return beta.read_ply(path)

if __name__ == "__main__":
    if sys.argv[1] == "solid":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments" / "mapper" / "incr"))
        import core
        V, F = core.read_ply(Path(sys.argv[2]))
        p = [float(x) for x in sys.argv[3].split(",")]
        print(json.dumps(printable(V, F, p, float(sys.argv[4]), float(sys.argv[5]), Path(sys.argv[6]))))
