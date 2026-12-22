"""Photogrammetry pipeline: photos -> mesh.

Real path:  COLMAP (sparse SfM) -> OpenMVS (dense + mesh), via subprocess. The cameras are placed by COLMAP 4's global
            mapper where the image has it (_global_mapper(), MAPPER), else by COLMAP 3.9.1's own incremental mapper;
            where that can't place the photos, VGGT places them and COLMAP refines that (vggt_place.py). The photos
            the mapper left out are then tried again, one at a time, against the model it made (_place_rest()).
Fallback:   if either tool is missing, builds a labelled DEMO relief mesh from
            the first photo so the rest of the app can be exercised.

Every step logs to a callback so the UI can show progress.
"""
from __future__ import annotations

import contextlib
import functools
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Callable

import barmask
import camalign
import densecloud
import diagnostics
import gputurn
import siftmem
import incremental
import joinmodels
import lenses
import meshopts
import neighbours
import occlusion
import orientation
import reconstruction
import skymask
import textmask
import undistort
import vggt_place
from climbs.common import Cancelled, jobctl
from cores import cpu_budget, memory_free_gb
from climbs.relevance import MIN_INLIERS
from diagnostics import gpu_free_mb
from progress import Tracker

Log = Callable[[str], None]

MAPPER_ATTEMPTS = 3
# placing the photos the mapper left out against its finished model: fewer of a photo's matches need to fit a camera
# position than the mapper's 30 and 25% (its defaults), as the model is then complete; a wrong one is rare, as each must
# still fit 15 points of the model it's seen to, within 12 px, and bundle adjustment then refines it with the rest
REST_ARGS = ["--Mapper.abs_pose_min_num_inliers", "15", "--Mapper.abs_pose_min_inlier_ratio", "0.15"]
GPU_MIN_FREE_MB = 4000  # matching 113 photos peaked at about 3 GB
# COLMAP's minimum of 15 raw matches, on the GPU. Its matcher finds about 4% fewer, which would drop
# borderline pairs before guided matching can rescue them; design.md has the measurements.
GPU_MATCH_ARGS = ["--TwoViewGeometry.min_num_inliers", "12"]
# GPU_SIFT (on unless GPU_SIFT=0): features for photos from the internet on the GPU. COLMAP has no GPU version of the
# affine shape and domain-size pooling those use, so the GPU's are plain SIFT, which changes which photos are placed:
# turned on Nov 15 without raising MESH_RULES (Tom), with the CPU's SIFT as its fallback (PLAIN_SIFT_LEAST below).
# With no GPU to be had, features are the CPU's as before.
GPU_SIFT = os.environ.get("GPU_SIFT", "1") == "1"
AFFINE_SIFT = ["--SiftExtraction.estimate_affine_shape", "1", "--SiftExtraction.domain_size_pooling", "1"]
# What makes a mesh, as each records it (pipeline.json beside it, then its inputs.json's "pipeline" and "texture"): when
# these go up, the server counts meshes made under lower ones as made by an older pipeline (remade at low priority, from
# the admin page), or textured by an older one (textured again, keeping their shape). Tom (Nov 24): remake only the
# meshes a change would actually change, so for each change that would, first look for a check, quicker than remaking,
# of which meshes it touches (roicrop.py: those OpenMVS 2.4 cropped, from their job logs), with its own tier; raise
# PIPELINE_VERSION (any change to how photos are placed or the mesh is made from them) or TEXTURE_VERSION (texturing
# alone) only where no such check can be had.
#   PIPELINE_VERSION 1: COLMAP 3.9.1 (GPU SIFT, the CPU's as its fallback; the incremental mapper), OpenMVS 2.4: every
#                       mesh made before versions were recorded counts as this
#                    2: COLMAP 4.2.1 throughout, features kept for adding photos to a mesh's model later
#   TEXTURE_VERSION 1: people masked; 2: text laid over photos masked too (textmask.py); 3: textured from undistorted
#                      photos made again with Lanczos resampling, not COLMAP's bilinear (undistort.py). No check tells
#                      meshes apart for it: every placed photo's lens has distortion (all 46,732 of the site's 939
#                      meshes' on Dec 1), and of 390 meshes' photos measured all but one's gain 11 to 40% of their
#                      finest detail (design.md, "How sharp a texture is")
PIPELINE_VERSION = 2
TEXTURE_VERSION = 3
PIPELINE_FILE = "pipeline.json"
MAX_TEXTURE = 4096      # larger atlases get split: an 8192 x 8192 one takes 270 MB in a browser, which can refuse it
# meshes of at least this many faces are packed in one pass (the image's patched TextureMesh's --patch-packing-heuristic
# 300: tallest first, each patch at its bottom-left place on a skyline) rather than by its default (MaxRects, 3, which
# scores every unplaced patch for each one placed: over 2 h for The Crack V4's 970k patches; 24k took 9 s, one pass
# 82 ms, every patch the same pixels): their patches are placed again by xatlas afterwards anyway (texrepack.py, for
# meshes of settings' viewer.repack_faces, 300k by default since Dec 5, 2026, so all of these)
FAST_PACK_FACES = 2_000_000
MIN_FACES = 1000        # a mesh with fewer isn't one: harvests' empty meshes had 0-574, real ones 3,870 and up (design.md)
MIN_REGISTERED = 6      # photos COLMAP must place together for a mesh to be made from them
COLMAP4 = os.environ.get("COLMAP4_BIN") or shutil.which("colmap4")
# COLMAP 4.2.1 does every step (features, matching, the mappers, the rest step, levelling, undistorting), since
# PIPELINE_VERSION 2 (Tom, Nov 20: one version throughout, for adding photos to a kept model through pycolmap 4.2.1).
# The image's COLMAP 3.9.1 ("colmap") is no longer used. Its options are 4.2.1's: FeatureExtraction.* and
# FeatureMatching.* where 3.9.1 had SiftExtraction.* and SiftMatching.*, and --default_random_seed.
COLMAP = os.environ.get("COLMAP_BIN") or COLMAP4
# Which mapper places the cameras. "global": COLMAP 4.2.1's global mapper (the image's colmap4, Dockerfile), on a copy of
# the database; the incremental mapper is the fallback (_global_mapper()). "incremental": COLMAP's incremental mapper,
# the default since Nov 17 (the global mapper misplaced groups of cameras: experiments/mapper/global-mapper-issues.md). In the mapper benchmark
# (design.md, "The global mapper") the global mapper placed the cameras 6-14 times faster with as many photos placed,
# once the cameras it leaves seeing next to none of its points are taken out (UNTIED) for the rest step to place.
MAPPER = os.environ.get("MAPPER", "")     # set: this image's choice, whatever the site's (benchmarks, tests)


def mapper_method() -> str:
    """Which mapper places the cameras: MAPPER where it's set, else the site's choice (meshopts' method, the admin page's
    mesh.mapper, sent with each job to a machine), "global" or "incremental". Every other step is the same either way:
    GPU SIFT, its fallback, the consistent-cameras step, OpenMVS 2.4 with one geometric pass, thinned texturing."""
    return MAPPER or meshopts.mapper().get("method") or "incremental"
UNTIED = 15             # a camera the global mapper leaves seeing fewer of its model's points than this is taken out
# The global mapper solves on the GPU (global positioning, and bundle adjustments of 50 photos or more: COLMAP's own
# threshold) when its COLMAP 4 has CUDA and this much GPU memory is free, as in every benchmark run behind the switch.
# It peaked at about 430 MiB on 31de (82 photos, the app's own run) and 580 MiB on Drifter (234, the benchmark's).
GLOBAL_GPU_MIN_FREE_MB = 1000
SOLVE = re.compile(r"BENCH_(BA|GP) images=(\d+)\b.*?device=(\w+)")     # each solve, as the image's patched COLMAP 4 logs it
DENSE_TIME_FILE = "dense-time.json"   # in work/: how long densifying took ({seconds}), its run's last part if interrupted
NEAR_FILE = "nearpairs.json"    # in work/: how a phone capture's pairs to match were chosen (_match_near()), into MAPPER_FILE
MAPPER_FILE = "mapper.json"     # in work/, then beside the mesh: which mapper placed its cameras, and why (_global_mapper())
# OpenMVS binaries are usually installed under /usr/local/bin/OpenMVS
_MVS_DIRS = [os.environ.get("OPENMVS_BIN", ""), "/usr/local/bin/OpenMVS", "/usr/local/bin", "/usr/bin"]
# OpenMVS built with CUDA, where the image has one (Dockerfile, MVS=24): used for depth maps when a GPU has room. Its
# tools load the NVIDIA driver's library, so they don't start without a GPU: every other step uses the CPU build.
_MVS_CUDA_DIR = os.environ.get("OPENMVS_CUDA_BIN", "/usr/local/bin/OpenMVS-cuda")
GPU_MVS_MIN_FREE_MB = 2000  # its depth maps took 0.4-0.8 GB at resolution level 2 (experiments/mapper, 33-234 photos)
# The image's TextureMesh (patches/openmvs-texture.patch) reads its number of threads again, while it runs, from this file
# in its working folder (work/), where there is one: deploy/rethread.sh writes it, beside raising the container's quota.
THREADS_FILE = "threads"
os.environ.setdefault("OPENMVS_THREADS_FILE", THREADS_FILE)
# TextureMesh's progress, from the lines of the image's patched build at verbosity 3 (texture_args()): each its regex
# (with a percentage, or none for a stage that just ended) and the share of texturing done at its start and end. Shares
# are rough: on The Crack V4 (907 views, 25.7M faces, 1.18M patches, Dec 4, 2026) listing views took 15 min, choosing
# each face's view 83 min more, and the atlas over 7 hours, most of it in two parts this build made faster or measures.
# Packing's placements get quicker as fewer patches are left to try, so its count is weighted (_packed()).
TEXTURE_PHASES = [
    (r"Initialized views \d+ \(([\d.]+)%", 0, 0.05),
    (r"Checked faces for outlier views \d+ \(([\d.]+)%", 0.05, 0.08),
    (r"view labeling optimized", 0.08, 0.3),
    (r"Assigning the best view .*completed", 0.3, 0.32),
    (r"Projected patches \d+ \(([\d.]+)%", 0.32, 0.34),
    (r"Listed seam edges \d+ \(([\d.]+)%", 0.34, 0.36),
    (r"global seam leveling: colors solved", 0.36, 0.45),
    (r"Leveled patches globally \d+ \(([\d.]+)%", 0.45, 0.5),
    (r"Leveled patch borders \d+ \(([\d.]+)%", 0.5, 0.62),
    (r"Merged overlapping patches \d+ \(([\d.]+)%", 0.62, 0.66),
    (r"Packed patches \d+ \(([\d.]+)%", 0.66, 0.92, "packed"),
    (r"Copied patches \d+ \(([\d.]+)%", 0.92, 0.95),
    (r"Generating texture atlas .*completed", 0.95, 0.97),
]


def _packed(done: float) -> float:
    """The share of packing's work done, from the share of patches placed: each placement tries every patch left."""
    return 1 - (1 - done) ** 2


def _mvs(name: str) -> str | None:
    for d in _MVS_DIRS:
        if d and Path(d, name).exists():
            return str(Path(d, name))
    return shutil.which(name)


def _mvs_cuda(name: str) -> str | None:
    return str(Path(_MVS_CUDA_DIR, name)) if _MVS_CUDA_DIR and Path(_MVS_CUDA_DIR, name).exists() else None


def tools_available() -> dict:
    return {
        "colmap": COLMAP,
        "InterfaceCOLMAP": _mvs("InterfaceCOLMAP"),
        "DensifyPointCloud": _mvs("DensifyPointCloud"),
        "ReconstructMesh": _mvs("ReconstructMesh"),
        "TextureMesh": _mvs("TextureMesh"),
    }


def real_pipeline_ready() -> bool:
    t = tools_available()
    return all(t[k] for k in ("colmap", "InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh"))


@functools.cache
def colmap_has_cuda() -> bool:
    if not COLMAP:
        return False
    try:
        out = subprocess.run([COLMAP, "-h"], capture_output=True, text=True, timeout=30)
        return "with CUDA" in out.stdout + out.stderr     # COLMAP 4 writes its help to stderr
    except (OSError, subprocess.SubprocessError):
        return False


def colmap_build(colmap: str | None = None) -> str | None:
    """Which COLMAP this is (or the one named, e.g. COLMAP4), as the first lines of its help say (version, commit,
    CUDA), for what a mesh keeps."""
    return _colmap_build(colmap or COLMAP)     # COLMAP as it is now: use_colmap() changes it


@functools.cache
def _colmap_build(colmap: str | None) -> str | None:
    if not colmap:
        return None
    try:
        out = subprocess.run([colmap, "-h"], capture_output=True, text=True, timeout=30)
        lines = (out.stdout or out.stderr).splitlines()    # COLMAP 4 writes its help to stderr
    except (OSError, subprocess.SubprocessError):
        return None
    return " ".join(l.strip() for l in lines[:3] if l.strip()) or None


def gpu_choice(allowed: bool = True) -> tuple[bool, str]:
    """Whether a COLMAP step should use the GPU right now, and why or why not."""
    if not allowed:
        return False, "USE_GPU=0, or these settings need the CPU"
    if not colmap_has_cuda():
        return False, "this COLMAP was built without CUDA"
    free = gpu_free_mb()
    if free is None:
        return False, "no GPU visible"
    if free < GPU_MIN_FREE_MB:
        return False, f"only {free} MB of GPU memory free, and it needs {GPU_MIN_FREE_MB}"
    return True, f"{free} MB of GPU memory free"


# OpenMVS 2.4 changed defaults that 2.3 had: it fuses depth maps another way (--fusion-filter 2, "dense-fuse", where 2.3
# has none, which is 1), wants fewer views to agree (2 against 3), filters no depth maps (0 against 7), and meshes
# points 1.5 px apart (against 2.5). Together they gave a fifth of the points and two thirds of the faces of 2.3's,
# and dense-fuse segfaulted 1 time in 15 (experiments/mapper, Nov 14). With 2.3's own values, 2.4 made 2.3's cloud
# (4.73M points on Drifter against 4.95M) and a mesh of 1.28M faces, in 530 s after the mapper against 2.3's 1,131
# on the CPU (depth maps on the GPU). So 2.4 is given 2.3's values, and the meshes look as they did, sooner. Except one:
# one geometric-consistency pass over the depth maps where both make two (Tom's yes, Nov 15): in the mapper benchmark
# ("as23g1") the dense step went from 161 to 101 s on Drifter and 66 to 52 s on 31de, with the surface as close to
# two passes' as two runs of two passes are to each other, and the points within 2%.
# 2.4 also guesses a region of interest from the cameras and sparse points (--estimate-roi 1.1), and DensifyPointCloud
# and ReconstructMesh then crop to it, where 2.3 kept every point. From photos scattered around a boulder, that guess can
# be a sliver: on Swing Dance Boulder (Nov 23) it was 0.1 x 0.26 x 5 and cut 93% of the dense points, leaving 15,757
# faces where the mesh before had 1.05M. So none is guessed, and neither step crops to one, as in 2.3; pieces apart
# from the rock are hidden by meshclean.py.
GEOMETRIC_ITERS = 1
MVS24_DENSIFY = ["--estimate-roi", "0", "--crop-to-roi", "0", "--fusion-filter", "1", "--number-views-fuse", "3",
                 "--postprocess-dmaps", "7", "--geometric-iters", str(GEOMETRIC_ITERS)]
MVS24_MESH = ["--crop-to-roi", "0", "--min-point-distance", "2.5"]
# OpenMVS's develop (past 2.4.0: the image's since Dec 5, 2026) removes long-edged faces with surface close behind them
# ("lids over cavities", --max-edge-scale 2), which on rock tears real surface out: off, as 2.4.0 had none
# (experiments/openmvs-develop/README.md).
MVS_DEV_MESH = ["--max-edge-scale", "0"]
# DensifyPointCloud takes a scene whose cameras lie along a line for a tower (--tower-mode 4, the default): it picks the
# photos' neighbours from a cylinder of made-up points about that line (as if Z-up, in metres), and adds those points to
# the sparse cloud it keeps in scene_dense.mvs, with normals where the rest have none, which develop's loader refuses
# ("point attributes have different lengths"), so ReconstructMesh stopped (Mystical Vibrations, Dec 17, 2026; 2.4.0
# read past them). Rock is no tower: those neighbours gave its 92 photos 467k dense points, and 1.68M without.
MVS_DEV_DENSIFY = ["--tower-mode", "0"]


class IncompleteOutput(RuntimeError):
    """A tool's output came out cut short, though the tool said it was written (glb_problem())."""


def glb_problem(path: Path) -> str | None:
    """What's wrong with a binary glTF's layout, or None if it hangs together: its header's length the file's own, its
    JSON chunk inside it and ending in "}", and a BIN chunk after it, if any, ending where the file does. OpenMVS writes
    through a C++ stream whose errors it doesn't look at: on Nov 18, 2026, hal's /data filled while TextureMesh wrote The
    Chube's, and the stream wrote its first 10 MiB, then its 20-byte header again (still in its buffer), and said it was
    saved. Read from its first and last bytes and chunk headers alone, not its JSON."""
    import struct
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(20)
            if len(head) < 20 or head[:4] != b"glTF":
                return "not a binary glTF"
            total, jlen, jtype = struct.unpack("<I", head[8:12])[0], *struct.unpack("<II", head[12:20])
            if total != size:
                return f"its header says {total:,} bytes, and the file has {size:,}"
            if jtype != 0x4E4F534A or 20 + jlen > size:
                return "its JSON chunk runs past the file's end"
            f.seek(20 + jlen - min(jlen, 64))
            if not f.read(min(jlen, 64)).rstrip(b" \0").endswith(b"}"):
                return "its JSON chunk doesn't end in }"
            if 20 + jlen < size:
                bin_head = f.read(8)
                if len(bin_head) < 8:
                    return "its BIN chunk's header is cut short"
                blen, btype = struct.unpack("<II", bin_head)
                if btype != 0x004E4942 or 20 + jlen + 8 + blen != size:
                    return "its BIN chunk doesn't end where the file does"
    except OSError as e:
        return f"it can't be read ({e})"
    return None


FIT_SIDE = MAX_TEXTURE - 32     # the longer side undistorted photos are held to, where held (undistort_fit())
FIT_NEAR = 1.05                 # photos within this much of FIT_SIDE, either way, are held to it as a matter of course
NO_FIT = "cannot fit a patch"   # in TextureMesh's last line where a patch is over --max-texture-size a side


def undistort_fit(model: Path, always: bool = False) -> list[str]:
    """image_undistorter's arguments that hold the undistorted photos to FIT_SIDE on their longer side, where that's
    wanted. TextureMesh cuts patches as large as a whole photo, and ends without a texture where one is over
    MAX_TEXTURE a side ("the maximum texture size chosen cannot fit a patch"); COLMAP undistorts a Pixel's 3072 x 4080
    photos to 3082 x 4108 (Vanishing Point's left-out scene, Dec 9, 2026: a patch of 1354 x 4104, twice). Held from the
    start where the model's largest photo is within FIT_NEAR of FIT_SIDE (undistorting may add to it), which costs it
    under 5% of its size; larger ones (a 24 MP phone's 5712 px, whose patches mostly fit) only with always: texturing
    again once it has failed so (textureagain.texture_again()), not to make every such mesh's depth maps and texture
    from smaller photos."""
    sides = [max(lens["width"], lens["height"]) for lens in orientation.read_lenses(model).values()]
    if not sides or not (always or FIT_SIDE / FIT_NEAR <= max(sides) <= FIT_SIDE * FIT_NEAR):
        return []
    return ["--max_image_size", str(FIT_SIDE)]


def texture_args(work: Path, images: Path, mask_args: list[str], log=None, faces: int | None = None) -> list[str]:
    """TextureMesh's arguments after its input, output and work folder, as every mesh is textured (here and by
    textureagain.py); with faces, the mesh's, its quickest packing if it has FAST_PACK_FACES or more."""
    fast = ["--patch-packing-heuristic", "300"] if faces and faces >= FAST_PACK_FACES and not mvs_develop() else []
    return ["--export-type", "glb", "--empty-color", str(0x808080), "--max-texture-size", str(MAX_TEXTURE), *mask_args,
            *texture_views(work, images, log), *fast, *mvs_threads(), "--verbosity", "3"]   # 3: each stage's progress


def sharper_photos(work: Path, photos: Path, model: Path, dense: Path, args: list[str], log) -> None:
    """Before TextureMesh: the undistorted photos it will texture from (every one, or those of its --views-file, from
    its arguments `args`) made again from the photos as taken with sharper resampling than COLMAP's
    (undistort.sharpen()). After the dense steps, which keep COLMAP's. Never fails texturing: where they can't be made
    again, the mesh is textured from them as they were. SHARP_PHOTOS=0 leaves them all as they were.

    Args:
        photos: the photos as taken.
        model: the model that was undistorted into dense/.
    """
    (dense / undistort.RECORD).unlink(missing_ok=True)
    if os.environ.get("SHARP_PHOTOS", "1") == "0":
        return
    try:
        only = None
        if "--views-file" in args:
            only = set((work / args[args.index("--views-file") + 1]).read_text().splitlines()) - {""}
        undistort.sharpen(photos, orientation.read_cameras(model), orientation.read_cameras(dense / "sparse"),
                          dense / "images", log, only=only)
    except Exception as e:  # noqa: BLE001 - only costs the sharper photos
        if log:
            log(f"texture: the undistorted photos weren't made sharper ({type(e).__name__}: {e}); textured from them as COLMAP made them")


# Threads. COLMAP and OpenMVS start one per core they see, and in a container that's every core of the machine even
# where Docker gives it fewer (--cpus is a CPU quota, not fewer cores): hal-2 and hal-3, at 6 of 48, ran CPU SIFT on 48
# threads, about 0.5 GB each, and peaked at 24 GB where atlas and blackbox peaked under 8. Given as many threads as
# the quota's cores, a step runs as fast (the quota already held it to that much CPU time) in a fraction of the memory;
# SIFT's features and OpenMVS's depth maps are each one photo's, so they're the same whatever the count. Feature
# extraction, the one step whose memory goes with its threads, is also held to what the memory free can take.
EXTRACT_GB_PER_THREAD = 0.6     # CPU SIFT's memory a thread (2400 px, affine shapes, domain-size pooling): 0.5 on hal
EXTRACT_RESERVE_GB = 2.0        # memory left aside for the rest of the job and the machine


