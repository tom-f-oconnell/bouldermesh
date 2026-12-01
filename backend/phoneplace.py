"""Placing a capture's photos from where the phone's own tracking had them (design.md, "Placing from the phone's
positions"), where COLMAP's mapper left photos out or put some where the tracking doesn't have them.

The tracking's places are good to a few centimetres and degrees, so they only start COLMAP off, as VGGT's do
(vggt_place.py): the matches it already verified are triangulated from them, then everything is refined together, over
the same three rounds. Only the photos of the largest session: another's world sits somewhere else. A photo tied to too
few of the points is left out, as where it is then rests on the tracking alone.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import statistics
import struct
from pathlib import Path
from typing import Callable

import modelcheck
import orientation
import phonedata
import vggt_place

Log = Callable[[str], None]
FILE = "phoneplace.json"    # in work/, then beside the mesh: what was tried and whether it was kept
TIED = modelcheck.UNTIED    # a photo seeing fewer of the points than this isn't kept
PAIR_TIMES = 1.5            # a placing whose cameras are further than this times the other's from their pairs is worse,
PAIR_DEG = 0.25             # and one over this much further, on the pairs both place


def session(blobs: dict[str, dict]) -> list[str]:
    """The photos of the session with the most that were tracked, with a lens, a place and a turn each."""
    by: dict[str, list[str]] = {}
    for n, b in sorted(blobs.items()):
        ar, k = b.get("ar") or {}, b.get("k") or {}
        if isinstance(ar.get("p"), list) and isinstance(ar.get("q"), list) and ar.get("track", "normal") == "normal" and k.get("fx"):
            by.setdefault(str(ar.get("s", "")), []).append(n)
    return max(by.values(), key=len) if by else []


def write_start(path: Path, db: Path, names: list[str], blobs: dict[str, dict]) -> list[str]:
    """A COLMAP text model of these photos as the phone tracked them, with no points; their lens is the middle of the
    phone's own. Returns those the database has, with one lens between them (a capture's photos are from one camera)."""
    con = sqlite3.connect(db)
    try:
        rows = {n: (i, c) for i, n, c in con.execute("SELECT image_id, name, camera_id FROM images")}
        sizes = {c: (w, h) for c, w, h in con.execute("SELECT camera_id, width, height FROM cameras")}
    finally:
        con.close()
    names = [n for n in names if n in rows]
    if not names or len({rows[n][1] for n in names}) != 1:
        return []
    cam = rows[names[0]][1]
    w, h = sizes[cam]
    # a lens is said for the picture as ARCore has it, which may not be the stored photo's size
    k = [blobs[n]["k"] for n in names]
    f = statistics.median(float(x["fx"]) * max(w, h) / max(float(x["w"]), float(x["h"])) for x in k)
    ims = []
    for n in names:
        q, p = blobs[n]["ar"]["q"], blobs[n]["ar"]["p"]
        R = phonedata._turn([float(x) for x in q]).T
        t = -R @ [float(x) for x in p]
        ims.append(f"{rows[n][0]} {q[0]:.12f} {-q[1]:.12f} {-q[2]:.12f} {-q[3]:.12f} {t[0]:.12f} {t[1]:.12f} {t[2]:.12f} {cam} {n}\n")
    path.mkdir(parents=True, exist_ok=True)
    (path / "cameras.txt").write_text(f"{cam} SIMPLE_RADIAL {w} {h} {f:.4f} {w / 2} {h / 2} 0\n")
    (path / "images.txt").write_text("\n".join(ims) + "\n")
    (path / "points3D.txt").write_text("")
    return names


def judged(model: Path, db: Path, blobs: dict[str, dict]) -> dict:
    """A placing to compare: {placed, tied, agree, off, med, pairs: {(photo, photo): degrees}}."""
    cams = orientation.read_cameras(model)
    tied = [c for c in cams if (c.get("seen") or 0) >= TIED]
    got, _, _ = modelcheck.read_model(model)
    t = phonedata.tracked(tied, blobs)
    pairs = {tuple(sorted((a, b))): d for a, b, d in modelcheck.pair_list(got, db)}
    return {"placed": len(cams), "tied": len(tied), "agree": t["agree"] if t else 0, "off": len(t["off"]) if t else 0,
            "med": statistics.median(pairs.values()) if pairs else None, "pairs": pairs}


def better(new: dict, old: dict | None) -> tuple[bool, str]:
    """Whether the phone-started placing is to replace the mapper's, and why (not)."""
    if new["tied"] < 6:
        return False, f"only {new['tied']} of its photos are tied to its points"
    if old is None:
        return True, "nothing else was placed"
    if new["agree"] <= old["agree"]:
        return False, f"{new['agree']} of its photos are where the tracking has them, against {old['agree']}"
    if new["tied"] < old["tied"] and not old["off"]:
        return False, f"it places {new['tied']} photos against {old['tied']}"
    both = sorted(set(new["pairs"]) & set(old["pairs"]))
    if both:
        a, b = (statistics.median(x["pairs"][p] for p in both) for x in (new, old))
        if a > b + PAIR_DEG:
            return False, f"its cameras are {a:.2f} degrees from the pairs both place, against {b:.2f}"
    if new["med"] is not None and old["med"] is not None and new["med"] > PAIR_TIMES * old["med"] + PAIR_DEG:
        return False, f"its cameras are {new['med']:.2f} degrees from their pairs, against {old['med']:.2f}"
    return True, f"{new['agree']} of its photos are where the tracking has them, against {old['agree']}"


