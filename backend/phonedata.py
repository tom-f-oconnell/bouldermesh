"""What BoulderMesh's phone apps record with each photo they take (app/), and what a mesh made from such photos learns
from it: which way is down, how big it is, and where it is.

Each photo carries its readings in its own file, so that they go wherever the photo does (a project's photos, a
machine's job): in the EXIF UserComment, as MARK followed by JSON. app/FORMAT.md has every field. Those used here:

  down       gravity, a unit vector in the stored pixels' axes: x along the rows, y down the columns, z the way the camera
             looks (as orientation.down_in_image() gives an iPhone's); down_src where it came from ("turn": a turn on the
             spot in the same spell of tracking, how far off likely in down_exp; "ar"; "accel"), read by orientation.py
  ar         {s, p}: the phone's place when it was taken, in metres, in the frame its motion tracking (ARKit, ARCore)
             kept for session s: +Y up
  gps        {lat, lng, acc}: its fix then, and how far off it says that may be, in metres

Where the camera pointed is in the standard GPSImgDirection, from true north, which heading.py reads already.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

MARK = b"BMSH1:"
EXIF_IFD, USER_COMMENT = 0x8769, 0x9286
AR_SD = 0.02            # log sd of a scale from motion tracking, however well its places fit: its own drift
AR_MIN = 4              # photos of one session a scale from it needs
AR_SPREAD = 0.3         # metres its places have to be spread over (rms), to say anything of scale
TRACK_LEAST = 4         # placed photos of one session that tracked() needs
TRACK_M = 0.15          # metres a camera may be from where the phone's tracking has it, and
TRACK_SHARE = 0.05      # the share of the others' spread it may (tracking drifts as it goes), and
TRACK_DEG = 10.0        # how far it may be turned from it
TRACK_TRIES = 4000      # pairs of cameras tried for what most agree on
GPS_MIN = 4             # photos with fixes a position needs
GPS_WORST = 25.0        # metres: a fix that says it may be further off than this isn't used
EARTH = 6378137.0


def parse(comment) -> dict | None:
    """The readings in an EXIF UserComment, as bytes or text (with or without its 8-byte character code)."""
    raw = comment.encode("utf-8", "replace") if isinstance(comment, str) else bytes(comment or b"")
    at = raw.find(MARK)
    for codec in ("utf-16-le", "utf-16-be") if at < 0 else ():     # written as Unicode: two bytes a character, either way round
        wide = raw.find(MARK.decode().encode(codec))
        if wide >= 0:
            raw, at = raw[wide:].decode(codec, "replace").encode("utf-8", "replace"), 0
            break
    if at < 0:
        return None
    try:
        blob = json.loads(raw[at + len(MARK):].split(b"\0", 1)[0].decode("utf-8", "replace"))
    except ValueError:
        return None
    return blob if isinstance(blob, dict) else None


def read(path: Path) -> dict | None:
    """A photo's readings, or None if an app didn't take it."""
    from PIL import Image
    try:
        with Image.open(path) as im:
            comment = im.getexif().get_ifd(EXIF_IFD).get(USER_COMMENT)
    except Exception:
        return None
    return parse(comment) if comment else None


def down(blob: dict | None) -> list[float] | None:
    """Its gravity reading, a unit vector in the stored pixels' axes, or None if it has none worth using."""
    v = (blob or {}).get("down")
    if not isinstance(v, list) or len(v) != 3 or not all(isinstance(x, (int, float)) for x in v):
        return None
    size = math.sqrt(sum(x * x for x in v))
    return [x / size for x in v] if 0.5 < size < 1.5 else None


def _centre(cam: dict):
    import numpy as np
    w, x, y, z = cam["q"]
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                  [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                  [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])
    return -R.T @ np.asarray(cam["t"], float)


def similarity(X, Y) -> tuple[float, "object", "object"]:
    """The scale, rotation and shift taking points X onto Y, least squares (Umeyama): Y ~ s R X + t."""
    import numpy as np
    X, Y = np.asarray(X, float), np.asarray(Y, float)
    mx, my = X.mean(axis=0), Y.mean(axis=0)
    A, B = X - mx, Y - my
    U, S, Vt = np.linalg.svd(B.T @ A / len(X))
    D = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        D[2, 2] = -1
    R = U @ D @ Vt
    s = float(np.trace(np.diag(S) @ D) / (A * A).sum() * len(X))
    return s, R, my - s * R @ mx


