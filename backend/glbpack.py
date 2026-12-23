"""Copies of a reconstruction's GLB made for the viewer to download, while the GLB itself stays as it is, for downloads and
everything else on the server. glbpack.mjs makes them with meshoptimizer, run by node or deno (the Docker image's):

  packed/<stem>.full.glb          the same faces, compressed (Caveman: 35 MB to 6.9 MB)
  packed/<stem>.preview.glb       for a mesh of at least twice the faces a preview is to have (the admin page's
                                  viewer.preview_faces, PREVIEW_FACES by default), simplified to about that many
                                  (Caveman, to 150,000: 1.1 MB), to show while the rest comes
  packed/<stem>.middle.glb        for a mesh of at least twice MIDDLE_FACES, simplified to about that many: what phones
                                  get in place of every face (only big meshes need it: 149 of 928 packed on Nov 28)
  packed/<stem>.<lod>.faces.bin   which of the GLB's own faces each of a packed one's comes from, so its cleanup applies
  packed/<stem>.json              what was made, from which version of the GLB: written last, so it says the rest is there

Simplified copies keep the rock around holds marked on the mesh (its sets of beta) closer to the source than the rest
(holds_of()): a hold's few centimetres of shape matter more than as many of blank rock. They're made again when its
holds move, come or go.

They're kept beside the GLB they're made from: mesh.glb, permitted/mesh.glb, or the untextured copy (meshclean.py).
"""
from __future__ import annotations

import glbjson
import json
import os
import shutil
import signal
import struct
import subprocess
import time
from pathlib import Path
from typing import Callable

Log = Callable[[str], None]
VERSION = 1
LODS = ("full", "middle", "preview")
DIR = "packed"
PREVIEW_FACES = 150_000     # about 1 MB; 0: no previews
MIDDLE_FACES = 500_000      # 20 MB of a phone's graphics memory, against 124 MB for Spots of Time's 3.1M (1M until Nov 28)
# how copies are made (a record's "simplified"): 4, since those of several primitives are made with their seams closed
# squeezing no face (2 and 3: many were; none: one by one, so they parted), and on one grid where their own would be coarse;
# those of one are as they were before any of that (none and 3; by 2 they came out worse)
SIMPLIFIED = 4
# in every GLB the site gives out: its copies for viewing (glbpack.mjs, which has its own copy of it) and downloads (marked())
COPYRIGHT = ("BoulderMesh (https://boulderme.sh) and the photographers whose photos it was made from. Not licensed for "
             "copying or redistribution without permission.")
SCRIPT = Path(__file__).with_name("glbpack.mjs")
LACKED = "this machine's image hasn't node, which makes copies for viewing"
TRIES = 3                   # at packing a mesh, should Node crash (_run())
HOLD_BEYOND_M = 0.05        # the rock kept closer around a hold: this far beyond its reach (r_m, or beta.HOLD_R_M)
HOLD_ERROR_M = 0.002        # the most a simplified copy moves it
HOLD_R_M = 0.075            # beta.HOLD_R_M: a hold's reach, where it isn't given


def runtime() -> list[str] | None:
    """The command that runs glbpack.mjs here, or None."""
    if shutil.which("node"):
        return ["node", str(SCRIPT)]
    if shutil.which("deno"):
        return ["deno", "run", "--allow-read", "--allow-write", "--no-prompt", str(SCRIPT)]
    return None


def available() -> bool:
    return runtime() is not None


def stamp(src: Path) -> list[int]:
    st = src.stat()
    return [st.st_size, st.st_mtime_ns]


def _record_file(src: Path) -> Path:
    return src.parent / DIR / f"{src.stem}.json"


