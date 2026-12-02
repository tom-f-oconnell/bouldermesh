"""Scores and pictures of the hold regions' meshes (holddetail.py made them; README.md has what was found).

A region's meshes are compared as heights over its own plane (the plane across its normal, cells of CELL_MM), inside
0.9 of its radius:

  edge_mm        the median edge of the faces within the radius
  covered        the share of the plane's cells that have surface
  resolved_mm    from the two halves' meshes, which share no photo (nor, for most, any source): the shortest wavelength
                 of relief at which they still agree. Their heights' correlation is taken band by band of wavelength
                 (as resolution is measured between half-maps in electron microscopy), and the wavelength is where it
                 first falls under 0.5, going finer from 50 mm. Relief finer than that is each half's own noise, or guess.
  halves_mm      the median gap between the halves' heights
  to_live_mm     the median gap between the mesh from all the photos and the rock's mesh as it is on the site

    score.py scores <mesh> [variant...]             ROOT/scores/<mesh>.json
    score.py table [--meshes a,b] [variant...]      the summary of every mesh scored (and summary.json)
    score.py sheets <out folder> [variant...]       pictures of each region: its best photo and each mesh, lit from one side
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

import holddetail as hd

CELL_MM = 0.5
INNER = 0.9
FSC_AT = 0.5
SHOW = 360          # a picture's side, pixels
SHOW_REACH = 1.15


def read_mesh(path: Path):
    import open3d as o3d
    m = o3d.io.read_triangle_mesh(str(path))
    return np.asarray(m.vertices, float), np.asarray(m.triangles, np.int64)


def scene_of(V, F):
    import open3d as o3d
    s = o3d.t.geometry.RaycastingScene()
    s.add_triangles(o3d.core.Tensor(V.astype(np.float32)), o3d.core.Tensor(F.astype(np.uint32)))
    return s


def edge_mm(V, F, p, r, mpu) -> tuple[float | None, int]:
    if not len(F):
        return None, 0
    inside = (np.linalg.norm(V - p, axis=1) <= r)[F].all(1)
    tri = V[F[inside]]
    if not len(tri):
        return None, 0
    return float(np.median(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2))) * mpu * 1000, int(inside.sum())


def basis(n) -> tuple[np.ndarray, np.ndarray]:
    a = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(n, a)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(n, e1)


def heights(scene, p, n, r, mpu) -> tuple[np.ndarray, np.ndarray]:
    """The surface's height over the region's plane, mm, on cells of CELL_MM out to INNER of the radius, and where
    there is any (looked for from a radius above the plane to a radius below)."""
    import open3d as o3d
    e1, e2 = basis(n)
    half = int(INNER * r * mpu * 1000 / CELL_MM)
    xs = (np.arange(-half, half + 1) * CELL_MM / 1000 / mpu)
    gx, gy = np.meshgrid(xs, xs)
    o = p + gx[..., None] * e1 + gy[..., None] * e2 + r * n
    rays = np.concatenate([o, np.broadcast_to(-n, o.shape)], -1).reshape(-1, 6).astype(np.float32)
    t = scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy().reshape(gx.shape)
    valid = np.isfinite(t) & (t < 2 * r) & (gx ** 2 + gy ** 2 <= (INNER * r) ** 2)
    return np.where(valid, (r - t) * mpu * 1000, 0.0), valid


def flat(h, valid):
    """h less the plane that fits it where valid."""
    yy, xx = np.nonzero(valid)
    A = np.stack([xx, yy, np.ones(len(xx))], 1)
    coef, *_ = np.linalg.lstsq(A, h[valid], rcond=None)
    gy, gx = np.mgrid[:h.shape[0], :h.shape[1]]
    return np.where(valid, h - (coef[0] * gx + coef[1] * gy + coef[2]), 0.0)


BANDS_MM = [float(x) for x in np.geomspace(2.0, 128.0, 13)]      # wavelengths looked at, a factor of 1.41 apart
RELIEF_MM = 50.0        # a hold's own relief is finer than this: coarser bands are the patch's tilt and place, not asked of the halves


def blurred(x, sigma):
    return cv2.GaussianBlur(x, (0, 0), sigma, borderType=cv2.BORDER_CONSTANT)


def band(h, valid, wavelength_mm: float, cell: float = CELL_MM) -> tuple[np.ndarray, np.ndarray]:
    """h's relief round one wavelength: a difference of Gaussians (sigma and 1.6 sigma, which passes wavelengths round
    5.7 sigma) taken twice, so that the patch's large shape leaks into it as the fourth power of how much coarser it is.
    Blurs count only cells with surface. Returns it and the cells far enough inside the surface to trust."""
    s = wavelength_mm / 5.72 / cell
    v = valid.astype(np.float32)

    def dog(x):
        return blurred(x * v, s) / np.maximum(blurred(v, s), 1e-6) - blurred(x * v, 1.6 * s) / np.maximum(blurred(v, 1.6 * s), 1e-6)
    return dog(dog(h.astype(np.float32))), valid & (blurred(v, 3.2 * s) > 0.98)


def ring_correlation(ha, hb, valid, cell: float = CELL_MM, bands=None, start: float = RELIEF_MM) -> dict:
    """Two height maps' (or pictures') correlation band by band of wavelength: {mm: [...], corr: [...], resolved_mm}.
    resolved_mm is where the correlation first falls under FSC_AT going finer from `start`, None if it's under it there
    already."""
    if valid.sum() < 0.3 * valid.size * math.pi / 4:
        return {"mm": [], "corr": [], "resolved_mm": None, "why": "the halves share too little surface"}
    mm, corr = [], []
    for lam in sorted(bands or BANDS_MM, reverse=True):
        A, inside = band(ha, valid, lam, cell)
        B, _ = band(hb, valid, lam, cell)
        if inside.sum() * cell ** 2 < 8 * lam ** 2:        # too few wavelengths across what's left to say
            continue
        a, b = A[inside] - A[inside].mean(), B[inside] - B[inside].mean()
        den = math.sqrt(float((a * a).sum()) * float((b * b).sum()))
        mm.append(lam)
        corr.append(float((a * b).sum()) / den if den > 0 else 0.0)
    use = [i for i, lam in enumerate(mm) if lam <= start * 1.01]
    resolved, why = None, "no band has enough surface"
    if use:
        why = None if corr[use[0]] >= FSC_AT else "the halves disagree on relief of every size looked at"
        if corr[use[0]] >= FSC_AT:
            resolved = mm[use[-1]]
            for i in use[1:]:
                if corr[i] < FSC_AT:        # between this band and the one before, by the correlation's fall
                    t = (corr[i - 1] - FSC_AT) / max(corr[i - 1] - corr[i], 1e-9)
                    resolved = float(np.exp(np.log(mm[i - 1]) + t * (np.log(mm[i]) - np.log(mm[i - 1]))))
                    break
    return {"mm": [round(x, 2) for x in mm], "corr": [round(x, 4) for x in corr], "resolved_mm": resolved and round(resolved, 2), "why": why}


def slide(ha, hb, valid, reach_mm: float = 20.0, by=(45.25, 64.0), cell: float = CELL_MM) -> tuple[int, int, float]:
    """How far (cells down, cells right) hb must slide over ha for their relief of 45 and 64 mm to match best, within
    reach_mm, and the correlation there. Two halves' cameras are placed against each other only as well as the model
    placed them, so their surfaces can sit apart sideways; the finer bands are then compared with that taken out."""
    acc = np.zeros(ha.shape, np.float64)
    for lam in by:
        A, B = band(ha, valid, lam, cell)[0], band(hb, valid, lam, cell)[0]
        A, B = np.where(valid, A - A[valid].mean(), 0), np.where(valid, B - B[valid].mean(), 0)
        den = math.sqrt(float((A * A).sum()) * float((B * B).sum())) or 1.0
        acc += np.fft.irfft2(np.fft.rfft2(A) * np.conj(np.fft.rfft2(B)), s=A.shape) / den / len(by)
    k = int(reach_mm / cell)
    win = np.block([[acc[-k:, -k:], acc[-k:, :k + 1]], [acc[:k + 1, -k:], acc[:k + 1, :k + 1]]])
    i, j = np.unravel_index(int(np.argmax(win)), win.shape)
    return int(i - k), int(j - k), float(win[i, j])


def slid(h, valid, dy: int, dx: int) -> tuple[np.ndarray, np.ndarray]:
    out, ok = np.roll(h, (dy, dx), (0, 1)), np.roll(valid, (dy, dx), (0, 1))
    if dy:
        ok[(slice(0, dy) if dy > 0 else slice(dy, None))] = False
    if dx:
        ok[:, (slice(0, dx) if dx > 0 else slice(dx, None))] = False
    return out, ok


def halves_row(a, b, p, n, r, mpu, circle: float) -> dict:
    """What two halves' meshes agree on: as made, and with one slid to the other."""
    if a is None or b is None:
        return {"resolved_mm": None, "why": "a half has no mesh"}
    ha, va = heights(scene_of(*a), p, n, r, mpu)
    hb, vb = heights(scene_of(*b), p, n, r, mpu)
    both = va & vb
    rc = ring_correlation(ha, hb, both)
    out = {"resolved_mm": rc["resolved_mm"], "why": rc["why"], "ring_mm": rc["mm"], "ring_corr": rc["corr"],
           "shared": round(float(both.sum()) / circle, 3),
           "halves_mm": round(float(np.median(np.abs(flat(ha, both) - flat(hb, both))[both])), 2) if both.sum() > 100 else None}
    if both.sum() > 0.3 * circle:
        dy, dx, at = slide(flat(ha, both), flat(hb, both), both)
        hs, vs = slid(hb, vb, dy, dx)
        rs = ring_correlation(ha, hs, va & vs)
        out.update(slid_mm=round(math.hypot(dy, dx) * CELL_MM, 1), slid_corr=round(at, 3), resolved_slid_mm=rs["resolved_mm"], ring_corr_slid=rs["corr"],
                   ring_mm_slid=rs["mm"])
    return out