def extract_threads(gb_each: float = EXTRACT_GB_PER_THREAD) -> tuple[int, str]:
    """Feature extraction's threads (cpu_budget(), fewer where the memory free can't take that many at gb_each, a
    thread's memory: EXTRACT_GB_PER_THREAD, or extract_gb_each()'s for own photos), and why, for the log."""
    n, free = cpu_budget(), memory_free_gb()
    fits = max(1, int((free - EXTRACT_RESERVE_GB) / gb_each)) if free is not None else n
    if fits < n:
        return fits, f"{fits} threads, as {free:.0f} GB of memory is free (about {gb_each:.1f} GB each), of {n} cores"
    return n, f"{n} threads, one a core it's given"


OWN_MAX_IMAGE_SIZE = 3200       # COLMAP's own --FeatureExtraction.max_image_size, which own photos are extracted at
DECODED_BYTES_A_PIXEL = 16      # a photo as read, before it's made smaller for SIFT


def extract_gb_each(photos: list[Path]) -> float:
    """CPU SIFT's memory a thread for own photos: EXTRACT_GB_PER_THREAD's, made for 2400 px, scaled to the size SIFT
    is given (the longest side, at most OWN_MAX_IMAGE_SIZE), and the largest photo as read. Johnny can't lead's 24 MP
    iPhone photos took 1.5 GB a thread (Dec 2026: 16 threads, 23.8 GB, killed on disco's 30 GB); this gives 1.46."""
    from PIL import Image
    side, pixels = 2400, 0
    for f in photos:
        try:
            with Image.open(f) as im:
                w, h = im.size
        except Exception:
            continue
        side, pixels = max(side, min(max(w, h), OWN_MAX_IMAGE_SIZE)), max(pixels, w * h)
    return EXTRACT_GB_PER_THREAD * (side / 2400) ** 2 + pixels * DECODED_BYTES_A_PIXEL / 1e9


# Each COLMAP step's option for its threads, which it otherwise starts one a core it sees (all the machine's, in a
# container held to fewer by a CPU quota): given cpu_budget() by _run(). Feature extraction's are its own (extract_threads()).
COLMAP_THREADS = {"exhaustive_matcher": "--FeatureMatching.num_threads", "matches_importer": "--FeatureMatching.num_threads",
                  "mapper": "--Mapper.num_threads", "image_registrator": "--Mapper.num_threads",
                  "point_triangulator": "--Mapper.num_threads", "global_mapper": "--GlobalMapper.num_threads",
                  "image_undistorter": "--num_threads"}


def colmap_threads(cmd: list[str]) -> list[str]:
    """A COLMAP command with its threads held to cpu_budget(), where it has an option for them not already given."""
    opt = COLMAP_THREADS.get(cmd[1]) if len(cmd) > 1 and cmd[0] in (COLMAP, COLMAP4) else None
    return [*cmd, opt, str(cpu_budget())] if opt and opt not in cmd else cmd


def mvs_threads() -> list[str]:
    """OpenMVS's --max-threads: a thread a core this process is given (cpu_budget())."""
    return ["--max-threads", str(cpu_budget())]


@functools.cache
@functools.cache
def mvs_develop() -> bool:
    """Whether OpenMVS is upstream's develop (past 2.4.0), told by ReconstructMesh's --max-edge-scale, which 2.4.0
    hasn't: develop's CUDA build takes --gpu-device for 2.4.0's --cuda-device, its GLBs turn the scene Y-up in their
    node, and it has no --patch-packing-heuristic."""
    tool = _mvs("ReconstructMesh")
    if not tool:
        return False
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as td:
            out = subprocess.run([tool, "--help"], capture_output=True, text=True, timeout=60, cwd=td)
    except (OSError, subprocess.SubprocessError):
        return False
    return "--max-edge-scale" in out.stdout + out.stderr


@functools.cache
def mvs_metal() -> bool:
    """Whether the OpenMVS here makes depth maps on a Mac's GPU itself: develop built on macOS has a Metal backend in
    its one build (no CUDA build beside it), chosen by --gpu-device, and uses the GPU unless told not to."""
    import sys
    tool = _mvs("DensifyPointCloud")
    if sys.platform != "darwin" or not tool:
        return False
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as td:
            out = subprocess.run([tool, "--help"], capture_output=True, text=True, timeout=60, cwd=td)
    except (OSError, subprocess.SubprocessError):
        return False
    return "--gpu-device" in out.stdout + out.stderr


def plain_glb(path: Path) -> bool:
    """Take the turn develop's TextureMesh puts in a GLB's node (Z-up to glTF's Y-up) back out, rewriting only its JSON
    chunk, so that its points are where the scene's are, as 2.4.0 wrote them and as everything here reads them; and
    put the buffers it writes into its JSON as base64 (all but its first) in its BIN chunk: Vanishing Point Boulder's
    JSON was 923 MB so, several GB to read (glbjson.py). Whether it changed it."""
    import base64
    import struct
    b = path.read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    j = json.loads(b[20:20 + n])
    turned = False
    for node in j.get("nodes", []):
        for k in ("matrix", "rotation", "translation", "scale"):
            turned |= node.pop(k, None) is not None
    rest = b[20 + n:]
    buffers = j.get("buffers", [])
    inline = [i for i, buf in enumerate(buffers) if str(buf.get("uri", "")).startswith("data:") and ";base64," in buf["uri"]]
    if inline and buffers and "uri" not in buffers[0] and len(rest) >= 8:
        blen, kind = struct.unpack("<II", rest[:8])
        if kind == 0x004E4942:
            data = bytearray(rest[8:8 + blen])[:buffers[0].get("byteLength", blen)]
            at = {}
            for i in inline:
                data += b"\0" * (-len(data) % 4)
                at[i] = len(data)
                data += base64.b64decode(buffers[i]["uri"].split(";base64,", 1)[1])
            data += b"\0" * (-len(data) % 4)
            keep = [i for i in range(len(buffers)) if i not in at]       # the first, and any not in the JSON
            renum = {old: k for k, old in enumerate(keep)}
            for view in j.get("bufferViews", []):
                old = view.get("buffer", 0)
                if old in at:
                    view["buffer"], view["byteOffset"] = 0, view.get("byteOffset", 0) + at[old]
                else:
                    view["buffer"] = renum[old]
            j["buffers"] = [buffers[i] for i in keep]
            j["buffers"][0] = {**j["buffers"][0], "byteLength": len(data)}
            rest = struct.pack("<II", len(data), 0x004E4942) + bytes(data) + rest[8 + blen:]
            turned = True
    if not turned:
        return False
    text = json.dumps(j, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + len(rest)) + struct.pack("<II", len(text), 0x4E4F534A) + text + rest
    tmp = path.with_suffix(".plain")
    tmp.write_bytes(out)
    tmp.replace(path)
    return True


def mvs_version() -> tuple[int, int] | None:
    """OpenMVS's version (major, minor), from DensifyPointCloud's own banner, or None if it can't be told."""
    tool = _mvs("DensifyPointCloud")
    if not tool:
        return None
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as td:     # it writes a log file where it runs
            out = subprocess.run([tool, "--help"], capture_output=True, text=True, timeout=60, cwd=td)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"OpenMVS \S* ?v(\d+)\.(\d+)", out.stdout + out.stderr)
    return (int(m[1]), int(m[2])) if m else None


def keep_poses(work: Path, out_dir: Path) -> bool:
    """The poses limbs_for_texturing() found, kept beside the mesh: what scale.py would look for again. There are none
    where no photo had people to look at (scale.find_poses() then writes nothing), which until Dec 9, 2026 threw the
    finished texture away: the copy failed, and the mesh was kept untextured."""
    found = work / "poses" / "poses.json"
    if not found.is_file():
        return False
    shutil.copyfile(found, out_dir / "poses.json")
    return True


def limbs_for_texturing(work: Path, images: Path, masks: Path | None, model: Path, dense: Path, mask_args: list[str], log) -> int | None:
    """Climbers' limbs, feet and hands, which the people masker misses, taken out of the undistorted photos' masks
    (dense/images/<stem>.mask.png) for texturing alone, as texturing again does (limbmask.py): their poses found
    (scale.find_poses(), in work/poses/poses.json) in the placed photos with people. Without it a mesh was textured
    again for them once its size was found (Vanishing Point Boulder: 112 min more of a GPU machine, Dec 2026). The
    limbmask.VERSION used, or None where they weren't (no masks, no pose model, or it failed: never fails texturing)."""
    if not mask_args or not masks or not masks.is_dir() or os.environ.get("LIMB_MASKS", "1") == "0":
        return None
    try:
        import limbmask
        import scale
        if not scale.available():
            return None
        d = work / "poses"
        d.mkdir(exist_ok=True)
        cams = orientation.read_cameras(model)
        (d / "cameras.json").write_text(json.dumps([{"name": c["name"]} for c in cams]))
        scale.find_poses(d, images, masks, log)
        n = limbmask.combine(masks, d / limbmask.FILE, work / "masks-limbs")
        if n:
            occlusion.warp_masks(work / "masks-limbs", cams, orientation.read_cameras(dense / "sparse"), dense / "images",
                                 lambda f: f"{f.stem}.mask.png", log)
        log(f"limbs: {n} photos' masks take more of their people in, for texturing")
        return limbmask.VERSION
    except Exception as e:  # noqa: BLE001 - textured with the masker's alone, and again later for them (limbs_check())
        log(f"limbs: not masked for texturing ({type(e).__name__}: {e})")
        return None


def texture_record(images: Path, mask_args: list[str], limbs: int | None = None, fit: bool = False) -> dict:
    """How a mesh was textured, for its pipeline record: TEXTURE_VERSION, whether people and text were masked (text
    if textmask.add_to_masks() ran over these photos: its shares beside them), bars: the barmask.VERSION videos' bars
    were masked by, where they were looked for, how many of the photos it was textured from were made again sharper,
    of those asked for (sharper_photos(); None if none was), limbs: the limbmask.VERSION its people's bodies were
    masked by too, where they were (texturing again, once poses are found), and fit: FIT_SIDE, where its photos were held to that only as a patch of one fitted no texture (undistort_fit()'s
    always)."""
    try:
        sharp = json.loads((images.parent / undistort.RECORD).read_text())
        sharp = [sharp["sharp"], sharp["of"]]
    except (OSError, ValueError, KeyError):
        sharp = None
    return {"version": TEXTURE_VERSION, "masked": bool(mask_args), "text": (images.parent / textmask.SHARES).exists(),
            "sky": (images.parent / skymask.SHARES).exists(),
            **({"bars": barmask.VERSION} if (images.parent / barmask.SHARES).exists() else {}),
            "max_size": MAX_TEXTURE, "every": int(meshopts.mapper().get("texture_every") or 1), "sharp": sharp,
            **({"limbs": limbs} if limbs else {}), **({"fit": FIT_SIDE} if fit else {})}


def features_record(extract: dict | None, how: dict | None, fell: list[dict]) -> dict:
    """Which features a mesh's placing was made from, and why: {kept: "gpu" | "cpu" | "gpu+cpu" | None, why}. why is
    "judged" where the CPU's were tried after GPU SIFT's placing fell short and kept as better, "gpu-failed" where GPU
    SIFT itself failed, "not-tried" where the CPU's were used without GPU SIFT being tried (no GPU or no room for it,
    GPU_SIFT off, photos from a phone), or None for GPU SIFT's."""
    kept = (extract or {}).get("device")
    rejected = (how or {}).get("plain_sift_rejected") or {}
    if kept == "gpu":
        why = None
    elif rejected.get("kept") == "cpu" or (rejected and not rejected.get("kept")):
        why = "judged"      # before the better was kept (Nov 17), the CPU's always was, once tried
    elif any(f.get("step") == "feature_extractor" for f in fell):
        why = "gpu-failed"
    else:
        why = "not-tried"
    return {"kept": kept, "why": why}


def fallback_tier(record: dict | None) -> str | None:
    """Why a mesh's features are the CPU's for a reason other than being judged better than GPU SIFT's (what the admin
    page offers to remake at the lowest priority), or None."""
    f = (record or {}).get("features") or {}
    return f.get("why") if f.get("kept") in ("cpu", "gpu+cpu") and f.get("why") in ("gpu-failed", "not-tried") else None


def lenses_record(work: Path) -> dict | None:
    """What a placing's lenses came to, for the mesh's record: _hold_lenses()'s record ({why, refined, held, better,
    kept}) where its middles were held to try, {"kept": "refined"} where they were looked at and needn't be, or None
    where they weren't (photos not from the internet, or made before Dec 14, 2026)."""
    try:
        return json.loads((work / LENSES_FILE).read_text())
    except (OSError, ValueError):
        return {"kept": "refined"} if _finished(work, "lenses") else None


def lenses_tier(record: dict | None, check: dict | None) -> bool:
    """Whether a mesh's placing (pipeline.json's record, and its check.json) should be placed again with its lenses'
    middles held, which it was made before (_hold_lenses()): over LENSES_ODD of its lenses can't be real."""
    placed, odd = (check or {}).get("placed") or 0, (check or {}).get("odd_lenses") or 0
    return (record or {}).get("lenses") is None and placed > 0 and odd > LENSES_ODD * placed


def write_record(work: Path, out_dir: Path, texture: dict | None) -> dict:
    """What made this mesh (PIPELINE_FILE in out_dir): PIPELINE_VERSION, the tools' versions, the features its placing
    kept and why, the mapper, OpenMVS's settings, and how it was textured (texture_record(), None if it wasn't)."""
    read = lambda f: json.loads(f.read_text()) if f.exists() else None  # noqa: E731
    how = read(work / MAPPER_FILE) or {}
    rec = {"version": PIPELINE_VERSION, "colmap": colmap_build(), "openmvs": list(mvs_version() or []) or None, "openmvs_develop": mvs_develop(),
           "image": os.environ.get("BOULDERMESH_COMMIT") or None,
           "features": {**features_record(read(work / EXTRACT_FILE), how, read(work / FALLBACKS_FILE) or []),
                        "gpu_sift": GPU_SIFT, "least": PLAIN_SIFT_LEAST},
           "mapper": how.get("mapper"), "lenses": lenses_record(work), "vggt_skipped": next((f["why"] for f in read(work / FALLBACKS_FILE) or []
                                                               if f.get("step") == VGGT_SKIPPED), None),
           "dense": _mvs24(MVS24_DENSIFY) + (MVS_DEV_DENSIFY if mvs_develop() else []),
           "neighbours_given": len((work / neighbours.FILE).read_text().splitlines()) if (work / neighbours.FILE).exists() else 0, "mesh": _mvs24(MVS24_MESH) + (MVS_DEV_MESH if mvs_develop() else []), "texture": texture}
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / PIPELINE_FILE).write_text(json.dumps(rec, indent=1))
    except OSError:
        pass
    return rec


def texture_views(work: Path, images: Path, log=None) -> list[str]:
    """TextureMesh's arguments for texturing from every still and every meshopts' texture_every-th frame of each video
    (VIDEO_FRAME's names; in their order, the first kept), as a list of them in work/texture-views.txt: none where every
    photo is used, no frame would be left out, there are too few to thin, or OpenMVS is before 2.4, which has no
    --views-file, or is develop: its view choice from thinned frames put blurred patches with a line through them on
    faces that every photo textures cleanly (Dec 5, 9f3b4b740847: from the same 133 photos listed whole, they're gone;
    texturing took 66 s, not 50 s). Only frames are thinned: a video's next frame mostly shows what the last did, where a still is a
    viewpoint of its own, and leaving stills out left faces coloured from fewer, further photos (Stem Bem Boulder,
    Nov 16: blotches of another photo's light where every second photo was used). Only photos are counted and listed:
    not their masks, nor the masks' record beside them (people.json, which was taken for a still until Dec 1)."""
    every = int(meshopts.mapper().get("texture_every") or 1)
    names = sorted(f.name for f in images.iterdir() if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png")
                   and not f.name.endswith(".mask.png")) if images.is_dir() else []
    if every < 2 or len(names) < TEXTURE_VIEWS_LEAST or not _mvs24(["x"]) or mvs_develop():
        return []
    videos: dict[str, list[str]] = {}
    for n in names:
        if VIDEO_FRAME.match(n):
            videos.setdefault(n.rsplit("_", 1)[0], []).append(n)
    left = {n for frames in videos.values() for n in frames if n not in frames[::every]}
    if not left:
        return []
    kept = [n for n in names if n not in left]
    (work / "texture-views.txt").write_text("\n".join(kept) + "\n")
    if log:
        frames = sum(map(len, videos.values()))
        log(f"texture: from {len(kept)} of {len(names)} photos (every still, and {frames - len(left)} of {frames} video frames: "
            f"every {'second' if every == 2 else f'{every}th'} of each video)")
    return ["--views-file", "texture-views.txt"]


VIDEO_FRAME = re.compile(r"(yt|vid)_[0-9a-f]+_\d+\.")   # a video's frames, as the harvest names them (yt_<tag>_NNN.jpg, vid_ for uploads)


TEXTURE_VIEWS_LEAST = 10    # photos left to texture from, at least, for only some to be used


def _mvs24(args: list[str]) -> list[str]:
    """These arguments where OpenMVS is 2.4 or later, to keep 2.3's defaults; none for 2.3, which rejects --fusion-filter."""
    v = mvs_version()
    return list(args) if v and v >= (2, 4) else []


def mvs_gpu_choice(allowed: bool = True) -> tuple[bool, str]:
    """Whether OpenMVS's depth maps should use the GPU right now (given a CUDA build of it), and why or why not."""
    if not allowed:
        return False, "USE_GPU=0"
    free = gpu_free_mb()
    if free is None:
        return False, "no GPU visible"
    if free < GPU_MVS_MIN_FREE_MB:
        return False, f"only {free} MB of GPU memory free, and it needs {GPU_MVS_MIN_FREE_MB}"
    return True, f"{free} MB of GPU memory free"


COLMAP391 = shutil.which("colmap")     # the image's COLMAP 3.9.1, for A/B tests against 4.2.1 alone (use_colmap())
_as_391 = False
OPTIONS_391 = {"--FeatureExtraction.max_image_size": "--SiftExtraction.max_image_size", "--FeatureExtraction.use_gpu":
               "--SiftExtraction.use_gpu", "--FeatureMatching.guided_matching": "--SiftMatching.guided_matching",
               "--FeatureMatching.use_gpu": "--SiftMatching.use_gpu", "--default_random_seed": "--random_seed",
               "--FeatureExtraction.num_threads": "--SiftExtraction.num_threads"}


@contextlib.contextmanager
def use_colmap(version: str):
    """Within the block, COLMAP is the image's 3.9.1 ("3.9.1") or 4.2.1 ("4.2.1"), for comparing them on the same
    photos (remote_job.py --task abtest): 3.9.1's option names are given it where 4.2.1's differ (OPTIONS_391)."""
    global COLMAP, _as_391
    was = COLMAP, _as_391
    if version == "3.9.1":
        if not COLMAP391:
            raise RuntimeError("COLMAP 3.9.1 isn't in this image")
        COLMAP, _as_391 = COLMAP391, True
    elif version == "4.2.1":
        COLMAP, _as_391 = COLMAP4, False
    else:
        raise ValueError(f"no COLMAP {version}")
    try:
        yield
    finally:
        COLMAP, _as_391 = was


# A failed tool's kit (failure_kit()): what it was given and its logs, for its failure to be run again elsewhere. Only a
# machine's job sets where they go (remote_job.py), which sends them back with its failure (worker script 63 on): disco's
# InterfaceCOLMAP ended with code 1 saying nothing, and its job's folder was gone with the next job (Dec 11, 2026)
KIT_DIR: Path | None = None
KIT_FILE_MB, KIT_MB, KIT_MOST = 25, 60, 3     # the most of a file, of a kit, and kits in a job
KIT_LISTED = 5000       # files named in a kit's list (kit.json), kept or not
KIT_SKIP = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".dmap", ".mp4", ".mov", ".mkv"}    # photos are the server's


def failure_kit(cmd: list[str], cwd: Path, code: int, log: Log) -> Path | None:
    """Keep in KIT_DIR, as a tar, what a failed tool was given: the files in its folder and in those its arguments name
    (three folders deep), but photos, video and depth maps, and none over KIT_FILE_MB, its own logs (*.log) first, then
    what's in the files and folders its arguments name other than its own folder (or one holding it), then the
    smallest, to KIT_MB in all; and kit.json, its command and every file there with its size, kept or not. (By size
    alone, fe94f2a870ae's kit for InterfaceCOLMAP kept the set-aside models of the work folder and not dense/sparse's
    images.bin and points3D.bin, Dec 17, 2026.) None where there's no KIT_DIR, already KIT_MOST kits, or nothing could
    be kept (said, never raised)."""
    if KIT_DIR is None:
        return None
    try:
        KIT_DIR.mkdir(parents=True, exist_ok=True)
        had = len(list(KIT_DIR.glob("*.tar")))
        if had >= KIT_MOST:
            return None
        cwd = Path(cwd)
        roots = [cwd] + [Path(a) if os.path.isabs(a) else cwd / a for a in cmd[1:] if a and not a.startswith("-")]
        seen, listed, files = set(), [], []
        for root in roots:
            if not root.exists() or root.resolve() in seen:
                continue
            found = [root] if root.is_file() else (p for p in sorted(root.rglob("*")) if len(p.relative_to(root).parts) <= 3)
            for p in found:
                if not p.is_file() or p.resolve() in seen:
                    continue
                seen.add(p.resolve())
                size = p.stat().st_size
                listed.append([str(p), size])
                if p.suffix.lower() not in KIT_SKIP and size <= KIT_FILE_MB * 2**20:
                    files.append((p, size))
        named = [r.resolve() for r in roots[1:] if r.exists() and r.resolve() not in (cwd.resolve(), *cwd.resolve().parents)]
        files.sort(key=lambda f: (f[0].suffix != ".log", not any(f[0].resolve().is_relative_to(r) for r in named), f[1]))
        kept, total = [], 0
        for p, size in files:
            if total + size <= KIT_MB * 2**20:
                kept.append(p)
                total += size
        out = KIT_DIR / f"{had + 1}-{time.strftime('%H%M%S')}-{Path(cmd[0]).name}.tar"
        about = json.dumps({"cmd": cmd, "cwd": str(cwd), "code": code, "kept": [str(p) for p in kept],
                            "files": listed[:KIT_LISTED], "more_files": max(0, len(listed) - KIT_LISTED)}, indent=1).encode()
        with tarfile.open(out, "w") as tar:
            info = tarfile.TarInfo("kit.json")
            info.size = len(about)
            tar.addfile(info, io.BytesIO(about))
            for p in kept:
                tar.add(p, arcname=str(p).lstrip("/"))
        log(f"failure kit: {len(kept)} of {len(listed)} files ({total / 1e6:.1f} MB) of what {Path(cmd[0]).name} was given, "
            f"and its logs, sent back with the failure to be run again elsewhere")
        return out
    except Exception as e:  # noqa: BLE001 - the failure itself is what matters
        log(f"failure kit: not made ({type(e).__name__}: {e})")
        return None