def record(src: Path, offloaded: bool = False) -> dict | None:
    """What was packed from src, if from this version of it and of the packer; else None. offloaded: src is in the
    backup (an older version's, offload_step()), and its copies are taken as they were, never made again."""
    try:
        r = json.loads(_record_file(src).read_text())
        now = None if offloaded else stamp(src)
    except (OSError, json.JSONDecodeError):
        return None
    if r.get("version") != VERSION or not offloaded and r.get("source") != now:
        return None
    if offloaded:
        return r
    if r.get("simplified") != SIMPLIFIED and "primitives" not in r:
        r["primitives"] = _primitives(src, now)     # packed before SIMPLIFIED: whether that changed its copies (lacking())
    if r.get("preview") or r.get("middle"):
        now = cut_of(src)
        if now != r.get("cut"):
            r["cut_now"] = now      # cut since, or by what no copy of it was made by: lacking()
        held = holds_token(holds_of(src))
        if held != r.get("holds"):
            r["holds_now"] = held   # holds marked, moved or taken away since: lacking()
        if not r.get("filled") and (r.get("primitives") or _primitives(src, stamp(src))) > 1 and r.get("textures"):
            r["unfilled"] = True    # its textures' copies, from before their unused areas were filled (texcopies.py): made again
    return r


_prims: dict[Path, tuple[list[int], int]] = {}      # a GLB's primitives, by its stamp: read once, as every list of meshes asks


def _primitives(src: Path, at: list[int]) -> int:
    hit = _prims.get(src)
    if not hit or hit[0] != at:
        try:
            j = _header(src)
            hit = (at, sum(len(m.get("primitives", [])) for m in j.get("meshes", [])))
        except (OSError, ValueError, struct.error):
            hit = (at, 0)
        _prims[src] = hit
    return hit[1]


def lacking(rec: dict, preview_faces: int, middle_faces: int = MIDDLE_FACES) -> set[str]:
    """Which of a mesh's copies (LODS) aren't what would be made now, by its record, for previews of preview_faces faces
    (or none, if 0) and middle copies of middle_faces: to be made, dropped, or looked at (unsure()). Each on its own, so
    that a change to one leaves the others, and what's made from them, as they were.

    How copies are made changed (SIMPLIFIED) for meshes of several primitives only, whose copies parted where those meet,
    or had holes there. None of the 10 of one primitive measured had either."""
    big = lambda least: bool(least) and rec.get("source_faces", 0) >= 2 * least  # noqa: E731
    how, one = rec.get("simplified"), rec.get("primitives") == 1
    as_now = how == SIMPLIFIED or (one and how in (None, 3))
    out = set() if as_now or one else {"full"}
    for lod, target, want in (("preview", rec.get("preview_target", PREVIEW_FACES), preview_faces),
                              ("middle", rec.get("middle_target"), middle_faces)):
        if bool(rec.get(lod)) != big(want) or (rec.get(lod) and (target != want or not as_now or "cut_now" in rec or "holds_now" in rec)):
            out.add(lod)
    return out


def unsure(rec: dict, preview_faces: int, middle_faces: int = MIDDLE_FACES) -> set[str]:
    """Which of those lacking() may do as they are, for glbpack.mjs to look at (--check): the copy of every face, if its
    grid is fine enough; and those simplified all together (2 and 3), if they've no holes either."""
    lacks = lacking(rec, preview_faces, middle_faces)
    if rec.get("primitives") == 1 or rec.get("simplified") == SIMPLIFIED or "cut_now" in rec or "holds_now" in rec:
        return set()
    wants = {"preview": (rec.get("preview_target", PREVIEW_FACES), preview_faces), "middle": (rec.get("middle_target"), middle_faces)}
    return {lod for lod in lacks if lod == "full" or (rec.get("simplified") in (2, 3) and rec.get(lod) and wants[lod][0] == wants[lod][1])}


def made_for(rec: dict, preview_faces: int, middle_faces: int = MIDDLE_FACES) -> bool:
    """Whether a record's copies are all what would be made now (lacking())."""
    return not lacking(rec, preview_faces, middle_faces) and not rec.get("unfilled")