def run_mesh(mesh_id: str, reg_id: str, variant: str, part: str):
    f = hd.ROOT / "runs" / mesh_id / reg_id / f"{variant}-{part}" / "scene_dense_mesh.ply"
    if not f.exists():
        return None
    V, F = read_mesh(f)
    return (V, F) if len(F) else None


def score_region(m: hd.Mesh, reg: dict, variants: list[str]) -> list[dict]:
    p, n, r = np.asarray(reg["p"]), np.asarray(reg["n"]), reg["r_m"] / m.mpu
    hl, vl = heights(m.scene, p, n, r, m.mpu)
    e, faces = edge_mm(m.V, m.F[m.faces_near(p, 1.2 * r)], p, r, m.mpu)
    base = {"mesh": m.id, "region": reg["id"], "r_m": reg["r_m"], "views": len(reg["views"]), "best_mm": reg["best_mm"],
            "spread_deg": reg["spread_deg"], "split": reg["split"]}
    half = hl.shape[0] // 2
    circle = float((np.hypot(*np.mgrid[-half:half + 1, -half:half + 1]) <= half).sum())       # the cells within INNER of the radius
    rows = [{**base, "variant": "live", "edge_mm": e and round(e, 2), "faces": faces, "covered": round(float(vl.sum()) / circle, 3)}]
    for v in variants:
        row = {**base, "variant": v}
        whole = run_mesh(m.id, reg["id"], v, "all")
        done = hd.ROOT / "runs" / m.id / reg["id"] / f"{v}-all" / "done.json"
        if done.exists():
            d = json.loads(done.read_text())
            row["seconds"] = round(sum(d.get("seconds", {}).values()), 1)
        if whole is None:
            rows.append({**row, "status": "no mesh"})
            continue
        V, F = whole
        e, faces = edge_mm(V, F, p, r, m.mpu)
        h, valid = heights(scene_of(V, F), p, n, r, m.mpu)
        both = valid & vl
        row.update(edge_mm=e and round(e, 2), faces=faces, covered=round(float(valid.sum()) / circle, 3),
                   to_live_mm=round(float(np.median(np.abs(h - hl)[both])), 2) if both.sum() > 100 else None)
        rl = ring_correlation(h, hl, both)      # against the site's mesh, which is made of these photos and more: not a half's check
        row.update(live_mm=rl["mm"], live_corr=rl["corr"])
        row.update(halves_row(run_mesh(m.id, reg["id"], v, "a"), run_mesh(m.id, reg["id"], v, "b"), p, n, r, m.mpu, circle))
        if (hd.ROOT / "runs" / m.id / reg["id"] / f"{v}-c").exists():       # every other photo: the same sources on both sides
            row["photos"] = halves_row(run_mesh(m.id, reg["id"], v, "c"), run_mesh(m.id, reg["id"], v, "d"), p, n, r, m.mpu, circle)
        rows.append(row)
    return rows


