"""How much of the photos' detail the picture on a mesh keeps at its holds, and what laying a video's frames over each
other adds to a picture (README.md has what was found).

  texture   for each region (holddetail.py's regions.json): the size of one texel of the mesh's texture there
            (ROOT/src/<mesh>/tex/smaller/*-4096.jpg, the texture as the app made it), against the best photo's pixel;
            and the mesh drawn with its texture from that photo's camera against the photo itself, band by band of
            wavelength (score.ring_correlation), with the two slid over each other first: the finest wavelength at
            which the texture still shows what the photo shows
  gain      for each of a region's video frames whose video is here: the frames of the second before it laid over each
            other against those of the second after, and one frame of each second against the other, band by band.
            Where two pictures taken apart in time agree, the detail is the rock's; where they don't, it's noise.

    picture.py texture [<out folder for pictures>]      texture.json, a table
    picture.py gain <mesh>...                           gain.json, a table
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

import fuse as fz
import holddetail as hd
import score as sc

SHOWP = 720         # the pictures compared, pixels a side
BANDS = [float(x) for x in np.geomspace(2.0, 64.0, 11)]


class Textured:
    """A mesh's texture: each vertex's place in it, and each face's image."""

    def __init__(self, m: hd.Mesh):
        info = json.loads((m.dir / "mesh.json").read_text())
        self.uv = np.fromfile(m.dir / "mesh.uv.f32", np.float32).reshape(-1, 2).astype(np.float64)
        self.images, self.of_face = [], np.zeros(len(m.F), np.int64)
        for k, p in enumerate(info["prims"]):
            self.images.append(cv2.imread(str(m.dir / "tex" / "smaller" / f"{Path(p['image']).stem}-4096.jpg")))
            self.of_face[p["first_face"]:p["first_face"] + p["faces"]] = k

    def texel_mm(self, m: hd.Mesh, p, r) -> float | None:
        """The side of one texel on the rock within r of p, mm (the surface's area over its texels')."""
        f = m.faces_near(p, r)
        if not len(f):
            return None
        uv = self.uv[m.F[f]]
        e1, e2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
        a = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2
        sizes = np.array([im.shape[0] * im.shape[1] for im in self.images])[self.of_face[f]]
        texels = float((a * sizes).sum())
        return math.sqrt(float(m.area[f].sum()) * (m.mpu * 1000) ** 2 / texels) if texels > 0 else None

    def render(self, m: hd.Mesh, cam, K, size: int) -> tuple[np.ndarray, np.ndarray]:
        """The textured mesh from a camera (K as score.show_camera's, for `size` pixels a side), and where it is."""
        import open3d as o3d
        j, i = np.mgrid[:size, :size].astype(float)
        d = np.stack([(i - K[0, 2]) / K[0, 0], (j - K[1, 2]) / K[1, 1], np.ones_like(i)], -1) @ cam["R"]
        rays = np.concatenate([np.broadcast_to(cam["c"], d.shape), d], -1).reshape(-1, 6).astype(np.float32)
        got = m.scene.cast_rays(o3d.core.Tensor(rays))
        hit = np.isfinite(got["t_hit"].numpy())
        face = got["primitive_ids"].numpy().astype(np.int64)
        bary = got["primitive_uvs"].numpy().astype(np.float64)
        face[~hit] = 0
        uv = self.uv[m.F[face]]
        at = uv[:, 0] * (1 - bary[:, :1] - bary[:, 1:]) + uv[:, 1] * bary[:, :1] + uv[:, 2] * bary[:, 1:]
        out = np.zeros((size * size, 3), np.uint8)
        for k, im in enumerate(self.images):
            mine = hit & (self.of_face[face] == k)
            if mine.any():
                x = (at[:, 0] * im.shape[1] - 0.5).astype(np.float32).reshape(size, size)
                y = (at[:, 1] * im.shape[0] - 0.5).astype(np.float32).reshape(size, size)
                out[mine] = cv2.remap(im, x, y, cv2.INTER_LINEAR).reshape(-1, 3)[mine]
        return out.reshape(size, size, 3), hit.reshape(size, size)


def show_k(m: hd.Mesh, reg: dict, size: int, view: dict | None = None):
    cam, K, v = sc.show_camera(m, reg, view)
    s = size / sc.SHOW
    K = K.copy()
    K[0, 0], K[1, 1] = K[0, 0] * s, K[1, 1] * s
    K[0, 2], K[1, 2] = s * K[0, 2] + (s - 1) / 2, s * K[1, 2] + (s - 1) / 2
    return cam, K, v


