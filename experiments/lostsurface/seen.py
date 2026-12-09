"""How many cameras of the old and of the new model have each old surface point in frame (no occlusion test), for the
points the new mesh lost and those it kept."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import lost

old, new, npz = Path(sys.argv[1]), Path(sys.argv[2]), np.load(sys.argv[3])
X, gone = npz["X"].astype(np.float64), ~npz["present"]
(s, R, t), n, res = lost.align(old, new)


def in_frame(d, X, to_new=None):
    names, counts = [], np.zeros(len(X), int)
    per = {}
    for c in json.loads((d / "cameras.json").read_text()):
        Rc, tc = lost.rot(c["q"]), np.array(c["t"])
        Y = X if to_new is None else (to_new[1].T @ (X - to_new[2]).T).T / to_new[0]     # into the old frame
        p = (Rc @ Y.T).T + tc
        L = c["lens"]
        f, cx, cy = L["params"][0], L["params"][1], L["params"][2]
        z = p[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            u, v = f * p[:, 0] / z + cx, f * p[:, 1] / z + cy
        ok = (z > 0) & (u >= 0) & (u < L["width"]) & (v >= 0) & (v < L["height"])
        counts += ok
        per[c["name"]] = ok
    return counts, per


n_old, per_old = in_frame(old, X, (s, R, t))
n_new, per_new = in_frame(new, X)
for label, m in (("kept", ~gone), ("LOST", gone)):
    print(f"{label}: {m.sum():,} points; cameras with it in frame, median old {np.median(n_old[m]):.0f} new {np.median(n_new[m]):.0f}; "
          f"share with <3 old {np.mean(n_old[m] < 3):.1%}, <3 new {np.mean(n_new[m] < 3):.1%}, fewer new than old {np.mean(n_new[m] < n_old[m]):.1%}")
dropped = sorted(set(per_old) - set(per_new))
if dropped:
    only = np.zeros(len(X), bool)
    for nme in dropped:
        only |= per_old[nme]
    print(f"old cameras the new model didn't place: {len(dropped)}; LOST points in frame of one: {np.mean(only[gone]):.1%}, kept points: {np.mean(only[~gone]):.1%}")
# which new cameras (not in old) look at the lost points most
added = [nme for nme in per_new if nme not in per_old]
if added:
    share = np.mean([per_new[nme][gone].mean() for nme in added]), np.mean([per_new[nme][~gone].mean() for nme in added])
    print(f"cameras only the new model has: {len(added)}; an average one has {share[0]:.1%} of the LOST points in frame, {share[1]:.1%} of the kept")