def session_fits(cams: list[dict], blobs: dict[str, dict]) -> dict[str, dict]:
    """How each motion-tracking session's world sits in the model, from the photos of it that were placed: the
    scale, turn and shift taking the model's coordinates to the session's (AR ~ s R model + t). Places the two disagree
    on (a photo misplaced, tracking that jumped) are left out, twice over. Sessions with fewer than AR_MIN photos left,
    or spread over less than AR_SPREAD metres, are left out.

    Returns:
        {session: {s, R, t, n, of, rms_m, spread_m}}.
    """
    import numpy as np
    by: dict[str, list[tuple]] = {}
    for cam in cams:
        ar = (blobs.get(cam["name"]) or {}).get("ar") or {}
        p = ar.get("p")
        if isinstance(p, list) and len(p) == 3 and ar.get("track", "normal") == "normal":
            by.setdefault(str(ar.get("s", "")), []).append((_centre(cam), np.asarray(p, float)))
    out = {}
    for session, pairs in sorted(by.items()):
        X, Y = np.array([a for a, _ in pairs]), np.array([b for _, b in pairs])
        keep = np.ones(len(X), bool)
        for _ in range(3):
            if keep.sum() < AR_MIN:
                break
            s, R, t = similarity(X[keep], Y[keep])
            off = np.linalg.norm(Y - (s * (R @ X.T).T + t), axis=1)
            again = off <= max(0.05, 3 * 1.4826 * float(np.median(off[keep])))
            if (again == keep).all():
                break
            keep = again
        n = int(keep.sum())
        if n < AR_MIN:
            continue
        s, R, t = similarity(X[keep], Y[keep])
        spread = float(np.sqrt(((Y[keep] - Y[keep].mean(axis=0)) ** 2).sum(axis=1).mean()))
        if spread < AR_SPREAD or s <= 0:
            continue
        rms = float(np.sqrt((np.linalg.norm(Y[keep] - (s * (R @ X[keep].T).T + t), axis=1) ** 2).mean()))
        out[session] = {"s": s, "R": R, "t": t, "n": n, "of": len(pairs), "rms_m": rms, "spread_m": spread}
    return out


def _turn(q):
    """The rotation matrix of a quaternion (w, x, y, z)."""
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def _degrees(R) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, (float(R.trace()) - 1) / 2))))


