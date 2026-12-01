#!/usr/bin/env python3
"""Made-up gym walls for the tests of gymwall.py and holdlib.py: holds of made-up shapes bolted to a flat wall, as the
mesh a capture of it would give (rough, in units that aren't metres, in a frame of its own), with the cameras that
took it.

    shape(seed)                 a hold's shape: how far it stands out at each spot round its middle
    wall(placed, ...)           a wall with holds on it: {V, F, cams, metres_per_unit, frame, placed}
    below(w), front(w)          cameras that only look up at it from the ground, or stand all round each hold
    write_mesh(folder, w)       the wall as a mesh's folder (mesh.glb)
"""
from __future__ import annotations

import math

import numpy as np

from capture_fixture import camera, quat


def shape(seed: int, r: float | None = None, h: float | None = None):
    """A hold's shape, from a seed: an outline that's a wobbly circle, a dome over it that's steeper on one side, and a
    dimple or a knob somewhere on it.

    Returns:
        (f, reach): f(x, y) is how far it stands out (metres) at (x, y) from its middle, arrays or numbers; nothing
        of it is further than reach from its middle.
    """
    rng = np.random.default_rng(1000 + seed)
    r = r or float(rng.uniform(0.035, 0.10))
    h = h or float(rng.uniform(0.018, 0.06))
    amp = rng.uniform(0.06, 0.22, 3)
    phase = rng.uniform(0, 2 * math.pi, 3)
    p, q = float(rng.uniform(2.0, 4.0)), float(rng.uniform(0.45, 1.0))
    lean, way = float(rng.uniform(0.2, 0.7)), float(rng.uniform(0, 2 * math.pi))
    knob = (float(rng.uniform(-0.4, 0.4)) * r, float(rng.uniform(-0.4, 0.4)) * r, float(rng.uniform(0.15, 0.3)) * r, float(rng.uniform(-0.35, 0.35)))

    def f(x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        rho, phi = np.hypot(x, y), np.arctan2(y, x)
        edge = r * (1 + sum(a * np.cos((k + 2) * phi + ph) for k, (a, ph) in enumerate(zip(amp, phase))))
        dome = np.clip(1 - (rho / edge) ** p, 0, None) ** q
        tilt = np.clip(1 + lean * (x * math.cos(way) + y * math.sin(way)) / r, 0.25, 1.75)
        bump = 1 + knob[3] * np.exp(-((x - knob[0]) ** 2 + (y - knob[1]) ** 2) / (2 * knob[2] ** 2))
        return h * dome * tilt * bump
    return f, r * 1.7


def _turn(deg: float):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s], [s, c]])


def wall(placed: list[dict], size=(2.4, 2.0), step: float = 0.005, overhang_deg: float = 15.0, yaw_deg: float = 30.0,
         metres_per_unit: float = 0.37, noise_m: float = 0.001, seed: int = 0, floor: bool = True, shift=(3.0, 0.0, -2.0)) -> dict:
    """A wall with holds on it, as a capture's mesh.

    Args:
        placed: the holds: [{seed, at: (x, y) metres from the wall's bottom left, turn_deg, r, h}] (r, h optional; with
            flat: (half width, height), a flat-topped block instead of the seed's shape).
        size: the wall's width and height, metres. step: its mesh's triangles' short sides.
        overhang_deg, yaw_deg: how far it leans over, and which way it faces. metres_per_unit: the mesh's size.
        noise_m: how rough the mesh is (each vertex moved in and out by about this).
        floor: a floor in front of it too, as flat as it.

    Returns:
        {V, F (the mesh, its own units, +Y up), frame: {o, u, v, n} (the wall's bottom left corner and axes, metres, in
        the mesh's frame scaled to metres), metres_per_unit, placed, size}.
    """
    rng = np.random.default_rng(seed)
    nx, ny = int(size[0] / step) + 1, int(size[1] / step) + 1
    xs, ys = np.arange(nx) * step, np.arange(ny) * step
    X, Y = np.meshgrid(xs, ys)
    Z = np.zeros_like(X)
    for h in placed:
        f, reach = shape(h["seed"], h.get("r"), h.get("h"))
        if h.get("flat"):       # a block with a flat top instead: (half its width, how far it stands out), its sides a centimetre wide
            half, out = h["flat"]
            f, reach = (lambda x, y, half=half, out=out: out * np.clip((half - np.maximum(np.abs(x), np.abs(y))) / 0.01, 0, 1)), half * 1.5
        x0, y0 = h["at"]
        j0, j1 = max(0, int((x0 - reach) / step)), min(nx, int((x0 + reach) / step) + 2)
        i0, i1 = max(0, int((y0 - reach) / step)), min(ny, int((y0 + reach) / step) + 2)
        local = np.stack([X[i0:i1, j0:j1] - x0, Y[i0:i1, j0:j1] - y0], axis=-1) @ _turn(h.get("turn_deg", 0.0))     # row vectors: R(-turn)
        Z[i0:i1, j0:j1] = np.maximum(Z[i0:i1, j0:j1], f(local[..., 0], local[..., 1]))
    Z = Z + rng.normal(0, noise_m, Z.shape)
    o = math.radians(overhang_deg)
    u, v, n = np.array([1.0, 0, 0]), np.array([0, math.cos(o), math.sin(o)]), np.array([0, -math.sin(o), math.cos(o)])
    P = np.multiply.outer(X.ravel(), u) + np.multiply.outer(Y.ravel(), v) + np.multiply.outer(Z.ravel(), n)
    idx = np.arange(nx * ny).reshape(ny, nx)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    F = np.concatenate([np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)])
    if floor:       # a floor from the wall's foot out towards the cameras, coarser
        fs = 0.04
        fx, fz = np.arange(0, size[0] + fs, fs), np.arange(0.0, 2.0 + fs, fs)
        FX, FZ = np.meshgrid(fx, fz)
        FP = np.stack([FX.ravel(), rng.normal(0, noise_m, FX.size), FZ.ravel()], axis=1)
        fidx = np.arange(FX.size).reshape(FX.shape) + len(P)
        a, b, c, d = fidx[:-1, :-1].ravel(), fidx[:-1, 1:].ravel(), fidx[1:, 1:].ravel(), fidx[1:, :-1].ravel()
        F = np.concatenate([F, np.stack([a, c, b], axis=1), np.stack([a, d, c], axis=1)])       # facing up
        P = np.vstack([P, FP])
    yaw = math.radians(yaw_deg)
    R = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
    t = np.asarray(shift, float)
    return {"V": (P @ R.T + t) / metres_per_unit, "F": F, "metres_per_unit": metres_per_unit, "placed": placed, "size": size,
            "frame": {"o": t, "u": R @ u, "v": R @ v, "n": R @ n}}


