"""What a machine had done of a reconstruction it hands back for one with more memory (pipeline.NeedsMoreMemory), for
that one to carry on from rather than start again: the job's work/ as the pipeline's finished steps leave it, so that
pipeline.reconstruct_colmap_openmvs() skips what's done, as it does after an interruption.

Its placing (COLMAP's database and models, and the steps' records) always goes, a few GB at most for hundreds of
photos: it's what takes hours (finding features, matching every pair, the mapper). Once densifying has finished, its
point cloud and the undistorted photos go too, but not its depth maps (10+ GB for hundreds), where all that's sent
stays under MAX; else, as where the next machine's work/ is at another path (OpenMVS's scene names its photos by their
paths), densifying is done again from the placing.

    checkpoint.tar, in the job's out/ (sent with the failure), then in the next machine's job/ (sent with its input)
        work/              the work/ files kept
        masks/             the job's masks/ (where people are in its photos), as finding them again is skipped too
        checkpoint.json    {work: the path work/ was at, dense: whether densifying's output is in, made}
"""
from __future__ import annotations

import io
import json
import shutil
import tarfile
import time
from pathlib import Path
from typing import Callable

FILE = "checkpoint.tar"
NOTE = "checkpoint.json"
AFTER_PLACING = ("undistort", "people-undistorted", "import", "dense", "carry", "mesh")     # pipeline.py's steps from densifying on
AFTER_DENSE = ("mesh",)
# what densifying makes in work/, with *.dmap; and what carrying the cloud before over to it does (densecloud.FILE, SUPPORT, RECORD)
DENSE = ("dense", "scene.mvs", "scene_dense.mvs", "scene_dense.ply", "dense-cloud.bin", "dense-support.bin", "dense-carry.json", "alone")
DENSE_TIME = "dense-time.json"      # pipeline.DENSE_TIME_FILE: how long densifying took here
UNKNOWN_RATE = 2.5e6    # bytes a second a link is taken to manage where its machine hasn't said (20 Mbit/s: a slow home
                        # upload), so that what's quick to make again isn't sent
MAX = 6 * 2**30     # bytes sent at most (the server keeps it in the job's input till it's done): densifying's output
                    # is left out to keep under it, and a placing alone over it isn't sent


def worth_sending(nbytes: int, link: dict | None, seconds: float | None) -> tuple[bool, str]:
    """Whether nbytes of what a step made are worth sending to the server and on to the next machine, rather than made
    again there, which took seconds here: by how fast this machine's link to the server has been (link: {up, down},
    bytes a second, as its script measured; UNKNOWN_RATE where it hasn't said), down at that speed too, as the next
    machine's isn't known. And why, for the log."""
    up = (link or {}).get("up") or UNKNOWN_RATE
    down = (link or {}).get("down") or up
    takes = nbytes / up + nbytes / down
    said = (f"{nbytes / 2**30:.1f} GB would take about {takes / 60:.0f} min to send and fetch "
            f"({up / 1e6:.1f} MB/s up{'' if (link or {}).get('up') else ', a guess'})")
    if not seconds:
        return True, said + ", and how long it took to make isn't known"
    return takes < seconds, said + f", and making it again about {seconds / 60:.0f} min"