def tracked(cams: list[dict], blobs: dict[str, dict]) -> dict | None:
    """How a model's cameras sit against the phone's own tracking of where each was and how it was turned, which doesn't
    depend on the photos' matches. For each session, the most photos that agree on one similarity are found (from pairs
    of cameras, whose turns give the rotation: three places would not say it where they lie along a line), and the rest
    are off: further than TRACK_M (or TRACK_SHARE of how far the agreeing ones are spread) or turned more than
    TRACK_DEG. It says where the two disagree, not which is right: tracking can jump or drift.

    Returns:
        {photos, agree, sessions, off: {photo: [metres, degrees]}} of the placed photos whose session has TRACK_LEAST or
        more, or None if no session has.
    """
    import numpy as np
    by: dict[str, list[tuple]] = {}
    for cam in cams:
        ar = (blobs.get(cam["name"]) or {}).get("ar") or {}
        p, q = ar.get("p"), ar.get("q")
        if isinstance(p, list) and len(p) == 3 and isinstance(q, list) and len(q) == 4 and ar.get("track", "normal") == "normal":
            by.setdefault(str(ar.get("s", "")), []).append(
                (cam["name"], _centre(cam), _turn(cam["q"]).T, np.asarray(p, float), _turn(q)))
    photos = agree = sessions = 0
    off: dict[str, list[float]] = {}
    for got in by.values():
        if len(got) < TRACK_LEAST:
            continue
        sessions += 1
        X, Y = np.array([g[1] for g in got]), np.array([g[3] for g in got])
        turns = np.array([g[4] @ g[2].T for g in got])       # what takes the model's axes to the session's, as each photo has it
        best = None
        pairs = [(i, j) for i in range(len(got)) for j in range(i + 1, len(got))]
        for i, j in pairs[::max(1, len(pairs) // TRACK_TRIES)]:
            if _degrees(turns[i].T @ turns[j]) > TRACK_DEG:
                continue
            d, e = turns[i] @ (X[j] - X[i]), Y[j] - Y[i]
            if np.linalg.norm(e) < TRACK_M or d @ e <= 0:
                continue
            s = float(d @ e / (d @ d))
            t = (Y[i] + Y[j] - s * turns[i] @ (X[i] + X[j])) / 2
            far = np.linalg.norm(Y - (s * (turns[i] @ X.T).T + t), axis=1)
            ok = (far <= TRACK_M) & (np.einsum("nij,ij->n", turns, turns[i]) >= 1 + 2 * math.cos(math.radians(TRACK_DEG)))
            if best is None or (ok.sum(), -far[ok].sum()) > (best[0].sum(), -best[1]):
                best = (ok, far[ok].sum())
        photos += len(got)
        if best is None or best[0].sum() < 3:
            off.update({g[0]: None for g in got})
            continue
        ok = best[0]
        for _ in range(4):      # fitted to those that agree, and who agrees told again by that fit
            s, R, t = similarity(X[ok], Y[ok])
            U, _, Vt = np.linalg.svd(sum(turns[ok]))        # their mean turn: steadier than the places' where those are near a line
            R = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
            A, B = (R @ (X[ok] - X[ok].mean(axis=0)).T).T, Y[ok] - Y[ok].mean(axis=0)
            s = float((A * B).sum() / (A * A).sum())
            t = Y[ok].mean(axis=0) - s * R @ X[ok].mean(axis=0)
            far = np.linalg.norm(Y - (s * (R @ X.T).T + t), axis=1)
            spread = float(np.sqrt(((Y[ok] - Y[ok].mean(axis=0)) ** 2).sum(axis=1).mean()))
            turned = np.array([_degrees(R.T @ g) for g in turns])
            now = (far <= max(TRACK_M, TRACK_SHARE * spread)) & (turned <= TRACK_DEG)
            if now.sum() < 3 or (now == ok).all():
                break
            ok = now
        agree += int(ok.sum())
        off.update({g[0]: [round(float(far[k]), 3), round(float(turned[k]), 1)] for k, g in enumerate(got) if not ok[k]})
    return {"photos": photos, "agree": agree, "sessions": sessions, "off": off} if photos else None


def scale_estimates(cams: list[dict], blobs: dict[str, dict]) -> list[dict]:
    """A scale from each motion-tracking session whose photos were placed (session_fits()): how far apart the phone
    says they were taken, against how far apart the model has them.

    Returns:
        For scale.combine(): [{kind: "phone", metres_per_unit, sd, n, of, session, rms_m, spread_m}].
    """
    return [{"kind": "phone", "metres_per_unit": round(f["s"], 6), "sd": round(float(math.hypot(AR_SD, f["rms_m"] / f["spread_m"] / math.sqrt(f["n"]))), 4),
             "n": f["n"], "of": f["of"], "session": session, "rms_m": round(f["rms_m"], 3), "spread_m": round(f["spread_m"], 2)}
            for session, f in session_fits(cams, blobs).items()]


def to_model(fit: dict, p) -> list[float]:
    """A point in a session's world (metres, as its photos' ar.p) in the model's coordinates, by session_fits()'s fit of it."""
    import numpy as np
    return [float(x) for x in fit["R"].T @ (np.asarray(p, float) - fit["t"]) / fit["s"]]


HOLD_WALL_M = 0.6      # the wall this far round a hold being captured (from its edge) is part of what's captured


def hold_discs(rec: dict, found: dict[str, dict]) -> dict[str, list]:
    """Where the holds of a capture to add holds to a gym's library (mode "holds"), and the wall round each, are in its
    photos, by the phone's own tracking: {photo: [[u, v, radius] in pixels]}. Empty for any other capture.

    Args:
        rec: the capture's record. found: its photos' readings (blobs()).
    """
    if not isinstance(rec, dict) or rec.get("mode") != "holds":
        return {}
    gym = rec.get("gym") if isinstance(rec.get("gym"), dict) else {}
    size = {str(h.get("id")): h.get("r_m") for h in gym.get("holds") or [] if isinstance(h, dict)}
    out: dict[str, list] = {}
    for name, blob in found.items():
        ar, k = blob.get("ar") or {}, blob.get("k") or {}
        try:
            fx, fy, cx, cy = (float(k[a]) for a in ("fx", "fy", "cx", "cy"))
            w, x, y, z = (float(a) for a in ar["q"])
            R = [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                 [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                 [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]
            for m in rec.get("marked") or []:
                if m.get("s") != ar.get("s"):
                    continue
                d = [float(a) - float(b) for a, b in zip(m["p"], ar["p"])]
                cx_, cy_, depth = (sum(R[i][j] * d[i] for i in range(3)) for j in range(3))
                if depth > 0.05:
                    r = min(float(size.get(str(m.get("id"))) or 0.1), 0.5) + HOLD_WALL_M
                    out.setdefault(name, []).append([round(cx + fx * cx_ / depth, 1), round(cy + fy * cy_ / depth, 1), round(fx * r / depth, 1)])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def position(cams: list[dict], blobs: dict[str, dict], metres_per_unit: float, point=None, north: float | None = None) -> dict | None:
    """Where a levelled mesh is, from the GPS fixes of its placed photos: the phone's places around it, as the model
    has them, turned and shifted onto their fixes. Fixes far from the rest are left out.

    Args:
        metres_per_unit: its scale.
        point: the point of the mesh to place (its own coordinates); its origin if None.
        north: its heading if known (heading.py's deg: the compass bearing of its -Z axis), used where the fixes are too
            close together to say which way it faces.

    Returns:
        {lat, lng, acc_m (a standard error, counting fixes within 10 s of each other as one), n, of, heading_deg and
        heading_se_deg (None if the fixes couldn't say), heading_from ("gps", "given" or None)}, or None with too few.
    """
    import numpy as np
    rows = []
    for cam in cams:
        blob = blobs.get(cam["name"]) or {}
        g = blob.get("gps") or {}
        try:
            lat, lng, acc = float(g["lat"]), float(g["lng"]), float(g.get("acc") or 10.0)
        except (KeyError, TypeError, ValueError):
            continue
        if acc <= GPS_WORST and abs(lat) <= 90 and abs(lng) <= 180:
            c = _centre(cam)
            rows.append((c[0] * metres_per_unit, c[2] * metres_per_unit, lat, lng, max(acc, 1.0), float(blob.get("t") or 0)))
    if len(rows) < GPS_MIN:
        return None
    a = np.array(rows)
    lat0, lng0 = float(np.median(a[:, 2])), float(np.median(a[:, 3]))
    east = np.radians(a[:, 3] - lng0) * EARTH * math.cos(math.radians(lat0))
    nrth = np.radians(a[:, 2] - lat0) * EARTH
    w = 1 / a[:, 4] ** 2
    keep = np.ones(len(a), bool)
    for _ in range(3):
        ww = w * keep
        mx, mz = np.average(a[:, 0], weights=ww), np.average(a[:, 1], weights=ww)
        me, mn = np.average(east, weights=ww), np.average(nrth, weights=ww)
        dx, dz, de, dn = a[:, 0] - mx, a[:, 1] - mz, east - me, nrth - mn
        # in the mesh's frame -Z is its north and +X its east (heading._bearing()): turned by H, a point (x, z) is
        # (x cos H - z sin H) east and (-x sin H - z cos H) north of the middle
        num = float(np.sum(ww * (-de * dz - dn * dx)))
        den = float(np.sum(ww * (de * dx - dn * dz)))
        radius = float(np.sqrt(np.average(dx * dx + dz * dz, weights=ww)))
        H = math.atan2(num, den)
        told = radius > 0 and math.hypot(num, den) > 0
        use = H if told else math.radians(north or 0.0)
        pe = dx * math.cos(use) - dz * math.sin(use)
        pn = -dx * math.sin(use) - dz * math.cos(use)
        off = np.hypot(de - pe, dn - pn)
        again = off <= max(3.0, 3 * 1.4826 * float(np.median(off[keep])))
        if (again == keep).all() or again.sum() < GPS_MIN:
            break
        keep = again
    n = int(keep.sum())
    times = np.sort(a[keep, 5])
    independent = max(1, 1 + int(np.sum(np.diff(times) > 10))) if times[-1] > 0 else max(1, n // 5)
    resid = float(np.sqrt(np.average(off[keep] ** 2, weights=w[keep])))
    heading_se = math.degrees(max(resid, 1.0) / (radius * math.sqrt(independent))) if radius > 0.5 else None
    by_gps = told and heading_se is not None and heading_se <= 25
    if not by_gps and north is not None:
        use = math.radians(north)
    px, pz = (0.0, 0.0) if point is None else (float(point[0]) * metres_per_unit, float(point[2]) * metres_per_unit)
    e = me + (px - mx) * math.cos(use) - (pz - mz) * math.sin(use)
    nn = mn - (px - mx) * math.sin(use) - (pz - mz) * math.cos(use)
    return {"lat": round(lat0 + math.degrees(nn / EARTH), 7), "lng": round(lng0 + math.degrees(e / (EARTH * math.cos(math.radians(lat0)))), 7),
            "acc_m": round(max(resid, float(np.median(a[keep, 4]))) / math.sqrt(independent), 2), "n": n, "of": len(a),
            "heading_deg": round(math.degrees(H) % 360, 1) if by_gps else None,
            "heading_se_deg": round(heading_se, 1) if by_gps else None,
            "heading_from": "gps" if by_gps else "given" if north is not None else None}


def blobs(photos: Path, names: list[str]) -> dict[str, dict]:
    """The readings of those of these photos an app took, by name."""
    out = {}
    for n in names:
        b = read(photos / n)
        if b:
            out[n] = b
    return out
