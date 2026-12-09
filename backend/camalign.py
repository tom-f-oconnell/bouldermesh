"""Lining one placing of some photos up with another, by the cameras both have: the scale, rotation and shift that take
the first's world to the second's. For telling what a mesh's remake lost of it (lostsurface.py) and carrying its dense
cloud over to it (densecloud.py), where the photos were placed again and nothing else ties the two.

Robust to cameras one placing has elsewhere (House Boulder's two versions, Dec 2026: 18 cameras in both, one of them
70 times the boulder's size away in the older, which a least-squares fit of the centres follows): the rotation most
cameras' own agree on, the scale their spacings do, the shift their centres do; then a least-squares fit of the
cameras that agree, where their centres span enough to hold one.
"""
from __future__ import annotations

import json
from pathlib import Path

LEAST = 3           # cameras in both for the two to be lined up
AGREE_DEG = 3.0     # cameras whose own rotations give the world's within this of each other agree
SPAN = 0.05         # centres whose second spread is under this share of their first are on a line: no fit of them


def rotation(q) -> "np.ndarray":
    """The rotation matrix of a quaternion (w, x, y, z)."""
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def cameras(source) -> dict:
    """{photo: (world-to-camera rotation, centre)} of a mesh's cameras.json (its folder, the file, or its list)."""
    import numpy as np
    if isinstance(source, (str, Path)):
        path = Path(source)
        source = json.loads((path / "cameras.json" if path.is_dir() else path).read_text())
    out = {}
    for c in source:
        R = rotation(c["q"])
        out[c["name"]] = (R, -R.T @ np.asarray(c["t"], dtype=float))
    return out


def umeyama(A, B) -> tuple:
    """(s, R, t) with B ~ s R A + t, least squares."""
    import numpy as np
    ma, mb = A.mean(0), B.mean(0)
    X, Y = A - ma, B - mb
    U, S, Vt = np.linalg.svd(Y.T @ X / len(A))
    D = np.diag([1, 1, np.sign(np.linalg.det(U) * np.linalg.det(Vt))])
    R = U @ D @ Vt
    s = np.trace(np.diag(S) @ D) / max((X ** 2).sum() / len(A), 1e-300)
    return float(s), R, mb - s * R @ ma


def _angles(Rs, R) -> "np.ndarray":
    """Degrees between each of the rotations Rs (n, 3, 3) and R."""
    import numpy as np
    tr = np.einsum("nij,ij->n", Rs, R)
    return np.degrees(np.arccos(np.clip((tr - 1) / 2, -1, 1)))


def similarity(a: dict, b: dict) -> dict | None:
    """What takes placing a's world to placing b's, from the cameras both have (cameras()).

    Returns:
        {s, R, t (b ~ s R a + t), shared, agree (the cameras the fit is of), residual (their centres' median miss, as
        a share of their spread)}; None with fewer than LEAST shared, or agreeing.
    """
    import numpy as np
    names = sorted(set(a) & set(b))
    if len(names) < LEAST:
        return None
    Ca, Cb = np.array([a[n][1] for n in names]), np.array([b[n][1] for n in names])
    Rw = np.array([b[n][0].T @ a[n][0] for n in names])      # the world's rotation, as each camera has it
    tried = range(len(names)) if len(names) <= 60 else np.random.default_rng(0).choice(len(names), 60, replace=False)
    best = max((_angles(Rw, Rw[i]) < AGREE_DEG for i in tried), key=lambda ok: ok.sum())
    if best.sum() < LEAST:
        return None
    U, _, Vt = np.linalg.svd(Rw[best].sum(0))
    R = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    idx = np.flatnonzero(best)
    i, j = np.triu_indices(len(idx), 1)
    if len(i) > 4000:
        pick = np.random.default_rng(0).choice(len(i), 4000, replace=False)
        i, j = i[pick], j[pick]
    da, db = np.linalg.norm(Ca[idx[i]] - Ca[idx[j]], axis=1), np.linalg.norm(Cb[idx[i]] - Cb[idx[j]], axis=1)
    apart = da > 1e-9 * max(float(da.max()), 1e-300)
    if not apart.any():
        return None
    s = float(np.median(db[apart] / da[apart]))
    t = np.median(Cb[idx] - s * (R @ Ca[idx].T).T, axis=0)

    def miss(s, R, t):
        return np.linalg.norm(s * (R @ Ca.T).T + t - Cb, axis=1)

    spread = float(np.median(np.linalg.norm(Cb[idx] - np.median(Cb[idx], axis=0), axis=1))) or 1e-300
    r = miss(s, R, t)
    agree = best & (r <= max(3 * float(np.median(r[best])), 0.02 * spread))
    if agree.sum() >= 4:
        sv = np.linalg.svd(Ca[agree] - Ca[agree].mean(0), compute_uv=False)
        if sv[1] > SPAN * sv[0]:
            s2, R2, t2 = umeyama(Ca[agree], Cb[agree])
            if np.median(miss(s2, R2, t2)[agree]) <= np.median(r[agree]):
                s, R, t = s2, R2, t2
                r = miss(s, R, t)
    return {"s": s, "R": R, "t": t, "shared": len(names), "agree": int(agree.sum()),
            "residual": float(np.median(r[agree]) / spread) if agree.any() else None}


def apply(T: dict, X) -> "np.ndarray":
    """Points of the first placing's world in the second's."""
    return T["s"] * (X @ T["R"].T) + T["t"]