def _run(cmd: list[str], cwd: Path, log: Log, watch: Callable[[str], None] | None = None) -> None:
    if _as_391 and cmd and cmd[0] == COLMAP:
        cmd = [OPTIONS_391.get(a, a) for a in cmd]
    else:
        cmd = colmap_threads(cmd)
    log("$ " + " ".join(cmd))
    proc = jobctl.popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    assert proc.stdout
    running = diagnostics.ToolWatch(proc.pid)
    sender = None
    try:
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                log(line)
                sender = diagnostics.read_sender(line) or sender
                if watch:
                    watch(line)
        code = proc.wait()
    finally:
        running.stop()
    jobctl.check()
    log(running.summary())
    if code != 0:
        failure = diagnostics.ToolFailed(cmd[0], code, sender, running.oom_kills, starved=running.starved())
        failure.peak_gb = running.peak / diagnostics.GB     # what it had come to, where it was killed for memory
        log(f"{failure}")
        for line in running.report(code, cwd):
            log(line)
        failure_kit(cmd, cwd, code, log)
        raise failure


FALLBACKS_FILE = "fallbacks.json"   # in work/, then beside the mesh: each time a step fell back from the GPU to the CPU


def _fell_back(work: Path, step: str, why: str, log: Log, **more) -> None:
    """Records that a step fell back to the CPU (or to the CPU's way of doing it), in work/FALLBACKS_FILE, which goes
    beside the mesh for the server to log (server.py, note_fallbacks()), and says so in the job's log as a line
    starting "FALLBACK:", which a machine's worker script also logs as its own."""
    f = work / FALLBACKS_FILE
    try:
        had = json.loads(f.read_text()) if f.exists() else []
    except ValueError:
        had = []
    f.write_text(json.dumps(had + [{"step": step, "why": why[:500], "t": round(time.time()), **more}], indent=1))
    log(f"FALLBACK: {step}: {why}")


def _gpu_turn(step: str, log: Log, wanted: bool = True):
    """gputurn.turn() for a step that may use the GPU: its choice of GPU or CPU, made once its turn has come, and the
    GPU's run; nothing to wait for where it won't use the GPU anyway."""
    return gputurn.turn(step, log) if wanted else contextlib.nullcontext()


def _gpu_or_cpu(cmd: list[str], flag: str, allowed: bool, cwd: Path, log: Log, watch: Callable[[str], None] | None = None,
                gpu_args: list[str] | None = None) -> str:
    """Run a COLMAP step on the GPU if it can be, otherwise on the CPU.

    The GPU is shared, and COLMAP aborts outright if it runs out of memory, which can happen at any
    point. Going again on the CPU only does what's left, as COLMAP skips work already in its database.

    Args:
        flag: the option that turns the GPU on or off.
        allowed: False to stay on the CPU, for settings the GPU can't do or USE_GPU=0.
        gpu_args: further options for a run on the GPU.

    Returns:
        What it ran on: "gpu", "cpu", or "gpu+cpu" if the GPU failed partway.
    """
    with _gpu_turn(cmd[1], log, allowed):
        gpu, why = gpu_choice(allowed)
        log(f"{cmd[1]}: using the {'GPU' if gpu else 'CPU'} ({why})")
        if gpu:
            try:
                _run(cmd + (gpu_args or []) + [flag, "1"], cwd, log, watch)
                return "gpu"
            except RuntimeError as e:
                log(f"{cmd[1]}: GPU run failed ({e}), carrying on with the CPU")
                _fell_back(cwd, cmd[1], f"the GPU run failed ({e}): carried on with the CPU", log)
    _run(cmd + [flag, "0"], cwd, log, watch)
    return "gpu+cpu" if gpu else "cpu"


def steps() -> list[tuple[str, str, float]]:
    """The progress steps of reconstruct(), weighted by typical CPU share of the run."""
    if not real_pipeline_ready():
        return [("demo", "Build demo mesh", 1)]
    people = occlusion.available()
    out = ([("people", "Find people in photos", 1)] if people else []) + [("add", "Add photos to its model", 10),
        ("features", "Find features", 3), ("matching", "Match photos", 15), ("mapper", "Place cameras", 40),
        ("rest", "Place the rest", 2), ("level", "Level the model", 1), ("undistort", "Undistort photos", 1)]
    out += ([("people-undistorted", "Mask people for dense steps", 1)] if people else []) + [
        ("import", "Import scene", 1), ("dense", "Dense reconstruction", 25), ("mesh", "Build mesh", 8)]
    return out + ([("texture", "Texture mesh", 6)] if _mvs("TextureMesh") else [])


def _phases(tracker: Tracker, key: str, *phases: tuple) -> Callable[[str], None]:
    """A log watcher: each phase is (regex, fraction of the step at its start, and at its end), and optionally "packed"
    for a count to weigh by _packed().

    The regex's groups give progress within the phase: "12 (37.5%" style with one group
    (a percentage), "[3/72]" style with two (a count), or none for a phase that just ended. Each report says where the
    next will be (the phase's end, or once it's ended the next phase's), for the page's bar to move on meanwhile.
    """
    compiled = [(re.compile(rx), lo, hi, weigh) for rx, lo, hi, *weigh in phases]

    def watch(line: str) -> None:
        for i, (rx, lo, hi, weigh) in enumerate(compiled):
            m = rx.search(line)
            if m:
                g = m.groups()
                within = int(g[0]) / max(1, int(g[1])) if len(g) == 2 else float(g[0]) / 100 if g else 1.0
                within = _packed(within) if weigh == ["packed"] else within
                upto = hi if within < 1 else compiled[i + 1][2] if i + 1 < len(compiled) else None
                tracker.update(key, lo + (hi - lo) * within, upto=upto)
                return
    return watch


def _matching(tracker: Tracker) -> Callable[[str], None]:
    # 3.9.1's, 4.2.1's; matches_importer's, a list of pairs, without the second
    rx = re.compile(r"(?:Matching|Processing) block \[(\d+)/(\d+)(?:, (\d+)/(\d+))?\]")

    def watch(line: str) -> None:
        m = rx.search(line)
        if m:
            a, b, c, d = (int(x or 1) for x in m.groups())
            tracker.update("matching", ((a - 1) * d + c - 1) / max(1, b * d), f"block {(a - 1) * d + c} of {b * d}")
    return watch


def _mapper(tracker: Tracker, n_images: int) -> Callable[[str], None]:
    rx = re.compile(r"Registering image #\d+ \((?:num_reg_frames=)?(\d+)\)")     # 3.9.1's, 4.2.1's

    def watch(line: str) -> None:
        m = rx.search(line)
        if m:
            k = int(m[1])
            tracker.update("mapper", k / max(1, n_images), f"{k} of {n_images} photos in this model")
    return watch


def _global(tracker: Tracker) -> Callable[[str], None]:
    """The global mapper's phases, in each connected part of the photos it reconstructs: the bar moves at the start of
    each, by about its share of the time in the benchmark's runs."""
    part = re.compile(r"Reconstructing component (\d+) / (\d+)")
    phases = [("rotation averaging", 0.05, "turning the cameras"), ("track establishment", 0.15, "linking the matches"),
              ("global positioning", 0.25, "placing the cameras"), ("iterative bundle adjustment", 0.5, "refining"),
              ("iterative retriangulation", 0.8, "refining the points")]
    state = {"k": 1, "n": 1}

    def watch(line: str) -> None:
        if m := part.search(line):
            state.update(k=int(m[1]), n=int(m[2]))
            return
        for text, at, what in phases:
            if f"Running {text}" in line:
                k, n = state["k"], state["n"]
                tracker.update("mapper", (k - 1 + at) / n, what + (f" (part {k} of {n})" if n > 1 else ""))
                return
    return watch


def _geometric(tracker: Tracker, passes: int = 2) -> Callable[[str], None]:
    """DensifyPointCloud's depth phases; the geometric-consistency one runs `passes` times over (OpenMVS's own 2, or
    GEOMETRIC_ITERS where it's given)."""
    rx = re.compile(r"(Geometric-consistent estimated|Estimated|Fused|Dense fused) depth-maps \d+ \(([\d.]+)%")   # "Dense fused": OpenMVS 2.4
    state = {"passes": 0, "last": 0.0}

    def watch(line: str) -> None:
        m = rx.search(line)
        if not m:
            return
        pct = float(m[2]) / 100
        if m[1] == "Estimated":
            tracker.update("dense", 0.45 * pct, "estimating depth maps")
        elif m[1] in ("Fused", "Dense fused"):
            tracker.update("dense", 0.85 + 0.15 * pct, "fusing depth maps")
        else:
            if pct < state["last"]:
                state["passes"] += 1
            state["last"] = pct
            tracker.update("dense", 0.45 + 0.40 * min(1.0, (state["passes"] + pct) / passes), "checking depth consistency")
    return watch


def model_points(model: Path) -> int | None:
    """How many points a COLMAP binary model has (points3D.bin's count), or None if that can't be read."""
    try:
        with open(model / "points3D.bin", "rb") as f:
            return struct.unpack("<Q", f.read(8))[0]
    except (OSError, struct.error):
        return None


NEAR_POINT = 0.01     # a point closer to a camera that sees it than this share of that camera's median depth is dropped


def drop_near_points(model: Path, log: Log) -> int:
    """Drop from a COLMAP binary model the points that sit almost on a camera that sees them, or behind it (closer than
    NEAR_POINT of that camera's median depth). Such a point (a bad triangulation) makes DensifyPointCloud take the
    camera as seeing it hundreds of times larger than a neighbour does (Scene::SelectNeighborViews()'s footprint
    ratio), which it keeps where few neighbours are left and scales that neighbour's image up by: OpenCV then asks for
    tens of gigabytes to terabytes, and the job ends in SIGABRT ("Failed to allocate", 4e9af1321725 on Dec 3, 2026: one
    point at 8e-8 of a camera, scale 315; 30 such of its 57,705). Placing is unchanged: the cameras, and the other points.
    Returns how many were dropped (0, and the model untouched, if none or it can't be read)."""
    try:
        import numpy as np
    except ImportError:
        return 0
    try:
        images, raw = {}, []
        with open(model / "images.bin", "rb") as f:
            for _ in range(struct.unpack("<Q", f.read(8))[0]):
                head = f.read(64)
                iid, qw, qx, qy, qz, tx, ty, tz = struct.unpack("<I7d", head[:60])
                name = bytearray()
                while (c := f.read(1)) not in (b"\0", b""):
                    name += c
                n = struct.unpack("<Q", f.read(8))[0]
                obs = np.frombuffer(f.read(24 * n), dtype=[("x", "<f8"), ("y", "<f8"), ("p", "<i8")]).copy()
                # the third row of its rotation, and its translation's z: a point's depth in it is row . X + tz
                images[iid] = (np.array([2 * (qx * qz - qw * qy), 2 * (qy * qz + qw * qx), 1 - 2 * (qx * qx + qy * qy)]), tz)
                raw.append((head, bytes(name), obs))
        points = []
        with open(model / "points3D.bin", "rb") as f:
            for _ in range(struct.unpack("<Q", f.read(8))[0]):
                head = f.read(43)
                n = struct.unpack("<Q", f.read(8))[0]
                track = f.read(8 * n)
                points.append((struct.unpack("<Q", head[:8])[0], np.array(struct.unpack("<3d", head[8:32])), head, n, track))
    except (OSError, struct.error, ValueError) as e:
        log(f"points near cameras: the model couldn't be read ({type(e).__name__}: {e}); left as it is")
        return 0
    seen = [(pid, X, sorted(set(np.frombuffer(track, "<u4").reshape(-1, 2)[:, 0].tolist()))) for pid, X, _, _, track in points]
    depths: dict[int, list[float]] = {i: [] for i in images}
    for _, X, views in seen:
        for i in views:
            if i in images:
                depths[i].append(float(images[i][0] @ X + images[i][1]))
    median = {i: float(np.median(d)) for i, d in depths.items() if d}
    near = {pid for pid, X, views in seen
            if any(i in median and float(images[i][0] @ X + images[i][1]) < NEAR_POINT * median[i] for i in views)}
    if not near:
        return 0
    with open(model / "points3D.bin", "wb") as f:
        kept = [p for p in points if p[0] not in near]
        f.write(struct.pack("<Q", len(kept)))
        for _, _, head, n, track in kept:
            f.write(head + struct.pack("<Q", n) + track)
    gone = np.array(sorted(near), dtype="<i8")
    with open(model / "images.bin", "wb") as f:
        f.write(struct.pack("<Q", len(raw)))
        for head, name, obs in raw:
            obs["p"][np.isin(obs["p"], gone)] = -1
            f.write(head + name + b"\0" + struct.pack("<Q", len(obs)) + obs.tobytes())
    log(f"points near cameras: {len(near)} of {len(points)} dropped, each closer to a camera that sees it than "
        f"{NEAR_POINT:g} of that camera's median depth (or behind it), which OpenMVS would take as a view hundreds of times nearer")
    return len(near)


def drop_unseen_points(model: Path, log: Log) -> int:
    """Drop from a COLMAP binary model the points no photo sees (an empty track): OpenMVS's InterfaceCOLMAP refuses the
    whole model at the first, exiting 1 without a word. Tie joins of models sharing photos left such points
    (joinmodels.moved_points(), Dec 11-17, 2026). Returns how many were dropped (0, and the model untouched, if none or
    it can't be read)."""
    path = model / "points3D.bin"
    if not path.exists():       # tidied to text already (openmvs_ready_model())
        return 0
    try:
        data = path.read_bytes()
        count, at, kept = struct.unpack_from("<Q", data)[0], 8, []
        for _ in range(count):
            n = struct.unpack_from("<Q", data, at + 43)[0]
            end = at + 51 + 8 * n
            if end > len(data):
                raise ValueError("it ends partway through a point")
            if n:
                kept.append(data[at:end])
            at = end
    except (OSError, struct.error, ValueError) as e:
        log(f"points no photo sees: the model couldn't be read ({type(e).__name__}: {e}); left as it is")
        return 0
    if len(kept) == count:
        return 0
    part = path.with_name(path.name + ".part")
    part.write_bytes(struct.pack("<Q", len(kept)) + b"".join(kept))
    part.replace(path)
    log(f"points no photo sees: {count - len(kept)} of {count} dropped, as OpenMVS refuses a model with any")
    return count - len(kept)


def _densify(densify: list[str], work: Path, log: Log, tracker: Tracker, use_gpu: bool) -> None:
    """Run DensifyPointCloud with these arguments: OpenMVS's CUDA build where the image has one and a GPU has room, else
    (or if that fails) the CPU build. On a Mac, whose one build has Metal (mvs_metal()), on its GPU, then the CPU."""
    cuda, passes = _mvs_cuda("DensifyPointCloud"), GEOMETRIC_ITERS if "--geometric-iters" in densify else 2
    watch = _geometric(tracker, passes)
    if cuda:
        with _gpu_turn("DensifyPointCloud", log, use_gpu):
            gpu, why = mvs_gpu_choice(use_gpu)
            log(f"DensifyPointCloud: using the {'GPU' if gpu else 'CPU'} ({why})")
            if gpu:
                try:
                    _run([cuda, *densify, "--gpu-device" if mvs_develop() else "--cuda-device", "-1"], work, log, watch)
                    return
                except RuntimeError as e:   # the CPU build carries on from the depth maps made so far
                    log(f"DensifyPointCloud: GPU run failed ({e}), carrying on with the CPU")
                    _fell_back(work, "DensifyPointCloud", f"the GPU run failed ({e}): carried on with the CPU build", log)
    elif mvs_metal():   # a Mac's one build: on its GPU (Metal) unless MVS_METAL=0, and on the CPU if that fails
        gpu = os.environ.get("MVS_METAL", "1") != "0"
        log(f"DensifyPointCloud: using the {'GPU (Metal)' if gpu else 'CPU (MVS_METAL=0)'}")
        if gpu:
            try:
                _run([_mvs("DensifyPointCloud"), *densify, "--gpu-device", "-1"], work, log, watch)
                return
            except RuntimeError as e:
                log(f"DensifyPointCloud: GPU run failed ({e}), carrying on with the CPU")
                _fell_back(work, "DensifyPointCloud", f"the GPU (Metal) run failed ({e}): carried on with the CPU", log)
        _run([_mvs("DensifyPointCloud"), *densify, "--gpu-device", "cpu"], work, log, watch)
        return
    _run([_mvs("DensifyPointCloud"), *densify], work, log, watch)


def _densify_lone(densify: list[str], dense: Path, work: Path, log: Log, tracker: Tracker, use_gpu: bool) -> None:
    """Densify a capture of holds again with neighbours given to the photos OpenMVS paired with none (neighbours.py), if
    there are any and they share enough points with others. If that fails, or gives fewer points, the cloud made without
    them stays."""
    try:
        names = neighbours.order(work / "scene.mvs", [c["name"] for c in orientation.read_cameras(dense / "sparse")])
        ks = neighbours.lone(work, len(names)) if names else []
        given = neighbours.choose(dense / "sparse", names, ks) if ks else {}
    except Exception as e:
        log(f"neighbours: couldn't look for photos paired with none ({type(e).__name__}: {e})")
        return
    if not names:
        log("neighbours: the scene doesn't have each photo once, so none is given neighbours")
        return
    if not ks:
        return
    log(f"neighbours: OpenMVS paired {len(ks)} of {len(names)} photos with none; {len(given)} of those share enough with others"
        + (": " + "; ".join(f"{names[k]} with {', '.join(names[j] for j in js)}" for k, js in given.items()) if given else ""))
    if not given:
        return
    made = [work / "scene_dense.mvs", work / "scene_dense.ply"]
    for f in made:
        if f.exists():
            f.replace(f.with_name(f.name + ".alone"))
    for f in work.glob("depth*.dmap"):
        f.unlink()
    path = work / neighbours.FILE
    path.write_text("".join(f"{k} {' '.join(map(str, js))}\n" for k, js in given.items()))
    aside = [f.with_name(f.name + ".alone") for f in made]
    try:
        _densify([*densify, "--view-neighbors-file", str(path)], work, log, tracker, use_gpu)
        before, after = neighbours.ply_points(aside[1]), neighbours.ply_points(made[1])
        why = f"there are fewer points with them ({after:,}, {before:,} without)" if before and after is not None and after < before else None
    except RuntimeError as e:
        why = f"densifying with them failed ({e})"
        if not aside[0].exists():
            raise
    if why:
        log(f"neighbours: {why}: keeping what was made without")
        path.unlink()
        for f, kept in zip(made, aside):
            if kept.exists():
                kept.replace(f)


# --------------------------------------------------------------------------
# Real pipeline
# --------------------------------------------------------------------------
def _largest_model(sparse: Path) -> tuple[Path | None, int]:
    """COLMAP may output several disconnected models (sparse/0, sparse/1, ...).
    Pick the one with most registered images; count via images.bin header or images.txt."""
    best, best_n = None, 0
    for m in sorted(sparse.iterdir()) if sparse.exists() else []:
        n = 0
        if (m / "images.bin").exists():
            with open(m / "images.bin", "rb") as f:
                n = struct.unpack("<Q", f.read(8))[0]
        elif (m / "images.txt").exists():
            n = sum(1 for l in open(m / "images.txt") if l.strip() and not l.startswith("#")) // 2
        if n > best_n:
            best, best_n = m, n
    return best, best_n


# Beside a mesh: each model COLMAP made of its photos, largest first, and the photos each placed; with the database, which
# of them the mesh is made from (main), and each photo that one doesn't place with the placed photo it shares most verified
# matches with (left: {photo: {with, inliers}}, inliers 0 if it shares none).
#   models.json   {models: [{name, photos}], main, left}
MODELS_FILE = "models.json"
EXTRACT_FILE = "extract.json"    # in work/: the feature extraction's options and device, for what the mesh keeps (reconstruction.py)
MODEL_LEAST = 4                 # models placing fewer photos than this aren't worth recording
TIE_LEAST = MIN_INLIERS         # verified matches two photos share for them to be tied: as the off-topic filter takes a match
WATERMARK = 7                   # COLMAP's two-view configuration for matches that are an overlay in the same place in both
                                # (a logo or caption on a video's frames), not of the scene
PAIR_BASE = 2147483647          # COLMAP's pair id: PAIR_BASE * the lower image id + the higher


def check_model(model: Path, db: Path, out_dir: Path, log: Log, images: Path | None = None) -> dict | None:
    """The model's check of itself (modelcheck.py), of the levelled model the mesh is made from, kept beside the mesh
    as check.json and said in the log; with the photos (`images`), also where its cameras aren't where the tracking of
    the phone that took them has them (phonedata.tracked()), as its "phone". A model that fails only for being split passes where
    the groups are only unjoined (modelcheck.linked()) and every photo is where the phone tracked it. It decides nothing about the mesh
    and never fails one: whatever goes wrong is logged and nothing is written."""
    try:
        import modelcheck
        c = modelcheck.check(model, db)
        phone = _by_phone(model, images, log) if images else None
        if phone:
            c["phone"] = phone
            if c["failed"] == ["split"] and phone["agree"] == c["placed"] and modelcheck.linked(model, db):
                # nothing disagrees: groups with no usable pair between them, that share points and are where they were tracked
                c.update(ok=True, failed=[], unlinked=True, why="its photos fall into groups no usable pair joins, with nothing at "
                         f"odds between them, sharing points and all where the phone tracked them; {c['why'].partition('; ')[2]}")
        modelcheck.save(out_dir, c)
        log(modelcheck.line(c))
        return c
    except Exception as e:  # noqa: BLE001: a check must not cost a mesh
        log(f"model check: not made ({type(e).__name__}: {e})")
        return None


def _by_phone(model: Path, images: Path, log: Log) -> dict | None:
    """Where the model's cameras sit against the phone's tracking (phonedata.tracked()), said in the log; None where no
    photo has any, or it can't be told."""
    try:
        import orientation
        import phonedata
        cams = orientation.read_cameras(model)
        t = phonedata.tracked(cams, phonedata.blobs(images, [c["name"] for c in cams]))
    except Exception as e:  # noqa: BLE001: a check must not cost a mesh
        log(f"tracking check: not made ({type(e).__name__}: {e})")
        return None
    if t:
        log(f"tracking check: {t['agree']} of {t['photos']} photos are where the phone's tracking has them"
            + "".join(f"; {n} " + (f"{o[0]:.2f} m and {o[1]:.0f} degrees off" if o else "can't be told") for n, o in sorted(t["off"].items())[:20]))
    return t