def place(colmap: str, db: Path, images: Path, blobs: dict[str, dict], work: Path, log: Log, run: Callable[[list[str]], None]) -> Path | None:
    """The phone-started placing as a binary model in work/model, or None if there's nothing to start from.

    Args:
        colmap: COLMAP's binary. db: its database, with features and verified matches (read only: a copy is used).
        run: runs a command, raising if it fails.
    """
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    mine = work / "database.db"
    src, dst = sqlite3.connect(db), sqlite3.connect(mine)       # its lens differs from the mapper's: not written into the app's own
    try:
        src.backup(dst)
        names = write_start(work / "start", db, session(blobs), blobs)
        if len(names) < phonedata.TRACK_LEAST:
            return None
        cid, _, w, h, f, *_ = (work / "start" / "cameras.txt").read_text().split()
        dst.execute("UPDATE cameras SET model=2, params=?, prior_focal_length=1 WHERE camera_id=?",
                    (struct.pack("<4d", float(f), float(w) / 2, float(h) / 2, 0.0), int(cid)))
        dst.commit()
    finally:
        src.close()
        dst.close()
    model = work / "start"
    for i, (angle, err, _) in enumerate(vggt_place.ROUNDS):
        tri, adj = work / f"t{i}", work / f"b{i}"
        tri.mkdir()
        adj.mkdir()
        log(f"== COLMAP: points from the phone's own places, round {i + 1} of {len(vggt_place.ROUNDS)} (up to {angle}° and {err} px off)")
        run([colmap, "point_triangulator", "--database_path", str(mine), "--image_path", str(images), "--input_path", str(model),
             "--output_path", str(tri), "--clear_points", "1", "--refine_intrinsics", "0",
             "--Mapper.tri_create_max_angle_error", str(angle), "--Mapper.tri_continue_max_angle_error", str(angle),
             "--Mapper.tri_re_max_angle_error", str(angle), "--Mapper.tri_merge_max_reproj_error", str(err),
             "--Mapper.tri_complete_max_reproj_error", str(err), "--Mapper.filter_max_reproj_error", str(err),
             "--Mapper.tri_ignore_two_view_tracks", "0"])
        run([colmap, "bundle_adjuster", "--input_path", str(tri), "--output_path", str(adj), "--BundleAdjustment.refine_focal_length", "1"])
        model = adj
    for again in range(3):      # leaving some out leaves others with fewer points
        loose = unsure(model, blobs)
        if not loose:
            break
        log(f"left out, as their places rest on the tracking alone or aren't where it has them: {', '.join(loose)}")
        (work / "loose.txt").write_text("\n".join(loose) + "\n")
        cut, adj = work / f"cut{again}", work / f"c{again}"
        cut.mkdir()
        adj.mkdir()
        run([colmap, "image_deleter", "--input_path", str(model), "--output_path", str(cut), "--image_names_path", str(work / "loose.txt")])
        if vggt_place.count(cut, "images") < phonedata.TRACK_LEAST:
            return None
        run([colmap, "bundle_adjuster", "--input_path", str(cut), "--output_path", str(adj), "--BundleAdjustment.refine_focal_length", "1"])
        model = adj
    if unsure(model, blobs):
        return None
    out = work / "model"
    model.rename(out)
    return out


def unsure(model: Path, blobs: dict[str, dict]) -> list[str]:
    """The photos of a phone-started model not to keep: those seeing fewer than TIED of its points, those that ended up
    where the tracking doesn't have them, and those that share fewer than TIED points with the largest part that
    holds together so (with nothing between two parts, only the tracking says where they sit: some centimetres)."""
    points = modelcheck.photo_points(model)
    cams = orientation.read_cameras(model)
    t = phonedata.tracked(cams, blobs)
    bad = {n for n, p in points.items() if len(p) < TIED} | set(t["off"] if t else {})
    left, parts = set(points) - bad, []
    while left:
        part = {min(left)}
        seen = set(points[min(left)])
        while joins := {n for n in left - part if len(points[n] & seen) >= TIED}:
            part |= joins
            seen = seen.union(*(points[n] for n in joins))
        left -= part
        parts.append(part)
    return sorted(set(points) - max(parts, key=len, default=set()))


def save(work: Path, rec: dict) -> None:
    (work / FILE).write_text(json.dumps(rec, indent=1))
