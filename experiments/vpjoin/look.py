"""Pictures and numbers of the joined mesh against the two it was made from. Run on the host with the repo's venv.

    look.py <main mesh folder> <left-out mesh folder> <joined out folder, or its scene_dense_mesh.ply> <joined model's cameras json> <sim3 json> <photos> <out folder>

The joined model's cameras json: [{name, R, t, f, cx, cy, w, h}] in the main model's frame (cams.py writes it).
Each mesh is drawn as its vertices, shaded by their normals, from web photos' cameras and from a few close-ups'."""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parents[1] / "lostsurface")); sys.path.insert(0, str(Path(__file__).parents[2] / "backend"))
import lost, meshclean

W = 1000


def geometry(glb):
    j, bufs = meshclean._read_glb(Path(glb), check=False)
    P, I, _ = meshclean._geometry(j, bufs)
    return P.astype(np.float64), I


def textured(glb):
    """A textured GLB's vertices with the colour its texture has at each (vertices are per patch, so one colour each)."""
    import io
    j, bufs = meshclean._read_glb(Path(glb), check=False)
    Ps, Cs, Is, UVs, Ts, offset = [], [], [], [], [], 0
    images = {}
    for mi, pi, p in meshclean._primitives(j):
        P = meshclean._accessor(j, bufs, p["attributes"]["POSITION"]).astype(np.float64)
        uv = meshclean._accessor(j, bufs, p["attributes"]["TEXCOORD_0"]).astype(np.float64)
        tex = j["materials"][p["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        src = j["textures"][tex]["source"]
        if src not in images:
            im = j["images"][src]
            if "uri" in im:
                images[src] = np.asarray(Image.open(Path(glb).parent / im["uri"]).convert("RGB"))
            else:
                bv = j["bufferViews"][im["bufferView"]]
                raw = bufs[bv.get("buffer", 0)][bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
                images[src] = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
        t = images[src]; h, w = t.shape[:2]
        x = np.clip((uv[:, 0] % 1.0) * w, 0, w - 1).astype(int); y = np.clip((uv[:, 1] % 1.0) * h, 0, h - 1).astype(int)
        Ps.append(P); Cs.append(t[y, x]); Is.append(meshclean._accessor(j, bufs, p["indices"]).reshape(-1, 3).astype(np.int64) + offset)
        UVs.append(uv % 1.0); Ts.append(np.full(len(Is[-1]), src))
        offset += len(P)
    return np.vstack(Ps), np.vstack(Is), np.vstack(Cs), (np.vstack(UVs), np.concatenate(Ts), images)


def ply(path):
    """A binary PLY mesh as OpenMVS writes it (float vertices, a count byte and three indices a face)."""
    with open(path, "rb") as f:
        nv = nf = 0
        while True:
            line = f.readline().decode().strip()
            if line.startswith("element vertex"):
                nv = int(line.split()[-1])
            if line.startswith("element face"):
                nf = int(line.split()[-1])
            if line == "end_header":
                break
        P = np.frombuffer(f.read(12 * nv), np.float32).reshape(nv, 3).astype(np.float64)
        I = np.frombuffer(f.read(13 * nf), np.dtype([("n", "u1"), ("v", "<u4", 3)]))["v"].astype(np.int64)
    return P, I


def normals(P, I):
    n = np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]])
    out = np.zeros_like(P)
    for k in range(3):
        np.add.at(out, I[:, k], n)
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)


