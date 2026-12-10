"""Where the two meshes cover the same rock: is the joined mesh one surface there, or both laid over each other?
Joined vertices near the main mesh, by how far they are from its surface (its local plane), and the joined mesh's
roughness there against the main mesh's own.   Usage: seam.py <main mesh folder> <left-out mesh folder> <joined ply> <sim3 json>"""
import json, sys
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
sys.path.insert(0, str(Path(__file__).parent))
import look

main_dir, rest_dir, joined, sim_json = map(Path, sys.argv[1:5])
sim = json.load(open(sim_json)); s, R, t = sim["s"], np.array(sim["R"]), np.array(sim["t"])
Pm, Im = look.geometry(main_dir / "mesh.glb"); Pj, Ij = look.ply(joined); Pr, Ir = look.ply(rest_dir / "mesh.ply")
Pr = s * (R @ Pr.T).T + t
cm = json.load(open(main_dir / "scale.json"))["estimates"][0]["metres_per_unit"] * 100
tm, tr = cKDTree(Pm), cKDTree(Pr)
rng = np.random.default_rng(0)

def plane_dist(Q, tree, P, k=16):
    d, j = tree.query(Q, k=k)
    nb = P[j]; c = nb.mean(1); U, S, Vt = np.linalg.svd(nb - c[:, None, :], full_matrices=False)
    return np.abs(((Q - c) * Vt[:, 2, :]).sum(1)) * cm, d[:, 0] * cm

sub = Pj[rng.permutation(len(Pj))[:400000]]
dm = tm.query(sub)[0] * cm; dr = tr.query(sub)[0] * cm
both = (dm < 3) & (dr < 3)
print(f"joined vertices: {np.mean(dm < 3) * 100:.0f}% near the main mesh, {np.mean(dr < 3) * 100:.0f}% near the left-out mesh, {both.mean() * 100:.0f}% near both, "
      f"{np.mean((dm >= 3) & (dr >= 3)) * 100:.1f}% near neither")
Q = sub[both]
pm, nm = plane_dist(Q, tm, Pm); pr, nr = plane_dist(Q, tr, Pr)
print(f"where both cover ({len(Q)} sampled vertices): off the main mesh's surface a median {np.median(pm):.2f} cm (90th pct {np.percentile(pm, 90):.2f}, 99th {np.percentile(pm, 99):.2f}); "
      f"off the left-out mesh's a median {np.median(pr):.2f} cm (90th {np.percentile(pr, 90):.2f})")
print(f"  on the main mesh's surface (within 1 mm): {np.mean(pm < 0.1) * 100:.0f}%; within 3 mm: {np.mean(pm < 0.3) * 100:.0f}%; over 5 mm off: {np.mean(pm > 0.5) * 100:.1f}%")
# the main mesh's own vertices in the same places, against the left-out mesh: how far apart the two surfaces are there
M = Pm[rng.permutation(len(Pm))[:400000]]; M = M[tr.query(M)[0] * cm < 3]
gm, _ = plane_dist(M, tr, Pr)
print(f"the two meshes' surfaces there are a median {np.median(gm):.2f} cm apart (90th pct {np.percentile(gm, 90):.2f})")
# roughness: each vertex against the plane of its own mesh's neighbours within reach
def rough(P, where, k=24):
    tree = cKDTree(P); sel = where[rng.permutation(len(where))[:60000]]
    d, j = tree.query(sel, k=k)
    nb = P[j]; c = nb.mean(1); U, S, Vt = np.linalg.svd(nb - c[:, None, :], full_matrices=False)
    return S[:, 2] / np.sqrt(k) * cm, d[:, -1] * cm
rj, reach_j = rough(Pj, Q); rm_, reach_m = rough(Pm, M)
print(f"roughness there (thickness of each vertex's 24 nearest): joined a median {np.median(rj) * 10:.2f} mm over {np.median(reach_j) * 10:.1f} mm; main alone {np.median(rm_) * 10:.2f} mm over {np.median(reach_m) * 10:.1f} mm")