def path(src: Path, lod: str, faces: bool = False, offloaded: bool = False) -> Path | None:
    """A packed copy of src (lod "full", "middle" or "preview"), or with faces its faces' origins; None if there's none
    for this version of src. offloaded: as record()'s."""
    r = record(src, offloaded)
    if not r or not r.get(lod):
        return None
    p = src.parent / DIR / f"{src.stem}.{lod}.{'faces.bin' if faces else 'glb'}"
    return p if p.is_file() else None


def holds_of(src: Path) -> dict | None:
    """The holds marked on the mesh src is of, for glbpack.mjs's --holds: {"holds": [[x, y, z, reach]], "error"}, in the
    mesh's units, from its sets of beta and its size (scale.json); None if it has none, or no size."""
    d = src.parent.parent if src.parent.name == "permitted" else src.parent    # retexture.DIR's copy is of the mesh beside it
    try:
        sets = json.loads((d / "betasets.json").read_text()).get("sets") or []
        sc = json.loads((d / "scale.json").read_text())
    except (OSError, ValueError, AttributeError):
        return None
    mpu = sc.get("metres_per_unit") or (sc.get("previous") or {}).get("metres_per_unit")
    if not isinstance(mpu, (int, float)) or mpu <= 0:
        return None
    seen, holds = set(), []
    for st in sets if isinstance(sets, list) else []:
        for h in (st.get("holds") or []) if isinstance(st, dict) else []:
            p = h.get("p") if isinstance(h, dict) else None
            if not (isinstance(p, list) and len(p) == 3 and all(isinstance(x, (int, float)) for x in p)):
                continue
            r = h.get("r_m") if isinstance(h.get("r_m"), (int, float)) else HOLD_R_M
            one = (round(p[0], 6), round(p[1], 6), round(p[2], 6), round((r + HOLD_BEYOND_M) / mpu, 6))
            if one not in seen:
                seen.add(one)
                holds.append(list(one))
    return {"holds": sorted(holds), "error": round(HOLD_ERROR_M / mpu, 8)} if holds else None


def holds_token(holds: dict | None) -> str | None:
    """holds_of() as a short token, kept in a record to tell whether its copies were made for the holds there are now."""
    import hashlib
    return hashlib.sha1(json.dumps(holds, sort_keys=True).encode()).hexdigest()[:16] if holds else None


def cut_of(src: Path) -> str | None:
    """Which faces a mesh edited by hand hides, as a token: its simplified copies are made so that none crosses the cut. None
    for one whose pieces are all as cleanup found them, which are apart anyway."""
    try:
        c = json.loads((src.parent / "cleanup.json").read_text())
        if not c.get("edits") or not c.get("removed"):
            return None
        st = (src.parent / "cleanup_faces.bin").stat()
        return f"{st.st_size}.{st.st_mtime_ns}." + ",".join(str(x) for x in sorted(c["removed"]))
    except (OSError, ValueError, AttributeError):
        return None


def hidden_faces(src: Path) -> bytes | None:
    """A byte for each of src's faces, 1 for one hidden, for glbpack.mjs's --hidden; None where cut_of() is."""
    if not cut_of(src):
        return None
    import numpy as np
    c = json.loads((src.parent / "cleanup.json").read_text())
    labels = np.fromfile(src.parent / "cleanup_faces.bin", f"<u{int(c.get('label_bytes') or 2)}")
    return np.isin(labels, c["removed"]).astype("u1").tobytes()


def _header(src: Path) -> dict:
    """A GLB's JSON, read alone."""
    with open(src, "rb") as f:
        magic, _, _, n, kind = struct.unpack("<IIIII", f.read(20))
        if magic != 0x46546C67 or kind != 0x4E4F534A:
            raise ValueError("not a GLB file")
        return glbjson.load(f, n)