def draw(P, N, cam, tint=(1.0, 1.0, 1.0), I=None, colours=None, tex=None):
    """A mesh from a camera, by a z-buffer: its vertices, and points over every face bigger than a pixel there (so a coarse
    mesh is drawn whole, not as dots). Lit from the camera, or in its own colours (colours a vertex; tex: textured()'s
    (uv, each face's texture, images), read where a face is drawn bigger than a pixel)."""
    R, t, f, cx, cy, w, h = (np.array(cam[k]) if k in ("R", "t") else cam[k] for k in ("R", "t", "f", "cx", "cy", "w", "h"))
    k = W / w; H = int(round(h * k))
    p = (R @ P.T).T + t
    front = p[:, 2] > 1e-6
    u = (f * p[:, 0] / np.where(front, p[:, 2], 1) + cx) * k; v = (f * p[:, 1] / np.where(front, p[:, 2], 1) + cy) * k
    nc = (R @ N.T).T

    def lit(n):
        shade = np.clip(0.35 + 0.65 * np.clip(-n[:, 2], 0, 1) ** 0.7 + 0.25 * (n @ np.array([-0.6, -0.6, -0.5])), 0, 1)
        return shade[:, None] * 235 * np.array(tint)
    ok = front & (u >= 0) & (u < W - 1) & (v >= 0) & (v < H - 1) & (nc[:, 2] < 0.2)
    us, vs, zs = [u[ok]], [v[ok]], [p[ok, 2]]
    cs = [lit(nc[ok]) if colours is None else colours[ok].astype(float)]
    if I is not None:
        near = front & (u > -W) & (u < 2 * W) & (v > -H) & (v < 2 * H)
        F = np.flatnonzero(near[I].all(1))
        a, b, c = I[F, 0], I[F, 1], I[F, 2]
        area = np.abs((u[b] - u[a]) * (v[c] - v[a]) - (u[c] - u[a]) * (v[b] - v[a])) / 2
        big = area > 0.6
        F, a, b, c, area = F[big], a[big], b[big], c[big], area[big]
        n = np.minimum(np.ceil(area * 2.5), 600000).astype(np.int64)
        rep = np.repeat(np.arange(len(F)), n)
        rng = np.random.default_rng(0)
        r1, r2 = rng.random(len(rep)), rng.random(len(rep))
        flip = r1 + r2 > 1
        r1, r2 = np.where(flip, 1 - r1, r1), np.where(flip, 1 - r2, r2)
        w0 = (1 - r1 - r2)[:, None]; w1 = r1[:, None]; w2 = r2[:, None]
        pc = w0 * p[a[rep]] + w1 * p[b[rep]] + w2 * p[c[rep]]              # in the camera's frame, so the depth is true
        nn = w0 * nc[a[rep]] + w1 * nc[b[rep]] + w2 * nc[c[rep]]
        nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-12)
        uu = (f * pc[:, 0] / pc[:, 2] + cx) * k; vv = (f * pc[:, 1] / pc[:, 2] + cy) * k
        keep = (uu >= 0) & (uu < W - 1) & (vv >= 0) & (vv < H - 1) & (nn[:, 2] < 0.2)
        if colours is None:
            col = lit(nn[keep])
        elif tex is None:
            col = (w0 * colours[a[rep]] + w1 * colours[b[rep]] + w2 * colours[c[rep]])[keep]
        else:
            uv, of_face, images = tex
            q = (w0 * uv[a[rep]] + w1 * uv[b[rep]] + w2 * uv[c[rep]])[keep]
            which = of_face[F[rep]][keep]
            col = np.zeros((len(q), 3))
            for src in np.unique(which):
                m = which == src; im = images[src]; hh, ww = im.shape[:2]
                col[m] = im[np.clip(q[m, 1] * hh, 0, hh - 1).astype(int), np.clip(q[m, 0] * ww, 0, ww - 1).astype(int)]
        us.append(uu[keep]); vs.append(vv[keep]); zs.append(pc[keep, 2]); cs.append(col)
    u, v, z, rgb = np.concatenate(us), np.concatenate(vs), np.concatenate(zs), np.vstack(cs)
    img = np.full((H, W, 3), 255, np.uint8); zb = np.full((H, W), np.inf)
    order = np.argsort(-z)                          # far first, near last: the nearest wins
    for du in range(2):
        for dv in range(2):
            x = (u[order] + du).astype(int); y = (v[order] + dv).astype(int)
            zb[y, x] = z[order]
            img[y, x] = rgb[order].astype(np.uint8)
    return img, zb


def crop(img, box):
    x0, y0, x1, y1 = box
    return img[y0:y1, x0:x1]