def make(work: Path, out: Path, log: Callable[[str], None], link: dict | None = None) -> Path | None:
    """Write out/FILE from work/: what's done of it, with what's begun after it left out (and marked not done). None
    if nothing's placed yet, which leaves nothing worth sending, or its placing alone is over MAX. Densifying's output
    goes where it fits and is quicker to send than to make again (worth_sending(), by link)."""
    done = work / "finished"
    if not (done / "level").exists():
        return None
    files = [f for f in work.rglob("*") if f.is_file() and f.suffix != ".dmap" and not f.name.startswith("scene_dense_mesh")
             and not f.relative_to(work).parts[0].startswith("interrupted_sparse")]
    dense_bytes = sum(f.stat().st_size for f in files if f.relative_to(work).parts[0] in DENSE)
    placing = sum(f.stat().st_size for f in files) - dense_bytes
    if placing > MAX:
        log(f"checkpoint: its placing alone is {placing / 2**30:.1f} GB, over {MAX / 2**30:.0f} GB: not sent")
        return None
    dense = (done / "dense").exists()
    if dense and placing + dense_bytes > MAX:
        log(f"checkpoint: with densifying's output it'd be over {MAX / 2**30:.0f} GB: that's left to be made again")
        dense = False
    if dense:
        try:
            seconds = json.loads((work / DENSE_TIME).read_text())["seconds"]
        except (OSError, ValueError, KeyError, TypeError):
            seconds = None
        dense, why = worth_sending(dense_bytes, link, seconds)
        log(f"checkpoint: densifying's output: {why}: " + ("sent" if dense else "left to be made again"))
    undone = set(AFTER_DENSE if dense else AFTER_PLACING)

    def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
        rel = Path(info.name).relative_to("work") if info.name != "work" else Path()
        if not rel.parts:
            return info
        if rel.parts[0] == "finished" and len(rel.parts) == 2 and rel.parts[1] in undone:
            return None
        if rel.suffix == ".dmap" or rel.name.startswith("scene_dense_mesh") or rel.parts[0].startswith("interrupted_sparse"):
            return None
        if not dense and rel.parts[0] in DENSE:
            return None
        return info

    out.mkdir(parents=True, exist_ok=True)
    path = out / FILE
    note = json.dumps({"work": str(work), "dense": dense, "made": time.time()}).encode()
    with tarfile.open(path, "w") as tar:
        tar.add(work, arcname="work", filter=keep)
        if (work.parent / "masks").is_dir():
            tar.add(work.parent / "masks", arcname="masks")
        info = tarfile.TarInfo(NOTE)
        info.size, info.mtime = len(note), time.time()
        tar.addfile(info, io.BytesIO(note))
    log(f"checkpoint: {path.stat().st_size / 2**30:.1f} GB of what's done (its placing"
        + (", and its dense point cloud" if dense else "") + ") to carry on from on another machine")
    return path


def restore(job: Path, work: Path, log: Callable[[str], None]) -> bool:
    """Unpack job/FILE, if the job has one, as work/, for the pipeline to carry on from. Paths the steps recorded are
    made this work/'s; densifying's output, which names its photos by path, is dropped where work/ is somewhere else.
    Returns whether there was one."""
    tar_path = job / FILE
    if not tar_path.is_file():
        return False
    shutil.rmtree(work, ignore_errors=True)
    staging = job / "checkpoint"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    with tarfile.open(tar_path) as tar:
        members = [m for m in tar.getmembers() if (m.isfile() or m.isdir()) and not Path(m.name).is_absolute()
                   and ".." not in Path(m.name).parts and Path(m.name).parts[0] in ("work", "masks", NOTE)]
        tar.extractall(staging, members=members)
    note = json.loads((staging / NOTE).read_text())
    (staging / "work").rename(work)
    if (staging / "masks").is_dir():
        shutil.rmtree(job / "masks", ignore_errors=True)
        (staging / "masks").rename(job / "masks")
    shutil.rmtree(staging, ignore_errors=True)
    tar_path.unlink()
    was = str(note["work"]).rstrip("/")
    if was != str(work):
        for f in work.glob("*.json"):
            text = f.read_text(errors="replace")
            if was in text:
                f.write_text(text.replace(was, str(work)))
        if note.get("dense"):
            for n in DENSE:
                p = work / n
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            for step in AFTER_PLACING:
                (work / "finished" / step).unlink(missing_ok=True)
            note["dense"] = False
    log("checkpoint: carrying on from what another machine had done (its placing"
        + (", and its dense point cloud" if note.get("dense") else "") + ")")
    return True


def attach(output: Path, input_tar: Path) -> int | None:
    """On the server: put a handed-back job's checkpoint (its output, as the machine's script sends FILE alone) into its
    input, as FILE, in place of any it had. Returns the input's new size, or None if the output isn't one."""
    with tarfile.open(output) as tar:
        if not any(m.name == NOTE for m in tar.getmembers()):
            return None
    rebuilt = input_tar.with_name(input_tar.name + ".new")
    with tarfile.open(input_tar) as old, tarfile.open(rebuilt, "w") as new:
        for m in old.getmembers():
            if m.name != FILE:
                new.addfile(m, old.extractfile(m) if m.isfile() else None)
        info = tarfile.TarInfo(FILE)
        info.size, info.mtime = output.stat().st_size, time.time()
        with open(output, "rb") as src:
            new.addfile(info, src)
    rebuilt.replace(input_tar)
    return input_tar.stat().st_size