def marked(src: Path, copyright: str) -> tuple[bytes, int]:
    """A GLB's start with copyright in its asset (as glbpack.mjs's copies have COPYRIGHT): its header and JSON chunk, made
    again; and where in src the rest (its binary chunk) starts, to be sent after them as it is."""
    with open(src, "rb") as f:
        magic, version, _, n, kind = struct.unpack("<IIIII", f.read(20))
        if magic != 0x46546C67 or kind != 0x4E4F534A:
            raise ValueError("not a GLB file")
        j = glbjson.load(f, n)
    if glbjson.stripped(j):
        raise ValueError(f"{src.name} has its buffers in its JSON (glbjson.py): not sent whole from here")
    j["asset"] = {**j.get("asset", {}), "copyright": copyright}
    text = json.dumps(j, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    rest_at = 20 + n
    total = 12 + 8 + len(text) + src.stat().st_size - rest_at
    return struct.pack("<IIIII", magic, version, total, len(text), kind) + text, rest_at


def image_files(src: Path) -> list[str]:
    """The files a GLB's images are in, beside it, from its JSON alone."""
    return [i["uri"] for i in _header(src).get("images", []) if i.get("uri") and not i["uri"].startswith("data:") and "/" not in i["uri"]]


def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Run glbpack.mjs, again (TRIES times in all) if it's killed by a signal: the server's Node 18 now and then crashes in
    the simplifier (SIGSEGV, 3 runs of 36 on one mesh, by this packer and the one before it), and is fine the next time."""
    for left in reversed(range(TRIES)):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "DENO_NO_UPDATE_CHECK": "1"})
        if r.returncode not in (-signal.SIGSEGV, -signal.SIGABRT, -signal.SIGBUS, -signal.SIGILL, -signal.SIGTRAP) or not left:
            return r
    raise AssertionError("no tries")


def make(src: Path, out: Path, preview_faces: int, middle_faces: int, keep: set[str], look: dict[str, Path], timeout: float = 900,
         hidden: Path | None = None, holds: dict | None = None) -> dict:
    """Run glbpack.mjs here: the copies of src not in keep into out/ (<lod>.glb, <lod>.faces.bin), but for those of look
    (a copy's file, by its lod) that are as good as they'd be; what it says it made. holds: holds_of()'s, kept closer."""
    cmd = runtime()
    if not cmd:
        raise RuntimeError("packing meshes needs node or deno")
    held = None
    if holds:
        held = out / ".holds.json"
        held.write_text(json.dumps(holds))
    nice = ["nice", "-n", "15"] if shutil.which("nice") else []
    r = _run([*nice, *cmd, str(src), str(out), str(preview_faces), str(2 * preview_faces), str(middle_faces), str(2 * middle_faces),
              *([f"--keep={','.join(sorted(keep))}"] if keep else []), *(f"--check={lod}:{f}" for lod, f in sorted(look.items())),
              *([f"--hidden={hidden}"] if hidden else []), *([f"--holds={held}"] if held else [])], timeout)
    if held:
        held.unlink(missing_ok=True)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or [f"exit status {r.returncode}"])[-1])
    return json.loads(r.stdout.strip().splitlines()[-1])