def scores(variants: list[str], mesh_id: str) -> list[dict]:
    """One mesh's regions' scores, kept in ROOT/scores/<mesh>.json (a mesh a process: they take a while)."""
    rec = json.loads((hd.ROOT / "runs" / mesh_id / "regions.json").read_text())
    m, rows = hd.Mesh(mesh_id), []
    for reg in rec["regions"]:
        rows += score_region(m, reg, variants)
    (hd.ROOT / "scores").mkdir(exist_ok=True)
    (hd.ROOT / "scores" / f"{mesh_id}.json").write_text(json.dumps(rows))
    print(mesh_id, "scored", flush=True)
    return rows


def all_scores(meshes: list[str] | None = None) -> list[dict]:
    return [r for f in sorted((hd.ROOT / "scores").glob("*.json")) if not meshes or f.stem in meshes for r in json.loads(f.read_text())]


TABLE_BANDS = [90.51, 64.0, 45.25, 32.0, 22.63, 16.0, 11.31, 8.0]


def at_band(mm: list, corr: list, lam: float):
    for x, c in zip(mm or [], corr or []):
        if abs(x - lam) < 0.05 * lam:
            return c
    return None


def table(rows: list[dict], variants: list[str]) -> dict:
    """Prints the scores' summary and returns it: each variant's medians, and its halves' agreement band by band."""
    def med(xs, nd=2):
        xs = [x for x in xs if x is not None]
        return (round(float(np.median(xs)), nd) if xs else None), len(xs)
    regions = sorted({(r["mesh"], r["region"]) for r in rows})
    out = {"regions": len(regions), "variants": {}, "bands": TABLE_BANDS, "agreement": {}}
    print(len(regions), "regions")
    for v in ["live"] + variants:
        mine = [r for r in rows if r["variant"] == v]
        made = [r for r in mine if r.get("edge_mm") is not None]
        rec = {"meshes": len(made), "of": len(mine), "edge_mm": med([r.get("edge_mm") for r in made])[0], "covered": med([r.get("covered") for r in made])[0],
               "to_live_mm": med([r.get("to_live_mm") for r in made])[0], "seconds": med([r.get("seconds") for r in mine], 1)[0],
               "halves_mm": med([r.get("halves_mm") for r in mine])[0],
               "resolved": med([r.get("resolved_mm") for r in mine], 1), "resolved_slid": med([r.get("resolved_slid_mm") for r in mine], 1),
               "slid_mm": med([r.get("slid_mm") for r in mine], 1)[0]}
        out["variants"][v] = rec
        print(f"{v:6s}", rec)
    for split, get in (("sources", lambda r: r if r.get("split") == "sources" else {}), ("photos", lambda r: r.get("photos") or {})):
        for kind, mk, ck in (("as made", "ring_mm", "ring_corr"), ("slid", "ring_mm_slid", "ring_corr_slid")):
            print(f"-- halves by {split}, {kind}: median agreement at", " ".join(f"{x:g}" for x in TABLE_BANDS), "mm (regions)")
            for v in variants:
                mine = [get(r) for r in rows if r["variant"] == v]
                cells = [med([at_band(r.get(mk), r.get(ck), lam) for r in mine]) for lam in TABLE_BANDS]
                out["agreement"][f"{v}|{split}|{kind}"] = cells
                if any(n for _, n in cells):
                    print(f"   {v:6s}", " ".join(f"{c:5.2f}({n})" if c is not None else "    - " for c, n in cells))
    print("-- each variant's mesh from all its photos against the site's mesh: median agreement at the same wavelengths")
    for v in variants:
        mine = [r for r in rows if r["variant"] == v]
        cells = [med([at_band(r.get("live_mm"), r.get("live_corr"), lam) for r in mine]) for lam in TABLE_BANDS]
        out["agreement"][f"{v}|live"] = cells
        if any(n for _, n in cells):
            print(f"   {v:6s}", " ".join(f"{c:5.2f}({n})" if c is not None else "    - " for c, n in cells))
    by = {(r["mesh"], r["region"], r["variant"]): r for r in rows}
    print("-- pairs, halves by sources as made: how often the second variant's halves agree more (by over 0.05), at 45, 32, 23, 16 mm")
    for a, b in [(x, y) for i, x in enumerate(variants) for y in variants[i + 1:]]:
        cells = []
        for lam in (45.25, 32.0, 22.63, 16.0):
            d = [at_band(by[(m, g, b)].get("ring_mm"), by[(m, g, b)].get("ring_corr"), lam) - at_band(by[(m, g, a)].get("ring_mm"), by[(m, g, a)].get("ring_corr"), lam)
                 for m, g in regions if (m, g, a) in by and (m, g, b) in by
                 and at_band(by[(m, g, a)].get("ring_mm"), by[(m, g, a)].get("ring_corr"), lam) is not None
                 and at_band(by[(m, g, b)].get("ring_mm"), by[(m, g, b)].get("ring_corr"), lam) is not None]
            cells.append(f"{sum(x > 0.05 for x in d)}/{sum(x < -0.05 for x in d)} of {len(d)} (median {np.median(d):+.2f})" if d else "-")
        out["agreement"][f"pair|{a}|{b}"] = cells
        print(f"   {a} -> {b}:", "; ".join(cells))
    (hd.ROOT / "summary.json").write_text(json.dumps(out))
    return out


