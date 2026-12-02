"""Meshes of hold regions from VGGT's depth (vggt_run.py's pred.npz): holddetail's `vggt` variant.

VGGT's own cameras aren't used: the windows' cameras are the mesh's (COLMAP's), which are far better than VGGT's where
COLMAP worked. Each window's depth, which VGGT gives to an unknown scale, is laid on the rock's mesh as it is by a scale,
a shift and a tilt (four numbers a window, fitted where VGGT is confident and no person is), so the rock's mesh says
where the surface is and how it leans, and VGGT says what its relief is. The windows' depths are then merged in a grid of VOXEL_MM
(Open3D's TSDF volume, a cube round the region), and the surface taken from it: <run>/scene_dense_mesh.ply, as the other variants leave.

    vggt_fuse.py [--wide] <mesh>...          (--wide: from the `wide` windows, as vggtw)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import holddetail as hd

VOXEL_MM = 2.0
BOX = 1.2           # the cube merged in reaches this many radii from the region's middle
TRUNC_VOXELS = 6
CONF_LEAST = 1.2


def live_depth(m: hd.Mesh, cam: dict, K, size: int) -> np.ndarray:
    """The rock's mesh's depth along the camera's axis in a window's pixels (K: fx, fy, cx, cy with a pixel's middle
    at halves); inf where it isn't."""
    import open3d as o3d
    j, i = np.mgrid[:size, :size].astype(float)
    d = np.stack([(i + 0.5 - K[2]) / K[0], (j + 0.5 - K[3]) / K[1], np.ones_like(i)], -1) @ cam["R"]
    rays = np.concatenate([np.broadcast_to(cam["c"], d.shape), d], -1).reshape(-1, 6).astype(np.float32)
    return m.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy().reshape(size, size)


def lay(d: np.ndarray, live: np.ndarray, ok: np.ndarray) -> tuple[np.ndarray, float] | None:
    """VGGT's depth laid on the mesh's: a scale, a shift and a tilt across the window (four numbers), fitted twice (the
    second time without what was over 2.5 spreads off). Returns the depth laid, and the median gap left."""
    use = ok & np.isfinite(live)
    if use.sum() < 500:
        return None
    j, i = np.mgrid[:d.shape[0], :d.shape[1]].astype(np.float64) / d.shape[0] - 0.5
    T = np.stack([d, np.ones_like(d), i, j], -1)
    for _ in range(2):
        coef, *_ = np.linalg.lstsq(T[use], live[use], rcond=None)
        res = np.abs(T @ coef - live)
        sd = 1.4826 * np.median(res[use])
        use = use & (res <= 2.5 * sd + 1e-9)
        if use.sum() < 500:
            return None
    return T @ coef, float(np.median(res[use]))


def fuse(m: hd.Mesh, reg: dict, part: str, windows: str = "full") -> dict | None:
    import open3d as o3d
    name = {"full": "vggt", "wide": "vggtw"}[windows]
    full, out = hd.ROOT / "runs" / m.id / reg["id"] / f"{windows}-{part}", hd.ROOT / "runs" / m.id / reg["id"] / f"{name}-{part}"
    if not (out / "pred.npz").exists():
        return None
    t0 = time.time()
    pred = np.load(out / "pred.npz")
    shots = {s["file"]: s for s in json.loads((full / "run.json").read_text())["shots"]}
    cams = {c["name"]: c for c in m.cams}
    vox = VOXEL_MM / 1000 / m.mpu
    p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
    side = 2 * BOX * r      # a cube round the region (Open3D 0.20's ScalableTSDFVolume gave no surface at all, at any size)
    vol = o3d.pipelines.integration.UniformTSDFVolume(length=side, resolution=int(round(side / vox)), sdf_trunc=TRUNC_VOXELS * vox,
                                                      color_type=o3d.pipelines.integration.TSDFVolumeColorType.RGB8, origin=p - BOX * r)
    size = int(pred["size"][0])
    used, gaps = 0, []
    for k, file in enumerate(pred["files"]):
        if str(file) not in shots:
            continue
        s = shots[str(file)]
        cam, sc = cams[s["name"]], size / s["w"]
        K = [s["K"][0] * sc, s["K"][1] * sc, s["K"][2] * sc, s["K"][3] * sc]
        mask = cv2.resize(cv2.imread(str(full / "dense" / "images" / str(file).replace(".png", ".mask.png")), 0), (size, size), interpolation=cv2.INTER_NEAREST) > 0
        d, conf = pred["depth"][k].astype(np.float64), pred["conf"][k]
        ok = mask & (conf >= max(CONF_LEAST, float(np.quantile(conf, 0.2)))) & (d > 0)
        got = lay(d, live_depth(m, cam, K, size), ok)
        if got is None:
            continue
        laid, gap = got
        D = np.where(ok & (laid > 0), laid, 0).astype(np.float32)
        rgbd = o3d.geometry.RGBDImage.create_from_color_and_depth(
            o3d.geometry.Image(np.full((size, size, 3), 128, np.uint8)), o3d.geometry.Image(D), depth_scale=1.0, depth_trunc=1e6,
            convert_rgb_to_intensity=False)
        ext = np.eye(4)
        ext[:3, :3], ext[:3, 3] = cam["R"], cam["t"]
        vol.integrate(rgbd, o3d.camera.PinholeCameraIntrinsic(size, size, K[0], K[1], K[2] - 0.5, K[3] - 0.5), ext)
        used += 1
        gaps.append(gap * m.mpu * 1000)
    if not used:
        return None
    mesh = vol.extract_triangle_mesh()
    V, F = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    if not len(F):
        (out / "done.json").write_text(json.dumps({"ok": False, "why": "no surface came of the windows' depths", "windows": used}))
        return None
    o3d.io.write_triangle_mesh(str(out / "scene_dense_mesh.ply"), mesh)
    secs = json.loads((out / "seconds.json").read_text()) if (out / "seconds.json").exists() else {}
    rec = {"ok": True, "seconds": {"vggt": secs.get("vggt"), "fuse": round(time.time() - t0, 2)}, "windows": used,
           "gap_mm": round(float(np.median(gaps)), 2), "gpu_mb": secs.get("gpu_mb")}
    (out / "done.json").write_text(json.dumps(rec))
    return rec


if __name__ == "__main__":
    args = sys.argv[1:]
    windows = "wide" if "--wide" in args else "full"
    for mid in [a for a in args if not a.startswith("--")]:
        m = hd.Mesh(mid)
        for reg in json.loads((hd.ROOT / "runs" / mid / "regions.json").read_text())["regions"]:
            for part in ("all", "a", "b"):
                print(mid, reg["id"], part, fuse(m, reg, part, windows), flush=True)