def check_made(src: Path, out: Path, made: dict, keep: set[str], look: dict[str, Path]) -> None:
    """RuntimeError if what a machine sent back (made, and its files in out) can't be src's copies."""
    h = _header(src)
    faces = sum(h["accessors"][p["indices"]]["count"] // 3 for m in h["meshes"] for p in m["primitives"])
    kept = made.get("whole", [])
    if made.get("source_faces") != faces or not set(kept) <= set(look) or not ("full" in keep or "full" in kept or made.get("full")):
        raise RuntimeError("what came back isn't of this mesh")
    for lod in LODS:
        if not made.get(lod):
            (out / f"{lod}.glb").unlink(missing_ok=True)
            (out / f"{lod}.faces.bin").unlink(missing_ok=True)
            continue
        glb, n = out / f"{lod}.glb", made[lod]["faces"]
        if lod in keep or lod in kept or not glb.is_file() or glb.stat().st_size != made[lod]["bytes"] \
                or (out / f"{lod}.faces.bin").stat().st_size != 4 * n or (lod == "full" and n != faces):
            raise RuntimeError(f"the {lod} copy that came back isn't whole")
        _header(glb)


def pack(src: Path, log: Log = print, extra: dict | None = None, timeout: float = 900, preview_faces: int = PREVIEW_FACES,
         middle_faces: int = MIDDLE_FACES, maker: Callable[..., dict] | None = None) -> dict:
    """Make src's packed copies, at a low priority: those there aren't, or that aren't as they'd be made now (lacking()),
    leaving the others, with their version ("made") kept if none changes, and the one a mesh's picture is drawn from
    ("pictured") if the copy that shows does not; or, with nothing lacking, all of them.

    Args:
        extra: kept in the record too (the server's sizes of its textures).
        preview_faces: about how many faces a preview has, made only for a mesh of at least twice as many; 0: none.
        middle_faces: the same for the middle copy, which phones get in place of every face.
        maker: makes them in place of make(), as on a machine; checked (check_made()).

    Returns:
        The record: {"full": {"bytes", "faces"}, "preview" and "middle": the same, with "error", or absent,
        "source_faces", "seconds", ...}.
    """
    if not maker and not available():
        raise RuntimeError("packing meshes needs node or deno")
    out = src.parent / DIR
    out.mkdir(exist_ok=True)
    tmp = out / f".{src.stem}.partial"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    made_from, cut, holds = stamp(src), cut_of(src), holds_of(src)
    old = record(src)
    keep = set(LODS) - lacking(old, preview_faces, middle_faces) if old else set()
    there = lambda lod: all(path(src, lod, faces) for faces in (False, True))  # noqa: E731
    keep = {lod for lod in keep if not old.get(lod) or there(lod)}
    look = {lod for lod in unsure(old, preview_faces, middle_faces) if there(lod)} if old else set()
    if old and keep == set(LODS) and not old.get("unfilled"):
        old, keep = None, set()
    try:
        files = {lod: path(src, lod) for lod in look}
        if maker:
            made = maker(src, tmp, preview_faces, middle_faces, keep, files)
            if stamp(src) != made_from:
                raise RuntimeError("the mesh changed meanwhile")
            check_made(src, tmp, made, keep, files)
        else:
            mask = hidden_faces(src)
            if mask:
                (tmp / "hidden.bin").write_bytes(mask)
            made = make(src, tmp, preview_faces, middle_faces, keep, files, timeout, tmp / "hidden.bin" if mask else None, holds)
        _record_file(src).unlink(missing_ok=True)     # what follows isn't what it described
        keep |= set(made.pop("whole", []))      # looked at, and as good as made now
        made.update({lod: old[lod] for lod in keep if old.get(lod)})
        for lod in LODS:
            if lod in keep:
                continue
            for part in ("glb", "faces.bin"):
                f, dst = tmp / f"{lod}.{part}", out / f"{src.stem}.{lod}.{part}"
                if f.exists():
                    f.replace(dst)
                else:
                    dst.unlink(missing_ok=True)
        rec = {"version": VERSION, "source": made_from, "made": time.time(), "preview_target": preview_faces,
               "middle_target": middle_faces, "simplified": SIMPLIFIED, "cut": cut, "holds": holds_token(holds), "filled": True,
               **made, **(extra or {})}
        shown = "preview" if rec.get("preview") else "full"
        if old and keep == set(LODS):     # nothing's other than it was
            rec["made"] = old["made"]
            rec.update({"pictured": old["pictured"]} if "pictured" in old else {})
        elif old and shown in keep and bool(old.get("preview")) == bool(rec.get("preview")):
            rec["pictured"] = old.get("pictured", old["made"])
        if old and old.get("unfilled"):     # its picture has the specks
            rec["pictured"] = time.time()
        partial = out / f"{src.stem}.json.partial"
        partial.write_text(json.dumps(rec))
        partial.replace(_record_file(src))
        log(f"packed for viewing: {made['full']['bytes'] / 1e6:.1f} MB"
            + (f", and a preview of {made['preview']['faces']:,} faces, {made['preview']['bytes'] / 1e6:.1f} MB" if made.get("preview") else "")
            + (f", and for phones {made['middle']['faces']:,} faces, {made['middle']['bytes'] / 1e6:.1f} MB" if made.get("middle") else "")
            + f" (from {src.stat().st_size / 1e6:.1f} MB, in {made['seconds']:.0f} s)")
        return rec
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def decoded(copy: Path, timeout: float = 600, uvs: bool = False):
    """A packed copy's vertices and triangles (numpy float32 (n, 3), uint32 (m, 3)), as one mesh in its primitives'
    order: face k is the k-th of its faces.bin. Python can't read their meshopt compression; glbpack.mjs --decode can.
    With uvs, its vertices' texture coordinates too (float32 (n, 2); zeros for a primitive with none)."""
    import numpy as np
    import tempfile
    cmd = runtime()
    if not cmd:
        raise RuntimeError("reading packed copies needs node or deno")
    with tempfile.TemporaryDirectory(prefix="glbdecode-") as tmp:
        vf, ff, uf = Path(tmp) / "p.f32", Path(tmp) / "f.u32", Path(tmp) / "uv.f32"
        r = _run([*cmd, "--decode", str(copy), str(vf), str(ff), *([str(uf)] if uvs else [])], timeout)
        if r.returncode:
            raise RuntimeError((r.stderr.strip().splitlines() or [f"exit status {r.returncode}"])[-1])
        got = np.fromfile(vf, "<f4").reshape(-1, 3), np.fromfile(ff, "<u4").reshape(-1, 3)
        return (*got, np.fromfile(uf, "<f4").reshape(-1, 2)) if uvs else got


def simplified(src: Path, dst: Path, faces: int, timeout: float = 900) -> dict:
    """A copy of src simplified to about this many faces (or all of them, packed, if it has fewer than twice as many),
    written to dst (a GLB) at a low priority, with no textures needed, for comparing two meshes in the viewer.

    Returns:
        {"faces", "source_faces", "error": the most it moved the surface, as a share of the mesh's size (0 if not
        simplified), "bytes", "seconds"}.
    """
    cmd = runtime()
    if not cmd:
        raise RuntimeError("simplifying meshes needs node or deno")
    tmp = dst.parent / f".{dst.name}.partial"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        nice = ["nice", "-n", "15"] if shutil.which("nice") else []
        r = _run([*nice, *cmd, str(src), str(tmp), str(faces), str(2 * faces)], timeout)
        if r.returncode:
            raise RuntimeError((r.stderr.strip().splitlines() or [f"exit status {r.returncode}"])[-1])
        made = json.loads(r.stdout.strip().splitlines()[-1])
        lod = "preview" if made.get("preview") else "full"
        (tmp / f"{lod}.glb").replace(dst)
        return {"faces": made[lod]["faces"], "source_faces": made["source_faces"], "error": made[lod].get("error", 0),
                "bytes": made[lod]["bytes"], "seconds": made["seconds"]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def labels(src: Path, lod: str, faces_file: Path, label_bytes: int, offloaded: bool = False) -> bytes | None:
    """A cleanup's piece for each face (meshclean.FACES_FILE, label_bytes each) put in the order of src's packed copy's
    faces; None if it has none. offloaded: as record()'s."""
    import numpy as np
    order = path(src, lod, faces=True, offloaded=offloaded)
    if order is None:
        return None
    pieces = np.frombuffer(faces_file.read_bytes(), {2: "<u2", 4: "<u4"}[label_bytes])
    origin = np.frombuffer(order.read_bytes(), "<u4")
    if origin.size and int(origin.max()) >= pieces.size:
        raise ValueError("the cleanup doesn't fit this mesh")
    return pieces[origin].tobytes()