# ---------------------------------------------------------------- pictures

def show_camera(m: hd.Mesh, reg: dict, view: dict | None = None):
    """The photo a region is shown from (and the camera matrix of a SHOW-pixel picture of it): the one most square on
    to it among those nearly as fine as the finest, unless one is given."""
    cams = {c["name"]: c for c in m.cams}
    n = np.asarray(reg["n"])
    near = [v for v in reg["views"] if v["gsd_mm"] <= 1.5 * reg["best_mm"]]
    v = view or max(near, key=lambda v: float(n @ np.asarray(v["dir"])))
    cam = cams[v["name"]]
    p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
    uv, z = hd.project(cam, p[None])
    rad = cam["fx"] * SHOW_REACH * r / z[0]
    s = SHOW / (2 * rad)
    K = np.array([[s * cam["fx"], 0, s * (cam["cx"] - 0.5 - (uv[0, 0] - rad)) + (s - 1) / 2],
                  [0, s * cam["fy"], s * (cam["cy"] - 0.5 - (uv[0, 1] - rad)) + (s - 1) / 2], [0, 0, 1]])
    return cam, K, v


def photo_window(m: hd.Mesh, cam, K) -> np.ndarray:
    img = cv2.imread(str(m.dir / "photos" / cam["name"]))
    K0 = np.array([[cam["fx"], 0, cam["cx"] - 0.5], [0, cam["fy"], cam["cy"] - 0.5], [0, 0, 1]])
    m1, m2 = cv2.initUndistortRectifyMap(K0, np.array(cam["dist"], float), None, K, (SHOW, SHOW), cv2.CV_32FC1)
    return cv2.remap(img, m1, m2, cv2.INTER_CUBIC)


