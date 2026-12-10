"""How well the two surfaces meet under a similarity: the main model's well-seen sparse points against the left-out
side's dense mesh (its vertices), as signed distances along the mesh's local normal. Then a rigid nudge (point-to-plane
ICP; with 'scale', the scale too) to see how far the surfaces themselves would move the join.
Usage: surf.py <similarity json> [out json for the nudged similarity] [scale]"""
import json, sys
sys.path.insert(0, "/j/t")
from jl import *

sim = json.load(open(work / sys.argv[1]))
s, R, t = sim["s"], np.array(sim["R"]), np.array(sim["t"])
m_per = json.load(open(work / "rest-scale.json"))["metres_per_unit"]
main = pycolmap.Reconstruction(str(work / "unpacked" / "model"))
P = np.array([p.xyz for p in main.points3D.values() if p.track.length() >= 4 and p.error < 1.5])
with open("/vp/mesh/mesh.ply", "rb") as f:
    n = 0
    while True:
        line = f.readline().decode().strip()
        if line.startswith("element vertex"):
            n = int(line.split()[-1])
        if line == "end_header":
            break
    V = np.frombuffer(f.read(12 * n), np.float32).reshape(n, 3).astype(float)
tree = cKDTree(V)
print(f"main's well-seen points {len(P)}; the left-out mesh's vertices {len(V)}; {m_per * 100:.1f} cm a unit")

def measure(s, R, t, label, reach=0.10 / m_per):
    Q = (R.T @ (P - t).T).T / s                       # main's points in the left-out frame
    d, j = tree.query(Q, k=12)
    near = d[:, 0] < reach
    nb = V[j[near]]                                   # (m, 12, 3)
    c = nb.mean(1); U, S, Vt = np.linalg.svd(nb - c[:, None, :], full_matrices=False)
    nrm = Vt[:, 2, :]
    flat = S[:, 2] / np.maximum(S[:, 1], 1e-12) < 0.3
    sd = ((Q[near] - c) * nrm).sum(1)
    # normals are unsigned: orient them away from the mesh's centre so the sign means something across the rock
    flip = ((c - V.mean(0)) * nrm).sum(1) < 0
    sd = np.where(flip, -sd, sd); nrm = np.where(flip[:, None], -nrm, nrm)
    a = np.abs(sd[flat]) * m_per * 100
    print(f"{label}: {near.mean() * 100:.1f}% of main's points within 10 cm of the left-out mesh; off its surface a median {np.median(a):.2f} cm "
          f"(75th pct {np.percentile(a, 75):.2f}, 90th {np.percentile(a, 90):.2f}); signed median {np.median(sd[flat]) * m_per * 100:+.2f} cm; "
          f"within 1 cm: {np.mean(a < 1) * 100:.0f}%, 2 cm: {np.mean(a < 2) * 100:.0f}%")
    return Q[near][flat], c[flat], nrm[flat], sd[flat]

Q, c, nrm, sd = measure(s, R, t, "by the tie points")
# point-to-plane ICP in the left-out frame: a small rotation w and shift u of main's points, minimising ((Q + w x Q + u - c) . n)
Rm, tm, km = np.eye(3), np.zeros(3), 1.0
SCALE = len(sys.argv) > 3 and sys.argv[3] == "scale"
for it in range(120):
    keep = np.abs(sd) < np.percentile(np.abs(sd), 80)
    mid = Q[keep].mean(0)
    A = np.column_stack([np.cross(Q[keep], nrm[keep]), nrm[keep], ((Q[keep] - mid) * nrm[keep]).sum(1)]); b = -sd[keep]
    x = np.linalg.lstsq(A, b, rcond=None)[0]
    w, u, g = x[:3], x[3:6], (x[6] if SCALE else 0.0)
    th = np.linalg.norm(w); K = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
    dR = np.eye(3) + K + K @ K / 2 if th < 1e-3 else (np.eye(3) + np.sin(th) / th * K + (1 - np.cos(th)) / th ** 2 * K @ K)
    # q' = (1 + g) dR q + u + (mid - (1 + g) mid) : scaled about the points' middle, so the shift stays small
    k = 1.0 + g
    Rm, tm, km = dR @ Rm, k * dR @ tm + u - g * mid, km * k
    # main's points in the left-out frame are now km Rm q + tm  ->  X_main = (s / km) R Rm^T (q' - tm) + t
    R2 = R @ Rm.T; s2 = s / km; t2 = t - s2 * R2 @ tm
    Q0 = (R2.T @ (P - t2).T).T / s2
    d, j = tree.query(Q0, k=12); near = d[:, 0] < 0.10 / m_per
    nb = V[j[near]]; c = nb.mean(1); U, S, Vt = np.linalg.svd(nb - c[:, None, :], full_matrices=False)
    nrm = Vt[:, 2, :]; flat = S[:, 2] / np.maximum(S[:, 1], 1e-12) < 0.3
    Q, c, nrm = Q0[near][flat], c[flat], nrm[flat]; sd = ((Q - c) * nrm).sum(1)
    if th < 2e-5 and np.linalg.norm(u) * m_per < 2e-4 and abs(g) < 1e-5:
        break
ang = np.degrees(np.arccos(np.clip((np.trace(Rm) - 1) / 2, -1, 1)))
moved = np.median(np.linalg.norm((R2.T @ (P - t2).T).T / s2 - (R.T @ (P - t).T).T / s, axis=1)) * m_per * 100
print(f"the surfaces' own nudge after {it + 1} rounds: {ang:.2f} deg, scale {s:.4f} -> {s2:.4f}, main's points moved a median {moved:.2f} cm")
measure(s2, R2, t2, "after the nudge")
if len(sys.argv) > 2:
    json.dump({"s": s2, "R": R2.tolist(), "t": t2.tolist()}, open(work / sys.argv[2], "w"))