def _cams(w: dict, spots: list[tuple], prefix: str) -> list[dict]:
    """Cameras at spots given on the wall's own axes: [(from: (x, y, out), at: (x, y))], as its cameras.json: each upright,
    or with the wall's own way up at the top of its picture where it looks straight up or down."""
    fr, k = w["frame"], w["metres_per_unit"]
    world = lambda x, y, z: (fr["o"] + x * fr["u"] + y * fr["v"] + z * fr["n"]) / k  # noqa: E731
    out = []
    for i, (src, dst) in enumerate(spots):
        c, at = world(*src), world(dst[0], dst[1], 0.0)
        fwd = (at - c) / np.linalg.norm(at - c)
        if abs(fwd[1]) < 0.98:
            out.append(camera(f"{prefix}_{i:03d}.jpg", c, at, f=1400.0, size=(1080, 1920)))
            continue
        right = np.cross(fwd, fr["v"])
        right = right / np.linalg.norm(right)
        R = np.array([right, np.cross(fwd, right), fwd])
        out.append({"name": f"{prefix}_{i:03d}.jpg", "q": quat(R), "t": list(-R @ c), "lens": {"model": 2, "width": 1080, "height": 1920, "params": [1400.0, 540.0, 960.0, 0.0]}})
    return out


def front(w: dict) -> list[dict]:
    """Cameras all round each hold, 0.7 m off: square on, and from its left, right, above and below."""
    spots = []
    for h in w["placed"]:
        x, y = h["at"]
        spots += [((x, y, 0.7), (x, y)), ((x - 0.55, y, 0.45), (x, y)), ((x + 0.55, y, 0.45), (x, y)), ((x, y + 0.55, 0.45), (x, y)), ((x, y - 0.55, 0.45), (x, y)),
                  ((x - 0.4, y + 0.4, 0.45), (x, y)), ((x + 0.4, y - 0.4, 0.45), (x, y))]
    return _cams(w, spots, "front")


def below(w: dict, eye: float = -0.6) -> list[dict]:
    """Cameras that only look up at the wall: from below its foot (`eye` up the wall, so under every hold: for a wall
    made with no floor, which they'd be under), a step or two out."""
    width = w["size"][0]
    spots = [((x, eye, out), (x + dx, 1.2)) for x in np.linspace(0.1, width - 0.1, 7) for out in (0.9, 1.5) for dx in (-0.4, 0.0, 0.4)]
    return _cams(w, spots, "below")


def write_mesh(d, w: dict) -> None:
    """A made-up wall as a mesh's folder, as far as gyms.run() and the site's viewer read one: mesh.glb, plain grey."""
    import holdlib
    d.mkdir(parents=True)
    holdlib.write_glb(d / "mesh.glb", w["V"], w["F"], rgb="#b9b6ae", per_vertex=False)