def render(scene, cam, K, n) -> np.ndarray:
    """A surface from a camera, grey, lit from the picture's upper left, 55 degrees off the region's normal n (so a
    flat patch is mid-grey whichever way it faces, and relief shows as shading)."""
    import open3d as o3d
    j, i = np.mgrid[:SHOW, :SHOW].astype(float)
    d = np.stack([(i - K[0, 2]) / K[0, 0], (j - K[1, 2]) / K[1, 1], np.ones_like(i)], -1)
    d /= np.linalg.norm(d, axis=-1, keepdims=True)
    dw = d @ cam["R"]
    rays = np.concatenate([np.broadcast_to(cam["c"], dw.shape), dw], -1).reshape(-1, 6).astype(np.float32)
    got = scene.cast_rays(o3d.core.Tensor(rays))
    t, nw = got["t_hit"].numpy().reshape(SHOW, SHOW), got["primitive_normals"].numpy().reshape(SHOW, SHOW, 3)
    nc = nw @ cam["R"].T
    nc[(nc * d).sum(-1) > 0] *= -1
    n_c = cam["R"] @ np.asarray(n, float)
    if n_c[2] > 0:
        n_c = -n_c
    side = np.array([-0.77, -0.64, 0.0])
    side -= (side @ n_c) * n_c
    side /= np.linalg.norm(side)
    light = math.cos(math.radians(55)) * n_c + math.sin(math.radians(55)) * side
    shade = 0.12 + 0.88 * np.clip(nc @ light, 0, 1) ** 0.8
    out = np.where(np.isfinite(t), shade * 255, 40).astype(np.uint8)
    return cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)