def photo_at(m: hd.Mesh, cam, K, size: int) -> np.ndarray:
    img = cv2.imread(str(m.dir / "photos" / cam["name"]))
    K0 = np.array([[cam["fx"], 0, cam["cx"] - 0.5], [0, cam["fy"], cam["cy"] - 0.5], [0, 0, 1]])
    m1, m2 = cv2.initUndistortRectifyMap(K0, np.array(cam["dist"], float), None, K, (size, size), cv2.CV_32FC1)
    return cv2.remap(img, m1, m2, cv2.INTER_LANCZOS4)


def grey(x) -> np.ndarray:
    return cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32)


def texture(out: Path | None) -> list[dict]:
    rows = []
    for f in sorted((hd.ROOT / "runs").glob("*/regions.json")):
        rec = json.loads(f.read_text())
        m = hd.Mesh(rec["mesh"])
        tex = Textured(m)
        for reg in rec["regions"]:
            p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
            cam, K, v = show_k(m, reg, SHOWP)
            photo = photo_at(m, cam, K, SHOWP)
            drawn, hit = tex.render(m, cam, K, SHOWP)
            cell = 2 * sc.SHOW_REACH * reg["r_m"] * 1000 / SHOWP        # mm a pixel of these pictures, at the region
            a, b = grey(photo), grey(drawn)
            dy, dx, at = sc.slide(a, b, hit, reach_mm=8.0, by=(16.0, 22.6), cell=cell)
            bs, vs = sc.slid(b, hit, dy, dx)
            rc = sc.ring_correlation(a, bs, hit & vs, cell=cell, bands=[x for x in BANDS if x >= 3 * cell], start=64.0)
            row = {"mesh": m.id, "region": reg["id"], "texel_mm": tex.texel_mm(m, p, r), "best_mm": reg["best_mm"],
                   "shown_mm": round(v["gsd_mm"], 3), "shown": v["name"], "slid_mm": round(math.hypot(dy, dx) * cell, 2),
                   "mm": rc["mm"], "corr": rc["corr"], "resolved_mm": rc["resolved_mm"], "cell_mm": round(cell, 3)}
            # against each of its fine photos from that photo's own camera: the one the texture agrees with most is
            # (nearest to) the one it was taken from, and what's lost against that one was lost in making the texture
            own = None
            for view in reg["views"]:
                if view["gsd_mm"] > 2.0 * reg["best_mm"]:
                    continue
                cam2, K2, _ = show_k(m, reg, SHOWP, view)
                a2, (d2, hit2) = grey(photo_at(m, cam2, K2, SHOWP)), tex.render(m, cam2, K2, SHOWP)
                b2 = grey(d2)
                dy2, dx2, _ = sc.slide(a2, b2, hit2, reach_mm=8.0, by=(16.0, 22.6), cell=cell)
                bs2, vs2 = sc.slid(b2, hit2, dy2, dx2)
                rc2 = sc.ring_correlation(a2, bs2, hit2 & vs2, cell=cell, bands=[x for x in BANDS if x >= 3 * cell], start=64.0)
                key = (rc2["resolved_mm"] or 1e9, -float(np.mean(rc2["corr"])) if rc2["corr"] else 0.0)
                if own is None or key < own[0]:
                    own = (key, {"name": view["name"], "gsd_mm": round(view["gsd_mm"], 3), "resolved_mm": rc2["resolved_mm"],
                                 "mm": rc2["mm"], "corr": rc2["corr"]})
            row["own"] = own[1] if own else None
            rows.append(row)
            if out:
                out.mkdir(parents=True, exist_ok=True)
                half = SHOWP // 2
                cv2.imwrite(str(out / f"{m.id}-{reg['id']}-photo.jpg"), photo[half // 2:half // 2 + half, half // 2:half // 2 + half], [cv2.IMWRITE_JPEG_QUALITY, 92])
                cv2.imwrite(str(out / f"{m.id}-{reg['id']}-texture.jpg"), drawn[half // 2:half // 2 + half, half // 2:half // 2 + half], [cv2.IMWRITE_JPEG_QUALITY, 92])
        print(m.id, "done", flush=True)
    (hd.ROOT / "texture.json").write_text(json.dumps(rows))
    return rows


def texture_table(rows: list[dict]) -> None:
    def med(k):
        xs = [r[k] for r in rows if r.get(k)]
        return round(float(np.median(xs)), 2), len(xs)
    print(len(rows), "regions | texel mm", med("texel_mm"), "| best photo's pixel mm", med("best_mm"), "| the shown photo's", med("shown_mm"),
          "| texture shows the photo down to mm", med("resolved_mm"), "| slid mm", med("slid_mm"))
    ratio = [r["texel_mm"] / r["best_mm"] for r in rows if r.get("texel_mm")]
    print("texel / best pixel: median", round(float(np.median(ratio)), 2), "quartiles", [round(float(x), 2) for x in np.percentile(ratio, [25, 75])])
    res = [r["resolved_mm"] / r["shown_mm"] for r in rows if r.get("resolved_mm")]
    print("finest wavelength shown, in the shown photo's pixels: median", round(float(np.median(res)), 1), "of", len(res), "regions;",
          sum(1 for r in rows if not r.get("resolved_mm")), "show none")
    for lam in (45.3, 22.6, 11.3, 8.0, 5.7, 4.0):
        c = [r["corr"][i] for r in rows for i, x in enumerate(r["mm"]) if abs(x - lam) < 0.2]
        o = [r["own"]["corr"][i] for r in rows if r.get("own") for i, x in enumerate(r["own"]["mm"]) if abs(x - lam) < 0.2]
        if c:
            print(f"  {lam:5.1f} mm: median agreement with the shown photo {np.median(c):.2f} over {len(c)}; with the photo it agrees with most {np.median(o):.2f}")
    own = [r["own"] for r in rows if r.get("own")]
    res = [o["resolved_mm"] for o in own if o["resolved_mm"]]
    px = [o["resolved_mm"] / o["gsd_mm"] for o in own if o["resolved_mm"]]
    print("against the photo it agrees with most: shows it down to", round(float(np.median(res)), 1), "mm (median of", len(res), "of", len(own), "),",
          round(float(np.median(px)), 1), "of that photo's pixels")


# ---------------------------------------------------------------- what fusing adds to a picture

GAIN_PX = [1.5, 2.0, 2.83, 4.0, 5.66, 8.0, 11.3, 16.0]      # wavelengths, in the frame's own pixels


def gain_one(m: hd.Mesh, reg: dict, cam: dict, photo, frames, at: int) -> dict | None:
    """As fuse.fuse_one(), but the frames before the placed one and those after are laid over each other apart."""
    p, r = np.asarray(reg["p"]), reg["r_m"] / m.mpu
    x0, y0, w, h = hd.window(cam, p, r)
    K = np.array([[cam["fx"], 0, cam["cx"] - 0.5], [0, cam["fy"], cam["cy"] - 0.5], [0, 0, 1]])
    Kn = np.array([[2 * cam["fx"], 0, 2 * (cam["cx"] - 0.5 - x0) + 0.5], [0, 2 * cam["fy"], 2 * (cam["cy"] - 0.5 - y0) + 0.5], [0, 0, 1]])
    m1, m2 = cv2.initUndistortRectifyMap(K, np.array(cam["dist"], float), None, Kn, (2 * w, 2 * h), cv2.CV_32FC1)
    bx0, by0 = max(0, int(np.floor(m1.min())) - fz.PAD), max(0, int(np.floor(m2.min())) - fz.PAD)
    bx1, by1 = min(photo.shape[1], int(np.ceil(m1.max())) + fz.PAD), min(photo.shape[0], int(np.ceil(m2.max())) + fz.PAD)
    g = lambda f: cv2.cvtColor(f[by0:by1, bx0:bx1], cv2.COLOR_BGR2GRAY).astype(np.float32)        # noqa: E731
    ref, eye = g(frames[at]), np.eye(2, 3, dtype=np.float32)
    u, v = m1 - bx0, m2 - by0
    sides = []
    for order in (range(at - 1, -1, -1), range(at + 1, len(frames))):
        last, stack = eye, []
        for k in order:
            got = fz.fit(ref, g(frames[k]), last)
            if got is None or got[1] < fz.CC_LEAST:
                break
            W = last = got[0]
            xk, yk = W[0, 0] * u + W[0, 1] * v + W[0, 2] + bx0, W[1, 0] * u + W[1, 1] * v + W[1, 2] + by0
            one = grey(cv2.remap(frames[k], xk.astype(np.float32), yk.astype(np.float32), cv2.INTER_LANCZOS4))
            stack.append((one - one.mean()) / (one.std() + 1e-6))
        sides.append(stack)
    if min(len(s) for s in sides) < 8:
        return None
    n = min(len(s) for s in sides)
    ok = np.ones(sides[0][0].shape, bool)
    out = {"frames": n, "px": GAIN_PX}
    for key, a, b in (("one", sides[0][n // 2], sides[1][n // 2]),
                      ("fused", np.median(np.stack(sides[0][:n]), 0), np.median(np.stack(sides[1][:n]), 0))):
        rc = sc.ring_correlation(a, b, ok, cell=0.5, bands=GAIN_PX, start=16.0)
        out[key] = dict(zip([str(x) for x in rc["mm"]], rc["corr"]))
        out[key + "_resolved_px"] = rc["resolved_mm"]
    return out


def gain(mesh_id: str) -> list[dict]:
    m = hd.Mesh(mesh_id)
    rec = json.loads((hd.ROOT / "runs" / mesh_id / "regions.json").read_text())
    urls = {x["file"]: x["url"].split("v=")[-1][:11] for x in json.loads((m.dir / "sources.json").read_text())["files"] if x.get("url")}
    cams = {c["name"]: c for c in m.cams}
    wanted: dict[str, list[dict]] = {}
    for reg in rec["regions"]:
        for v in reg["views"]:
            wanted.setdefault(v["name"], []).append((reg, v))
    videos, rows = {}, []
    for name in sorted(wanted):
        vid = urls.get(name)
        files = sorted((hd.ROOT / "videos").glob(f"{vid}.*")) if vid else []
        if not files:
            continue
        if vid not in videos:
            videos[vid] = fz.Video(files[0])
        photo = cv2.imread(str(m.dir / "photos" / name))
        t = videos[vid].when(photo)
        if t is None:
            continue
        frames, at, unlike = videos[vid].around(photo, t)
        if unlike > 6:
            continue
        reg, v = wanted[name][0]        # one region a frame is enough here
        got = gain_one(m, reg, cams[name], photo, frames, at)
        if got:
            rows.append({"mesh": mesh_id, "region": reg["id"], "name": name, "video": vid, "gsd_mm": v["gsd_mm"], **got})
            print(name, got["frames"], "frames a side; one:", got["one_resolved_px"], "px, fused:", got["fused_resolved_px"], "px", flush=True)
    return rows


def gain_table(rows: list[dict]) -> dict:
    """Prints, and returns, what the frames say: apart for videos whose camera stood still (the window slid under half
    a pixel among the frames used: there a second's frames share the codec's blocks, and agree whatever they show)."""
    for r in rows:
        f = hd.ROOT / "fused" / r["mesh"] / r["region"] / f"{r['name']}.json"
        r["moved_px"] = json.loads(f.read_text())["moved_px"][0] if f.exists() else None
    out = {}
    for label, mine in (("camera moving", [r for r in rows if (r["moved_px"] or 0) >= 0.5]), ("camera still", [r for r in rows if (r["moved_px"] or 0) < 0.5])):
        if not mine:
            continue
        rec = {"frames": len(mine), "videos": len({r["video"] for r in mine}), "bands": {}}
        print(f"-- {label}: {len(mine)} frames from {rec['videos']} videos")
        for px in GAIN_PX[::-1]:
            one = [r["one"].get(str(px)) for r in mine if r["one"].get(str(px)) is not None]
            fused = [r["fused"].get(str(px)) for r in mine if r["fused"].get(str(px)) is not None]
            if one:
                rec["bands"][str(px)] = [round(float(np.median(one)), 2), round(float(np.median(fused)), 2)]
                print(f"  {px:5.2f} px: one frame {np.median(one):.2f}, fused {np.median(fused):.2f}")
        for key in ("one", "fused"):
            xs = [r[key + "_resolved_px"] for r in mine if r[key + "_resolved_px"]]
            mm = [r[key + "_resolved_px"] * r["gsd_mm"] for r in mine if r[key + "_resolved_px"]]
            rec[key] = {"px": round(float(np.median(xs)), 2) if xs else None, "mm": round(float(np.median(mm)), 2) if mm else None,
                        "n": len(xs), "none": len(mine) - len(xs)}
            print("  ", key, "repeats down to", rec[key])
        out[label] = rec
    return out


if __name__ == "__main__":
    step, rest = sys.argv[1], sys.argv[2:]
    if step == "texture":
        texture_table(texture(Path(rest[0]) if rest else None))
    elif step == "gain":
        rows = [r for mid in rest for r in gain(mid)]
        (hd.ROOT / "gain.json").write_text(json.dumps(rows))
        gain_table(rows)
    elif step == "gaintable":
        gain_table(json.loads((hd.ROOT / "gain.json").read_text()))
    elif step == "texturetable":
        texture_table(json.loads((hd.ROOT / "texture.json").read_text()))