def best_ties(db: Path, placed: set[str]) -> dict[str, dict]:
    """Each photo in a COLMAP database that isn't among those placed, with the placed photo it shares most verified
    matches with (its two-view geometry's inliers, unless they're a watermark): {photo: {"with": that photo or None,
    "inliers": n}}."""
    import sqlite3
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        names = dict(con.execute("SELECT image_id, name FROM images"))
        best = {n: {"with": None, "inliers": 0} for n in names.values() if n not in placed}
        for pair, n, config in con.execute("SELECT pair_id, rows, config FROM two_view_geometries WHERE rows > 0"):
            if config == WATERMARK:
                continue
            a, b = names.get(pair // PAIR_BASE), names.get(pair % PAIR_BASE)
            for x, y in ((a, b), (b, a)):
                if x in best and y in placed and n > best[x]["inliers"]:
                    best[x] = {"with": y, "inliers": n}
        return best
    finally:
        con.close()


def write_models(sparse: Path, dest: Path, db: Path | None = None, main: Path | None = None) -> dict:
    """Record every model the mapper made (not only the largest, which the mesh is made from), as {name, photos},
    largest first, in dest (the work folder, whence it goes beside the mesh): photos that land in a model together
    overlap, which says which climbs' photos can be pooled, and which made a separate piece. With the database and the
    model the mesh is made from (main), also how each photo that model leaves out is tied to those it places
    (best_ties()): what says whether another model is of the boulder's surroundings or of somewhere else, and whether a
    video's frame shows the climb's rock. Returns what's recorded."""
    models = []
    for m in sorted(sparse.iterdir()) if sparse.exists() else []:
        if not (m / "images.bin").exists():
            continue
        try:
            names = sorted(c["name"] for c in orientation.read_cameras(m))
        except (OSError, struct.error, UnicodeDecodeError):
            continue
        if len(names) >= MODEL_LEAST or m == main:
            models.append({"name": m.name, "photos": names})
    models.sort(key=lambda x: -len(x["photos"]))
    record: dict = {"models": models}
    placed = next((set(x["photos"]) for x in models if main is not None and x["name"] == main.name), None)
    if placed is not None and db is not None and db.exists():
        try:
            record.update(main=main.name, left=best_ties(db, placed))
        except Exception:   # only costs telling the other models and video frames apart
            pass
    dest.mkdir(parents=True, exist_ok=True)
    (dest / MODELS_FILE).write_text(json.dumps(record))
    return record


def load_models(mesh_dir: Path) -> dict | None:
    """A mesh's models.json (write_models()), or None if it has none."""
    try:
        return json.loads((mesh_dir / MODELS_FILE).read_text())
    except (OSError, ValueError):
        return None


def _upright(model: Path, images: Path, work: Path, log: Log, tracker: Tracker) -> Path:
    """COLMAP models have no meaningful orientation, and tend to come out upside down in the
    viewer. Level the model from its cameras (most photos are taken upright), which puts gravity
    along +Y, then flip it so +Y is up as glTF expects. Returns the model to use from here on."""
    log("== COLMAP: level the model")
    tracker.update("level")
    aligned = work / "aligned"
    aligned.mkdir(exist_ok=True)
    flip = work / "flip.txt"
    flip.write_text("1 0 1 0 0 0 0 0\n")  # scale, quaternion w x y z (180 degrees about X), translation
    try:
        _run([COLMAP, "model_orientation_aligner", "--image_path", str(images), "--input_path", str(model),
              "--output_path", str(aligned), "--method", "IMAGE-ORIENTATION"], work, log)
        _run([COLMAP, "model_transformer", "--input_path", str(aligned), "--output_path", str(aligned),
              "--transform_path", str(flip)], work, log)
        return aligned
    except RuntimeError as e:  # only costs the orientation
        log(f"levelling failed ({e}); keeping COLMAP's orientation")
        return model


CARRY_RESIDUAL = 0.02   # cameras placed over this share of their spread from where the cloud before's were: not carried by them
CARRY_SHARE = 0.9       # of the photos the mesh before placed, how many this must place for theirs to be densified alone


def _densify_alone(names: list[str], dense: Path, work: Path, densify: list[str], log: Log, use_gpu: bool) -> "densecloud.Cloud | None":
    """The dense cloud of these photos alone, as they're placed now: what a mesh of them would have been made from, where
    its own cloud wasn't kept (meshes from before clouds were). In work/alone, removed after; None if it comes to none."""
    aside = work / "alone"
    shutil.rmtree(aside, ignore_errors=True)
    (aside / "dense" / "sparse").mkdir(parents=True)
    try:
        others = aside / "others.txt"
        others.write_text("\n".join(c["name"] for c in orientation.read_cameras(dense / "sparse") if c["name"] not in set(names)) + "\n")
        _run([COLMAP, "image_deleter", "--input_path", str(dense / "sparse"), "--output_path", str(aside / "dense" / "sparse"),
              "--image_names_path", str(others)], work, log)
        (aside / "dense" / "images").symlink_to((dense / "images").resolve(), target_is_directory=True)
        import_scene(aside / "dense", aside, log)
        _densify([str(aside) if a == str(work) else a for a in densify], aside, log, Tracker([]), use_gpu)
        order = neighbours.order(aside / "scene.mvs", names)
        if order is None or not (aside / "scene_dense.ply").exists():
            return None
        return densecloud.read_ply(aside / "scene_dense.ply", order)
    finally:
        shutil.rmtree(aside, ignore_errors=True)


def _cloud_before(prior: Path | None, carry: list[str] | None, cams: list[dict], dense: Path, work: Path, densify: list[str],
                  log: Log, use_gpu: bool) -> tuple["densecloud.Cloud | None", dict | None, str]:
    """The dense cloud of the mesh this one is made from more photos than, to carry over (densecloud.carry()): (the
    cloud, what takes its world to this model's, how it was had).

    The one kept with that mesh (prior: its folder, or what a machine was sent of it), where its cameras are placed here
    as they were there, to CARRY_RESIDUAL; else, where this places CARRY_SHARE of the photos it placed (carry, or its
    kept model's) and more besides, those photos densified again alone (_densify_alone()), as they're placed now.
    """
    before, was = carry, None
    kept_model = work / "kept" / "model"      # its kept reconstruction, taken out by _add_photos() or _use_kept()
    if prior is not None and not kept_model.is_dir():
        reconstruction.unpack(prior, work / "kept")
    if kept_model.is_dir():
        was = orientation.read_cameras(kept_model)
        before = before or [c["name"] for c in was]
    now = {c["name"] for c in cams}
    shared = sorted(set(before or []) & now)
    if not before or len(shared) == len(now):       # no photos but that mesh's: nothing was added to it
        return None, None, "none"
    if was is not None and not carry and (prior / densecloud.FILE).is_file():
        T = camalign.similarity(camalign.cameras(was), camalign.cameras(cams))
        if T is not None and T["residual"] is not None and T["residual"] <= CARRY_RESIDUAL:
            return densecloud.load(prior / densecloud.FILE), T, "kept"
        log("its cloud before isn't carried over as kept: " + ("too few of its cameras are placed here" if T is None else
            f"its cameras are placed {T['residual']:.1%} of their spread from where they were"))
    if len(shared) < max(MIN_REGISTERED, CARRY_SHARE * len(set(before))):
        return None, None, "none"
    log(f"no cloud was kept of the mesh of {len(shared)} of these {len(now)} photos: densifying those alone, to carry its points over")
    return _densify_alone(shared, dense, work, densify, log, use_gpu), None, "densified alone"


def _carry_cloud(prior: Path | None, carry: list[str] | None, dense: Path, work: Path, densify: list[str], log: Log,
                 tracker: Tracker, use_gpu: bool) -> None:
    """Between densifying and meshing: the points of the mesh before's dense cloud that this one has none near are added
    to it (densecloud.py), so that photos added to a mesh don't take surface away from it; and the cloud the mesh is
    made from is kept (work/densecloud.FILE, then beside the mesh) for the next, with where it has points (SUPPORT),
    for the viewer's Coverage. Only costs that if it fails."""
    ply = work / "scene_dense.ply"
    try:
        cams = orientation.read_cameras(dense / "sparse")
        names = neighbours.order(work / "scene.mvs", [c["name"] for c in cams])
        if names is None:
            log("its dense cloud isn't kept or added to: its scene doesn't have each photo once")
            return
        new = densecloud.read_ply(ply, names)
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001
        log(f"its dense cloud couldn't be read to keep or add to ({type(e).__name__}: {e})")
        return
    if prior is not None or carry:
        try:
            tracker.update("dense", 0.99, "carrying over the cloud before")
            old, T, how = _cloud_before(prior, carry, cams, dense, work, densify, log, use_gpu)
            (work / densecloud.RECORD).write_text(json.dumps({"from": how, "carried": 0}))      # looked for, whatever was found
            if old is not None:
                more, report = densecloud.carry(new, old, T, cams, threads=cpu_budget() or 1)
                report["from"] = how
                densecloud.append_ply(ply, more)
                new = densecloud.merged(new, more)
                (work / densecloud.RECORD).write_text(json.dumps(report))
                log(f"carried over {report['carried']:,} of the {report['old']:,} points of the cloud before ({how}), where this "
                    f"one's {report['new']:,} had none within {report['radius']:.4g}" +
                    (f"; {report['gone']:,} left out as its new photos see past them" if report["gone"] else "") +
                    (f"; {report['unseen']:,} of photos it hasn't" if report["unseen"] else ""))
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001 - then it's meshed from its own cloud alone, as before
            log(f"carrying over the cloud before failed ({type(e).__name__}: {e}): meshed from its own alone")
    try:
        densecloud.save(work / densecloud.FILE, new)
    except Exception as e:  # noqa: BLE001
        log(f"keeping its dense cloud failed ({type(e).__name__}: {e})")
    try:    # and where it has points, which stays beside the mesh when the cloud is offloaded: what of the surface was measured
        if (support := densecloud.support(new.xyz, new.counts)) is not None:
            densecloud.save_support(work / densecloud.SUPPORT, support)
    except Exception as e:  # noqa: BLE001
        log(f"keeping where its dense cloud has points failed ({type(e).__name__}: {e})")


def _keep_cloud(work: Path, out_dir: Path) -> None:
    """The cloud the mesh was made from, where it has points, and what it took from the one before, beside the mesh."""
    for name in (densecloud.FILE, densecloud.SUPPORT, densecloud.RECORD):
        if (work / name).exists():
            shutil.copyfile(work / name, out_dir / name)


def _add_photos(add_to: Path, images: Path, masks: Path | None, work: Path, log: Log, tracker: Tracker, use_gpu: bool) -> dict | None:
    """Add the photos a mesh's model lacks to it (incremental.add()), leaving work/ as placing them all would have, with
    its steps up to the rest step marked done. None where that can't be done here (no pycolmap, no kept model or
    features, no new photos), or a gate says to solve it all again: then work/ is left as if nothing had been tried,
    for placing every photo, and what was decided kept for the mesh (incremental.ADD_FILE)."""
    log("== COLMAP: adding photos to the mesh's model")
    tracker.update("add", 0, "adding photos to its model")
    unpacked, record = work / "kept", None
    try:
        if reconstruction.unpack(add_to, unpacked) is None:
            raise incremental.Unavailable("it kept no reconstruction")
        gpu = use_gpu and gpu_choice(True)[0]
        record = incremental.add(add_to, unpacked, images, masks, work, log, COLMAP, lambda cmd: _run(cmd, work, log), gpu,
                                  cpu_budget())
        if record.get("kind") != "add":
            log(f"nothing added ({record.get('why')}): placing every photo")
            record = None
    except incremental.Resolve as e:
        log(f"FULL RE-SOLVE: {e}")
        (work / incremental.ADD_FILE).write_text(json.dumps(e.info, indent=1))
        if e.info.get("kept") and (work / "sparse" / "0").is_dir():     # sound (it passed its check): kept, for _resolve_or_add()
            aside = work / ADD_ASIDE
            shutil.rmtree(aside, ignore_errors=True)
            aside.mkdir()
            for f in [*work.glob("database.db*"), work / "sparse"]:
                f.rename(aside / f.name)
            build = json.loads((unpacked / "build.json").read_text())
            (aside / EXTRACT_FILE).write_text(json.dumps(build.get("extract") or {}))
            (aside / MAPPER_FILE).write_text(json.dumps({"mapper": "add", "to": add_to.name, "colmap": colmap_build(), "before": build.get("mapper"),
                                                         "why": "photos added to its model, as the full solve asked for instead "
                                                                "didn't place the photos it had"}, indent=1))
    except incremental.Unavailable as e:
        log(f"photos can't be added to its model here ({e}): placing every photo")
        (work / incremental.ADD_FILE).write_text(json.dumps({"kind": "unavailable", "to": add_to.name, "why": str(e)}, indent=1))
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001 - an add that fails is no reason not to place them all
        log(f"adding photos to its model failed ({type(e).__name__}: {e}): placing every photo")
        (work / incremental.ADD_FILE).write_text(json.dumps({"kind": "failed", "to": add_to.name, "why": f"{type(e).__name__}: {e}"}, indent=1))
    if record is None:      # as if nothing had been tried
        for f in [*work.glob("database.db*"), work / "sparse"]:
            shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
        (work / "sparse").mkdir(exist_ok=True)
        return None
    (work / incremental.ADD_FILE).write_text(json.dumps(record, indent=1))
    build = json.loads((unpacked / "build.json").read_text())
    (work / EXTRACT_FILE).write_text(json.dumps(build.get("extract") or {}))
    (work / MAPPER_FILE).write_text(json.dumps({"mapper": "add", "to": add_to.name, "why": "photos added to its model",
                                                "colmap": colmap_build(), "before": build.get("mapper")}, indent=1))
    for step in ("features", "matching", "mapper", "rest", "sift-judged"):
        _finish(work, step)
    return record


def _cloud_alone(model: Path, images: Path, work: Path, log: Log, use_gpu: bool):
    """The dense points (n, 3) of one of the mapper's models alone, in its own frame, for joinmodels to lay another
    model's points on: undistorted and densified in work/join-alone, removed after. People aren't masked (the fit
    takes points off the surface in its stride). None if it comes to none."""
    aside = work / "join-alone"
    shutil.rmtree(aside, ignore_errors=True)
    aside.mkdir(parents=True)
    try:
        dense = aside / "dense"
        _run([COLMAP, "image_undistorter", "--image_path", str(images), "--input_path", str(model), "--output_path", str(dense),
              "--output_type", "COLMAP", *undistort_fit(model)], work, log)
        if model_points(dense / "sparse") == 0:
            return None
        import_scene(dense, aside, log)
        _densify(["scene.mvs", "-w", str(aside), "--resolution-level", "2", *mvs_threads(), *_mvs24(MVS24_DENSIFY),
                 *(MVS_DEV_DENSIFY if mvs_develop() else [])], aside, log,
                 Tracker([]), use_gpu)
        order = neighbours.order(aside / "scene.mvs", [c["name"] for c in orientation.read_cameras(dense / "sparse")])
        if order is None or not (aside / "scene_dense.ply").exists():
            return None
        return densecloud.read_ply(aside / "scene_dense.ply", order).xyz
    finally:
        shutil.rmtree(aside, ignore_errors=True)


def _join_models(db: Path, images: Path, sparse: Path, work: Path, log: Log, tracker: Tracker, model: Path, registered: int,
                 use_gpu: bool) -> tuple[Path, int]:
    """Where the mapper made more than one model, join to the largest those that can be (joinmodels.join(): models
    that share photos, which the mapper doesn't merge, and a boulder's close-ups and the photos of its whole face,
    COLMAP's matches not reaching across the gap in distance), so that one mesh is made of them. Whatever goes wrong, the models are as the mapper left them. Returns
    the model to go on with and how many photos it places."""
    if not joinmodels.enabled() or sum((m / "images.bin").exists() for m in sparse.iterdir()) < 2:
        return model, registered
    log("== joining the mapper's models")
    tracker.update("rest", 0, "joining the models the mapper made apart")
    try:
        record = joinmodels.join(sparse, db, images, work, log, lambda m: _cloud_alone(m, images, work, log, use_gpu), use_gpu,
                                 lambda: _gpu_turn("join", log, use_gpu), COLMAP4 or COLMAP, lambda cmd: _run(cmd, work, log),
                                 cpu_budget() or 1)
    except Exception as e:      # noqa: BLE001 - only costs the join
        log(f"join: failed ({type(e).__name__}: {e}); the models are left apart")
        joinmodels.restore(sparse, work)
        return _largest_model(sparse)
    if record.get("joined"):
        how = json.loads((work / MAPPER_FILE).read_text()) if (work / MAPPER_FILE).exists() else {}
        (work / MAPPER_FILE).write_text(json.dumps({**how, "joined": len(record["joined"])}, indent=1))
    return _largest_model(sparse)


ADD_ASIDE = "added"     # in work/: the model photos were added to, where a gate asked for them all to be placed again instead


def _resolve_or_add(work: Path, sparse: Path, model: Path | None, registered: int, log: Log) -> tuple[Path | None, int]:
    """After the full solve an add's gates asked for (incremental.resolve_due()): that solve is kept where it places
    CARRY_SHARE of the photos the mesh before placed; else the model the photos were added to (set aside by
    _add_photos()) takes its place, with those cameras as they were, and the full solve goes to work/resolved. A solve
    of everything keeps the largest model whatever is in it: Vanishing Point Boulder's, with 366 photos more, kept 2 of
    the mesh before's 24 cameras, and a quarter of its surface (Dec 2026)."""
    aside = work / ADD_ASIDE
    try:
        was = {c["name"] for c in orientation.read_cameras(work / "kept" / "model")}
        now = {c["name"] for c in orientation.read_cameras(model)} if model is not None else set()
        added = len(orientation.read_cameras(aside / "sparse" / "0"))
    except (OSError, struct.error) as e:
        log(f"couldn't tell whether the full solve kept the mesh before's cameras ({type(e).__name__}: {e}): it's kept")
        shutil.rmtree(aside, ignore_errors=True)
        return model, registered
    kept = len(was & now)
    if was and kept >= CARRY_SHARE * len(was):
        log(f"the full solve places {kept} of the {len(was)} photos the mesh before placed: kept")
        shutil.rmtree(aside, ignore_errors=True)
        return model, registered
    log(f"the full solve places only {kept} of the {len(was)} photos the mesh before placed ({registered} in all): the model its "
        f"new photos were added to is kept instead ({added} placed, the mesh before's cameras as they were)")
    solved = work / "resolved"
    shutil.rmtree(solved, ignore_errors=True)
    solved.mkdir()
    for pattern in PLACING_FILES:
        for f in work.glob(pattern):
            f.rename(solved / f.name)
    for f in aside.iterdir():
        f.rename(work / f.name)
    aside.rmdir()
    try:
        record = json.loads((work / incremental.ADD_FILE).read_text())
    except (OSError, ValueError):
        record = {}
    (work / incremental.ADD_FILE).write_text(json.dumps({**record, "kind": "add", "resolved": {
        "placed": registered, "placed_before": kept, "of": len(was), "kept": "add"}}, indent=1))
    return _largest_model(sparse)


def _was_added(work: Path) -> bool:
    """Whether this placing added photos to a mesh's model (_add_photos()), rather than placing them all."""
    try:
        return json.loads((work / incremental.ADD_FILE).read_text()).get("kind") == "add"
    except (OSError, ValueError, AttributeError):
        return False


def _placed_none(work: Path) -> dict | None:
    """The add's record (incremental.ADD_FILE) where this placing is a mesh's model that photos were added to and none
    of them placed (directly, or after a full solve that didn't keep its cameras: _resolve_or_add()); else None."""
    try:
        rec = json.loads((work / incremental.ADD_FILE).read_text())
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("kind") == "add" and rec.get("added") and not rec.get("placed") else None


KEPT_STEPS = ("features", "matching", "mapper", "rest", "sift-judged", "consistent", "level")   # what _use_kept() leaves done


def _use_kept(kept: Path, images: Path, work: Path, log: Log, tracker: Tracker) -> None:
    """Take a mesh's kept model (reconstruction.py: its cameras placed and levelled, as its mesh was made from) as this
    placing: work/ as placing and levelling would leave it, with KEPT_STEPS marked done, and how it was placed (its
    MAPPER_FILE, from the kept build.json) as before, saying so. For a change to the dense steps alone (OpenMVS's
    cropping, Nov 2026), which the cameras and all that's made from them (beta, size, where climbs are seen from)
    don't depend on.

    Raises:
        RuntimeError: it kept no reconstruction, or a photo it placed isn't in images/.
    """
    log("== COLMAP: the cameras of the mesh made before, as they were (nothing placed again)")
    tracker.update("mapper", 0, "taking the cameras kept")
    unpacked = work / "kept"
    shutil.rmtree(unpacked, ignore_errors=True)
    build = reconstruction.unpack(kept, unpacked)
    if build is None:
        raise RuntimeError("the mesh kept no reconstruction, so its cameras aren't known")
    placed = {c["name"] for c in orientation.read_cameras(unpacked / "model")}
    missing = sorted(n for n in placed if not (images / n).is_file())
    if missing:
        raise RuntimeError(f"{len(missing)} of the {len(placed)} photos its cameras are of aren't here "
                           f"({', '.join(missing[:3])}{'...' if len(missing) > 3 else ''})")
    sparse = work / "sparse"
    shutil.rmtree(sparse, ignore_errors=True)
    sparse.mkdir()
    shutil.copytree(unpacked / "model", sparse / "0")
    (work / EXTRACT_FILE).write_text(json.dumps(build.get("extract") or {}))
    how = build.get("mapper") or {}
    (work / MAPPER_FILE).write_text(json.dumps({**how, "cameras": "kept", "why": f"{how.get('why') or 'as placed before'}; "
                                                "its cameras taken as they were kept"}, indent=1))
    (work / "level.json").write_text(json.dumps({"model": str(sparse / "0"), "report": None}))
    for step in KEPT_STEPS:
        _finish(work, step)
    log(f"{len(placed)} photos' cameras taken as they were, of the {len(list(p for p in images.iterdir() if p.is_file()))} here")


def _round_info(info: dict) -> dict:
    """A failed round of VGGT's placing (vggt_place.RoundFailed's info) as a fallback's details: its "why" as "error"."""
    return {**{k: v for k, v in info.items() if k != "why"}, "error": info.get("why")}


class NeedsBiggerGPU(RuntimeError):
    """VGGT is needed, and this machine's GPU can't run it (HAND_BACK): too small in all, or still short of memory
    after VGGT_WAIT. The job is for a machine with need_mb free."""

    def __init__(self, why: str, need_mb: int):
        super().__init__(f"{why}: handed back for a GPU with room for VGGT (needs_gpu_mb={need_mb})")
        self.need_mb = need_mb


HAND_BACK = False   # a GPU that can't run VGGT stops the job when VGGT is needed (NeedsBiggerGPU), rather than going
                    # without it: set by remote_job.py, as pullwork.py gives such GPUs meshing for less memory
VGGT_WAIT, VGGT_WAIT_EVERY = 1200, 30   # seconds a job waits for the GPU memory VGGT needs, others using it, and how often it looks
VGGT_SKIPPED = "vggt_skipped"           # the fallback recorded when VGGT was needed and couldn't run: vggt_tier()


def vggt_tier(record: dict | None) -> str | None:
    """Why a mesh was made without VGGT where its photos needed it (VGGT_SKIPPED, recorded in write_record()), for the
    admin page to offer it to be made again, or None."""
    return (record or {}).get("vggt_skipped")


def _vggt_room(log: Log) -> str | None:
    """Wait up to VGGT_WAIT for VGGT to fit in the GPU memory free, others using it: None once it does, else why not."""
    end = time.time() + VGGT_WAIT
    while True:
        try:
            vggt_place.capacity()
            return None
        except vggt_place.Unavailable as e:
            if time.time() >= end:
                return str(e)
            log(f"VGGT: {e}: waiting for others' use of the GPU to end (up to {VGGT_WAIT // 60} min)")
        for _ in range(VGGT_WAIT_EVERY):
            jobctl.check()
            time.sleep(1)


def _without_vggt(work: Path, registered: int, why: str, photos: int, log: Log) -> None:
    """VGGT was needed and can't run here: handed back for a GPU that can run it (HAND_BACK), or recorded as gone
    without (VGGT_SKIPPED), so the mesh can be made again where it can."""
    if HAND_BACK:
        raise NeedsBiggerGPU(why, vggt_place.need_mb(photos))
    _fell_back(work, VGGT_SKIPPED, f"COLMAP's mapper placed only {registered}, and VGGT couldn't run: {why}", log)


def _place_with_vggt(db: Path, images: Path, sparse: Path, work: Path, log: Log, tracker: Tracker, registered: int) -> None:
    """When the mapper placed too few photos: VGGT's placements, refined by COLMAP, as another model in sparse/ (vggt),
    for the largest to be chosen from as before. Failing only costs the time, but VGGT not running at all (not here,
    a GPU too small, or others keeping its memory for VGGT_WAIT) hands the job back, or is recorded (_without_vggt()).

    Raises:
        NeedsBiggerGPU: with HAND_BACK, VGGT can't run on this machine's GPU.
    """
    photos = sum(1 for p in images.iterdir() if p.is_file())
    why = vggt_place.unavailable()
    if why:
        log(f"VGGT could try placing them instead, but not here: {why}")
        if why != "VGGT_FALLBACK=0":    # turned off on purpose: as asked
            _without_vggt(work, registered, why, photos, log)
        return
    short = vggt_place.too_small(photos) or _vggt_room(log)
    if short:
        log(f"VGGT could try placing them, as COLMAP's mapper placed only {registered}, but {short}")
        _without_vggt(work, registered, short, photos, log)
        return
    log(f"== VGGT: placing the photos, as COLMAP's mapper placed only {registered}")
    tracker.update("mapper", 0, "placing them with VGGT")
    try:
        with gputurn.turn("VGGT", log):
            n = vggt_place.place(COLMAP, db, images, sparse / "vggt", work / "vggt", log, lambda cmd: _run(cmd, work, log))
        log(f"VGGT and COLMAP placed {n} photos")
        rec = work / "vggt" / "placed.json"
        failed = json.loads(rec.read_text()).get("failed") if rec.exists() else None
        if failed:
            _fell_back(work, "vggt_round", f"round {failed['round']} of VGGT's placing failed ({failed['why']}): the model from "
                       f"round {failed['round'] - 1} was kept", log, **_round_info(failed))
    except Cancelled:
        raise
    except vggt_place.Unavailable as e:     # its memory taken again since it was looked at
        log(f"placing them with VGGT failed: {e}")
        _without_vggt(work, registered, str(e), photos, log)
    except vggt_place.RoundFailed as e:
        log(f"placing them with VGGT failed: {e}")
        _fell_back(work, "vggt_round", f"round 1 of VGGT's placing failed ({e.info['why']}): nothing was placed", log,
                   **_round_info(e.info))
    except Exception as e:
        log(f"placing them with VGGT failed: {e}")


def _place_rest(db: Path, model: Path, work: Path, log: Log, tracker: Tracker, placed: int, n_images: int) -> tuple[Path, int]:
    """The photos the mapper left out, tried one at a time against the model it finished (COLMAP's image_registrator,
    with REST_ARGS), then everything refined together (bundle adjustment). The mapper grows its model from one pair
    of photos, and gives up on a photo that doesn't fit what it has at the time; against the whole model, more do.
    The model it makes takes the mapper's place, which is kept in work/. Returns the model to use and how many photos
    it places: the mapper's, if none more could be placed or it failed, which only costs the time."""
    log(f"== COLMAP: placing the rest ({n_images - placed} photos the mapper left out) against its model")
    tracker.update("rest")
    tmp = work / "rest"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        _run([COLMAP, "image_registrator", "--database_path", str(db), "--input_path", str(model), "--output_path", str(tmp),
              *REST_ARGS], work, log)
        n = vggt_place.count(tmp, "images")
        if n <= placed:
            log("none of them could be placed")
            return model, placed
        _run([COLMAP, "bundle_adjuster", "--input_path", str(tmp), "--output_path", str(tmp)], work, log)
    except RuntimeError as e:
        log(f"placing the rest failed ({e}); keeping the mapper's model")
        return model, placed
    kept = work / f"mapper_{model.name}"
    shutil.rmtree(kept, ignore_errors=True)
    model.rename(kept)
    tmp.rename(model)
    log(f"placed {n - placed} more of them")
    return model, n


def global_args(min_registered: int, internet: bool, gpu: bool = False, middles: bool | None = None) -> list[str]:
    """The global mapper's options: the app's own for the incremental mapper, in its spelling (models down to what a
    mesh can be made from; for photos from the internet each lens's principal point refined, unless middles is False
    (refine_middles()), and pairs of 20 matches or more), its solves on the GPU or the CPU, from seed 0."""
    args = ["--log_target", "stderr", "--default_random_seed", "0", "--GlobalMapper.random_seed", "0",
            "--GlobalMapper.min_model_size", str(min_registered)]
    if internet:
        args += ["--GlobalMapper.ba_refine_principal_point", "0" if middles is False else "1", "--GlobalMapper.min_num_matches", "20"]
    on = "1" if gpu else "0"
    return args + ["--GlobalMapper.gp_use_gpu", on, "--GlobalMapper.ba_ceres_use_gpu", on]


@functools.cache
def colmap4_has_cuda() -> bool:
    """Whether the image's COLMAP 4 was built with CUDA (the Dockerfile's colmap4-cuda stage)."""
    build = colmap_build(COLMAP4) if COLMAP4 else None
    return bool(build and "with CUDA" in build)


def global_gpu_choice(allowed: bool = True) -> tuple[bool, str]:
    """Whether the global mapper should solve on the GPU right now, and why or why not."""
    if not allowed:
        return False, "USE_GPU=0"
    if not colmap4_has_cuda():
        return False, "this COLMAP 4 was built without CUDA"
    free = gpu_free_mb()
    if free is None:
        return False, "no GPU visible"
    if free < GLOBAL_GPU_MIN_FREE_MB:
        return False, f"only {free} MB of GPU memory free, and it needs {GLOBAL_GPU_MIN_FREE_MB}"
    return True, f"{free} MB of GPU memory free"


def _solves(lines: list[str]) -> dict:
    """What the global mapper's solves ran on, from its log: {cuda: n, cpu: n, cpu_large: n}, cpu_large counting
    those of 50 photos or more, which COLMAP puts on the GPU when it's asked to."""
    out = {"cuda": 0, "cpu": 0, "cpu_large": 0}
    for line in lines:
        if m := SOLVE.search(line):
            device = "cuda" if m[3] == "cuda" else "cpu"
            out[device] += 1
            out["cpu_large"] += device == "cpu" and int(m[2]) >= 50
    return out


def _set_aside(sparse: Path, work: Path, prefix: str) -> None:
    """What the global mapper left in sparse/, moved out of the incremental mapper's way (kept in work/ to look at)."""
    if sparse.exists() and any(sparse.iterdir()):
        sparse.rename(work / f"{prefix}_sparse{len(list(work.glob(f'{prefix}_sparse*')))}")
    sparse.mkdir(exist_ok=True)


def _global_mapper(db: Path, images: Path, sparse: Path, work: Path, log: Log, tracker: Tracker, n_images: int,
                   min_registered: int, internet: bool, use_gpu: bool = False) -> tuple[dict | None, str]:
    """The cameras placed by COLMAP 4.2.1's global mapper, where mapper_method() is "global" and the image has it (COLMAP4).

    On a copy of the database (COLMAP 4 changes a 3.9.1 database into its own layout as it opens it), into
    work/sparse_global; each model it makes is converted to text by COLMAP 4 and back to binary by 3.9.1, into sparse/
    as 3.9.1's mapper would have left it, so that every later step sees what it always has. In its largest model, the
    cameras that see fewer than UNTIED of its points are then taken out: the global mapper keeps cameras whose every
    observation it filtered out, and those were its wrong ones (12-20 degrees off the others' in the benchmark). The
    rest step then tries them like any other photo the mapper left out. It solves on the GPU where it can
    (global_gpu_choice()), and if that fails, starts again on the CPU. Its log says what each solve ran on, and a
    large one left on the CPU when the GPU was chosen is said loudly: that's a build or a COLMAP that ignores it.

    Returns:
        What it did, for mapper.json ({mapper: "global", colmap4, args, device, solves, untied, placed, seconds}), or None and why
        not, with sparse/ left empty for the incremental mapper: the mapper chosen isn't "global", COLMAP 4 isn't here, the global
        mapper failed, its largest model places fewer than min_registered photos, or its models couldn't be converted.
    """
    if mapper_method() != "global":
        return None, f"the mapper chosen is {mapper_method()!r}"
    if not COLMAP4:
        return None, "this image has no COLMAP 4 (colmap4) for the global mapper"
    log("== COLMAP 4: sparse reconstruction (global mapper)")
    tracker.update("mapper", 0, "the global mapper")
    out, copy = work / "sparse_global", work / "global.db"
    done = work / "global.json"

    def attempt(gpu: bool) -> tuple[list[str], list[str]]:
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        for f in work.glob(copy.name + "*"):
            f.unlink()
        shutil.copyfile(db, copy)
        args, lines, progress = global_args(min_registered, internet, gpu, refine_middles(work, internet)), [], _global(tracker)

        def watch(line: str) -> None:
            progress(line)
            if "BENCH_" in line:
                lines.append(line)
        _run([COLMAP4, "global_mapper", "--database_path", str(copy), "--image_path", str(images), "--output_path", str(out),
              *args], work, log, watch)
        return args, lines

    if not _finished(work, "global"):
        start = time.time()
        failed = None
        try:
            with _gpu_turn("global_mapper", log, use_gpu):
                gpu, why = global_gpu_choice(use_gpu)
                log(f"global_mapper: solving on the {'GPU' if gpu else 'CPU'} ({why})")
                device = "gpu" if gpu else "cpu"
                try:
                    args, lines = attempt(gpu)
                except RuntimeError as e:
                    if not gpu:
                        raise
                    failed = e
            if failed:      # on the CPU, after the GPU's turn
                log(f"global_mapper: GPU run failed ({failed}), starting it again on the CPU")
                _fell_back(work, "global_mapper", f"the GPU run failed ({failed}): started again on the CPU", log)
                device = "gpu+cpu"
                args, lines = attempt(False)
        except (RuntimeError, OSError) as e:
            return None, f"the global mapper failed ({e})"
        solves = _solves(lines)
        log(f"global_mapper: {solves['cuda']} solve(s) on the GPU and {solves['cpu']} on the CPU")
        if device == "gpu" and solves["cpu_large"]:
            log(f"WARNING: global_mapper: the GPU was chosen, but {solves['cpu_large']} solve(s) of 50 photos or more ran on "
                f"the CPU: is this COLMAP 4's Ceres built with CUDA and cuDSS?")
        done.write_text(json.dumps({"seconds": round(time.time() - start, 1), "args": args, "device": device,
                                    "device_why": why, "solves": solves}))
        _finish(work, "global")
    ran = json.loads(done.read_text()) if done.exists() else {}
    seconds, args = ran.get("seconds"), ran.get("args") or global_args(min_registered, internet, middles=refine_middles(work, internet))
    models = sorted((m for m in out.iterdir() if (m / "images.bin").exists()), key=lambda m: m.name) if out.exists() else []
    if not models:
        return None, "the global mapper made no model"
    try:
        for m in models:
            text = work / "global_text" / m.name
            shutil.rmtree(text, ignore_errors=True)
            text.mkdir(parents=True)
            _run([COLMAP4, "model_converter", "--log_target", "stderr", "--input_path", str(m), "--output_path", str(text),
                  "--output_type", "TXT"], work, log)
            (sparse / m.name).mkdir()
            _run([COLMAP, "model_converter", "--input_path", str(text), "--output_path", str(sparse / m.name),
                  "--output_type", "BIN"], work, log)
    except (RuntimeError, OSError) as e:
        _set_aside(sparse, work, "global")
        return None, f"its models couldn't be converted for COLMAP 3.9.1 ({e})"
    model, placed = _largest_model(sparse)
    untied = []
    if model is not None:
        untied = sorted(c["name"] for c in orientation.read_cameras(model) if c["seen"] < UNTIED)
    if untied and placed - len(untied) < min_registered:
        _set_aside(sparse, work, "global")
        return None, (f"its largest model places only {placed - len(untied)} of {n_images} photos that see {UNTIED} or more "
                      f"of its points (need {min_registered})")
    if untied:
        names, tied = work / "untied.txt", work / "tied"
        names.write_text("".join(f"{n}\n" for n in untied))
        shutil.rmtree(tied, ignore_errors=True)
        tied.mkdir()
        try:
            _run([COLMAP, "image_deleter", "--input_path", str(model), "--output_path", str(tied), "--image_names_path", str(names)],
                 work, log)
        except RuntimeError as e:
            _set_aside(sparse, work, "global")
            return None, f"its cameras seeing next to none of its points couldn't be taken out ({e})"
        kept = work / f"global_untied_{model.name}"
        shutil.rmtree(kept, ignore_errors=True)
        model.rename(kept)
        tied.rename(model)
        log(f"global mapper: took out {len(untied)} of its {placed} cameras, which see fewer than {UNTIED} of its points, "
            f"for the rest step to try again: {', '.join(untied[:12])}{' ...' if len(untied) > 12 else ''}")
        model, placed = _largest_model(sparse)
    if placed < min_registered:
        _set_aside(sparse, work, "global")
        return None, f"its largest model places only {placed} of {n_images} photos (need {min_registered})"
    log(f"global mapper: {placed} of {n_images} photos placed in its largest model, of {len(models)} model(s)")
    return {"mapper": "global", "why": "the mapper chosen is 'global'", "colmap4": colmap_build(COLMAP4), "args": args,
            "device": ran.get("device"), "device_why": ran.get("device_why"), "solves": ran.get("solves"),
            "untied": untied, "untied_least": UNTIED, "models": len(models), "placed": placed, "seconds": seconds}, ""


def _finished(work: Path, step: str) -> bool:
    return (work / "finished" / step).exists()


def _finish(work: Path, step: str) -> None:
    """Record that a step is complete, so that a job interrupted later doesn't do it again."""
    (work / "finished").mkdir(exist_ok=True)
    (work / "finished" / step).touch()


def _level_from_readings(model: Path, images: Path, work: Path, log: Log) -> dict | None:
    """Check a levelled model against the phone gravity readings of its placed photos, and if there
    are any it can believe, level it from them instead. Only costs that if it fails.

    Returns:
        The report for the mesh, or None if it couldn't be worked out.
    """
    if model.name != "aligned" or not orientation.available():
        return None
    try:
        report = orientation.check(model, images)
        phone, estimate = report["iphone"], report["estimate"]

        def turn(down, method: str) -> None:
            q = orientation.level_quaternion(down)
            transform = work / "gravity.txt"
            transform.write_text("1 " + " ".join(f"{x:.12f}" for x in q) + " 0 0 0\n")
            _run([COLMAP, "model_transformer", "--input_path", str(model), "--output_path", str(model),
                  "--transform_path", str(transform)], work, log)
            orientation.after_levelling(report, q, method)
        if estimate.get("turned"):
            log(f"down: {estimate['turned']} placed photo(s) are stored turned (EXIF), so the estimate from how photos "
                f"were framed is {estimate['off_colmap_deg']} degrees from COLMAP's, which takes every photo as stored")
        if phone["status"] == "used":
            turn(phone["down"], "iphone")
            log(f"down: from the phone gravity readings of {len(phone['readings'])} placed photo(s); "
                f"the estimate from how photos were framed was {phone['off_estimate_deg']} degrees away")
        elif estimate.get("turned") and estimate["off_colmap_deg"] > 0.1:
            turn(estimate["down"], "photos")
            log("down: estimated from how photos were framed, each the way up its EXIF says"
                + (f"; the iPhone readings are {phone['off_estimate_deg']} degrees away, too far to believe" if phone["status"] == "rejected" else ""))
        elif phone["status"] == "rejected":
            log(f"down: estimated from how photos were framed; the iPhone readings are {phone['off_estimate_deg']} degrees away, too far to believe")
        else:
            log(f"down: estimated from how photos were framed; none of the {report['placed']} placed photos has an iPhone reading")
        return report
    except Exception as e:
        log(f"checking which way is down failed ({e}); keeping the estimate from how photos were framed")
        return None


def _incremental_mapper(db: Path, images: Path, sparse: Path, work: Path, log: Log, tracker: Tracker, n_images: int,
                        min_registered: int, internet: bool, why: str) -> dict:
    """The cameras placed by COLMAP 3.9.1's own incremental mapper, with its seeds and retries, and VGGT where it places
    too few: how every mesh was made before the global mapper. Returns what it did, for mapper.json."""
    log("== COLMAP: sparse reconstruction (mapper)")
    start = time.time()
    # models after the first as small as a mesh can be made from (COLMAP's own least is 10; the first is kept whatever
    # its size): what the largest leaves out may be another side or rock (write_models())
    cmd = [COLMAP, "mapper", "--database_path", str(db), "--image_path", str(images), "--output_path", str(sparse),
           "--Mapper.min_model_size", str(min_registered)]
    if internet:
        cmd += ["--Mapper.ba_refine_principal_point", "1" if refine_middles(work, internet) else "0", "--Mapper.min_num_matches", "20"]
    # COLMAP 3.9's mapper can abort on one failing model ("NumRegImages() >= 2"; 2 of 25 runs when
    # tried), or throw away a whole model it had grown, leaving too little (design.md), or place many fewer
    # photos of the same set from one run to the next (meshopts.py). It works from the database, so another seed
    # doesn't redo the matching, and the models an earlier attempt finished stay on disk as candidates.
    opts = meshopts.mapper()
    below, more = float(opts["retry_below"] or 0), int(opts["more"] or 0)
    attempt = failed = fewer = 0
    while True:
        try:
            _run(cmd + ["--default_random_seed", str(attempt)], work, log, _mapper(tracker, n_images))
            ran = True
        except RuntimeError as e:
            ran, problem = False, str(e)
        best = _largest_model(sparse)[1]
        if best >= min_registered and (ran or fewer):     # enough, from this seed or one before tried for more
            if not (ran and below > 0 and best < below * n_images and fewer < more):
                break
            fewer += 1
            log(f"mapper placed {best} of {n_images} photos, under {below:.0%} of them: trying another seed ({fewer} of "
                f"{more}), keeping the model that places most")
        else:
            failed += 1
            log(f"mapper failed ({problem if not ran else f'only {best} of {n_images} photos placed'}), attempt {failed} of "
                f"{MAPPER_ATTEMPTS}")
            if failed >= MAPPER_ATTEMPTS:
                break
        for m in list(sparse.iterdir()):
            if not m.name.startswith("aborted"):
                m.rename(sparse / f"aborted{attempt}-{m.name}")
        attempt += 1
    registered = _largest_model(sparse)[1]
    if registered < min_registered:
        _place_with_vggt(db, images, sparse, work, log, tracker, registered)
    return {"mapper": "incremental", "why": why, "colmap": colmap_build(), "seeds": attempt + 1,
            "vggt": (sparse / "vggt").is_dir(), "seconds": round(time.time() - start, 1)}


# GPU_SIFT's plain SIFT is checked once its model is placed: if the model fails its own check (modelcheck.py) or places
# under PLAIN_SIFT_LEAST of the photos that share verified matches with another, the photos are placed again from the
# CPU's SIFT with affine shapes and domain-size pooling (Tom, Nov 15, on atlas's measurements: GPU SIFT's surfaces were
# within two runs' of each other on both boulders and it placed 17 more on Drifter, but its cameras differ from the
# CPU's by more than two runs' do, and on 9f3b it placed 133 against 141). What the GPU's run made is kept aside in
# work/PLAIN_SIFT_ASIDE, and why in work/PLAIN_SIFT_FILE and mapper.json ("plain_sift_rejected").
PLAIN_SIFT_LEAST = 0.7
GPU_SIFT_RETRIES = 2        # tries again of photos GPU SIFT left out (a GPU out of memory), before the CPU's SIFT is used
GPU_SIFT_LEFT_OUT = 0.05    # the share of photos it may still leave out (unreadable ones), and keep its features


def extracted(db: Path) -> int | None:
    """How many photos a COLMAP database has features of; None where it can't be told (no database)."""
    import sqlite3
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            return con.execute("SELECT COUNT(*) FROM keypoints WHERE rows > 0").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return None
def _extract_left_out(cmd: list[str], db: Path, n_images: int, device: str, work: Path, log: Log,
                      gb_each: float = EXTRACT_GB_PER_THREAD) -> str:
    """After feature extraction on the GPU: the photos it left out, tried again on the GPU and then done on the CPU.

    COLMAP 4.2.1's GPU SIFT carries on past a GPU that ran out of memory or whose context broke, leaving photos out
    without failing: Johnny can't lead (Dec 2026, on disco's GTX 1080) had features of 7 of its 78 photos, and only those
    7 were placed. A new run does only the photos the database lacks.

    Returns:
        What extraction ran on: device as given, or "gpu+cpu" if the CPU did some.
    """
    if not device.startswith("gpu"):
        return device

    def short() -> int:
        got = extracted(db)
        return 0 if got is None else n_images - got
    for again in range(GPU_SIFT_RETRIES):
        left = short()
        if left <= 0:
            return device
        log(f"feature_extractor: {left} photo(s) left out on the GPU: trying them again ({again + 1} of {GPU_SIFT_RETRIES})")
        try:
            with gputurn.turn("feature_extractor", log):
                _run(cmd + ["--FeatureExtraction.use_gpu", "1"], work, log)
        except RuntimeError as e:
            log(f"feature_extractor: GPU run failed ({e})")
            break
    left = short()
    if left <= 0:
        return device
    threads, why = extract_threads(gb_each)     # for the memory free now, which the CPU's SIFT needs far more of
    if "--FeatureExtraction.num_threads" in cmd:
        cmd = list(cmd)
        cmd[cmd.index("--FeatureExtraction.num_threads") + 1] = str(threads)
    log(f"feature_extractor: {left} photo(s) still left out on the GPU: done on the CPU ({why})")
    _fell_back(work, "feature_extractor", f"GPU SIFT left out {left} of {n_images} photos: done on the CPU", log)
    _extract_on_cpu(cmd, threads, work, log)
    return "gpu+cpu"


def _sift_room(images: Path, log: Log) -> bool:
    """Whether the GPU has the memory free its SIFT needs for own photos of this size (siftmem.py): where it hasn't,
    COLMAP leaves most of them out and they're found on the CPU anyway, so they go there at once. Machines are given
    such jobs only with the room (pullwork.py), so this is for one whose GPU others took meanwhile, or this server's."""
    need, free = siftmem.need_mb([p for p in images.iterdir() if p.is_file()], False), gpu_free_mb()
    if need and free is not None and free < need:
        log(f"feature_extractor: GPU SIFT needs about {need} MB for photos this size, and {free} MB is free: on the CPU")
        return False
    return True


EXTRACT_OOM_TRIES = 3       # times CPU SIFT killed for memory is tried again, with half the threads each time


def _extract_on_cpu(cmd: list[str], threads: int, work: Path, log: Log, watch: Callable[[str], None] | None = None) -> None:
    """Feature extraction on the CPU, tried again with half the threads where the machine's out-of-memory killer ends
    it: the memory it was given room for at its start can go to another job on the machine meanwhile (disco, Dec 2026:
    16 threads on 24 MP photos killed with 0.8 of 30 GB left). Each try does only the photos still without features."""
    cmd = list(cmd)
    for left in range(EXTRACT_OOM_TRIES, -1, -1):
        try:
            return _run(cmd + ["--FeatureExtraction.use_gpu", "0"], work, log, watch)
        except diagnostics.ToolFailed as e:
            if not getattr(e, "oom", False) or threads <= 1 or not left:
                raise
            threads = max(1, threads // 2)
            if "--FeatureExtraction.num_threads" in cmd:
                cmd[cmd.index("--FeatureExtraction.num_threads") + 1] = str(threads)
            log(f"feature_extractor: killed for memory: trying again with {threads} thread(s)")


MOST_MEMORY_GB: float | None = None     # the most memory free any machine has had lately (pullwork.most_memory()),
                                        # as the server said in task.json; None where it didn't (set by remote_job.py)
MEMORY_HERE_GB: float | None = None     # this machine's memory free as its job began (remote_job.py)
BIGGEST_SHARE = 0.9     # of MOST_MEMORY_GB free here, to count as the machine with the most
MEM_MORE = 1.5          # times what a tool came to, or what was free here, that a machine handed one killed for memory needs


class NeedsAnotherMachine(RuntimeError):
    """A step failed here in a way another machine may not (its people finder, above all): the job is handed back for
    one that hasn't tried it, with what it had done (remote_job.py's checkpoint), rather than failed. The server fails
    it once OTHER_MOST machines have handed it back, or where there's no other to give it to (pullwork.py)."""

    def __init__(self, why: str):
        super().__init__(f"{why}: handed back for another machine (needs_other_machine=1)")


class NeedsMoreMemory(RuntimeError):
    """A tool was killed for memory, and a machine with more has been about lately: the job is handed back for one with
    need_gb free, with what it had done (remote_job.py's checkpoint), rather than made coarser or failed here."""

    def __init__(self, why: str, need_gb: float):
        super().__init__(f"{why}: handed back for a machine with more memory (needs_mem_gb={need_gb:.0f})")
        self.need_gb = need_gb


def bigger_elsewhere(e: Exception) -> float | None:
    """For a tool killed for memory (diagnostics.ToolFailed.oom): the memory free a machine with more would need, where
    one has had more lately (MOST_MEMORY_GB) and what the tool had come to doesn't say it'd run out there too; else None,
    as where it isn't known what others have."""
    if not getattr(e, "oom", False) or not MOST_MEMORY_GB or MEMORY_HERE_GB is None:
        return None
    peak = getattr(e, "peak_gb", 0.0) or 0.0
    if MEMORY_HERE_GB >= MOST_MEMORY_GB * BIGGEST_SHARE or peak >= MOST_MEMORY_GB:
        return None
    return min(MOST_MEMORY_GB, max(MEMORY_HERE_GB, peak) * MEM_MORE)


MESH_OOM_TRIES = 2      # times ReconstructMesh killed for memory is tried again, its points twice as far apart each time


def _reconstruct_mesh(cmd: list[str], work: Path, log: Log, watch: Callable[[str], None] | None = None) -> None:
    """ReconstructMesh, where the machine's out-of-memory killer ends it: handed back for a machine with more memory
    (NeedsMoreMemory) where one has been about lately; or, on the machine with the most, or where what it came to says
    that one would run out too, tried again with --min-point-distance doubled. Its memory goes with the dense points it
    keeps, about a quarter as many each time on a rock's surface (disco, Dec 3, 2026: a capture of 907 photos, 62M dense
    points kept as 18M, killed at 26 of 30 GB as it weighted their cells). Where what others have isn't known (the
    server's own runs), it fails as before, rather than made coarser."""
    cmd = list(cmd)
    for left in range(MESH_OOM_TRIES, -1, -1):
        try:
            return _run(cmd, work, log, watch)
        except diagnostics.ToolFailed as e:
            if not getattr(e, "oom", False) or not left or not MOST_MEMORY_GB or MEMORY_HERE_GB is None:
                raise
            need = bigger_elsewhere(e)
            if need:
                raise NeedsMoreMemory(str(e), need) from e
            if "--min-point-distance" not in cmd:     # OpenMVS's own, 1.5, where it isn't given
                cmd += ["--min-point-distance", "1.5"]
            at = cmd.index("--min-point-distance") + 1
            cmd[at] = f"{float(cmd[at]) * 2:g}"
            log(f"ReconstructMesh: killed for memory, and no machine has had more than {MOST_MEMORY_GB:.0f} GB free lately "
                f"({MEMORY_HERE_GB:.0f} GB here, {getattr(e, 'peak_gb', 0) or 0:.0f} GB used): trying again keeping dense "
                f"points at least {cmd[at]} px apart")


PLAIN_SIFT_FILE = "plain-sift.json"
PLAIN_SIFT_ASIDE = "plain-sift"
# what placing the photos leaves in work/, set aside to place them again, and the steps that made it
PLACING_FILES = ("database.db*", "sparse", "sparse_global", "global.db*", "global.json", "global_text", "untied.txt", "tied",
                 "vggt", "rest", MAPPER_FILE, EXTRACT_FILE, MODELS_FILE)
PLACING_STEPS = ("features", "matching", "global", "mapper", "rest")


def matched_photos(db: Path, least: int = 20) -> int:
    """How many photos in a COLMAP database share at least `least` verified matches with another (modelcheck's
    MIN_INLIERS, the pairs the mapper goes by): those a model could place."""
    import sqlite3
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        ids = set()
        for pid, in con.execute("SELECT pair_id FROM two_view_geometries WHERE rows >= ?", (least,)):
            ids.update(divmod(pid, 2147483647))
        return len(ids)
    finally:
        con.close()


def placing_summary(model: Path | None, registered: int, db: Path, log: Log) -> dict:
    """What a placing came to, to judge it and to compare two: {placed, matched (photos with verified matches, or
    None), ok (its model's own check, or None if it couldn't be made), why (the check's words)}. Cameras placed
    collapsed don't fail it here: whichever placing is kept, they're placed again (_replace_collapsed()), for far
    less than placing every photo again from the CPU's SIFT."""
    out = {"placed": registered if model is not None else 0, "matched": None, "ok": None, "why": None}
    try:
        out["matched"] = matched_photos(db)
    except Exception as e:  # noqa: BLE001: can't tell, so not on this ground
        log(f"GPU SIFT: couldn't count the photos with matches ({e})")
    if model is None:
        out["ok"], out["why"] = False, "it made no model"
        return out
    try:
        import modelcheck
        c = modelcheck.check(model, db)
        out["ok"], out["why"] = not [f for f in c.get("failed") or [] if f != "collapsed"], c.get("why")
    except Exception as e:  # noqa: BLE001
        log(f"GPU SIFT: the model couldn't be checked ({type(e).__name__}: {e})")
    return out


def _plain_sift_short(summary: dict) -> str | None:
    """Why GPU SIFT's placing (placing_summary()) falls short, for the CPU's to be tried instead, or None if it doesn't."""
    placed, matched = summary["placed"], summary["matched"]
    if summary["ok"] is False and placed == 0:
        return summary["why"]
    if matched and placed < PLAIN_SIFT_LEAST * matched:
        return f"its model places {placed} of the {matched} photos with matches, under {PLAIN_SIFT_LEAST:.0%}"
    if summary["ok"] is False:
        return f"its model fails its own check ({summary['why']})"
    return None


def _said(summary: dict) -> str:
    return (f"placed {summary['placed']}" + (f" of {summary['matched']} with matches" if summary["matched"] else "") +
            {True: ", check passed", False: ", check failed", None: ", not checked"}[summary["ok"]])


def plain_sift_better(gpu: dict, cpu: dict) -> bool:
    """Whether the CPU's placing did better than the GPU's it replaced: its check passed where the GPU's failed, or it
    placed more photos and its check didn't fail, or failed as the GPU's did (Nov 20: a GPU placing of 21 of 44 photos,
    70 degrees off, was kept over the CPU's 44 of 44 as both failed)."""
    if cpu["ok"] and gpu["ok"] is False:
        return True
    return cpu["placed"] > gpu["placed"] and (cpu["ok"] is not False or gpu["ok"] is False)


def _set_aside_placing(work: Path, aside_name: str = PLAIN_SIFT_ASIDE, files: tuple = PLACING_FILES,
                       steps: tuple = PLACING_STEPS) -> None:
    """Moves what placing the photos made (files) into work/aside_name, and forgets those steps were done."""
    aside = work / aside_name
    shutil.rmtree(aside, ignore_errors=True)
    aside.mkdir()
    for pattern in files:
        for f in work.glob(pattern):
            f.rename(aside / f.name)
    for step in steps:
        (work / "finished" / step).unlink(missing_ok=True)
    (work / "sparse").mkdir()


def _judge_placing(model: Path, db: Path) -> dict:
    """A placing's own check (modelcheck.py) and the cameras it would drop: those judged by their photo pairs that aren't
    in the largest group agreeing with the model (modelcheck.agreeing_groups()). {ok, failed, why, share, placed, keep
    (cameras left once those are dropped), out (their names)}."""
    import modelcheck
    cams, _, _ = modelcheck.read_model(model)
    groups, judged = modelcheck.agreeing_groups(cams, db)
    out = sorted(judged - (groups[0] if groups else set()))
    c = modelcheck.check(model, db)
    return {"ok": c["ok"], "failed": c["failed"], "why": modelcheck.line(c), "share": c.get("agree_share"),
            "placed": len(cams), "keep": len(cams) - len(out), "out": out}


def _match_near(db: Path, images: Path, work: Path, log: Log, tracker: Tracker, use_gpu: bool) -> bool:
    """A phone capture's photos matched only in the pairs nearpairs.py chooses, and its weakly tied photos with every
    photo where too many are. Returns False, having matched nothing, where it can't choose (too few photos the phone
    placed): every pair is matched then."""
    import nearpairs
    import phonedata
    import sqlite3
    if not db.exists():
        return False
    con = sqlite3.connect(db)
    try:
        names = sorted(n for (n,) in con.execute("SELECT name FROM images"))
    except sqlite3.Error:
        return False
    finally:
        con.close()
    chosen = nearpairs.choose(names, phonedata.blobs(images, names))
    if chosen is None:
        return False
    pairs, how = chosen
    log(f"matching {how['pairs']} of the {how['of']} pairs, as the phone placed {how['placed']} of the photos "
        f"({how['spells']} spell(s) of tracking, {how['stops']} stops; {how['unplaced']} not placed, matched with every photo)")
    t0 = time.time()

    def run(chosen: list[tuple[str, str]], name: str) -> None:
        listed = work / name
        listed.write_text("".join(f"{a} {b}\n" for a, b in chosen))
        cmd = [COLMAP, "matches_importer", "--database_path", str(db), "--match_list_path", str(listed),
               "--match_type", "pairs"]
        _gpu_or_cpu(cmd, "--FeatureMatching.use_gpu", use_gpu, work, log, _matching(tracker), GPU_MATCH_ARGS)

    run(pairs, "near-pairs.txt")
    weakest, n = nearpairs.weak(db)
    how.update(weak=len(weakest), seconds=round(time.time() - t0, 1))
    if len(weakest) > nearpairs.WEAK_SHARE * n:
        more = nearpairs.again(names, pairs, weakest)
        log(f"{len(weakest)} of {n} photos have fewer than {nearpairs.WEAK_PAIRS} well matched pairs: matching them with "
            f"every photo ({len(more)} pairs more)")
        run(more, "near-pairs-again.txt")
        weakest, _ = nearpairs.weak(db)
        how.update(again=len(more), weak_after=len(weakest), seconds=round(time.time() - t0, 1))
    else:
        log(f"{len(weakest)} of {n} photos have fewer than {nearpairs.WEAK_PAIRS} well matched pairs: none matched again")
    (work / NEAR_FILE).write_text(json.dumps(how))
    return True


def _place_by_phone(db: Path, images: Path, sparse: Path, work: Path, log: Log, tracker: Tracker, model: Path | None,
                    registered: int) -> tuple[Path | None, int]:
    """A capture whose photos the mapper left some of out, or placed some of where the phone's tracking doesn't have
    them, placed again from the phone's own places (phoneplace.py), and kept where more of its photos are where the
    tracking has them and its cameras are no further from their photos' pairs. Any other photos: as they were. Whatever
    goes wrong costs only the time. Returns the model and how many photos it places."""
    import phoneplace
    try:
        names = [f.name for f in images.iterdir() if f.suffix.lower() in (".jpg", ".jpeg", ".png")]
        blobs = phoneplace.phonedata.blobs(images, names)
        mine = phoneplace.session(blobs)
        if len(mine) < phoneplace.phonedata.TRACK_LEAST:
            return model, registered
        old = phoneplace.judged(model, db, blobs) if model is not None else None
        placed = {c["name"] for c in orientation.read_cameras(model)} if model is not None else set()
        if old and not old["off"] and not set(mine) - placed:
            return model, registered
        log(f"== COLMAP: placing the photos from where the phone tracked them ({len(set(mine) - placed)} of them left out, "
            f"{old['off'] if old else 0} placed where it doesn't have them)")
        tracker.update("rest", 0, "placing them from the phone's tracking")
        made = phoneplace.place(COLMAP4 or COLMAP, db, images, blobs, work / "phoneplace", log, lambda cmd: _run(cmd, work, log))
        if made is None:
            return model, registered
        new = phoneplace.judged(made, db, blobs)
        keep, why = phoneplace.better(new, old)
        log(f"from the phone's places: {new['tied']} photos, {new['agree']} where it tracked them: "
            f"{'kept' if keep else 'not kept'}: {why}")
        brief = lambda j: {k: v for k, v in j.items() if k != "pairs"} if j else None  # noqa: E731
        phoneplace.save(work, {"new": brief(new), "old": brief(old), "kept": keep, "why": why})
        if not keep:
            return model, registered
        if model is not None:       # kept in work/: the largest model in sparse/ is the one meshed, and this may be smaller
            model.rename(work / f"before_phone_{model.name}")
        to = sparse / "phone"
        made.rename(to)
        for other in [m for m in sparse.iterdir() if m != to and m.is_dir()]:     # its photos may be in this one too
            other.rename(work / f"before_phone_{other.name}")
        return to, new["placed"]
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001 - only costs the time
        log(f"placing from the phone's tracking failed ({type(e).__name__}: {e})")
        return _largest_model(sparse)


def _keep_consistent(db: Path, images: Path, sparse: Path, work: Path, log: Log, tracker: Tracker, model: Path,
                     registered: int, n_images: int, min_registered: int, internet: bool) -> tuple[Path, int]:
    """Only cameras placed consistently go on to the mesh. A placing by the global mapper whose own check fails (its
    cameras a median of over 5 degrees from their pairs, or split into groups that disagree: a video placed as a block in the
    wrong spot, two halves joined at the wrong angle, which made the ghost surfaces of JBMF and Caveman Boulder, Nov
    17) is placed again by 3.9.1's incremental mapper, which leaves such groups out rather than misplacing them; the
    one with more consistent cameras is kept. Then, where the global mapper's placing stands, the cameras outside the
    largest agreeing group are dropped (image_deleter), so that no surface is made from them; an incremental placing
    is left whole, as every mesh was made before Nov 15 (the share agreeing is no measure of an incremental model:
    experiments/mapper/global-mapper-issues.md). From any mapper, cameras placed collapsed are placed again
    (_replace_collapsed()). Said in the log, in mapper.json ("consistent") and, for a placing done again, in
    fallbacks.json. Returns the model and how many photos it places."""
    how = json.loads((work / MAPPER_FILE).read_text()) if (work / MAPPER_FILE).exists() else {}
    try:
        j = _judge_placing(model, db)
    except Exception as e:  # noqa: BLE001 - a check that can't be made decides nothing
        log(f"placing not judged ({type(e).__name__}: {e})")
        return _replace_collapsed(db, model, work, log, tracker, registered, n_images, min_registered, {})
    log(f"placing: {j['why']}")
    record = {"first": {k: j[k] for k in ("ok", "failed", "share", "placed", "keep")}, "mapper": how.get("mapper")}
    if how.get("mapper") == "global" and not j["ok"] and {"pairs", "split"} & set(j["failed"]):
        why = f"the global mapper's model failed its check ({', '.join(j['failed'])})"
        log(f"{why}: placing the photos again with COLMAP 3.9.1's incremental mapper")
        aside = work / "global-placing"
        shutil.rmtree(aside, ignore_errors=True)
        aside.mkdir()
        sparse.rename(aside / "sparse")
        if (work / MAPPER_FILE).exists():
            (work / MAPPER_FILE).rename(aside / MAPPER_FILE)
        sparse.mkdir()
        j2 = None
        try:
            how2 = _incremental_mapper(db, images, sparse, work, log, tracker, n_images, min_registered, internet, why)
            m2, r2 = _largest_model(sparse)
            if m2 is not None and min_registered <= r2 < n_images:
                m2, r2 = _place_rest(db, m2, work, log, tracker, r2, n_images)
            j2 = _judge_placing(m2, db) if m2 is not None else None
        except NeedsBiggerGPU:
            raise
        except Exception as e:  # noqa: BLE001 - the global mapper's placing stands
            log(f"the incremental mapper failed ({type(e).__name__}: {e})")
        better = j2 is not None and (j2["keep"] > j["keep"] or (j2["ok"] and j2["keep"] >= 0.9 * j["keep"]))
        record["again"] = {k: j2[k] for k in ("ok", "failed", "share", "placed", "keep")} if j2 else None
        record["kept"] = "incremental" if better else "global"
        if better:
            log(f"placing again: {j2['why']}")
            (work / MAPPER_FILE).write_text(json.dumps({**how2, "replaced_global": how}, indent=1))
            model, registered, j = m2, r2, j2
        else:
            shutil.rmtree(sparse, ignore_errors=True)
            (aside / "sparse").rename(sparse)
            if (aside / MAPPER_FILE).exists():
                (aside / MAPPER_FILE).rename(work / MAPPER_FILE)
            model, registered = _largest_model(sparse)
        _fell_back(work, "global_mapper_check", f"{why}: placed again with the incremental mapper, which kept "
                   f"{j2['keep'] if j2 else 0} consistent cameras against the global mapper's {record['first']['keep']}: "
                   + ("the incremental mapper's is kept" if better else "the global mapper's is kept"), log,
                   first=record["first"], again=record["again"], kept=record["kept"])
    final = json.loads((work / MAPPER_FILE).read_text()).get("mapper") if (work / MAPPER_FILE).exists() else None
    if j["out"] and model is not None and final == "global":     # an incremental placing is left as it always was
        names = work / "disagreeing.txt"
        names.write_text("\n".join(j["out"]) + "\n")
        kept = work / "consistent"
        shutil.rmtree(kept, ignore_errors=True)
        kept.mkdir()
        try:
            _run([COLMAP, "image_deleter", "--input_path", str(model), "--output_path", str(kept), "--image_names_path", str(names)],
                 work, log)
            before = work / f"before_consistent_{model.name}"
            shutil.rmtree(before, ignore_errors=True)
            model.rename(before)
            kept.rename(model)
            registered -= len(j["out"])
            record["dropped"] = j["out"]
            log(f"dropped {len(j['out'])} camera(s) that don't agree with the rest of the model (their photo pairs over "
                f"{modelcheck_agree_deg():g} degrees off it): {', '.join(j['out'][:8])}{'...' if len(j['out']) > 8 else ''}")
        except RuntimeError as e:
            log(f"couldn't drop the cameras that disagree ({e}); meshing from all of them")
    if model is not None:
        model, registered = _replace_collapsed(db, model, work, log, tracker, registered, n_images, min_registered, record)
    how = json.loads((work / MAPPER_FILE).read_text()) if (work / MAPPER_FILE).exists() else {}
    (work / MAPPER_FILE).write_text(json.dumps({**how, "consistent": record}, indent=1))
    return model, registered


def _collapsed(model: Path, log: Log) -> list[str]:
    """modelcheck.collapsed() of a model, or none where it can't be read (said in the log)."""
    try:
        import modelcheck
        return modelcheck.collapsed(model)
    except Exception as e:  # noqa: BLE001 - not looked for, so none dropped
        log(f"collapsed cameras not looked for ({type(e).__name__}: {e})")
        return []


def _drop_cameras(model: Path, names: list[str], work: Path, log: Log, what: str) -> bool:
    """Take these photos' cameras out of a model (COLMAP's image_deleter), the model before kept in work/. Whether it did."""
    listed = work / f"{what}.txt"
    listed.write_text("\n".join(names) + "\n")
    out = work / f"without_{what}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    try:
        _run([COLMAP, "image_deleter", "--input_path", str(model), "--output_path", str(out), "--image_names_path", str(listed)], work, log)
    except RuntimeError as e:
        log(f"couldn't drop the {what} cameras ({e}); meshing from all of them")
        return False
    before = work / f"before_{what}_{model.name}"
    shutil.rmtree(before, ignore_errors=True)
    model.rename(before)
    out.rename(model)
    return True


REPLACED_PAIRS_LEAST = 3   # verified pairs with the cameras kept that a photo placed again needs to be judged by


def _disagreeing(db: Path, model: Path, names: list[str], untrusted: set[str]) -> list[str]:
    """Of these cameras, those whose turns don't agree with the model's others (all but untrusted): under
    REPLACED_PAIRS_LEAST verified pairs with them, or those pairs a median over the check's pair_med_deg off the model."""
    import statistics
    import modelcheck
    cams = modelcheck.read_model(model)[0]
    per: dict[str, list[float]] = {n: [] for n in names if n in cams}
    for a, b, ang in modelcheck.pair_list(cams, db):
        if a in per and b not in untrusted:
            per[a].append(ang)
        if b in per and a not in untrusted:
            per[b].append(ang)
    most = modelcheck.THRESHOLDS["pair_med_deg"]
    return sorted(n for n, v in per.items() if len(v) < REPLACED_PAIRS_LEAST or statistics.median(v) > most)


def _replace_collapsed(db: Path, model: Path, work: Path, log: Log, tracker: Tracker, registered: int, n_images: int,
                       min_registered: int, record: dict) -> tuple[Path, int]:
    """Cameras placed collapsed (modelcheck.collapsed(): a block shrunk with its points to a speck, which no turn or
    reprojection error shows: Swing Dance Boulder's Nov 23 model had 72) are dropped from any placing, and their photos
    tried again against the rest of the model (_place_rest()), from its points at their true depth. Of those it places,
    only the ones whose turns agree with the cameras kept are left in (_disagreeing()): on Swing Dance, 1 of the 32 it
    placed again (the others 14-130 degrees off their pairs); any collapsing again are left out too. Said in the log
    and in the record ("collapsed", "placed_again", "collapsed_again"). The model and how many photos it places."""
    gone = _collapsed(model, log)
    if not gone or not _drop_cameras(model, gone, work, log, "collapsed"):
        return model, registered
    registered -= len(gone)
    record["collapsed"] = gone
    log(f"dropped {len(gone)} camera(s) placed collapsed, shrunk with their points to a speck: "
        f"{', '.join(gone[:8])}{'...' if len(gone) > 8 else ''}; placing them again against the rest")
    if min_registered <= registered < n_images:
        before = registered
        model, registered = _place_rest(db, model, work, log, tracker, registered, n_images)
        if registered > before:
            try:
                import modelcheck
                back = [n for n in gone if n in modelcheck.read_model(model)[0]]
                off = _disagreeing(db, model, back, set(gone))
            except Exception as e:  # noqa: BLE001 - then none of them is trusted
                log(f"the photos placed again couldn't be judged ({type(e).__name__}: {e}): leaving them out")
                back, off = [], None
            if off is None:     # the model as it was with them dropped, which _place_rest() kept aside
                shutil.rmtree(model, ignore_errors=True)
                (work / f"mapper_{model.name}").rename(model)
                registered = before
            elif off and _drop_cameras(model, off, work, log, "placed_again_off"):
                registered -= len(off)
            record["placed_again"] = [n for n in back if n not in (off or [])]
            log(f"{len(record['placed_again'])} of them placed again in agreement with the rest"
                + (f"; {len(off)} left out, their turns off the model's" if off else ""))
    again = _collapsed(model, log)
    if again and _drop_cameras(model, again, work, log, "collapsed_again"):
        registered -= len(again)
        record["collapsed_again"] = again
        log(f"{len(again)} of them collapsed again, and are left out")
    return model, registered


def modelcheck_agree_deg() -> float:
    import modelcheck
    return modelcheck.AGREE_DEG


def _swap_back_placing(work: Path) -> None:
    """Puts the GPU-SIFT placing set aside (_set_aside_placing()) back in place of the CPU's, which goes to
    work/plain-sift-cpu/, its steps marked done again: for when the CPU's did no better (plain_sift_better()). Of 84
    fallbacks to Nov 17 the CPU's placed fewer photos in 29 (net -193): experiments/mapper/gpu-sift-fallbacks.md."""
    cpu_dir, aside = work / "plain-sift-cpu", work / PLAIN_SIFT_ASIDE
    shutil.rmtree(cpu_dir, ignore_errors=True)
    cpu_dir.mkdir()
    for pattern in PLACING_FILES:
        for f in work.glob(pattern):
            f.rename(cpu_dir / f.name)
    for f in aside.iterdir():
        f.rename(work / f.name)
    aside.rmdir()
    (work / "finished").mkdir(exist_ok=True)
    for step in ("features", "matching", "rest") + (("global",) if (work / "global.json").exists() else ()):
        _finish(work, step)


# Photos from the internet have each lens's principal point (its middle) refined, as a cropped photo's isn't its
# picture's. Where the photos are few, or most pairs see only a flat face, that's ill-posed: the middles wander far
# off, and the whole model is bent to match. Boulder of the Gods (Dec 13, 2026): 8 photos placed, half their pairs
# planar, middles up to 280 px off in a 960 px picture; its near-vertical face was made a sheet tilted 24 degrees
# back. Where over LENSES_ODD of a placing's lenses can't be real (modelcheck: focal length or middle), whatever
# their number, it's placed again with every middle held at its picture's, and that's kept where it's no worse
# (lenses_held_better()). Said in work/LENSES_FILE, mapper.json ("lenses") and the mesh's pipeline.json.
LENSES_FILE = "lenses.json"         # in work/: {why, refined, held, better, kept}
LENSES_ASIDE = "lenses-refined"     # in work/: the placing with middles refined, set aside while they're held
LENSES_ODD = 0.2                    # modelcheck's THRESHOLDS["odd_lens_share"]
LENSES_KEEP = 0.9                   # held middles' placing must place this share of the refined one's photos,
LENSES_PAIRS_DEG = 1.0              # and its cameras be no more than this further from their pairs (median)
# what a placing again from the same features and matches leaves in work/, and the steps that made it
MAPPER_FILES = ("sparse", "sparse_global", "global.db*", "global.json", "global_text", "untied.txt", "tied", "vggt", "rest",
                "mapper_*", MAPPER_FILE, MODELS_FILE)
MAPPER_STEPS = ("global", "mapper", "rest")


def refine_middles(work: Path, internet: bool) -> bool:
    """Whether the mappers refine each lens's middle: for photos from the internet, unless placing them with the
    middles held is under way or was kept (_hold_lenses())."""
    if not internet:
        return False
    try:
        return json.loads((work / LENSES_FILE).read_text()).get("kept") == "refined"
    except (OSError, ValueError, AttributeError):
        return True


def lens_summary(model: Path, registered: int, db: Path, log: Log) -> dict:
    """A placing as _hold_lenses() judges it: placing_summary(), with odd (its lenses that can't be real), failed (what
    its check failed on, but lenses and collapsed cameras), pairs and pair_med_deg (modelcheck's numbers)."""
    import modelcheck
    out = placing_summary(model, registered, db, log)
    odd, _ = odd_lenses(model)
    try:
        c = modelcheck.check(model, db)
        failed, pairs, med = [f for f in c.get("failed") or [] if f not in ("lenses", "collapsed")], c.get("pairs"), c.get("pair_med_deg")
    except Exception:  # noqa: BLE001 - judged as placing_summary() could
        failed, pairs, med = ([] if out["ok"] is not False else ["check"]), None, None
    return {**out, "odd": odd, "failed": failed, "pairs": pairs, "pair_med_deg": med}


def odd_lenses(model: Path) -> tuple[int, int]:
    """How many of a model's lenses can't be real (modelcheck's odd_lenses), and how many photos it places."""
    import modelcheck
    cams, _, _ = modelcheck.read_model(model)
    return modelcheck.odd_count(cams), len(cams)


def lenses_held_better(refined: dict, held: dict | None) -> bool:
    """Whether a placing with the lenses' middles held (lens_summary()) is kept over the one with them refined: fewer
    of its lenses can't be real, it places LENSES_KEEP of the photos the other did, its check fails on nothing the
    other's didn't (lenses aside), and where both have enough pairs to say (modelcheck's min_pairs), its cameras are
    no more than LENSES_PAIRS_DEG further from their pairs. Dec 14, 2026: of five meshes' photos placed again on hal,
    one's held placing was 33.6 degrees from its pairs, against the refined one's 1.8, both failing (one only for its
    lenses): the refined one was kept."""
    import modelcheck
    if not held or not held.get("placed"):
        return False
    if not (held["odd"] / held["placed"] < refined["odd"] / max(refined["placed"], 1) and held["placed"] >= LENSES_KEEP * refined["placed"]
            and set(held.get("failed") or []) <= set(refined.get("failed") or [])):
        return False
    least = modelcheck.THRESHOLDS["min_pairs"]
    a, b = refined.get("pair_med_deg"), held.get("pair_med_deg")
    return (a is None or b is None or (refined.get("pairs") or 0) < least or (held.get("pairs") or 0) < least
            or b <= a + LENSES_PAIRS_DEG)


def _hold_lenses(work: Path, db: Path, sparse: Path, model: Path, registered: int, log: Log,
                 place: Callable[[], tuple[Path | None, int]]) -> tuple[Path | None, int]:
    """A placing of photos from the internet over LENSES_ODD of whose lenses can't be real, placed again from the same
    features and matches with every lens's middle held at its picture's, and kept where that's better
    (lenses_held_better()); else as it was. Carried on after an interruption, `model` is the held placing, which the
    job's first place() made. Returns the model and how many photos it places."""
    record_file = work / LENSES_FILE
    if not record_file.exists():
        try:
            odd, placed = odd_lenses(model)
        except Exception as e:  # noqa: BLE001 - a check that can't be made decides nothing
            log(f"lenses: not judged ({type(e).__name__}: {e})")
            return model, registered
        if odd <= LENSES_ODD * placed:
            return model, registered
        refined = lens_summary(model, registered, db, log)
        why = f"{odd} of the {placed} lenses its placing refined can't be real"
        log(f"lenses: {why}: placing the photos again with each lens's middle held at its picture's")
        _set_aside_placing(work, LENSES_ASIDE, MAPPER_FILES, MAPPER_STEPS)
        record_file.write_text(json.dumps({"why": why, "refined": refined}))
        model = None
    record = json.loads(record_file.read_text())
    if record.get("kept"):      # judged before an interruption, and placed again as kept
        return model, registered
    held = None
    try:
        if model is None:
            model, registered = place()
        # else carried on after an interruption, and the job's first place() has placed them, held
        if model is not None:
            held = lens_summary(model, registered, db, log)
    except (NeedsBiggerGPU, NeedsAnotherMachine):
        raise
    except Exception as e:  # noqa: BLE001 - the refined placing stands
        log(f"lenses: placing them again failed ({type(e).__name__}: {e})")
    better = lenses_held_better(record["refined"], held)
    if not better and (work / LENSES_ASIDE).is_dir():      # the refined placing back, the held one kept aside
        tried = work / "lenses-held"
        shutil.rmtree(tried, ignore_errors=True)
        tried.mkdir()
        for pattern in MAPPER_FILES:
            for f in work.glob(pattern):
                f.rename(tried / f.name)
        for f in (work / LENSES_ASIDE).iterdir():
            f.rename(work / f.name)
        (work / LENSES_ASIDE).rmdir()
        (work / "finished").mkdir(exist_ok=True)
        for step in ("rest",) + (("global",) if (work / "global.json").exists() else ()):
            _finish(work, step)
        model, registered = _largest_model(sparse)
    record.update(held=held, better=better, kept="held" if better else "refined")
    record_file.write_text(json.dumps(record))
    how = json.loads((work / MAPPER_FILE).read_text()) if (work / MAPPER_FILE).exists() else {}
    (work / MAPPER_FILE).write_text(json.dumps({**how, "lenses": record}, indent=1))
    said = lambda x: _said(x) + f", {x['odd']} lens(es) that can't be real" if x else "it placed none"  # noqa: E731
    _fell_back(work, "lenses", f"{record['why']}: placed again with their middles held. Refined, it {said(record['refined'])}; "
               f"held, {said(held)}: " + ("held is kept" if better else "refined is kept"), log, refined=record["refined"],
               held=held, better=better, kept=record["kept"])
    return model, registered


def reconstruct_colmap_openmvs(images: Path, work: Path, out_dir: Path, log: Log, use_gpu: bool,
                               internet: bool = False, min_registered: int = MIN_REGISTERED, tracker: Tracker | None = None,
                               add_to: Path | None = None, kept: Path | None = None, carry: list[str] | None = None,
                               skip_unplaced: bool = False) -> Path:
    """internet=True tunes COLMAP for unordered photos from many cameras (per-image intrinsics,
    affine-shape SIFT, domain-size pooling, guided matching) - slower but far more tolerant.

    carry: the photos an older mesh of these was made from, where no dense cloud was kept of it: densified alone, and
    its points carried over (_carry_cloud()), as the cloud kept with add_to's or kept's mesh is.

    add_to: a mesh's folder (or its kept reconstruction and features alone) to add the photos it lacks to its model,
    rather than place every photo again (_add_photos()); placed from scratch where it can't be, or a gate says so.
    skip_unplaced: with add_to, raise incremental.NothingPlaced where its model is kept with none of the photos added
        to it placed (_placed_none()), rather than make that mesh again from the same cameras: its caller keeps the
        mesh it added to (server.unplaced_add()).
    kept: a mesh's folder (or its kept reconstruction alone) whose cameras are taken as they are (_use_kept()): only
    the steps from undistorting the photos on run again, and nothing of its placing is written beside the new mesh,
    which the server carries over from that mesh (server.carry_kept()).

    Steps that finish are recorded in work/, so called again on the same work/ after an interruption,
    this carries on from there. Within a step, matching keeps its pairs and densifying its depth maps;
    the others start that step again. To start from scratch, delete work/.
    """
    tracker = tracker or Tracker([])
    work.mkdir(parents=True, exist_ok=True)
    db = work / "database.db"
    sparse = work / "sparse"
    dense = work / "dense"
    sparse.mkdir(exist_ok=True)
    n_images = len([p for p in images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])

    # Kept next to the photos rather than in work/, which is deleted, as where the people are is also
    # what estimating their size needs. Only photos without an up-to-date mask are looked at again.
    masks = images.parent / "masks"
    if (work / "masks").is_dir() and not masks.exists():    # where they used to be kept
        (work / "masks").rename(masks)
    if not _finished(work, "people"):
        # no mesh without them: people then give features, are meshed as rock and painted on it, and only the last can
        # be put right without making the mesh again (until Dec 9, 2026 a failure here, or no people finder at all,
        # only went without). Another machine may do better, so it's that one's (NeedsAnotherMachine)
        if not occlusion.available():
            raise NeedsAnotherMachine("people can't be found in the photos here, to leave them out (no torch and torchvision)")
        log("== Finding people to ignore")
        try:
            with _gpu_turn("occlusion", log, use_gpu):
                occlusion.write_masks(images, masks, lambda f: f"{f.name}.png", log, tracker.callback("people"), gpu=use_gpu)
            _finish(work, "people")
        except Exception as e:  # e.g. the model can't be downloaded
            raise NeedsAnotherMachine(f"people couldn't be found in the photos, to leave them out ({type(e).__name__}: {e})") from e

    rejected = work / PLAIN_SIFT_FILE

    def place() -> tuple[Path | None, int]:
        """Features, matching, the mapper and the rest step, each where not finished: the largest model and how many it places."""
        cmd = [COLMAP, "feature_extractor", "--database_path", str(db), "--image_path", str(images),
               "--ImageReader.camera_model", "SIMPLE_RADIAL"]
        one, lens_why = True, ""
        if internet:
            cmd += ["--ImageReader.single_camera", "0", "--FeatureExtraction.max_image_size", "2400"]
        else:
            one, lens_why = lenses.one_camera([p for p in images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
            cmd += ["--ImageReader.single_camera", "1" if one else "0"]
        if masks:
            cmd += ["--ImageReader.mask_path", str(masks)]
        gb_each = EXTRACT_GB_PER_THREAD if internet else extract_gb_each([p for p in images.iterdir() if p.is_file()])
        threads, why = extract_threads(gb_each)
        cmd += ["--FeatureExtraction.num_threads", str(threads)]
        if not _finished(work, "features"):
            log(f"== COLMAP: feature extraction ({'internet-collection' if internet else 'single-camera' if one else 'own photos, ' + lens_why} settings; {why})")
            tracker.update("features", 0, f"0 of {n_images} photos")
            watch = _phases(tracker, "features", (r"Processed file \[(\d+)/(\d+)\]", 0, 1))
            device = None
            if internet and GPU_SIFT and use_gpu and not rejected.exists():     # plain SIFT, all on the GPU or not at all: the two find different features
                with gputurn.turn("feature_extractor", log):
                    gpu, why = gpu_choice(True)
                    log(f"feature_extractor: GPU_SIFT is set: {'plain SIFT on the GPU' if gpu else 'not this time'} ({why})")
                    if gpu:
                        try:
                            _run(cmd + ["--FeatureExtraction.use_gpu", "1"], work, log, watch)
                            # COLMAP 4.2.1 carries on past a GPU that ran out of memory (or whose context broke), leaving
                            # photos out without failing (Nov 20 on hal's shared GPU: 26 of 76): those it left out are
                            # tried again on the GPU, where COLMAP does only photos the database lacks
                            def short() -> int:
                                got = extracted(db)
                                return 0 if got is None else n_images - got
                            for again in range(GPU_SIFT_RETRIES):
                                left = short()
                                if left <= 0:
                                    break
                                log(f"feature_extractor: {left} photo(s) left out on the GPU: trying them again ({again + 1} of {GPU_SIFT_RETRIES})")
                                _run(cmd + ["--FeatureExtraction.use_gpu", "1"], work, log)
                            left = short()
                            if left > GPU_SIFT_LEFT_OUT * n_images:
                                raise RuntimeError(f"{left} of {n_images} photos still left out on the GPU")
                            device = "gpu"
                        except RuntimeError as e:
                            log(f"feature_extractor: GPU run failed ({e}): starting again on the CPU, with its usual features")
                            _fell_back(work, "feature_extractor", f"GPU SIFT failed ({e}): started again with the CPU's SIFT", log)
                            for f in work.glob(db.name + "*"):
                                f.unlink()
            if device is None:
                # COLMAP has no GPU version of the affine shape and domain-size pooling of the internet settings
                cmd += AFFINE_SIFT if internet else []
                if not internet and use_gpu and not _sift_room(images, log):
                    _extract_on_cpu(cmd, threads, work, log, watch)
                    device = "cpu"
                else:
                    device = _gpu_or_cpu(cmd, "--FeatureExtraction.use_gpu", use_gpu and not internet, work, log, watch)
                    device = _extract_left_out(cmd, db, n_images, device, work, log, gb_each)
            (work / EXTRACT_FILE).write_text(json.dumps({"args": reconstruction.extract_args(cmd), "device": device,
                                                          **({"plain_sift": "rejected"} if rejected.exists() else {})}))
            _finish(work, "features")

        if not _finished(work, "matching"):
            log("== COLMAP: matching")
            tracker.update("matching")
            if internet or not _match_near(db, images, work, log, tracker, use_gpu):
                # smaller blocks than the default 50 only make for finer progress: all pairs get matched either way
                cmd = [COLMAP, "exhaustive_matcher", "--database_path", str(db), "--ExhaustiveMatching.block_size", "20"]
                if internet:
                    cmd += ["--FeatureMatching.guided_matching", "1"]
                _gpu_or_cpu(cmd, "--FeatureMatching.use_gpu", use_gpu, work, log, _matching(tracker), GPU_MATCH_ARGS)
            _finish(work, "matching")

        if not _finished(work, "mapper"):
            tracker.update("mapper")
            if any(sparse.iterdir()):   # what an interrupted run left may be half written, and it'll be made again
                sparse.rename(work / f"interrupted_sparse{len(list(work.glob('interrupted_sparse*')))}")
                sparse.mkdir()
                shutil.rmtree(work / joinmodels.ASIDE, ignore_errors=True)     # and its models are joined again (_join_models())
                (work / "finished" / "join").unlink(missing_ok=True)
            how, why = _global_mapper(db, images, sparse, work, log, tracker, n_images, min_registered, internet, use_gpu)
            if how is None:
                if mapper_method() == "global":
                    log(f"placing the cameras with COLMAP 3.9.1's incremental mapper instead: {why}")
                how = _incremental_mapper(db, images, sparse, work, log, tracker, n_images, min_registered, internet, why)
            if rejected.exists():
                how["plain_sift_rejected"] = json.loads(rejected.read_text())
            if (work / NEAR_FILE).exists():
                how["pairs"] = json.loads((work / NEAR_FILE).read_text())
            (work / MAPPER_FILE).write_text(json.dumps(how, indent=1))
        model, registered = _largest_model(sparse)
        if model is not None and min_registered <= registered < n_images and not _finished(work, "rest"):
            model, registered = _place_rest(db, model, work, log, tracker, registered, n_images)
            _finish(work, "rest")
        return model, registered

    if kept is not None and not _finished(work, "mapper"):      # its cameras as they were: nothing to place or level
        _use_kept(kept, images, work, log, tracker)
    if add_to is not None and not _finished(work, "mapper"):    # where it's added, placing has nothing left to do
        _add_photos(add_to, images, masks, work, log, tracker, use_gpu)
    model, registered = place()
    extract = json.loads((work / EXTRACT_FILE).read_text()) if (work / EXTRACT_FILE).exists() else {}
    if internet and extract.get("device") == "gpu" and not rejected.exists() and not _finished(work, "sift-judged"):
        gpu = placing_summary(model, registered, db, log)
        why = _plain_sift_short(gpu)
        log(f"GPU SIFT: {_said(gpu)}" + (f": {why}" if why else ""))
        if why:     # solved again from the CPU's SIFT, with affine shapes and domain-size pooling, as before GPU_SIFT
            log("GPU SIFT: placing the photos again from the CPU's SIFT, with affine shapes and domain-size pooling")
            rejected.write_text(json.dumps({"why": why, "gpu": gpu, "aside": PLAIN_SIFT_ASIDE}))
            _set_aside_placing(work)
    if rejected.exists() and not _finished(work, "sift-judged"):
        model, registered = place()
        record = json.loads(rejected.read_text())
        cpu = placing_summary(model, registered, db, log)
        record.update(cpu=cpu, better=plain_sift_better(record["gpu"], cpu))
        if not record["better"] and (work / PLAIN_SIFT_ASIDE).is_dir():     # the GPU's placing again, as no worse
            _swap_back_placing(work)
            model, registered = _largest_model(sparse)
        record["kept"] = "cpu" if record["better"] else "gpu"
        rejected.write_text(json.dumps(record))
        how = json.loads((work / MAPPER_FILE).read_text()) if (work / MAPPER_FILE).exists() else {}
        (work / MAPPER_FILE).write_text(json.dumps({**how, "plain_sift_rejected": record}, indent=1))
        _fell_back(work, "plain_sift", f"{record['why']}: placed again from the CPU's SIFT. The GPU's {_said(record['gpu'])}; "
                   f"the CPU's {_said(cpu)}: " + ("the CPU's did better, and is kept" if record["better"] else
                                                  "the CPU's did no better, so the GPU's is kept"),
                   log, gpu=record["gpu"], cpu=cpu, better=record["better"], kept=record["kept"])
    _finish(work, "sift-judged")
    if internet and kept is None and model is not None and not _was_added(work) and not _finished(work, "lenses"):
        model, registered = _hold_lenses(work, db, sparse, model, registered, log, place)
        _finish(work, "lenses")
    if (work / ADD_ASIDE).is_dir():     # all placed again as an add's growth asked: that, or the add, by the cameras it keeps
        model, registered = _resolve_or_add(work, sparse, model, registered, log)
    if skip_unplaced and add_to is not None and (none := _placed_none(work)):
        log(f"none of the {none['added']} photo(s) added to its model could be placed: what would be made is the mesh it was "
            "added to, from the same cameras, so nothing is made")
        raise incremental.NothingPlaced(none)
    if not _finished(work, "consistent") and model is not None:
        model, registered = _keep_consistent(db, images, sparse, work, log, tracker, model, registered, n_images,
                                             min_registered, internet)
        _finish(work, "consistent")
    if not _finished(work, "phone") and kept is None and not internet and not _was_added(work):    # placed again in full too
        model, registered = _place_by_phone(db, images, sparse, work, log, tracker, model, registered)
        _finish(work, "phone")
    if not _finished(work, "join") and model is not None and kept is None and not _was_added(work):
        model, registered = _join_models(db, images, sparse, work, log, tracker, model, registered, use_gpu)
        _finish(work, "join")
    log(f"registered {registered}/{n_images} images in the largest model")
    try:
        rec = write_models(sparse, work, db, model)
        others = [m for m in rec["models"] if model is None or m["name"] != model.name]
        tied = lambda m: sum((rec.get("left") or {}).get(p, {}).get("inliers", 0) >= TIE_LEAST for p in m["photos"])  # noqa: E731
        if others:
            log(f"other models: {', '.join(str(len(m['photos'])) for m in others[:8])} photo(s)" +
                (f"; of their photos the largest doesn't place, tied to one it does ({TIE_LEAST}+ verified matches): "
                 f"{', '.join(str(tied(m)) for m in others[:8])}" if "left" in rec else ""))
    except OSError as e:
        log(f"couldn't record the mapper's models: {e}")
    if model is None or registered < min_registered:
        raise RuntimeError(f"only {registered} image(s) could be registered (need >= {min_registered}); "
                           "the photos may not overlap enough for photogrammetry")
    _finish(work, "mapper")

    if _finished(work, "level"):
        level = json.loads((work / "level.json").read_text())
        model, report = Path(level["model"]), level["report"]
    else:
        model = _upright(model, images, work, log, tracker)
        report = _level_from_readings(model, images, work, log)
        (work / "level.json").write_text(json.dumps({"model": str(model), "report": report}))
        _finish(work, "level")

    def keep_orientation() -> None:
        if kept is not None:    # its placing is the mesh's it was taken from, whose files the server carries over
            if (work / FALLBACKS_FILE).exists():    # what fell back in this run's steps, added to that mesh's there
                shutil.copyfile(work / FALLBACKS_FILE, out_dir / FALLBACKS_FILE)
            return
        if report:
            orientation.save(out_dir, report, model)
        if _largest_model(sparse)[0] == sparse / "vggt" and (work / "vggt" / "placed.json").exists():   # the mesh's model came from VGGT's
            shutil.copyfile(work / "vggt" / "placed.json", out_dir / "placement.json")
        # what a round of VGGT's placing that failed started from, to look into: this placing's, and the other one's
        # where the photos were placed twice (GPU SIFT's set aside, or the CPU's put aside for it)
        for name, where in (("", work), ("-gpu-sift", work / PLAIN_SIFT_ASIDE), ("-cpu-sift", work / "plain-sift-cpu")):
            if (where / "vggt" / vggt_place.FAILED).is_dir():
                shutil.make_archive(str(out_dir / f"vggt-failed-round{name}"), "gztar", where / "vggt", vggt_place.FAILED)
        if (work / MODELS_FILE).exists():
            shutil.copyfile(work / MODELS_FILE, out_dir / MODELS_FILE)
        if (work / FALLBACKS_FILE).exists():
            shutil.copyfile(work / FALLBACKS_FILE, out_dir / FALLBACKS_FILE)
        if (work / "phoneplace.json").exists():      # what placing from the phone's tracking came to (phoneplace.py)
            shutil.copyfile(work / "phoneplace.json", out_dir / "phoneplace.json")
        if (work / incremental.ADD_FILE).exists():     # photos added to a mesh's model, or a full solve a gate asked for
            shutil.copyfile(work / incremental.ADD_FILE, out_dir / incremental.ADD_FILE)
        if (work / joinmodels.RECORD).exists():        # what joining the mapper's models came to (joinmodels.py)
            shutil.copyfile(work / joinmodels.RECORD, out_dir / joinmodels.RECORD)
        how = json.loads((work / MAPPER_FILE).read_text()) if (work / MAPPER_FILE).exists() else None
        if how:
            (out_dir / MAPPER_FILE).write_text(json.dumps(how, indent=1))
        extract = json.loads((work / EXTRACT_FILE).read_text()) if (work / EXTRACT_FILE).exists() else None
        reconstruction.keep(model, db, out_dir, log, colmap_build(), extract, how)
        reconstruction.keep_features(db, out_dir, log)
        check_model(model, db, out_dir, log, images)

    if not _finished(work, "undistort"):
        log("== COLMAP: undistort")
        tracker.update("undistort")
        _run([COLMAP, "image_undistorter", "--image_path", str(images), "--input_path", str(model),
              "--output_path", str(dense), "--output_type", "COLMAP", *undistort_fit(model)], work, log,
             _phases(tracker, "undistort", (r"Undistorting image \[(\d+)/(\d+)\]", 0, 1)))
        _finish(work, "undistort")

    mask_args = ["--ignore-mask-label", "0"] if _finished(work, "people-undistorted") else []
    if masks and not mask_args:
        # COLMAP can't undistort the masks along with the photos, so each is moved as its photo was (warp_masks());
        # people are only looked for again in a photo that couldn't be. OpenMVS looks for <image name>.mask.png
        # next to each image
        try:
            name_for = lambda f: f"{f.stem}.mask.png"  # noqa: E731
            try:
                left = occlusion.warp_masks(masks, orientation.read_cameras(model), orientation.read_cameras(dense / "sparse"),
                                            dense / "images", name_for, log, tracker.callback("people-undistorted"))
                if left:
                    log(f"occlusion: {len(left)} undistorted photo(s) had no mask to move: looking for people in them")
            except Exception as e:      # then as it was done before: people looked for again in every undistorted photo
                log(f"occlusion: the masks couldn't be moved to the undistorted photos ({type(e).__name__}: {e}); looking for people in those")
                left = None
            if left is None or left:
                with _gpu_turn("occlusion", log, use_gpu):
                    occlusion.write_masks(dense / "images", dense / "images", name_for, log,
                                          tracker.callback("people-undistorted"), gpu=use_gpu)
            mask_args = ["--ignore-mask-label", "0"]
            _finish(work, "people-undistorted")
        except Exception as e:      # as above: no mesh rather than one with people in it
            raise NeedsAnotherMachine(f"people couldn't be left out of the dense steps ({type(e).__name__}: {e})") from e

    if not _finished(work, "import"):
        if model_points(dense / "sparse") == 0:     # InterfaceCOLMAP stops with std::out_of_range (map::at) on a model with none
            raise RuntimeError(f"the mesh has only 0 face(s) (need >= {MIN_FACES}): too few points were found in the photos "
                               "to build a surface (their placing found none)")
        log("== OpenMVS: import scene")
        tracker.update("import")
        drop_near_points(dense / "sparse", log)
        import_scene(dense, work, log)
        _finish(work, "import")

    densify = ["scene.mvs", "-w", str(work), "--resolution-level", "2", *mask_args, *mvs_threads(),
               *(["--mask-path", str(dense / "images")] if mask_args else []), *_mvs24(MVS24_DENSIFY),
               *(MVS_DEV_DENSIFY if mvs_develop() else [])]
    if not _finished(work, "dense"):
        log("== OpenMVS: densify")
        tracker.update("dense")
        if (work / neighbours.FILE).exists():   # an interrupted run's, whose depth maps these go with
            densify += ["--view-neighbors-file", str(work / neighbours.FILE)]
        began = time.time()
        _densify(densify, work, log, tracker, use_gpu)
        if (images.parent / "masks" / occlusion.HOLDS).exists() and not (work / neighbours.FILE).exists():
            _densify_lone(densify, dense, work, log, tracker, use_gpu)
        (work / DENSE_TIME_FILE).write_text(json.dumps({"seconds": round(time.time() - began)}))   # checkpoint.py weighs it
        _finish(work, "dense")

    if not _finished(work, "carry") and (work / "scene_dense.ply").exists():
        _carry_cloud(add_to if add_to is not None else kept, carry, dense, work, densify, log, tracker, use_gpu)
        _finish(work, "carry")

    if not _finished(work, "mesh"):
        if not (work / "scene_dense.ply").exists():    # densified to no points: OpenMVS writes none, and ReconstructMesh stops
            raise RuntimeError(f"the mesh has only 0 face(s) (need >= {MIN_FACES}): too few points were found in the photos "
                               "to build a surface (densifying found none)")
        log("== OpenMVS: reconstruct mesh")
        tracker.update("mesh")
        _reconstruct_mesh([_mvs("ReconstructMesh"), "scene_dense.mvs", "-w", str(work), *_mvs24(MVS24_MESH),
                           *(MVS_DEV_MESH if mvs_develop() else []), *mvs_threads()], work, log,
                          _phases(tracker, "mesh", (r"Points inserted \d+ \(([\d.]+)%", 0, 0.5), (r"Points weighted \d+ \(([\d.]+)%", 0.5, 0.9)))
        _finish(work, "mesh")
    mesh = work / "scene_dense_mesh.ply"
    # OpenMVS 2.4 writes no file at all for a mesh it cleaned down to nothing (a few photos placed, a few points)
    faces = ply_faces(mesh) if mesh.exists() else 0
    if faces is not None and faces < MIN_FACES:
        raise RuntimeError(f"the mesh has only {faces} face(s) (need >= {MIN_FACES}): too few points were found in the photos "
                           "to build a surface")

    tex = _mvs("TextureMesh")
    if tex:
        log("== OpenMVS: texture mesh")
        tracker.update("texture")
        limbs = limbs_for_texturing(work, images, masks, model, dense, mask_args, log)
        mask_args = textmask.for_texturing(dense / "images", mask_args, log)
        mask_args = skymask.for_texturing(dense / "images", mask_args, log)
        mask_args = barmask.for_texturing(dense / "images", mask_args, log)
        try:
            # ReconstructMesh only writes the .ply, so texture it against the dense scene. GLB loads
            # directly in the viewer (and OpenMVS 2.3's OBJ writer segfaults); its texture images are
            # separate files referenced by relative URI, so they're copied alongside it. Faces no photo
            # saw get --empty-color, by default a bright orange that reads as part of the scene.
            args = texture_args(work, dense / "images", mask_args, log, faces)
            sharper_photos(work, images, model, dense, args, log)
            _run([tex, "scene_dense.mvs", "-m", "scene_dense_mesh.ply", "-o", "scene_dense_mesh_texture.mvs",
                  "-w", str(work), *args], work, log,
                 _phases(tracker, "texture", *TEXTURE_PHASES))
            glb = work / "scene_dense_mesh_texture.glb"
            if glb.exists():
                bad = glb_problem(glb)
                if bad:
                    raise IncompleteOutput(f"TextureMesh's GLB is incomplete ({bad}), though it said it was saved: "
                                           "as when its disk fills while it writes")
                plain_glb(glb)
                out_dir.mkdir(parents=True, exist_ok=True)
                keep_orientation()
                _keep_cloud(work, out_dir)
                write_record(work, out_dir, texture_record(dense / "images", mask_args, limbs))
                if limbs:
                    keep_poses(work, out_dir)
                for f in work.glob("scene_dense_mesh_texture_*"):
                    shutil.copyfile(f, out_dir / f.name)
                return Path(shutil.copyfile(glb, out_dir / "mesh.glb"))
        except IncompleteOutput:
            raise
        except Exception as e:  # texturing is optional
            log(f"texturing failed ({e}); keeping untextured mesh")

    out_dir.mkdir(parents=True, exist_ok=True)
    keep_orientation()
    _keep_cloud(work, out_dir)
    write_record(work, out_dir, None)
    dst = out_dir / "mesh.ply"
    shutil.copyfile(mesh, dst)    # not its mode: OpenMVS writes PLYs readable only by whoever ran it
    return dst


# --------------------------------------------------------------------------
# Fallback: DEMO relief mesh from the first photo (so the app is testable
# without COLMAP/OpenMVS). Clearly labelled as a demo in the job log.
# --------------------------------------------------------------------------
def import_scene(dense: Path, work: Path, log: Log) -> None:
    """OpenMVS's InterfaceCOLMAP on an undistorted model (dense/), into work/scene.mvs, its points no photo sees
    dropped first (drop_unseen_points()); once more from the model tidied for it (openmvs_ready_model()) if it fails on
    something there it can't take."""
    drop_unseen_points(dense / "sparse", log)
    imp = [_mvs("InterfaceCOLMAP"), "-i", str(dense), "-o", "scene.mvs", "--image-folder", str(dense / "images"), "-w", str(work)]
    try:
        _run(imp, work, log)
    except RuntimeError as e:
        if not openmvs_ready_model(dense / "sparse", log):
            raise
        log(f"InterfaceCOLMAP failed ({e}): importing again from the model tidied for it")
        _run(imp, work, log)


def openmvs_ready_model(sparse: Path, log: Log) -> bool:
    """After OpenMVS's InterfaceCOLMAP failed on an undistorted model (dense/sparse): says what in it OpenMVS can't
    take, and tidies it if anything. InterfaceCOLMAP stops reading cameras.bin at the first camera that isn't PINHOLE
    or SIMPLE_PINHOLE, and then aborts on the first photo whose camera it didn't read (std::out_of_range, unordered_map::
    at: three jobs on Nov 16, after the global mapper's untied cameras were taken out). The model goes to text (which
    InterfaceCOLMAP also reads, the binary files kept aside in sparse/binary/), without the cameras it can't take, the
    photos that use them and those photos' observations. Returns whether anything was changed, for it to be tried
    again."""
    txt = sparse.parent / "sparse_txt"
    shutil.rmtree(txt, ignore_errors=True)
    txt.mkdir()
    try:
        _run([COLMAP, "model_converter", "--input_path", str(sparse), "--output_path", str(txt), "--output_type", "TXT"], sparse.parent, log)
    except RuntimeError as e:
        log(f"the undistorted model couldn't be read ({e})")
        return False
    def rows(name):
        return [l for l in (txt / name).read_text().splitlines() if l and not l.startswith("#")]
    cams = {int(l.split()[0]): l.split()[1] for l in rows("cameras.txt")}
    lines = rows("images.txt")
    images = [(lines[i], lines[i + 1] if i + 1 < len(lines) else "") for i in range(0, len(lines), 2)]
    good_cams = {c for c, model in cams.items() if model in ("PINHOLE", "SIMPLE_PINHOLE")}
    bad = {int(h.split()[0]): h.split()[9] for h, _ in images if int(h.split()[8]) not in good_cams}
    unused = set(cams) - {int(h.split()[8]) for h, _ in images}
    log(f"the undistorted model: {len(cams)} camera(s) ({', '.join(sorted(set(cams.values())))}), {len(unused)} used by no photo; "
        f"{len(images)} photo(s), {len(bad)} with a camera OpenMVS can't take" + (f": {', '.join(list(bad.values())[:5])}" if bad else ""))
    if not bad and all(cams[c] in ("PINHOLE", "SIMPLE_PINHOLE") for c in cams):
        return False
    keep = [(h, o) for h, o in images if int(h.split()[0]) not in bad]
    (txt / "cameras.txt").write_text("\n".join(l for l in rows("cameras.txt") if int(l.split()[0]) in good_cams) + "\n")
    (txt / "images.txt").write_text("".join(f"{h}\n{o}\n" for h, o in keep))
    pts = []
    for l in rows("points3D.txt"):
        f = l.split()
        track = [(f[i], f[i + 1]) for i in range(8, len(f) - 1, 2) if int(f[i]) not in bad]
        if len(track) >= 2:
            pts.append(" ".join(f[:8] + [x for t in track for x in t]))
    (txt / "points3D.txt").write_text("\n".join(pts) + "\n")
    aside = sparse / "binary"
    aside.mkdir(exist_ok=True)
    for f in sparse.glob("*.bin"):
        f.rename(aside / f.name)
    for f in txt.glob("*.txt"):
        shutil.copyfile(f, sparse / f.name)
    log(f"tidied for OpenMVS: {len(good_cams)} camera(s), {len(keep)} photo(s), {len(pts)} point(s)")
    return True


def ply_faces(path: Path) -> int | None:
    """How many faces a PLY file says it has, from its header, or None if that can't be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    m = re.search(rb"^element face (\d+)", head.split(b"end_header", 1)[0], re.M)
    return int(m[1]) if m and head.startswith(b"ply") else None


def write_ply(path: Path, verts: list[tuple[float, float, float]], colors: list[tuple[int, int, int]],
              faces: list[tuple[int, int, int]]) -> None:
    with open(path, "wb") as f:
        f.write(("ply\nformat binary_little_endian 1.0\n"
                 f"element vertex {len(verts)}\n"
                 "property float x\nproperty float y\nproperty float z\n"
                 "property uchar red\nproperty uchar green\nproperty uchar blue\n"
                 f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n").encode())
        for (x, y, z), (r, g, b) in zip(verts, colors):
            f.write(struct.pack("<fffBBB", x, y, z, r, g, b))
        for a, b, c in faces:
            f.write(struct.pack("<Biii", 3, a, b, c))


def demo_relief(images: Path, out_dir: Path, log: Log, grid: int = 96) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / "mesh.ply"
    photos = sorted(p for p in images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    verts: list = []
    colors: list = []
    try:
        from PIL import Image  # optional
        if not photos:
            raise RuntimeError("no photos")
        img = Image.open(photos[0]).convert("RGB")
        img.thumbnail((grid, grid))
        w, h = img.size
        gray = img.convert("L")
        log(f"DEMO MODE: building a relief mesh from {photos[0].name} ({w}x{h} grid)")
        for j in range(h):
            for i in range(w):
                z = gray.getpixel((i, j)) / 255.0 * 0.25
                verts.append(((i / (w - 1) - 0.5) * 2, (0.5 - j / (h - 1)) * 2 * h / w, z))
                colors.append(img.getpixel((i, j)))
    except Exception as e:
        log(f"DEMO MODE: {e}; building a procedural surface instead")
        import math
        w = h = grid
        for j in range(h):
            for i in range(w):
                x = (i / (w - 1) - 0.5) * 2
                y = (j / (h - 1) - 0.5) * 2
                z = 0.25 * math.sin(3 * x) * math.cos(3 * y)
                verts.append((x, y, z))
                c = int(128 + 120 * z / 0.25)
                colors.append((c, 180, 255 - c))
    faces = []
    for j in range(h - 1):
        for i in range(w - 1):
            a = j * w + i
            b, c, d = a + 1, a + w, a + w + 1
            faces += [(a, c, b), (b, c, d)]
    write_ply(dst, verts, colors, faces)
    log(f"wrote {dst.name}: {len(verts)} vertices, {len(faces)} faces")
    return dst


# --------------------------------------------------------------------------
def reconstruct(images: Path, work: Path, out_dir: Path, log: Log, use_gpu: bool = False,
                internet: bool = False, tracker: Tracker | None = None, add_to: Path | None = None,
                kept: Path | None = None, carry: list[str] | None = None, skip_unplaced: bool = False) -> tuple[Path, bool]:
    """Returns (mesh_path, is_demo). internet=True for harvested web photo collections; add_to, kept, carry and
    skip_unplaced as reconstruct_colmap_openmvs() has them."""
    n = len([p for p in images.iterdir() if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png")])
    log(f"{n} photo(s) in {images}")
    if real_pipeline_ready():
        return reconstruct_colmap_openmvs(images, work, out_dir, log, use_gpu, internet=internet, tracker=tracker, add_to=add_to,
                                          kept=kept, carry=carry, skip_unplaced=skip_unplaced), False
    missing = [k for k, v in tools_available().items() if not v and k != "TextureMesh"]
    log(f"COLMAP/OpenMVS not found ({', '.join(missing)} missing) - falling back to DEMO mode. "
        "Install them (see Dockerfile) for real photogrammetry.")
    if tracker:
        tracker.update("demo", 0.1)
    return demo_relief(images, out_dir, log), True