def sheets(out: Path, variants: list[str], only: set | None = None) -> None:
    """Pictures of regions (all, or those in `only`: {(mesh, region)}): <mesh>-<region>-photo.jpg, -live.jpg, -<variant>.jpg."""
    out.mkdir(parents=True, exist_ok=True)
    for f in sorted((hd.ROOT / "runs").glob("*/regions.json")):
        rec = json.loads(f.read_text())
        if only is not None and not any(mid == rec["mesh"] for mid, _ in only):
            continue
        m = hd.Mesh(rec["mesh"])
        for reg in rec["regions"]:
            if only is not None and (m.id, reg["id"]) not in only:
                continue
            cam, K, v = show_camera(m, reg)
            stem = f"{m.id}-{reg['id']}"
            cv2.imwrite(str(out / f"{stem}-photo.jpg"), photo_window(m, cam, K), [cv2.IMWRITE_JPEG_QUALITY, 90])
            cv2.imwrite(str(out / f"{stem}-live.jpg"), render(m.scene, cam, K, reg["n"]), [cv2.IMWRITE_JPEG_QUALITY, 90])
            for var in variants:
                got = run_mesh(m.id, reg["id"], var, "all")
                if got is not None:
                    cv2.imwrite(str(out / f"{stem}-{var}.jpg"), render(scene_of(*got), cam, K, reg["n"]), [cv2.IMWRITE_JPEG_QUALITY, 90])
        print(rec["mesh"], "drawn", flush=True)


if __name__ == "__main__":
    step, rest = sys.argv[1], sys.argv[2:]
    VS = ["now", "full", "x2", "fused", "vggt", "vggtw"]
    if step == "scores":            # score.py scores <mesh> [variant...]
        scores(rest[1:] or VS, rest[0])
    elif step == "table":           # score.py table [--meshes a,b] [variant...]
        meshes = rest[rest.index("--meshes") + 1].split(",") if "--meshes" in rest else None
        vs = [x for i, x in enumerate(rest) if not x.startswith("--") and (i == 0 or rest[i - 1] != "--meshes")] or VS
        table(all_scores(meshes), vs)
    elif step == "sheets":
        sheets(Path(rest[0]), rest[1:] or VS)