def main():
    main_dir, rest_dir, out_dir, cams_json, sim_json, photos, dest = map(Path, sys.argv[1:8])
    dest.mkdir(parents=True, exist_ok=True)
    cams = {c["name"]: c for c in json.load(open(cams_json))}
    sim = json.load(open(sim_json)); s, R, t = sim["s"], np.array(sim["R"]), np.array(sim["t"])
    Pm, Im = geometry(main_dir / "mesh.glb")
    Pj, Ij = ply(out_dir) if out_dir.suffix == ".ply" else geometry(out_dir / "mesh.glb")     # a PLY is in the model's frame
    Pr, Ir = ply(rest_dir / "mesh.ply")                 # the left-out side's mesh as OpenMVS left it, in its model's frame
    Pr = s * (R @ Pr.T).T + t
    # each GLB's frame against its model's: from the mesh's own cameras.json (the frame its vertices are in)
    def to_model(mesh_dir, P, model_cams):
        own = json.loads((mesh_dir / "cameras.json").read_text())
        a, b = [], []
        for c in own:
            if c["name"] in model_cams:
                a.append(-lost.rot(c["q"]).T @ np.array(c["t"])); m = model_cams[c["name"]]; b.append(-np.array(m["R"]).T @ np.array(m["t"]))
        k, Rg, tg = lost.umeyama(np.array(a), np.array(b))
        res = np.linalg.norm((k * (Rg @ np.array(a).T).T + tg) - np.array(b), axis=1)
        print(f"{mesh_dir.name}: its frame to the joined model's from {len(a)} cameras, scale {k:.4f}, residual a median {np.median(res):.5f}")
        return k * (Rg @ P.T).T + tg, (k, Rg, tg)
    Pm, (k, Rg, tg) = to_model(main_dir, Pm, cams)
    Pt = Ct = None
    if (out_dir.parent / "joined-out" / "mesh.glb").is_file() and out_dir.suffix == ".ply":     # the textured GLB, in the frame the main mesh's GLB is in
        Pt, It, Ct, tex = textured(out_dir.parent / "joined-out" / "mesh.glb")
        Pt = k * (Rg @ Pt.T).T + tg
        d = cKDTree(Pj).query(Pt[np.random.default_rng(2).permutation(len(Pt))[:100000]])[0]
        print(f"the textured GLB: {len(It):,} faces; its vertices a median {np.median(d):.5f} units from the untextured mesh's")
        Nt = normals(Pt, It)
    m_per = json.load(open(main_dir / "scale.json"))["estimates"][0]["metres_per_unit"]
    print(f"faces: main {len(Im):,}, left-out {len(Ir):,}, joined {len(Ij):,}; {m_per * 100:.1f} cm a unit (main's)")
    # the joined mesh's own frame: is it the model's? its vertices against the two meshes' in the model's frame
    tj = cKDTree(Pj)
    for name, P in (("main", Pm), ("left-out", Pr)):
        sub = P[np.random.default_rng(0).permutation(len(P))[:200000]]
        d = tj.query(sub)[0] * m_per * 100
        print(f"the {name} mesh's surface in the joined mesh: its vertices a median {np.median(d):.2f} cm from the joined mesh's (75th pct {np.percentile(d, 75):.2f}, "
              f"90th {np.percentile(d, 90):.2f}); within 1 cm {np.mean(d < 1) * 100:.0f}%, 3 cm {np.mean(d < 3) * 100:.0f}%, further than 10 cm {np.mean(d > 10) * 100:.0f}%")
    for name, P in (("main", Pm), ("left-out", Pr)):
        d = cKDTree(P).query(Pj[np.random.default_rng(1).permutation(len(Pj))[:300000]])[0] * m_per * 100
        print(f"the joined mesh's vertices within 3 cm of the {name} mesh: {np.mean(d < 3) * 100:.0f}%")
    Nm, Nr, Nj = normals(Pm, Im), normals(Pr, Ir), normals(Pj, Ij)
    for name in sys.argv[8:]:
        cam = cams[name]
        ph = Image.open(photos / name).convert("RGB"); H = int(round(cam["h"] * W / cam["w"]))
        ph = np.asarray(ph.resize((W, H), Image.LANCZOS))
        a, _ = draw(Pm, Nm, cam, (0.75, 0.9, 1.0), Im); b, _ = draw(Pr, Nr, cam, (1.0, 0.85, 1.0), Ir); c, _ = draw(Pj, Nj, cam, I=Ij)
        stem = Path(name).stem
        if Pt is not None:
            Image.fromarray(draw(Pt, Nt, cam, I=It, colours=Ct, tex=tex)[0]).save(dest / f"{stem}.textured.jpg", quality=88)
        for tag, im in (("photo", ph), ("main", a), ("left", b), ("joined", c)):
            Image.fromarray(im).save(dest / f"{stem}.{tag}.jpg", quality=88)
        print("drawn", stem)


if __name__ == "__main__":
    main()
