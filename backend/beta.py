"""Where climbers put their hands and feet, from the videos a mesh was built from.

For each video with frames placed in a mesh: download it again, take FPS frames a second, find the
climber's hands and feet in each with a pose model (RTMPose, Halpe26 body with feet, through rtmlib),
and cast each one onto the mesh from the camera of the placed frame of the same video that the frame
matches best. A hand or foot whose point on the mesh stays still for HOLD_SECONDS is in contact with a
hold. Contacts close together are one hold, given a role as the Tension Board app colours them: the
first hands' holds are start holds, the last hands' finish holds, other hands' hand holds, and holds
only feet touched foot holds. People's masks only say where people are, not which parts are hands
and which feet, which is why a pose model is used.

How much of a video: up to MAX_SECONDS of it (the admin page's beta.minutes), its first LEAST_SECONDS frame by
frame and the rest wherever someone is on the rock; stretches with nobody on it are dozed through, a frame every
DOZE_SECONDS, so that a send late in a long video is found without the pose model going over all the talk before it
(analyse_video()).

Whose hands and feet: everyone found in a frame is followed from frame to frame (follow()), and the one whose hands
went somewhere over feet that left the ground is the climber (climbing(), chosen()), not the largest in the frame,
which a spotter in front of the rock is. Where nobody followed climbs, it's the largest, as it always was before.

A video can have more than one go on the rock, with time off it between, and what's still at its foot can look
like a climber too (a spotter, a dog on a jacket). Its holds are split into goes (goes()), and the roles come from
the go whose climber's centre rose most (by_goes()): the finish holds are the last the hands took up before the
climber came down (a downclimb, a jump off, a fall), not the last they touched. Holds only touched in goes that
never rose are marked off ("stray"), as the viewer hides those off their climbs' lines. That's a video's holds as
found; what the site shows is told again from every video of the climb together (betagoes.py, betalines.py).

  beta.json      per video: its holds, each limb's track on the mesh and the climber's centre's (centre), both
                 in pieces with spikes taken out, and how far it got
  beta_<tag>.jpg the video's placed frame most matched, with the tracks and holds drawn on it
  holds.json     holds marked by hand in the viewer: [{p: [x, y, z], role}]
  beta_edits.json editors' changes to what was found, by video (apply_edits()): its name in lists, hidden, and its
                 holds' roles, types and places, left out, or kept though set aside; kept apart so that finding beta
                 again keeps them
  beta_poses.json per video, each frame's climber: {t, kp, sc, ref, H}, all their keypoints and scores,
                 the placed frame it matched and the homography into it, which scale.py measures them by
  beta_<tag>.seen.json.gz everyone seen in each of a video's frames, not only the climber chosen (seen_record()), so
                 that who climbed, where their hands and feet held and all that follows can be told again by other
                 code without the video (judge_again()): some 200 bytes a person a frame, since Dec 30, 2026

Positions are in the mesh's own coordinates, as are its cameras in cameras.json.
"""
from __future__ import annotations

import functools
import gzip
import hashlib
import re
import importlib.util
import json
import math
import secrets
import shutil
import time
from pathlib import Path
from typing import Callable

import codestamp
import holdtypes

Log = Callable[[str], None]
FILE, HOLDS_FILE, POSES_FILE = "beta.json", "holds.json", "beta_poses.json"
SEEN_FILE = "beta_{tag}.seen.json.gz"
SEEN_VERSION = 1        # how seen_record() is laid out
ROLES = ("start", "hand", "finish", "foot")     # the order the Tension Board app cycles a hold through
COLORS = {"start": (60, 210, 25), "hand": (255, 107, 47), "finish": (42, 42, 255), "foot": (245, 61, 255)}   # BGR
FPS = 2.0               # frames a second looked at
MAX_SECONDS = 1800      # of each video, at most, unless told (the admin page's beta.minutes): a send can come late in a long one
LOOKED_BEFORE = 300     # what that was before it could be told: a video's entry with no "seconds" was looked at for this, at most
BEFORE_PLACED = 10      # where a video is looked at from its placed frames on (begin_at()): this long before the earliest,
AFTER_PLACED = 120      # and where to this long after the latest, as the rock goes on showing between the frames taken of it
LEAST_SECONDS = 150     # its first seconds are all looked at. Past them, once nobody has been placed on the rock for
IDLE_SECONDS = 30       # this long (or ever), it's dozed through (dozes()): talk, other rock, the way down, the next try's rest.
DOZE_SECONDS = 2.0      # Dozing, one frame this often is looked at: with someone placed on the rock in it, it's looked at closely again
CHUNK_SECONDS = 300     # a video's frames are cut this many seconds at a time, as they're come to
DET_EVERY = 5           # frames between person detections; the tracker follows them in between
HAND_REACH = 0.35       # a hand's point on a hold: this far past the wrist, as a share of the forearm
STILL = 0.03            # a hand or foot moving less than this share of the rock's size between frames is still,
STILL_M = 0.15          # or than this many metres where the mesh's size is known, if less (3% was 38 cm on Johnny can't lead:
                        # hands moving along the rope or to the chalk bag were "still")
HOLD_SECONDS = 1.0      # still for this long, it's on a hold
HOLD_RADIUS = 0.04      # contacts closer than this share of the rock's size are the same hold,
HOLD_RADIUS_M = 0.15    # or than this many metres where the mesh's size is known, if less (4% was 51 cm on Johnny
                        # can't lead, 38 cm and 28 cm on others: holds a forearm apart were one, Dec 4, 2026)
HOLDS_VERSION = 3       # how a video's holds are grouped from its contacts: those grouped otherwise are again (regroup())
HAND_SURE = 0.4         # a hand whose wrist or elbow keypoint is less sure than this may be hidden, its place guessed: no
                        # contact (Dec 6, 2026: a third of Johnny can't lead's hand contacts were hands hidden at the chest)
TRUNK_GROW = 0.15       # a hand on its own person's trunk (shoulders to hips, this share larger about its middle), or within
TRUNK_HIP = 0.35        # this share of the trunk's length of a hip, isn't on the rock: chalking, at the harness, clipping,
                        # hanging on the rope, or hidden in front of the body and guessed through it (on_body())
GROUND = 0.04           # feet this close to the lowest part of the mesh are on the ground
GO_GAP = 15.0           # seconds with no hand or foot on a hold that part one go on the rock from the next
DROP = 0.5              # a go's climb ends where its climber's centre comes down this share of how far it rose
CLIMBED = 0.5           # a go whose climber's centre rose less than this share of the most any go's did isn't climbing
GOES_VERSION = 1        # by_goes() as it is: beta.json's videos made under an older one are settled again (settle_goes())
PEOPLE_MOST = 12        # people followed in a frame at most: the largest of those found (a climber high up is the smallest there)
SAME_PERSON = 0.75      # someone within this share of their size (in the frame) of where a person was a frame before (as much
SAME_SIZE = 1.6         # again each frame since) is that person, if no more than SAME_SIZE times their size, and they were
SAME_FRAMES = 3         # last found within this many frames: else they're someone new
REJOIN_SECONDS = 6.0    # someone new found within this long of where a person followed before was lost, REJOIN_FAR of their
REJOIN_FAR = 1.5        # size from there at most, is that person again (rejoin()), unless there's another it could as well
REJOIN_CLEAR = 1.5      # be: one within REJOIN_CLEAR times as far, or someone followed into the frame that near them (found
REJOIN_SIZE = 3.0       # twice). Of REJOIN_SIZE times their size at most: half found, in the dark, sizes are rough
WENT = 0.08             # a climber's hands' holds are this share of the rock's size apart, at least, and their feet's places
PLANTED = 0.04          # this share: hands that go up over feet that stay put, or that aren't on the mesh at all (FEET_ON
FEET_ON = 0.1           # of the frames a foot is found in), are a spotter's,
SURE_FRAMES = 10        # for anyone whose feet are found in this many frames: fewer, and there's no telling
UP_M, UP = 3.0, 0.15    # feet this far over the ground (metres where the mesh's size is known, else this share of the
                        # rock's) aren't a spotter's however still they stay: a climber resting, or lowered (TS_Climb_-_1 on
                        # Johnny can't lead, Dec 5, 2026: the last 35 frames, 5 m up, taken for a spotter)
WHO_VERSION = 2         # how videos are looked at: a video's entry keeps it (who), so those found the old way are looked at
                        # again (old_look()); 2 (Dec 4, 2026): those with feet found first (chosen()), hands close up
                        # (touches, closeups), and holds joined across videos as bodies hold them
BEHIND_VERSION = 1      # a video's entry keeps it (behind) once looked at with behind() (Dec 5, 2026), or once its
                        # climber as chosen before is found to have had no points behind them (mark_behind()); the
                        # others are marked AGAIN there, and looked at again (old_look())
AGAIN = "again"
MIN_INLIERS = 25        # feature matches a frame needs with a placed frame to be placed by it
POSE = {"det": "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/yolox_m_8xb8-300e_humanart-c2c7a14a.zip",
        "det_input_size": (640, 640),
        "pose": "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/"
                "rtmpose-m_simcc-body7_pt-body7-halpe26_700e-256x192-4d3e73dd_20230605.zip",
        "pose_input_size": (192, 256)}
# hands close up (a video showing a hold, a hand on it): fingertips, where a hand fills enough of a frame placed on the
# rock (Big Slamm's 0pnI_r3BosM, its hands across a sixth of the frame; climbers' hands are under 3% of it)
HANDS = {"det": "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/rtmdet_nano_8xb32-300e_hand-267f9c8f.zip",
         "det_input_size": (320, 320),
         "pose": "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/"
                 "rtmpose-m_simcc-hand5_pt-aic-coco_210e-256x256-74fb594_20230320.zip",
         "pose_input_size": (256, 256)}
CLOSE_HAND = 0.12       # a hand this share of a frame's width across, or more, is close up,
CLOSE_HAND_MOST = 0.6   # and less than this: the detector boxes whole frames of bare rock close up as hands
TIPS = (4, 8, 12, 16, 20)   # the hand model's fingertips, thumb first
TIPS_LEAST = 3          # fingertips met on the mesh for a hand close up to be placed
TOUCH_VERSION = 3       # how hands close up are found (close_hands(), touch_point()): a video's entry keeps it (touched);
                        # 2: and the close-ups' clearest frames and hands (closeups()); 3: placed from the fingers, the
                        # thumb only for a pinch, and hands masked with the detector's box too
PINCH_FACING = -.3      # a thumb close up whose rock faces the fingers' this much (cosine, or less) pinches (body.py's too)
CLOSE_GAP = 2.0         # seconds without a hand close up that part one close-up shot from the next
CLOSE_PAD = 2.0         # seconds either side of a close-up shot looked through for its clearest frames
CLEAR_MOST = 4          # a close-up's clearest frames kept, at most (closeups()),
CLEAR_APART = 0.75      # this many seconds apart at least,
SAME_VIEW = 0.6         # whose small grey copies correlate this well with one of the shot's, at least
HAND_GROW = 0.35        # a hand's mask: its keypoints' hull made this share larger about its middle (the hull runs along
                        # the bones, inside the skin)
# Halpe26 keypoints: wrists 9, 10; elbows 7, 8; ankles 15, 16; big toes 20, 21
LIMBS = {"lh": ("hand", 9, 7), "rh": ("hand", 10, 8), "lf": ("foot", 15, 20), "rf": ("foot", 16, 21)}
KP_MIN = 0.3            # keypoint scores below this aren't used
# Halpe26 has no keypoint at the body's middle: its centre is taken as halfway between the middle of the shoulders (5, 6)
# and of the hips (11, 12)
CENTRE = (5, 6, 11, 12)
SPIKE = 0.1             # a centre point this share of the rock's size from the median of those within SPIKE_SECONDS is dropped
SPIKE_SECONDS = 1.0
GAP_SECONDS = 1.0       # a centre track breaks where no point is this long, or where it jumps SPIKE of the rock's size,
LEAST_RUN = 3           # and pieces of it with fewer points than this are dropped, as glitches (a cut, a bad match); a hand's
                        # or foot's of two, as long as a hold takes, are kept apart, for its holds alone (short_pieces())
# Someone in front of the rock (a belayer, people watching from the ground) has their hands and feet's rays meet the
# rock behind them, metres further than they are: Johnny can't lead's belayer's hands on the cave's back wall, picked
# as the climber for 27 s of a lead (Dec 5, 2026). How far someone is, their bones' lengths in the frame say (BONES:
# Halpe26 keypoint pairs and their usual length in metres; the second-longest of them for its length, as bones seen
# end-on are shorter). A point on the mesh is behind its hand or foot where it's further than that by BEHIND times,
# against the video's own nearest points (BEHIND_AT, its percentile of them all: the climber's on the rock were 1.0-1.4
# of it, people on the ground's 2.4-3.1), or by BEHIND_M times against the mesh's known size (climbers' 1.0-1.5, the
# middle 90% of 2,239 videos' medians)
BONES = (((5, 6), .38), ((11, 12), .28), ((5, 7), .30), ((6, 8), .30), ((7, 9), .26), ((8, 10), .26), ((11, 13), .43),
         ((12, 14), .43), ((13, 15), .42), ((14, 16), .42), ((17, 18), .22))
BEHIND, BEHIND_AT, BEHIND_M = 2.0, 15, 2.0
BEHIND_LEAST = 30       # points on the mesh a video needs for its own nearest to be told
AWAY = 0.5              # someone with this share of their points behind them (SURE_FRAMES of them or more) was off the rock
LEAST_FEET = 4          # a person's feet's points heights() goes by, at least
BEHIND_SOME = 2         # a video whose climber as chosen before had a hand or foot's points behind them this many
                        # frames in a row (as long as a hold takes) is looked at again


def available() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("numpy", "cv2", "rtmlib", "onnxruntime"))


# ------------------------------------------------------------------ cameras and the mesh
def _rotation(q):
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def lens(cam: dict, size: tuple[int, int]) -> tuple[float, float, float, float, bool]:
    """f, cx, cy, k (radial) of a camera, for an image of `size`; approximate if COLMAP's wasn't kept,
    from its usual starting guess."""
    w, h = size
    L = cam.get("lens")
    if L and L["model"] in (0, 2) and L["width"]:
        s = w / L["width"]
        f, cx, cy = (p * s for p in L["params"][:3])
        return f, cx, cy, (L["params"][3] if L["model"] == 2 else 0.0), False
    return 1.2 * max(w, h), w / 2, h / 2, 0.0, True


def normalized(cam: dict, size, uv) -> tuple[float, float]:
    """Pixel uv of a placed photo as x/z, y/z in its camera's coordinates, its lens's distortion undone."""
    f, cx, cy, k, _ = lens(cam, size)
    xd, yd = (uv[0] - cx) / f, (uv[1] - cy) / f
    x, y = xd, yd
    for _ in range(5):     # undo SIMPLE_RADIAL distortion: xd = x (1 + k r^2)
        r2 = x * x + y * y
        x, y = xd / (1 + k * r2), yd / (1 + k * r2)
    return x, y


def depth(cam: dict, X) -> float:
    """How far in front of a placed photo's camera a point is, along its axis."""
    import numpy as np
    return float((_rotation(cam["q"]) @ np.asarray(X, float) + np.asarray(cam["t"], float))[2])


def camera_ray(cam: dict, size, uv) -> tuple:
    """The ray through pixel uv of a placed photo, in the mesh's coordinates: origin, unit direction."""
    import numpy as np
    x, y = normalized(cam, size, uv)
    R, t = _rotation(cam["q"]), np.asarray(cam["t"], float)
    d = R.T @ np.array([x, y, 1.0])
    return -R.T @ t, d / np.linalg.norm(d)


def project(cam: dict, size, X) -> tuple[float, float] | None:
    """Where a point in the mesh's coordinates appears in a placed photo, or None if it's behind it."""
    import numpy as np
    f, cx, cy, k, _ = lens(cam, size)
    p = _rotation(cam["q"]) @ np.asarray(X, float) + np.asarray(cam["t"], float)
    if p[2] <= 0:
        return None
    x, y = p[0] / p[2], p[1] / p[2]
    r = 1 + k * (x * x + y * y)
    return float(f * x * r + cx), float(f * y * r + cy)


PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2", "ushort": "u2",
             "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4", "float": "f4", "float32": "f4",
             "double": "f8", "float64": "f8"}


def ply_faces(path: Path) -> int:
    """How many faces a PLY's header says it has."""
    with open(path, "rb") as f:
        head = f.read(4096).split(b"end_header")[0].decode("ascii", "replace")
    return next((int(ln.split()[2]) for ln in head.splitlines() if ln.startswith("element face ")), 0)


def ply_room(path: Path, more_per_face: int = 0) -> None:
    """Raise MemoryError if a PLY (and more_per_face bytes a face of what's made of it) wouldn't fit in the memory free
    here: a capture whose texturing failed kept a mesh.ply of 25M faces, read at every start by the pictures' and the
    lines' threads, and the 4 GB server ran out of memory every ~75 s (Dec 4)."""
    import meshclean
    faces = ply_faces(path)
    if why := meshclean.room(path.stat().st_size + faces * (meshclean.BYTES_PER_FACE + more_per_face), faces):
        raise MemoryError(f"{path.name} is too big to read here: {why}")


def read_ply(path: Path):
    """A PLY mesh's vertex positions and triangles (polygons split into fans): binary or ASCII, with any other
    vertex properties, and faces whose only property is their list of vertices, as OpenMVS writes them."""
    import numpy as np
    data = Path(path).read_bytes()
    end = data.index(b"end_header") + len(b"end_header")
    end += 2 if data[end:end + 2] == b"\r\n" else 1
    lines = data[:end].decode("ascii", "replace").splitlines()
    fmt = next(ln.split()[1] for ln in lines if ln.startswith("format "))
    elements = []    # [name, count, [(property name, numpy type) or (name, count type, index type)]]
    for ln in lines:
        w = ln.split()
        if w[:1] == ["element"]:
            elements.append([w[1], int(w[2]), []])
        elif w[:2] == ["property", "list"]:
            elements[-1][2].append((w[4], PLY_TYPES[w[2]], PLY_TYPES[w[3]]))
        elif w[:1] == ["property"]:
            elements[-1][2].append((w[2], PLY_TYPES[w[1]]))
    V = F = None
    if fmt == "ascii":
        rows = iter(data[end:].decode("ascii").splitlines())
        for name, count, props in elements:
            got = [next(rows).split() for _ in range(count)]
            if name == "vertex":
                cols = [p[0] for p in props]
                V = np.array([[float(r[cols.index(k)]) for k in "xyz"] for r in got])
            elif name == "face":
                F = [[int(x) for x in r[1:1 + int(r[0])]] for r in got]
    else:
        order = "<" if fmt == "binary_little_endian" else ">"
        at = end
        for name, count, props in elements:
            if any(len(p) == 3 for p in props):
                if name != "face" or len(props) != 1:
                    raise ValueError(f"can't read a PLY whose {name} has lists among other properties")
                _, ct, it = props[0]
                n0 = np.frombuffer(data, order + ct, 1, at)[0] if count else 3
                rec = np.dtype([("n", order + ct), ("i", order + it, (int(n0),))])
                try:
                    faces = np.frombuffer(data, rec, count, at)
                    fixed = bool((faces["n"] == n0).all())
                except ValueError:
                    fixed = False
                if fixed:
                    F, at = faces["i"], at + count * rec.itemsize
                else:     # polygons of different sizes: one at a time
                    F, cs, isz = [], np.dtype(order + ct), np.dtype(order + it)
                    for _ in range(count):
                        n = int(np.frombuffer(data, cs, 1, at)[0])
                        F.append(np.frombuffer(data, isz, n, at + cs.itemsize).tolist())
                        at += cs.itemsize + n * isz.itemsize
            else:
                rec = np.dtype([(p[0], order + p[1]) for p in props])
                rows = np.frombuffer(data, rec, count, at)
                at += count * rec.itemsize
                if name == "vertex":
                    V = np.stack([rows[k].astype(float) for k in "xyz"], axis=1)
    if V is None or F is None:
        raise ValueError("no vertices or faces in the PLY")
    if not isinstance(F, np.ndarray) or F.shape[1] != 3:
        F = np.array([(f[0], f[i], f[i + 1]) for f in (F if not isinstance(F, np.ndarray) else F.tolist())
                      for i in range(1, len(f) - 1)], dtype=np.int64).reshape(-1, 3)
    return V, np.asarray(F, dtype=np.int64)


def geometry(mesh_dir: Path):
    """A mesh's vertices and triangles: from its GLB, or the untextured mesh.ply a reconstruction keeps when texturing
    fails. Both are in the frame its cameras were placed in."""
    import meshclean
    path = meshclean.mesh_file(mesh_dir)
    if path:
        V, F, _ = meshclean._geometry(*meshclean._read_glb(path))
    elif (mesh_dir / "mesh.ply").exists():
        ply_room(mesh_dir / "mesh.ply")
        V, F = read_ply(mesh_dir / "mesh.ply")
    else:
        raise ValueError("no GLB or PLY mesh to read")
    return V, F


def geometry_or_copy(mesh_dir: Path):
    """A mesh's vertices and triangles as geometry() reads them, with None; or, where its GLB is too big to read in the
    memory free here, those of its packed copy for phones (glbpack.py's middle, else its preview), with for each of the
    copy's faces the GLB's face it comes from (so the cleanup's labels apply). Raises MemoryError if it has neither."""
    import numpy as np
    import glbpack
    import meshclean
    try:
        with meshclean.quietly():
            return (*geometry(mesh_dir), None)
    except MemoryError:
        src = meshclean.mesh_file(mesh_dir)
        for lod in ("middle", "preview"):
            glb, faces = (glbpack.path(src, lod), glbpack.path(src, lod, faces=True)) if src else (None, None)
            if glb and faces:
                V, F = glbpack.decoded(glb)
                origin = np.fromfile(faces, "<u4")
                if len(origin) == len(F):
                    return V.astype(float), F.astype(np.int64), origin
        raise


def rock_size(V) -> float:
    """How big a mesh's rock is: the most its vertices span along any axis, without the furthest twentieth either way
    (stray pieces, the ground around it)."""
    import numpy as np
    lo, hi = np.percentile(V, 5, axis=0), np.percentile(V, 95, axis=0)
    return float(max(hi - lo))


def size_of(mesh_dir: Path, V, origin=None) -> float:
    """rock_size() of a mesh as geometry_or_copy() read it (V, origin): where that was its copy for phones, of its GLB's
    own vertices, read alone. A copy's vertices aren't spread as its GLB's are: its small pieces kept whole, its rock's
    detail thinned out most, The Crack's copy was 9.4 across where its GLB is 5.8 (Dec 13, 2026). Of the copy's
    vertices if the GLB's can't be read so."""
    import meshclean
    path = meshclean.mesh_file(mesh_dir) if origin is not None else None
    if path is not None:
        try:
            return glb_rock_size(path)
        except (OSError, ValueError, KeyError, MemoryError):
            pass
    return rock_size(V)


def glb_rock_size(path: Path) -> float:
    """rock_size() of a GLB's vertices, as geometry() would read them, but with only their positions in memory, an
    axis at a time (a 19M-vertex GLB's: 78 MB). Raises ValueError where they aren't in its BIN chunk, plainly."""
    import struct
    import numpy as np
    import glbjson
    import meshclean
    with open(path, "rb") as f:
        if struct.unpack("<III", f.read(12))[0] != 0x46546C67:
            raise ValueError("not a GLB file")
        n, _ = struct.unpack("<II", f.read(8))
        j = glbjson.load(f, n)
    bin_at = 12 + 8 + n + 8
    pieces = []
    for _, _, p in meshclean._primitives(j):
        a = j["accessors"][p["attributes"]["POSITION"]]
        v = j["bufferViews"][a["bufferView"]]
        if v.get("buffer", 0) != 0 or j["buffers"][0].get("uri") or a["componentType"] != 5126 or a["type"] != "VEC3" \
                or v.get("byteStride", 12) != 12:
            raise ValueError("positions not plainly in the BIN chunk")
        pieces.append((bin_at + v.get("byteOffset", 0) + a.get("byteOffset", 0), a["count"]))
    if not pieces:
        raise ValueError("no geometry")
    spans = []
    for k in range(3):
        col = np.concatenate([np.memmap(path, "<f4", "r", at, (count, 3))[:, k] for at, count in pieces])
        lo, hi = np.percentile(col, [5, 95])
        spans.append(hi - lo)
        del col
    return float(max(spans))


class Mesh:
    """A mesh's triangles, ready to cast rays at, and its size."""

    def __init__(self, V, F):
        import numpy as np
        V = np.asarray(V, float)
        self.V, self.F = V, np.asarray(F)
        self.v0 = V[F[:, 0]]
        self.e1, self.e2 = V[F[:, 1]] - self.v0, V[F[:, 2]] - self.v0
        # each triangle's bounding sphere, so that a ray is only tested against the few it passes near
        self.c = self.v0 + (self.e1 + self.e2) / 3
        self.r = np.sqrt(np.max([np.einsum("ij,ij->i", d, d) for d in (self.v0 - self.c, self.e1 + self.v0 - self.c,
                                                                         self.e2 + self.v0 - self.c)], axis=0))
        self.cc = np.einsum("ij,ij->i", self.c, self.c)
        self.size = rock_size(V)
        self.ground = float(np.percentile(V[:, 1], 2))    # +Y is up in a levelled mesh

    @classmethod
    def load(cls, mesh_dir: Path) -> "Mesh":
        """A mesh as geometry() reads it."""
        return cls(*geometry(mesh_dir))

    def hit(self, origin, direction):
        """The nearest point where a ray meets the mesh, or None (Möller-Trumbore, on the triangles whose
        bounding spheres it passes through)."""
        import numpy as np
        origin, direction = np.asarray(origin, float), np.asarray(direction, float)
        along = self.c @ direction - origin @ direction
        perp2 = self.cc - 2 * (self.c @ origin) + origin @ origin - along * along
        near = np.flatnonzero((along > -self.r) & (perp2 <= self.r * self.r))
        if not near.size:
            return None
        e1, e2, v0 = self.e1[near], self.e2[near], self.v0[near]
        p = np.cross(direction, e2)
        det = np.einsum("ij,ij->i", e1, p)
        ok = np.abs(det) > 1e-12
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = origin - v0
        u = np.einsum("ij,ij->i", s, p) * inv
        qv = np.cross(s, e1)
        v = (qv @ direction) * inv
        t = np.einsum("ij,ij->i", e2, qv) * inv
        good = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
        if not good.any():
            return None
        return origin + direction * float(t[good].min())

    def view(self, cam: dict, size) -> "View":
        """Ready to cast many rays from one placed photo's camera."""
        return View(self, cam, size)


LEVEL_GROWTH = 4    # View: each size of triangle's cells this many times as wide as the last's
CELL_QUANTILE = 0.5     # View: its finest cells as wide as this share of the triangles are, or narrower (0.98 left a third of
                        # a million in them for every ray of a video frame on Johnny can't lead, Dec 4, 2026)


class View:
    """A mesh as one placed photo's camera sees it: each triangle's bounding sphere projected into the
    photo once, and filed by where it lands, so that a ray through a pixel is only tested against the
    triangles whose spheres cover it."""

    def __init__(self, mesh: Mesh, cam: dict, size):
        import numpy as np
        self.mesh, self.cam, self.size = mesh, cam, size
        R, t = _rotation(cam["q"]), np.asarray(cam["t"], float)
        p = mesh.c @ R.T + t
        z = p[:, 2]
        front = np.flatnonzero(z + mesh.r > 0)
        z, r = np.maximum(z[front], 1e-9), mesh.r[front]
        x, y = p[front, 0] / z, p[front, 1] / z
        # generously: a sphere off the axis looks wider, by up to 1 + x^2 + y^2, and one close by more than r/z
        rad = np.where(z > 2 * r, r / np.maximum(z - r, 1e-9) * (1 + x ** 2 + y ** 2), np.inf)
        corners = [normalized(cam, size, uv) for uv in ((0, 0), (size[0], 0), (0, size[1]), size)]
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        seen = (x + rad >= min(xs)) & (x - rad <= max(xs)) & (y + rad >= min(ys)) & (y - rad <= max(ys))
        front, x, y, rad = front[seen], x[seen], y[seen], rad[seen]
        finite = rad[np.isfinite(rad)]
        self.CELL = max(float(np.quantile(finite, CELL_QUANTILE)), 1e-4) if finite.size else 1.0
        # filed by size: in cells as wide as the most of them, and the bigger in cells LEVEL_GROWTH times as wide again,
        # and again, each in cells at least its own width (a ray meets one only where its centre is in a cell next to
        # the ray's); only those so near that they're unbounded are tried by every ray
        self.big = front[~np.isfinite(rad)]
        self.levels = []      # (cell width, ids sorted, triangles in that order)
        cell, left = self.CELL, np.isfinite(rad)
        while left.any():
            here = left & (rad <= cell)
            ids = self._cell(x[here], y[here], cell)
            order = np.argsort(ids)
            self.levels.append((cell, ids[order], front[here][order]))
            left &= ~here
            cell *= LEVEL_GROWTH
        self.origin = -R.T @ t
        self.R = R

    def _cell(self, x, y, cell=None):
        import numpy as np
        cell = cell or self.CELL
        return np.floor(np.asarray(x) / cell).astype(np.int64) * 1_000_003 + np.floor(np.asarray(y) / cell).astype(np.int64)

    def near(self, x, y):
        """The triangles a ray through x, y (as normalized() gives) may meet."""
        import numpy as np
        out = [self.big]
        for cell, ids, tri in self.levels:
            keys = [self._cell(x + dx * cell, y + dy * cell, cell) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
            lo, hi = np.searchsorted(ids, keys, "left"), np.searchsorted(ids, keys, "right")
            out += [tri[a:b] for a, b in zip(lo, hi) if b > a]
        return np.concatenate(out)

    def hit(self, uv, normal: bool = False):
        """Where the ray through pixel uv meets the mesh, and its depth along the camera's axis, or (None, None);
        with normal, also the unit normal of the triangle it meets, or None."""
        import numpy as np
        x, y = normalized(self.cam, self.size, uv)
        near = self.near(x, y)
        if not near.size:
            return (None, None, None) if normal else (None, None)
        d = self.R.T @ np.array([x, y, 1.0])
        d /= np.linalg.norm(d)
        m = self.mesh
        e1, e2, v0 = m.e1[near], m.e2[near], m.v0[near]
        p = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, p)
        ok = np.abs(det) > 1e-12
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = self.origin - v0
        u = np.einsum("ij,ij->i", s, p) * inv
        qv = np.cross(s, e1)
        v = (qv @ d) * inv
        t = np.einsum("ij,ij->i", e2, qv) * inv
        good = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
        if not good.any():
            return (None, None, None) if normal else (None, None)
        i = int(np.argmin(np.where(good, t, np.inf)))
        X = self.origin + d * float(t[i])
        if not normal:
            return X, depth(self.cam, X)
        n = np.cross(e1[i], e2[i])
        return X, depth(self.cam, X), n / max(np.linalg.norm(n), 1e-12)


# ------------------------------------------------------------------ contacts and holds
def contacts(track: list, still: float, min_frames: int) -> list[dict]:
    """Where a hand or foot stayed still on the mesh.

    Args:
        track: [(t, point or None)], in time order.
        still: largest move between frames that counts as still.
        min_frames: how many frames in a row it has to be still for.

    Returns:
        [{t0, t1, p}], p the median point of the run.
    """
    import numpy as np
    out, run = [], []

    def close():
        if len(run) >= min_frames:
            out.append({"t0": run[0][0], "t1": run[-1][0], "p": [float(x) for x in np.median([p for _, p in run], axis=0)]})

    for t, p in track:
        if p is None:
            close()
            run = []
            continue
        p = np.asarray(p, float)
        if run and np.linalg.norm(p - run[-1][1]) > still:
            close()
            run = []
        run.append((t, p))
    close()
    return out


def holds(found: dict[str, list[dict]], radius: float, ground: float | None = None, ground_margin: float = 0.0) -> list[dict]:
    """Contacts of each limb grouped into holds, each given a role.

    Args:
        found: contacts() of each limb, by LIMBS key.
        radius: contacts closer than this are the same hold.
        ground: feet below ground + ground_margin are standing on the ground, not on a hold.

    Returns:
        [{id, role, p, contacts: [{limb, t0, t1}]}], in the order they were first touched.
    """
    import numpy as np
    events = sorted((c["t0"], limb, c) for limb, cs in found.items() for c in cs
                    if not (LIMBS[limb][0] == "foot" and ground is not None and c["p"][1] < ground + ground_margin))
    groups: list[dict] = []
    for _, limb, c in events:
        p = np.asarray(c["p"])
        near = min(groups, key=lambda g: np.linalg.norm(g["_p"] - p), default=None)
        if near is None or np.linalg.norm(near["_p"] - p) > radius:
            near = {"_ps": [], "contacts": []}
            groups.append(near)
        near["_ps"].append(p)
        near["_p"] = np.mean(near["_ps"], axis=0)
        near["contacts"].append({"limb": limb, "t0": c["t0"], "t1": c["t1"]})
    groups = [g for g in groups if not all_at_once(g["contacts"])]
    given = roles([g["contacts"] for g in groups])
    return [{"id": i, "role": given[i], "p": [round(float(x), 6) for x in g["_p"]], "contacts": g["contacts"]} for i, g in enumerate(groups)]


def all_at_once(held: list[dict]) -> bool:
    """Whether every hand and foot was on a hold at once: a close-up of a hand or a brush on the rock, taken for a
    whole person crammed into it (Big Slamm's, Dec 6, 2026), not anyone climbing."""
    for c in held:
        if all(any(o["limb"] == limb and o["t0"] <= c["t1"] and c["t0"] <= o["t1"] for o in held) for limb in LIMBS):
            ts = [max(o["t0"] for o in held if o["limb"] == limb and o["t0"] <= c["t1"] and c["t0"] <= o["t1"]) for limb in LIMBS]
            te = [min(o["t1"] for o in held if o["limb"] == limb and o["t0"] <= c["t1"] and c["t0"] <= o["t1"]) for limb in LIMBS]
            if max(ts) <= min(te):
                return True
    return False


def roles(held: list[list[dict]]) -> list[str]:
    """Each hold's role, from when each hand and foot held it: each hand's first hold is a start hold, each hand's
    last a finish hold (a start hold stays one), other hands' holds hand holds, and those only feet held foot holds.

    Args:
        held: each hold's contacts, [{limb, t0, t1}].
    """
    hands = [(c["t0"], c["t1"], c["limb"], i) for i, cs in enumerate(held) for c in cs if LIMBS[c["limb"]][0] == "hand"]
    first = {min((x for x in hands if x[2] == limb), default=None) for limb in ("lh", "rh")} - {None}
    last = {max((x for x in hands if x[2] == limb), key=lambda x: x[1], default=None) for limb in ("lh", "rh")} - {None}
    starts, finishes = {x[3] for x in first}, {x[3] for x in last}
    out = []
    for i, cs in enumerate(held):
        handed = any(LIMBS[c["limb"]][0] == "hand" for c in cs)
        out.append("start" if i in starts else "finish" if i in finishes else "hand" if handed else "foot")
    return out


def goes(held: list[list[dict]]) -> list[list[tuple]]:
    """A video's holds' contacts split into goes on the rock: where no hand or foot is on a hold for GO_GAP seconds.

    Args:
        held: each hold's contacts, [{limb, t0, t1}].

    Returns:
        Each go's contacts, as (t0, t1, limb, hold's index), in time order.
    """
    out, end = [], None
    for x in sorted((c["t0"], c["t1"], c["limb"], i) for i, cs in enumerate(held) for c in cs):
        if end is None or x[0] - end > GO_GAP:
            out.append([])
            end = x[1]
        out[-1].append(x)
        end = max(end, x[1])
    return out


def by_goes(holds: list[dict], centre: list) -> tuple[list[str], set[int]]:
    """Each hold's role, and which are stray, by the go (goes()) whose climber's centre rose most.

    A go's climb ends where its climber came down from its highest point by DROP of how far they'd risen (a downclimb,
    a jump or fall off), else at its last contact: a traverse keeps level, and goes on. Each hand's first hold in the
    go that rose most is a start hold, and its finish the last hold it took up before that go's climb ended, unless
    that's its start (a failed go has none). Holds only touched in goes that rose less than CLIMBED of it are stray
    (someone or something else at the rock's foot, a try that never left the ground). With no centre track, or one
    that never rises, as roles().

    Args:
        holds: [{p, contacts: [{limb, t0, t1}]}].
        centre: the climber's centre track, in pieces of [t, x, y, z], +Y up.

    Returns:
        A role for each hold, in order, and the indices of the stray ones.
    """
    import numpy as np
    held = [h["contacts"] for h in holds]
    C = sorted(p for piece in centre or [] for p in piece)
    split = goes(held)

    def risen(go):  # how far its centre rose from where it began, and when the go ended
        last = max(x[1] for x in go)
        P = [p for p in C if go[0][0] - 1 <= p[0] <= last + 1]
        if len(P) < 3:
            return 0.0, last
        y = [float(np.median([q[2] for q in P[max(0, i - 2):i + 3]])) for i in range(len(P))]
        top, base = max(y), float(np.median(y[:5]))
        rise = top - base
        at = y.index(top)
        down = next((P[i][0] for i in range(at, len(P)) if y[i] < base + (1 - DROP) * rise), None) if rise > 0 else None
        return rise, last if down is None else down

    rose = [risen(go) for go in split]
    best = max(range(len(split)), key=lambda i: rose[i][0], default=None)
    if best is None or rose[best][0] <= 0:
        return roles(held), set()
    starts, finishes = set(), set()
    for limb in ("lh", "rh"):
        mine = [x for x in split[best] if x[2] == limb]
        if mine:
            starts.add(mine[0][3])
            before = [x for x in mine if x[0] < rose[best][1]]
            if before:
                finishes.add(before[-1][3])
    finishes -= starts
    kept = {x[3] for go, (r, _) in zip(split, rose) if r >= CLIMBED * rose[best][0] for x in go}
    out = []
    for i, cs in enumerate(held):
        handed = any(LIMBS[c["limb"]][0] == "hand" for c in cs)
        out.append("start" if i in starts else "finish" if i in finishes else "hand" if handed else "foot")
    return out, set(range(len(held))) - kept


def settled(holds: list[dict], centre: list) -> list[dict]:
    """A video's holds with roles by its goes (by_goes()), the stray ones off, as beta.json keeps them."""
    given, stray = by_goes(holds, centre)
    out = []
    for i, h in enumerate(holds):
        h = {k: v for k, v in h.items() if k not in ("off", "stray")}
        h["role"] = given[i]
        if i in stray:
            h.update(off=True, stray=True)
        out.append(h)
    return out


def settle_goes(mesh_dir: Path) -> int:
    """For beta found before GOES_VERSION: each video's holds given roles by its goes again, stray ones off (settled()),
    from the contacts and centre track kept; nothing is looked at again. Run after redraw_lines(), which gives older
    records their centre tracks. Returns how many videos were changed."""
    record = load(mesh_dir)
    if not record or record.get("status") == "running":
        return 0
    n = 0
    for v in record.get("videos") or []:
        if v.get("goes") == GOES_VERSION or "centre" not in v:
            continue
        if v.get("holds"):
            v["holds"] = settled(v["holds"], v["centre"])
        v["goes"] = GOES_VERSION
        n += 1
    if n:
        save(mesh_dir, record)
    return n


def still_of(size: float, metres_per_unit: float | None) -> float:
    """The most a hand or foot moves between frames and is still, in the mesh's units: STILL of the rock's size, or
    STILL_M where the mesh's size is known, if less."""
    r = STILL * size
    return min(r, STILL_M / metres_per_unit) if metres_per_unit else r


def hold_radius(size: float, metres_per_unit: float | None) -> float:
    """How near contacts are one hold, in the mesh's units: HOLD_RADIUS of the rock's size, or HOLD_RADIUS_M if less."""
    r = HOLD_RADIUS * size
    return min(r, HOLD_RADIUS_M / metres_per_unit) if metres_per_unit else r


def regroup(mesh_dir: Path, metres_per_unit: float | None) -> int:
    """Each video's holds grouped again from the contacts of its limbs' tracks and their short pieces (contacts(),
    holds(), settled()), where they were grouped under another HOLDS_VERSION or radius (hold_radius()): nothing is
    looked at again. One found before its short pieces were kept is given them first (lost_pieces()). Returns how many
    videos were changed."""
    import numpy as np
    record = load(mesh_dir)
    if not record or record.get("status") == "running":
        return 0
    todo = [v for v in record.get("videos") or [] if v.get("tracks") and v.get("centre") is not None]
    if not todo:
        return 0
    V, F, origin = geometry_or_copy(mesh_dir)
    size, ground = size_of(mesh_dir, V, origin), float(np.percentile(V[:, 1], 2))
    radius = hold_radius(size, metres_per_unit)
    grouped = [HOLDS_VERSION, round(radius, 6), round(still_of(size, metres_per_unit), 6), codestamp.of("grouped")]
    todo = [v for v in todo if v.get("grouped") != grouped and not any(_flat(tr) for tr in v["tracks"].values())]
    if not todo:
        return 0
    min_frames = max(2, int(round(HOLD_SECONDS * FPS)))
    try:
        kept = json.loads((mesh_dir / POSES_FILE).read_text())
    except (OSError, ValueError):
        kept = {}
    without, short = [v for v in todo if "short" not in v], {}
    if without:
        try:
            cams = {c["name"]: c for c in json.loads((mesh_dir / "cameras.json").read_text())}
        except (OSError, ValueError):
            cams = {}
        short = lost_pieces(V, F, size, without, kept, cams, metres_per_unit)
    del V, F
    made = {}
    for v in todo:
        found = {}
        poses = {round(p["t"], 2): p for p in kept.get(v["url"]) or []}
        for limb, pieces_ in v["tracks"].items():
            track = []
            for piece in sorted(pieces_ + (v.get("short") or short.get(v["url"]) or {}).get(limb, [])):
                track += [(q[0], q[1:4]) for q in piece] + [(piece[-1][0], None)]
            found[limb] = contacts(off_body(track, poses, limb), still_of(size, metres_per_unit), min_frames)
        made[v["url"]] = settled(holds(found, radius, ground, GROUND * size), v["centre"])
    now = load(mesh_dir)    # as it is now: a search may have started meanwhile
    if not now or now.get("status") == "running":
        return 0
    n = 0
    for v in now.get("videos") or []:
        if v.get("url") in made and v.get("grouped") != grouped:
            v["holds"], v["grouped"] = made[v["url"]], grouped
            if v["url"] in short:
                v["short"] = short[v["url"]]
            n += 1
    if n:
        save(mesh_dir, now)
    return n


GRIP_WEIGHT = 2         # a hold's place where bodies held it counts this much more for each grip than one cast from beta
TOUCH_GRIPS = 5         # and a hand close up's touch (touches) as this many grips: its fingertips, big in the frame
TOUCH_ID = 1000         # a video's touches shown as holds (touch_holds()): their ids from this on


def touch_holds(v: dict) -> list[dict]:
    """A video's touches (hands close up on the rock: analyse_video()) as holds, to show and join (join_holds())."""
    return [{"id": TOUCH_ID + i, "p": c["p"], "role": "hand", "touch": {"t0": c["t0"], "t1": c["t1"]}, "contacts": []}
            for i, c in enumerate(v.get("touches") or [])]


def join_holds(videos: list[dict], radius: float) -> int:
    """The same hold found in several videos, joined (in place): each video's hold not set aside (off) gets joined:
    {id, at, videos, grips} where another video's is the same, at the place they're each found at together. A video's
    touches (touch_holds(): a hand close up on it) join its own holds, and each other, too. A hold's own place
    is a touch's, where bodies held it (its grip's at, the median of their fingertips' or shoes' on the rock), else
    beta's (cast from the wrist or toe through the frame onto what's behind, 8 cm from the grip's at the median, 36 cm
    at the 90th percentile over 8 meshes on Dec 4, 2026); where it's together, each counts by its grips (GRIP_WEIGHT,
    TOUCH_GRIPS).
    Holds are joined nearest first, at most one of each video's, while all of them are within radius of each other
    (hold_radius(): as each video's contacts are grouped into holds).

    Args:
        videos: beta.json's videos, as shown (betalines.shown(), with grips from the bodies: grip {at, n}).
        radius: in the mesh's units.

    Returns:
        How many holds were joined with another video's.
    """
    import hashlib
    import numpy as np
    items = []      # (video, hold, place, weight)
    for k, v in enumerate(videos):
        for h in v.get("holds") or []:
            if (h.get("off") and not h.get("try")) or h.get("p") is None:
                continue
            g = h.get("grip") or {}
            at = g.get("at")
            if h.get("touch"):
                items.append(((k, "touch", h.get("id")), h, np.asarray(h["p"], float), 1.0 + GRIP_WEIGHT * TOUCH_GRIPS))
            else:
                items.append((k, h, np.asarray(at if at else h["p"], float), 1.0 + GRIP_WEIGHT * (g.get("n") or 0) if at else 1.0))
    if len(items) < 2:
        return 0
    P = np.array([x[2] for x in items])
    D = np.sqrt(((P[:, None, :] - P[None, :, :]) ** 2).sum(axis=2))
    of = list(range(len(items)))        # each item's group
    members = {i: [i] for i in range(len(items))}
    for i, j in sorted(zip(*np.nonzero(np.triu(D <= radius, 1))), key=lambda ij: D[ij]):
        a, b = of[i], of[j]
        if a == b or items[i][0] == items[j][0]:
            continue
        A, B = members[a], members[b]
        if {items[x][0] for x in A} & {items[x][0] for x in B} or D[np.ix_(A, B)].max() > radius:
            continue
        for x in B:
            of[x] = a
        members[a] = A + B
        del members[b]
    n = 0
    for group in members.values():
        if len(group) < 2:
            continue
        w = np.array([items[x][3] for x in group])
        at = (P[group] * w[:, None]).sum(axis=0) / w.sum()
        key = sorted(f"{videos[items[x][0] if isinstance(items[x][0], int) else items[x][0][0]].get('url')}#{items[x][1].get('id')}" for x in group)
        one = {"id": hashlib.sha1("|".join(key).encode()).hexdigest()[:10], "at": [round(float(c), 5) for c in at],
               "videos": len({items[x][0] if isinstance(items[x][0], int) else items[x][0][0] for x in group}),
               "grips": int(sum((items[x][1].get("grip") or {}).get("n") or 0 for x in group)),
               "touches": sum(1 for x in group if items[x][1].get("touch"))}
        for x in group:
            items[x][1]["joined"] = one
            n += 1
    return n


# ------------------------------------------------------------------ people in frames
def limb_points(kp, sc) -> dict:
    """Each hand's and foot's point of contact in a frame, from one person's keypoints, or None."""
    import numpy as np
    out = {}
    for limb, (kind, a, b) in LIMBS.items():
        if kind == "hand":
            ok = sc[a] >= KP_MIN and sc[b] >= KP_MIN
            out[limb] = tuple(kp[a] + HAND_REACH * (kp[a] - kp[b])) if ok else None
        else:   # the big toe where it's found, as feet stand on their toes; the ankle otherwise
            out[limb] = tuple(kp[b]) if sc[b] >= KP_MIN else tuple(kp[a]) if sc[a] >= KP_MIN else None
    return {k: (None if v is None else (float(v[0]), float(v[1]))) for k, v in out.items()}


def on_body(kp, sc, limb: str) -> bool:
    """Whether a hand isn't on the rock by where it is on its person: its point (limb_points()) is on their own trunk
    (TRUNK_GROW), or near a hip (TRUNK_HIP); or its wrist or elbow is less sure than HAND_SURE, so it may be hidden and
    its place guessed. Feet are never. Measured on Johnny can't lead and The Falcon (Dec 6, 2026): this takes 70-80% of
    the frames of hands judged by eye not on a hold, and 2-5% of those that were."""
    import numpy as np
    kind, a, b = LIMBS[limb]
    if kind != "hand":
        return False
    kp, sc = np.asarray(kp, float), np.asarray(sc, float)
    if min(sc[a], sc[b]) < HAND_SURE:
        return True
    q = limb_points(kp, sc)[limb]
    if q is None or min(sc[[5, 6, 11, 12]]) < KP_MIN:
        return False
    q = np.asarray(q, float)
    quad = kp[[5, 6, 12, 11]]
    quad = quad.mean(axis=0) + (1 + TRUNK_GROW) * (quad - quad.mean(axis=0))
    inside = False
    for i in range(4):      # a ray to the right crosses the quad's edges an odd number of times from inside it
        (x1, y1), (x2, y2) = quad[i], quad[(i + 1) % 4]
        if (y1 > q[1]) != (y2 > q[1]) and q[0] < x1 + (q[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    trunk = float(np.linalg.norm((kp[5] + kp[6]) / 2 - (kp[11] + kp[12]) / 2))
    return bool(inside or min(np.linalg.norm(q - kp[11]), np.linalg.norm(q - kp[12])) < TRUNK_HIP * trunk)


def off_body(track: list, poses: dict, limb: str) -> list:
    """A hand's track [(t, point or None)] without its points where it was on its person's body (on_body()), by the
    pose kept for each frame (poses: by t, rounded to 0.01; a frame with none is kept as it is)."""
    out = []
    for t, p in track:
        pose = poses.get(round(t, 2)) if p is not None else None
        out.append((t, None if pose is not None and on_body(pose["kp"], pose["sc"], limb) else p))
    return out


def bone_scale(kp, sc) -> float | None:
    """How many pixels a metre is at someone's distance in the frame, from their bones (BONES), or None if fewer than
    three are found."""
    import numpy as np
    got = sorted((float(np.linalg.norm(np.asarray(kp[a], float) - np.asarray(kp[b], float))) / m
                  for (a, b), m in BONES if sc[a] >= KP_MIN and sc[b] >= KP_MIN), reverse=True)
    return got[1] if len(got) >= 3 else None


def behind(frames: list[list[dict]], metres_per_unit: float | None = None) -> set:
    """Leave out the points on the mesh behind people's hands and feet (BEHIND), in place: each person's far ({limb:
    how far its point is, over how far their bones say they are, in the mesh's units a metre}) against the video's
    own nearest, and its known size. Returns who was off the rock (AWAY of their points behind them)."""
    import numpy as np
    qs = [q for here in frames for one in here for q in (one.get("far") or {}).values()]
    ref = float(np.percentile(qs, BEHIND_AT)) if len(qs) >= BEHIND_LEAST else None
    count: dict[int, list[int]] = {}
    for here in frames:
        for one in here:
            for limb, q in (one.get("far") or {}).items():
                off = bool(ref and q > BEHIND * ref or metres_per_unit and q * metres_per_unit > BEHIND_M)
                if off:
                    one["points"][limb] = None
                c = count.setdefault(one.get("who"), [0, 0])
                c[0] += off
                c[1] += 1
    return {who for who, (off, n) in count.items() if n >= SURE_FRAMES and off >= AWAY * n}


def centre_point(kp, sc) -> tuple[float, float] | None:
    """Where a climber's body is in a frame (CENTRE), from one person's keypoints, or None."""
    import numpy as np
    if min(float(sc[i]) for i in CENTRE) < KP_MIN:
        return None
    x, y = np.asarray(kp, float)[list(CENTRE)].mean(axis=0)
    return float(x), float(y)


def centre_track(mesh: "Mesh", cams: dict[str, dict], sizes: dict[str, tuple[int, int]], frames: list[dict],
                 views: dict | None = None) -> list[list[float]]:
    """The climber's centre through a video, cast onto the mesh from the placed frame each of its frames matched,
    as the hands and feet are: the rock behind them.

    Args:
        cams: placed frames' cameras.json entries, by name; sizes: those frames' sizes.
        frames: the video's entries in POSES_FILE.
        views: Mesh.view()s already made, by name; those made here are added.

    Returns:
        Its pieces (pieces()), each [[t, x, y, z]], for the frames where it meets the mesh, spikes taken out
        (despike()).
    """
    import numpy as np
    views = {} if views is None else views
    out = []
    for f in frames:
        ref, H = f.get("ref"), f.get("H")
        uv = centre_point(f["kp"], f["sc"]) if ref in cams and ref in sizes and H else None
        if uv is None:
            continue
        q = np.asarray(H, float).reshape(3, 3) @ np.array([uv[0], uv[1], 1.0])
        if abs(q[2]) < 1e-12:
            continue
        if ref not in views:
            views[ref] = mesh.view(cams[ref], sizes[ref])
        X = views[ref].hit(q[:2] / q[2])[0]
        if X is not None:
            out.append([round(float(f["t"]), 2), *(round(float(x), 5) for x in X)])
    return in_pieces(out, mesh.size)


def despike(track: list[list[float]], radius: float, window: float = SPIKE_SECONDS) -> list[list[float]]:
    """A track ([[t, x, y, z]], in time order) without its spikes: points further than radius from the median of
    those within window seconds of them, themselves included. A point with fewer than two others near in time is
    kept, as there's nothing to tell it by."""
    import numpy as np
    if len(track) < 3:
        return track
    a = np.asarray(track, float)
    t, P = a[:, 0], a[:, 1:]
    out = []
    for i, row in enumerate(track):
        near = np.flatnonzero(np.abs(t - t[i]) <= window)
        if len(near) < 3 or np.linalg.norm(P[i] - np.median(P[near], axis=0)) <= radius:
            out.append(row)
    return out


def pieces(track: list[list[float]], jump: float, gap: float = GAP_SECONDS, least: int = LEAST_RUN) -> list[list[list[float]]]:
    """A track ([[t, x, y, z]], in time order) broken where it's missing for longer than gap seconds or jumps further
    than jump: its pieces with at least `least` points."""
    import numpy as np
    out, run = [], []
    for row in track:
        if run and (row[0] - run[-1][0] > gap or np.linalg.norm(np.subtract(row[1:], run[-1][1:])) > jump):
            out.append(run)
            run = []
        run.append(row)
    out.append(run)
    return [r for r in out if len(r) >= least]


def in_pieces(track: list, size: float) -> list[list[list[float]]]:
    """A track ([[t, x, y, z]], in time order) as it's kept and drawn: spikes taken out (despike()), in pieces
    (pieces()), for a rock of this size."""
    return pieces(despike(track, SPIKE * size), SPIKE * size)


def short_pieces(track: list, size: float) -> list[list[list[float]]]:
    """A hand's or foot's track's pieces that in_pieces() drops, but long enough to be on a hold (two points). Of what
    regroup() found with them in 58 meshes' 323 videos (Dec 30, 2026: 3% more contacts), 51% were within 15 cm of a
    hold another video's climber used, and 40% of the others as short."""
    return [p for p in pieces(despike(track, SPIKE * size), SPIKE * size, least=2) if len(p) < LEAST_RUN]


MESH_BYTES = 600        # of memory for each of a mesh's faces, to cast rays at it (Mesh and a View, measured)
CAST_FACES = 250_000    # lost_pieces() casts at this many of them at a time


def lost_pieces(V, F, size: float, entries: list[dict], poses: dict[str, list[dict]], cams: dict[str, dict],
                metres_per_unit: float | None = None) -> dict[str, dict[str, list]]:
    """The short_pieces() of videos whose beta was found before they were kept (Dec 30, 2026), from the climber's kept
    poses: the points missing from their tracks cast onto the mesh again, those behind a hand or foot left out as
    behind() does, by the climber's own points alone. Over those 323 videos, 99.7% of the points kept came out in the
    same pieces, 0.006% of the rock's size from where they were at the median.

    Args:
        V, F, size: the mesh's vertices and triangles, and how big its rock is.
        entries: beta.json's videos, with their tracks in pieces.
        poses: POSES_FILE's, by url; cams: cameras.json's entries, by name.

    Returns:
        By url, each limb's: {} for a video whose poses weren't kept.
    """
    import numpy as np
    gap = GAP_SECONDS + .01
    had = {v["url"]: {limb: [p for piece in tr for p in piece] for limb, tr in v["tracks"].items()} for v in entries}
    cast: dict[str, list] = {}      # by placed frame, so that only one's View is held at a time
    far: dict[str, list] = {u: [] for u in had}     # each point's (limb, t or None for one kept, how far over how far they are)
    for v in entries:
        url, at = v["url"], {(limb, p[0]): p[1:] for limb, ps in had[v["url"]].items() for p in ps}
        lost: dict[str, list] = {limb: [] for limb in LIMBS}
        for f in poses.get(url) or []:
            cam, H = cams.get(f.get("ref")), f.get("H")
            L = (cam or {}).get("lens") or {}
            if not cam or not H or not L.get("width"):
                continue
            kp, sc, H, t = np.asarray(f["kp"], float), np.asarray(f["sc"], float), np.asarray(H, float).reshape(3, 3), round(float(f["t"]), 2)
            px = bone_scale(kp, sc)
            near = px * float(np.sqrt(abs(np.linalg.det(H[:2, :2])))) / lens(cam, (L["width"], L["height"]))[0] if px else None
            for limb, uv in limb_points(kp, sc).items():
                X = at.get((limb, t))
                if X is not None and near:
                    far[url].append(depth(cam, X) * near)
                elif X is None and uv is not None:
                    q = H @ np.array([*uv, 1.0])
                    if abs(q[2]) > 1e-12:
                        lost[limb].append((t, f["ref"], (float(q[0] / q[2]), float(q[1] / q[2])), near))
        for limb, ps in lost.items():       # one with no other near in time can't be in a piece of two of them
            for i, (t, ref, uv, near) in enumerate(ps):
                if i and t - ps[i - 1][0] <= gap or i + 1 < len(ps) and ps[i + 1][0] - t <= gap:
                    cast.setdefault(ref, []).append((url, limb, t, uv, near))
    met: dict[tuple, tuple] = {}        # each ray's (depth, point), by placed frame and its place among its rays
    V = np.asarray(V, float)
    for lo in range(0, len(F) if cast else 0, CAST_FACES):
        part = Mesh(V, F[lo:lo + CAST_FACES])
        for ref, rays in cast.items():
            L = cams[ref]["lens"]
            view = part.view(cams[ref], (L["width"], L["height"]))
            for i, (_, _, _, uv, _) in enumerate(rays):
                X, z = view.hit(uv)
                if X is not None and ((ref, i) not in met or z < met[ref, i][0]):
                    met[ref, i] = (z, X)
    found: dict[str, list] = {u: [] for u in had}
    for (ref, i), (z, X) in met.items():
        url, limb, t, _, near = cast[ref][i]
        q = float(z) * near if near else None
        found[url].append((limb, [t, *(round(float(x), 5) for x in X)], q))
        if q is not None:
            far[url].append(q)
    out = {}
    for url, got in found.items():
        ref = float(np.percentile(far[url], BEHIND_AT)) if len(far[url]) >= BEHIND_LEAST else None
        out[url] = {}
        for limb in LIMBS:
            new = [p for one, p, q in got if one == limb and not (q and (ref and q > BEHIND * ref or metres_per_unit and q * metres_per_unit > BEHIND_M))]
            kept = {p[0] for p in had[url].get(limb, [])}
            if new and (short := [r for r in short_pieces(sorted(had[url].get(limb, []) + new), size) if not kept & {p[0] for p in r}]):
                out[url][limb] = short
    return out


def _flat(track: list) -> bool:
    """Whether a track is as tracks were kept before they were in pieces: [[t, x, y, z]]."""
    return bool(track) and isinstance(track[0][0], (int, float))


def redraw_lines(mesh_dir: Path) -> int:
    """For beta found before its lines were filtered: each video's limbs' tracks in pieces (in_pieces()), and a
    centre track from POSES_FILE where it has none. A placed frame's size is its lens's, so its photo isn't needed.

    Returns:
        How many videos were changed.
    """
    record = load(mesh_dir)
    if not record or record.get("status") == "running":
        return 0
    try:
        poses = json.loads((mesh_dir / POSES_FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        poses = {}
    old = lambda v: any(_flat(tr) for tr in (v.get("tracks") or {}).values()) or ("centre" not in v and v.get("url") in poses)  # noqa: E731
    todo = [v for v in record.get("videos") or [] if old(v)]
    if not todo:
        return 0
    mesh, views, made = Mesh.load(mesh_dir), {}, {}
    if any("centre" not in v and v.get("url") in poses for v in todo):
        cams = {c["name"]: c for c in json.loads((mesh_dir / "cameras.json").read_text())}
        sizes = {n: (c["lens"]["width"], c["lens"]["height"]) for n, c in cams.items()
                 if (c.get("lens") or {}).get("width") and c["lens"].get("height")}
        made = {v["url"]: centre_track(mesh, cams, sizes, poses[v["url"]], views) for v in todo if "centre" not in v and v.get("url") in poses}
    now = load(mesh_dir)    # as it is now: a search may have started meanwhile
    if not now or now.get("status") == "running":
        return 0
    n = 0
    for v in now.get("videos") or []:
        if not old(v):
            continue
        v["tracks"] = {limb: in_pieces(tr, mesh.size) if _flat(tr) else tr for limb, tr in (v.get("tracks") or {}).items()}
        if "centre" not in v and v.get("url") in made:
            v["centre"] = made[v["url"]]
        n += 1
    if n:
        save(mesh_dir, now)
    return n


def people(kps, scs) -> list[dict]:
    """The people found well in a frame (8 keypoints or more), largest first, PEOPLE_MOST at most: each {kp, sc, at:
    their middle in the frame, size: how big they are in it, box: (x0, y0, x1, y1) round them with room to spare}."""
    import numpy as np
    out = []
    for kp, sc in zip(kps, scs):
        good = sc >= KP_MIN
        if good.sum() < 8:
            continue
        lo, hi = kp[good].min(axis=0), kp[good].max(axis=0)
        pad = 0.15 * (hi - lo)
        out.append({"kp": kp, "sc": sc, "at": kp[good].mean(axis=0), "size": float(np.sqrt(np.prod(hi - lo) + 1)), "box": (*(lo - pad), *(hi + pad))})
    return sorted(out, key=lambda one: -one["size"])[:PEOPLE_MOST]


def follow(frames: list[list[dict]]) -> int:
    """Say who is who from frame to frame: each person (people()) is given a number, who, the same as the person they
    were in a frame before. That's the one nearest where they are, if within SAME_PERSON of their size of it (for
    each frame since they were found) and no more than SAME_SIZE times their size, found within SAME_FRAMES frames;
    the nearest pairs first, so two people close together each keep their own. Anyone else is someone new: after a
    cut, everyone is.

    Args:
        frames: each frame's people, in order (changed in place).

    Returns:
        How many people there were in all.
    """
    import numpy as np
    last: dict[int, tuple[int, dict]] = {}      # each person's last frame and what they were in it
    n = 0
    for i, found in enumerate(frames):
        pairs = []
        for j, one in enumerate(found):
            for who, (k, was) in last.items():
                far = float(np.linalg.norm(one["at"] - was["at"])) / max(one["size"], was["size"])
                if i - k <= SAME_FRAMES and far <= SAME_PERSON * (i - k) and max(one["size"], was["size"]) <= SAME_SIZE * min(one["size"], was["size"]):
                    pairs.append((far, j, who))
        given: dict[int, int] = {}      # which of this frame's people is who
        for _, j, who in sorted(pairs):
            if j not in given and who not in given.values():
                given[j] = who
        for j, one in enumerate(found):
            if j not in given:
                given[j], n = n, n + 1
            one["who"] = given[j]
            last[one["who"]] = (i, one)
    return n


def rejoin(frames: list[list[dict]]) -> int:
    """Say that someone new is a person followed before, lost for longer or found further off than follow() allows:
    the first place they're found in is within REJOIN_FAR of their size of where that person was last, REJOIN_SECONDS
    before at most, and they're of a size (REJOIN_SIZE). A climber low at a start, small and half in the dark, is found for a few frames
    at a time, each time as someone new of whom there's no telling, while a spotter followed throughout, hands up
    under them, is taken for the climber until the climber's found for good (Chasen Sugimoto on Vanishing Point,
    Dec 9, 2026: the spotter for its first 15 s). Where two could be the one lost, or the one found could be either of
    two lost (the next nearest within REJOIN_CLEAR times as far), nobody is joined: there's no telling. Nor is someone
    found beside a person followed into the frame, that near: the pose model finds one person twice at times (a
    spotter's raised arms, under a climber it had just lost, would be taken for the climber).

    Args:
        frames: each frame's people, in order, each with who (follow()): changed in place.

    Returns:
        How many were joined to someone before.
    """
    import numpy as np
    first: dict[int, int] = {}
    last: dict[int, tuple[int, dict]] = {}
    for i, found in enumerate(frames):
        for one in found:
            first.setdefault(one["who"], i)
    is_now: dict[int, int] = {}         # who someone found later turned out to be
    joined = 0
    for i, found in enumerate(frames):
        new = [one for one in found if first[one["who"]] == i and one["who"] not in is_now]
        here = {is_now.get(one["who"], one["who"]) for one in found}
        known = [one for one in found if first[one["who"]] < i or one["who"] in is_now]      # followed into this frame
        pairs = []
        for j, one in enumerate(new):
            for who, (k, was) in last.items():
                far = float(np.linalg.norm(one["at"] - was["at"])) / max(one["size"], was["size"])
                if who not in here and k < i <= k + REJOIN_SECONDS * FPS and far <= REJOIN_FAR \
                        and max(one["size"], was["size"]) <= REJOIN_SIZE * min(one["size"], was["size"]) \
                        and not any(float(np.linalg.norm(one["at"] - other["at"])) / max(one["size"], other["size"]) <= REJOIN_CLEAR * far
                                    for other in known):       # someone there already, found twice
                    pairs.append((far, j, who))
        taken: set[int] = set()
        for far, j, who in sorted(pairs):
            if any((j2 == j) != (who2 == who) and far2 <= REJOIN_CLEAR * max(far, 1e-6) for far2, j2, who2 in pairs):
                continue        # another it could as well be
            if new[j]["who"] not in is_now and who not in taken:
                is_now[new[j]["who"]] = who
                taken.add(who)
                joined += 1
        for one in found:
            one["who"] = is_now.get(one["who"], one["who"])
            last[one["who"]] = (i, one)
    return joined


def climbing(seen: list[dict], size: float, min_frames: int, up: float | None = None) -> float:
    """How far someone's hands went on the rock while they were followed, if they could be a climber; 0 if there's
    no telling; -1 if they weren't one.

    A climber's hands hold two places or more WENT of the rock's size apart, their feet are on the mesh (in FEET_ON
    of the frames a foot of theirs is found in) and get about it (PLANTED). A spotter's hands go up after the climber
    too, over feet that stay where they are, on ground the mesh often hasn't; someone watching touches the rock in one
    place. Someone followed for SURE_FRAMES or more whose feet aren't on the mesh, or stay put, wasn't climbing. Feet
    never found (out of shot) say nothing either way, nor does being followed for a moment.

    Args:
        seen: one person's frames, in order: each {t, points: {limb: where it met the mesh, or None}, feet: whether
            a foot of theirs was found in the frame}.
        size: the rock's size.
        min_frames: frames a hand or foot is still for to be on a hold (as contacts()).
        up: the height feet staying put over are no spotter's (UP_M): theirs is no telling, as for hands that went
            nowhere.

    Returns:
        The furthest apart two of their hands' holds are, in the mesh's units; or 0; or -1.
    """
    import numpy as np
    feet = {limb: [f["points"][limb] for f in seen if f["points"].get(limb) is not None] for limb, (kind, _, _) in LIMBS.items() if kind == "foot"}
    found = [f for f in seen if f.get("feet")]
    sure = len(found) >= SURE_FRAMES
    if found and sum(1 for f in found if any(f["points"].get(limb) is not None for limb in feet)) < FEET_ON * len(found):
        return -1.0 if sure else 0.0
    moved = [float(np.max(np.percentile(ps, 90, axis=0) - np.percentile(ps, 10, axis=0))) for ps in feet.values() if len(ps) >= 4]
    high = up is not None and float(np.median([p[1] for ps in feet.values() for p in ps])) > up if moved else False
    if sure and moved and max(moved) < PLANTED * size and not high:     # each foot by itself: the two are apart anyway
        return -1.0
    hands = [c["p"] for limb, (kind, _, _) in LIMBS.items() if kind == "hand"
             for c in contacts([(f["t"], f["points"].get(limb)) for f in seen], STILL * size, min_frames)]
    if len(hands) < 2 or (moved and max(moved) < PLANTED * size):
        return 0.0
    H = np.asarray(hands, float)
    went = float(np.sqrt(((H[:, None, :] - H[None, :, :]) ** 2).sum(axis=2)).max())
    return went if went >= WENT * size else 0.0


def footed(seen: list[dict]) -> bool:
    """Whether someone's feet were found on the mesh, in SURE_FRAMES of their frames or more: someone seen to stand on
    the rock, unlike a spotter below whose feet are out of shot (seen: as climbing()'s)."""
    return sum(1 for f in seen if f.get("feet") and any(f["points"].get(limb) is not None
                                                         for limb, (kind, _, _) in LIMBS.items() if kind == "foot")) >= SURE_FRAMES


def heights(by_who: dict[int, list[dict]]) -> dict[int, float]:
    """How high each person was on the mesh (+Y up), by who: the median height of their feet's points, or of all their
    points where their feet's are too few (LEAST_FEET)."""
    import numpy as np
    out = {}
    for who, seen in by_who.items():
        feet = [f["points"][limb][1] for f in seen for limb, (kind, _, _) in LIMBS.items() if kind == "foot" and f["points"].get(limb) is not None]
        every = feet if len(feet) >= LEAST_FEET else [p[1] for f in seen for p in f["points"].values() if p is not None]
        if every:
            out[who] = float(np.median(every))
    return out


def chosen(frames: list[list[dict]], score: dict[int, float], footed_: set | None = None, away: set = frozenset(),
           height: dict[int, float] | None = None) -> list[dict | None]:
    """Each frame's climber, of the people in it: the one who climbed furthest while followed (climbing(), by who),
    those whose feet were found on the mesh (footed_, by who: footed()) before those never seen so. A spotter's hands
    go up under the climber over feet out of shot, and they're followed throughout, while the climber high up is
    lost and found again as someone new, each of whom climbed less far (FynFMqt5fzA: the spotter for 20 s).
    With none of them a climber: if the video has one, someone there's no telling of (the climber, perhaps, followed
    too briefly to tell: the one chosen the frame before, else the largest), but nobody who wasn't climbing; if it
    has none at all, the one chosen in the frame before if they're still there, else the largest (as every frame's
    was chosen before people were followed), there being nothing better to go by. Nobody off the rock (away, by who:
    behind()) is ever chosen. Of climbers (both footed, or neither), whoever was higher on the rock (height, by who:
    heights()) is chosen before whoever climbed further: a belayer at a lead's foot, their hands' points on the wall just
    behind them going up and down with the rope, climbed further than the lead climber did as each of the pieces they
    were followed in (TS_Climb_-_1 on Johnny can't lead, Dec 5, 2026: 169 frames of 375). Of those there's no telling
    of, too, the highest is chosen (a lead climber high up, not someone at its foot), and nobody lower than most
    climbers were (sitting on a boulder below, while the climber's lost).
    Where a frame's climber would be someone other than one chosen before them who isn't found in it, but was within
    REJOIN_SECONDS before and is again within as long after, nobody is: the climber, missed for a frame or two low in
    the dark, hasn't become the spotter standing by, whose hands went up too (Chasen Sugimoto on Vanishing Point: 10
    of its first 30 frames). Someone there's no telling of is still chosen there, as before."""
    has = any(far > 0 for far in score.values())

    def key(who: int) -> tuple:
        return (score.get(who, 0.0) > 0 and who in (footed_ or ()),
                (height or {}).get(who, -math.inf) if score.get(who, 0.0) > 0 else -math.inf, score.get(who, 0.0))
    at: dict[int, list[int]] = {}       # the frames each is found in
    for i, found in enumerate(frames):
        for one in found:
            if one["who"] not in away:
                at.setdefault(one["who"], []).append(i)
    reach = REJOIN_SECONDS * FPS

    def around(who: int, i: int) -> bool:
        """Whether someone not in frame i was found shortly before it and is again shortly after."""
        import bisect
        seen = at[who]
        k = bisect.bisect_left(seen, i)
        return 0 < k < len(seen) and seen[k] != i and i - seen[k - 1] <= reach and seen[k] - i <= reach
    import statistics
    up = [(height or {})[who] for who, far in score.items() if far > 0 and who in (height or {})]
    lowest = statistics.median(up) if up else -math.inf     # (scramblers on the boulders below count as climbers too)
    out, was = [], None
    for found in frames:
        found = [one for one in found if one["who"] not in away]
        best = max(found, key=lambda one: key(one["who"]), default=None)
        if best is not None and score.get(best["who"], 0.0) > 0 \
                and any(score.get(who, 0.0) > 0 and key(who) > key(best["who"]) and around(who, len(out)) for who in at):
            out.append(None)        # the one chosen before them is only missed here
            continue
        if best is not None and score.get(best["who"], 0.0) <= 0:
            among = [one for one in found if score.get(one["who"], 0.0) == 0 and (height or {}).get(one["who"], math.inf) >= lowest] if has else found
            best = max(enumerate(among), key=lambda io: ((height or {}).get(io[1]["who"], -math.inf), io[1]["who"] == was, -io[0]),
                       default=(None, None))[1]
        was = best["who"] if best is not None else was
        out.append(best)
    return out


# ------------------------------------------------------------------ one video
def begin_at(times, seconds: float = MAX_SECONDS, long: float | None = None) -> float:
    """Where in a video to start looking, in seconds: `seconds` of it are looked through from there.

    A video no longer than that is looked through from its start. Else it's by where the rock shows in it: the times
    of its frames placed in the mesh (None for those taken before times were kept), from BEFORE_PLACED before the
    earliest to AFTER_PLACED after the latest. If that's within its first `seconds`, from its start, as ever; if it
    fits in `seconds`, from where it begins (a moment linked far into a long video, a film that comes to the rock
    late); and if it's more than can be looked through, its end is what is: a video's send comes after its tries,
    late in it, and what's left out is the earlier of them. With no times to go by, a video known to be longer is
    looked through to its end, for the same reason.

    Args:
        times: when in the video each of its frames placed in the mesh was taken, or None.
        seconds: how much of it is looked through.
        long: how long the video is, if that's known.
    """
    ts = [t for t in times if isinstance(t, (int, float))]
    if long is not None and long <= seconds:
        return 0.0
    if not ts:
        return max(0.0, long - seconds) if long else 0.0
    lo, hi = min(ts) - BEFORE_PLACED, max(ts) + AFTER_PLACED
    if hi <= seconds:
        return 0.0
    return max(0.0, lo if hi - lo <= seconds else hi - seconds)


def video_of(url: str, tmp: Path) -> Path:
    """A video's file: from youtube's cache if it's there (as the harvest, or a volunteer, fetched it: then YouTube
    isn't asked again), else fetched into tmp, at up to 720p."""
    from climbs import youtube
    import subprocess
    tmp.mkdir(parents=True, exist_ok=True)
    video = youtube.cached(url)
    if not video:
        youtube.call(["yt-dlp", "-q", "--no-playlist", "-f", "bv*[height<=720]/b[height<=720]/b", "--max-filesize", "300m",
                      "-o", str(tmp / "video.%(ext)s"), url], timeout=900, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        video = next(p for p in tmp.glob("video.*") if not p.name.endswith((".json", ".part")))
    return video


def video_seconds(video: Path) -> float | None:
    """How long a video is, as ffprobe says, or None if it won't say."""
    import subprocess
    try:
        got = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return float(got) if float(got) > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def frames_from(video: Path, tmp: Path, begin: float = 0.0, seconds: float = MAX_SECONDS):
    """FPS frames a second of a video, from begin for up to `seconds`, at up to 720p: each as (its time in the video,
    its file), in order. They're cut CHUNK_SECONDS at a time, as they're come to, so that a long video isn't all cut
    into frames before any is looked at, nor what's past where its looking stops. A frame's file is the caller's to
    delete."""
    from climbs.common import jobctl
    at = 0.0
    while at < seconds - 1e-6:
        length = min(CHUNK_SECONDS, seconds - at)
        d = tmp / f"cut{int(at)}"
        d.mkdir(parents=True, exist_ok=True)
        jobctl.run(["ffmpeg", "-loglevel", "error", *(["-ss", f"{begin + at:.2f}"] if begin + at > 0 else []), "-t", f"{length:.2f}", "-i", str(video),
                    "-vf", f"fps={FPS},scale=-2:'min(720,ih)'", "-q:v", "3", str(d / "f%05d.jpg")], timeout=900)
        got, most = sorted(d.glob("f*.jpg")), int(round(length * FPS))
        for extra in got[most:]:        # a frame over, by how ffmpeg rounds: the next cut's first
            extra.unlink()
        for i, path in enumerate(got[:most]):
            yield begin + at + (i + 0.5) / FPS, path
        if len(got) < most - 1:     # the video ended
            return
        at += length


class Matcher:
    """Finds which of a video's placed frames a frame of it matches, and maps points into that frame."""

    def __init__(self, placed: dict[str, Path]):
        import cv2
        self.orb = cv2.ORB_create(2000)
        self.bf = cv2.BFMatcher(cv2.NORM_HAMMING)
        self.refs, self.last = {}, None
        for name, path in placed.items():
            im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if im is None:
                continue
            s = 960 / max(im.shape)
            small = cv2.resize(im, None, fx=s, fy=s) if s < 1 else im
            kp, des = self.orb.detectAndCompute(small, None)
            if des is not None:
                self.refs[name] = ([(p.pt[0] / min(s, 1), p.pt[1] / min(s, 1)) for p in kp], des, (im.shape[1], im.shape[0]))

    def _try(self, name, pts, des):
        import cv2
        import numpy as np
        rpts, rdes, _ = self.refs[name]
        pairs = [m for m, n in (x for x in self.bf.knnMatch(des, rdes, k=2) if len(x) == 2) if m.distance < 0.75 * n.distance]
        if len(pairs) < MIN_INLIERS:
            return 0, None
        H, inl = cv2.findHomography(np.float32([pts[m.queryIdx] for m in pairs]), np.float32([rpts[m.trainIdx] for m in pairs]), cv2.RANSAC, 6.0)
        n = int(inl.sum()) if inl is not None else 0
        return n, H

    def match(self, gray, person_box=None):
        """The placed frame a frame matches, and the homography into it, or (None, None).

        Args:
            person_box: (x0, y0, x1, y1) to leave out, as people move and the rock doesn't; or several of them.
        """
        import numpy as np
        mask = np.full(gray.shape, 255, np.uint8)
        boxes = [] if person_box is None else [person_box] if np.ndim(person_box) == 1 else list(person_box)
        for box in boxes:
            x0, y0, x1, y1 = (int(v) for v in box)
            mask[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 0
        kp, des = self.orb.detectAndCompute(gray, mask)
        if des is None or len(kp) < MIN_INLIERS:
            return None, None
        pts = [p.pt for p in kp]
        if self.last in self.refs:
            n, H = self._try(self.last, pts, des)
            if n >= 2 * MIN_INLIERS:
                return self.last, H
        best = (0, None, None)
        for name in self.refs:
            n, H = self._try(name, pts, des)
            if n > best[0]:
                best = (n, name, H)
        if best[0] < MIN_INLIERS:
            return None, None
        self.last = best[1]
        return best[1], best[2]


def _pose_model(log: Log):
    from rtmlib import BodyWithFeet, PoseTracker
    from rtmlib.tools.file import download_checkpoint
    from climbs.common import CACHE_DIR
    where = str(CACHE_DIR.parent / "models" / "rtmlib")
    det, pose = download_checkpoint(POSE["det"], where), download_checkpoint(POSE["pose"], where)
    log(f"beta: pose model {Path(pose).name}")
    # the tracker makes its own model, from whatever it's given to call: here, one with these files
    model = functools.partial(BodyWithFeet, det=det, pose=pose, det_input_size=POSE["det_input_size"],
                              pose_input_size=POSE["pose_input_size"])
    # tracking off: follow() says who is who itself, and rtmlib's IoU tracking can lose count of its own ids and
    # fail a whole video (IndexError: pop from empty list, Nov 17); detections still carry over between DET_EVERY
    return PoseTracker(model, det_frequency=DET_EVERY, tracking=False, backend="onnxruntime", device="cpu")


def _hand_model(log: Log):
    """The hand model (HANDS): a detector of hands and their keypoints, as rtmlib's Hand."""
    from rtmlib import Hand
    from rtmlib.tools.file import download_checkpoint
    from climbs.common import CACHE_DIR
    where = str(CACHE_DIR.parent / "models" / "rtmlib")
    det, pose = download_checkpoint(HANDS["det"], where), download_checkpoint(HANDS["pose"], where)
    log(f"beta: hand model {Path(pose).name}")
    return Hand(det=det, det_input_size=HANDS["det_input_size"], pose=pose, pose_input_size=HANDS["pose_input_size"],
                backend="onnxruntime", device="cpu")


def close_hands(model, im, people_boxes=(), boxes=None) -> list[dict]:
    """The hands close up in a frame (CLOSE_HAND, CLOSE_HAND_MOST), where the hand model is sure of the wrist: each
    {tips: its fingertips (TIPS) as [(x, y) or None], those it's sure enough of (KP_MIN); hull: its keypoints' convex
    hull [[x, y]]; box: the detector's [x0, y0, x1, y1], which takes in fingers curled over a hold, where the keypoints
    stop at the knuckles}. Not one in a person's box (people_boxes: of those all in view, as someone talking with their hands
    together in front of the boulder). boxes: the hand detector's of the frame, if already found."""
    import cv2
    import numpy as np
    W = im.shape[1]
    boxes = [b for b in (model.det_model(im) if boxes is None else boxes) if CLOSE_HAND * W <= b[2] - b[0] < CLOSE_HAND_MOST * W
             and not any(p[0] <= (b[0] + b[2]) / 2 <= p[2] and p[1] <= (b[1] + b[3]) / 2 <= p[3] for p in people_boxes)]
    if not boxes:
        return []
    kps, scs = model.pose_model(im, bboxes=boxes)
    return [{"tips": [(float(kp[i][0]), float(kp[i][1])) if sc[i] >= KP_MIN else None for i in TIPS],
             "hull": [[round(float(x), 1), round(float(y), 1)] for x, y in cv2.convexHull(np.float32(kp))[:, 0]],
             "box": [round(float(v), 1) for v in b[:4]]}
            for kp, sc, b in zip(kps, scs, boxes) if sc[0] >= KP_MIN]


def hand_mask(hulls: list, size: tuple[int, int], scale: float = 1.0, grow: float = HAND_GROW, boxes=()):
    """Where hands are in a frame (close_hands()' hulls, in a frame scale times smaller), as a bool array of size
    (width, height): each hull made grow larger about its middle, and each of boxes (close_hands()' detector boxes)
    filled: the hull stops at the knuckles of fingers curled over a hold (Big Slamm at 4:30), the box doesn't. For a frame's mask with the people
    masker's (occlusion.person_mask()), which missed a chalked fist and took half a frame of bare rock round a hand for
    a person in Big Slamm's close-ups (0pnI_r3BosM, Dec 4, 2026)."""
    import cv2
    import numpy as np
    W, H = size
    out = np.zeros((H, W), np.uint8)
    for hull in hulls:
        P = np.asarray(hull, float) * scale
        if len(P) < 3:
            continue
        c = P.mean(axis=0)
        P = c + (P - c) * (1 + grow)
        cv2.fillPoly(out, [np.round(P).astype(np.int32)], 1)
    for b in boxes:
        x0, y0, x1, y1 = (np.asarray(b[:4], float) * scale).round().astype(int)
        out[max(y0, 0):max(y1, 0), max(x0, 0):max(x1, 0)] = 1
    return out.astype(bool)


def closeups(close: dict[float, list], touches: list[dict], looked: dict[float, tuple]) -> list[dict]:
    """A video's close-up shots of a hold being touched: runs of frames with a hand close up (close: their hulls, by
    frame time; CLOSE_GAP apart at most) in which a touch began. Each {t0, t1: the shot, CLOSE_PAD either side, for
    its frames at full size; clear: up to CLEAR_MOST of its frames that show the most of the rock sharpest (no person
    all in view, the least hand, CLEAR_APART seconds apart at least), of the same view as the shot's (SAME_VIEW: not
    another shot across a cut); hands: {time: hulls} of its frames with a hand close up, for their masks
    (hand_mask())}. A close-up's camera often follows the hand all through (Big Slamm's), so the hold is seen whole
    only by several frames together, each with its hand masked.

    Args:
        looked: every frame looked at, by time: (its sharpness, whether a person all in view was in it, the share of
            it that's hands close up, a small grey copy of it for telling views apart (view_thumb())).
    """
    import numpy as np
    shots: list[list[float]] = []
    for t in sorted(close):
        if shots and t - shots[-1][-1] <= CLOSE_GAP:
            shots[-1].append(t)
        else:
            shots.append([t])
    out = []
    for ts in shots:
        if not any(ts[0] - .01 <= c["t0"] <= ts[-1] + .01 for c in touches):
            continue
        t0, t1 = max(0.0, ts[0] - CLOSE_PAD), ts[-1] + CLOSE_PAD
        ref = [looked[t][3] for t in ts if t in looked and looked[t][3] is not None]

        def same(t):
            th = looked[t][3]
            return th is not None and bool(ref) and max(float(np.corrcoef(th.ravel(), r.ravel())[0, 1]) for r in ref) >= SAME_VIEW
        cand = sorted((t for t, (_, busy, _, _) in looked.items() if t0 <= t <= t1 and not busy and same(t)),
                      key=lambda t: -looked[t][0] * (1 - looked[t][2]))
        clear: list[float] = []
        for t in cand:
            if len(clear) < CLEAR_MOST and all(abs(t - c) >= CLEAR_APART for c in clear):
                clear.append(t)
        out.append({"t0": round(t0, 2), "t1": round(t1, 2), "clear": sorted(round(t, 2) for t in clear),
                    "hands": {str(round(t, 2)): close[t] for t in ts}})
    return out


def view_thumb(gray):
    """A frame's small grey copy, as closeups() tells one view from another by."""
    import cv2
    import numpy as np
    small = cv2.resize(gray, (32, 18), interpolation=cv2.INTER_AREA).astype(np.float32)
    return small - small.mean()


def touch_point(tips: list, H, view) -> list | None:
    """Where a hand close up touched the rock: its fingertips (TIPS, thumb first) cast onto the mesh through the
    frame's homography into the placed frame it matched (view), if TIPS_LEAST or more meet it, one a finger at least.
    The fingers' median; or, where the thumb pinches (its rock faces the fingers', PINCH_FACING), midway between it and
    the fingers: a thumb only resting beside them would pull the point off the hold."""
    import cv2
    import numpy as np
    hits = []
    for uv in tips:
        X = n = None
        if uv is not None:
            X, _, n = view.hit(cv2.perspectiveTransform(np.float32([[uv]]), H)[0][0], normal=True)
        hits.append((X, n))
    fingers = [(X, n) for X, n in hits[1:] if X is not None]
    thumb, tn = hits[0]
    if not fingers or len(fingers) + (thumb is not None) < TIPS_LEAST:
        return None
    at = np.median([X for X, _ in fingers], axis=0)
    ns = [n for _, n in fingers if n is not None]
    if thumb is not None and tn is not None and ns:
        nf = np.mean(ns, axis=0)
        if float(tn @ nf) / max(float(np.linalg.norm(nf)), 1e-12) <= PINCH_FACING:
            at = (at + thumb) / 2
    return [float(x) for x in at]


def dozes(t: float, on_rock: float | None) -> bool:
    """Whether a video is only dozed through at t seconds into what's looked at: it's past LEAST_SECONDS, and nobody
    was placed on the rock (on_rock, when one last was; None for never) for IDLE_SECONDS or more. Long videos go on to
    talk, other boulders and the walk down, at a second or so of pose model a frame; and to the next try, or the send,
    which is why they're dozed through, a frame every DOZE_SECONDS, and not left."""
    return t >= LEAST_SECONDS and (on_rock is None or t - on_rock >= IDLE_SECONDS)


def look_through(url: str, placed: dict[str, dict], photos: Path, mesh: Mesh, tracker, tmp: Path, log: Log,
                 progress: Callable[..., None], begin: float, seconds: float | None, hands) -> dict:
    """analyse_video()'s look at a video's frames, which takes the video and the models; what follows from it is
    judge()'s. Its arguments are analyse_video()'s.

    Returns:
        {times: when each frame gone through was, everyone: the people in each (people(), with where their hands and
        feet met the mesh), sizes: the placed frames', views: their View()s made, touching, close_at, looked: by frame
        time, where a hand close up met the rock, the hulls of the hands close up, and what closeups() goes by, shown:
        the frames with a hand close up, for seen_record(), posed, dozed, seconds, left: as analyse_video() says}.
    """
    import cv2
    import numpy as np
    import betagoes
    from climbs.common import jobctl
    seconds = float(seconds or MAX_SECONDS)
    video = video_of(url, tmp)
    long = video_seconds(video)
    most = int(round(min(seconds, max(long - begin, 0.0) if long else seconds) * FPS)) or 1
    matcher = Matcher({n: photos / n for n in placed})
    sizes = {n: v[2] for n, v in matcher.refs.items()}
    tracker.reset()
    views = {}
    everyone: list[list[dict]] = []     # each frame gone through's people, with where each one's hands and feet met the mesh
    times: list[float] = []
    on_rock, posed = None, 0            # when someone was last placed on the rock; frames the pose model looked at
    passed: list[tuple[int, float, Path]] = []      # the frames dozed past since the last one looked at
    dozed: list[list[float]] = []
    every = max(1, int(round(DOZE_SECONDS * FPS)))
    touching: dict[float, list] = {}    # where a hand close up met the rock, by frame time
    close_at: dict[float, list] = {}    # the hulls of the hands close up, by frame time
    looked: dict[float, tuple] = {}     # each frame looked at, for closeups()
    shown: list[list] = []              # each frame with a hand close up, as seen_record() keeps it

    def look(t: float, path: Path) -> list[dict]:
        """A frame's people, each with where their hands and feet met the mesh."""
        nonlocal on_rock, posed
        posed += 1
        im = cv2.imread(str(path))
        kps, scs = tracker(im)
        here = people(kps, scs) if len(kps) else []
        whole = [one["box"] for one in here if (betagoes.body_px(one["kp"], one["sc"]) or float("inf")) <= betagoes.CLOSE * max(im.shape[:2])]
        boxes = hands.det_model(im) if hands is not None else []
        close = close_hands(hands, im, whole, boxes) if hands is not None else []
        if hands is not None:
            gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
            share = float(hand_mask([c["hull"] for c in close], (im.shape[1], im.shape[0]),
                                    boxes=[c["box"] for c in close if c.get("box")]).mean()) if close else 0.0
            looked[t] = (float(cv2.Laplacian(cv2.resize(gray, (640, round(640 * im.shape[0] / im.shape[1]))), cv2.CV_64F).var()),
                         bool(whole), share, view_thumb(gray))
        if close:       # a hand showing a hold: what it touches is placed, whoever's it is, and it's looked at closely
            close_at[t] = [c["hull"] for c in close]
            name, H = matcher.match(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
            shown.append([round(t, 3), name, _flat_H(H), [[[None if uv is None else [round(x, 1) for x in uv] for uv in c["tips"]], c["box"]] for c in close]])
            if name is not None:
                if name not in views:
                    views[name] = mesh.view(placed[name], sizes[name])
                at = [p for p in (touch_point(c["tips"], H, views[name]) for c in close) if p is not None]
                if at:
                    touching[t] = at[0]
                    on_rock = t if on_rock is None else max(on_rock, t)
        if here:
            name, H = matcher.match(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), [one["box"] for one in here])
            if name is not None:
                # someone all in view, that is: a head talking in front of the boulder isn't on it (nor are their
                # holds anyone's, later: betagoes.CLOSE), and talk goes on for minutes
                if any((betagoes.body_px(one["kp"], one["sc"]) or float("inf")) <= betagoes.CLOSE * max(im.shape[:2]) for one in here):
                    on_rock = t if on_rock is None else max(on_rock, t)
                if name not in views:
                    views[name] = mesh.view(placed[name], sizes[name])
            for one in here:
                on = limb_points(one["kp"], one["sc"])
                one.update(t=t, ref=name, H=H, points={limb: None for limb in LIMBS}, far={},
                           feet=any(on[limb] is not None for limb, (kind, _, _) in LIMBS.items() if kind == "foot"))
                px = bone_scale(one["kp"], one["sc"]) if name is not None else None
                if px:      # pixels a metre at their distance, in the placed frame
                    px *= float(np.sqrt(abs(np.linalg.det(np.asarray(H, float)[:2, :2]))))
                for limb, uv in on.items() if name is not None else ():
                    if uv is not None:
                        X, z = views[name].hit(cv2.perspectiveTransform(np.float32([[uv]]), H)[0][0])
                        one["points"][limb] = X
                        if X is not None and px:
                            one["far"][limb] = float(z) * px / lens(placed[name], sizes[name])[0]
        return here

    for i, (t, path) in enumerate(frames_from(video, tmp, begin, seconds)):
        jobctl.check()
        if i % 10 == 0:
            progress(f"frame {i + 1} of {most}", (min(i, most), most))
        times.append(t)
        everyone.append([])
        if not dozes(t - begin, on_rock - begin if on_rock is not None else None):
            everyone[i] = look(t, path)
            path.unlink()
            continue
        if not dozed or dozed[-1][1] < t - 1.5 / FPS:
            dozed.append([round(t, 2), round(t, 2)])
        dozed[-1][1] = round(t, 2)
        if len(passed) < every - 1:     # passed over, unless the next one looked at shows someone on the rock
            passed.append((i, t, path))
            continue
        # a look: is the rock in the frame at all, and if so, is anyone on it
        if matcher.match(cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2GRAY))[0] is not None:
            tracker.reset()     # so that it looks for people afresh, not where they were when last it looked
            here = look(t, path)
            if on_rock == t:    # someone is: the frames passed over are looked at too, and on closely from here
                dozed[-1][1] = round(passed[0][1] if passed else t, 2)
                for j, tj, pj in passed:
                    everyone[j] = look(tj, pj)
                if dozed[-1][1] <= dozed[-1][0]:
                    dozed.pop()
            everyone[i] = here
        for _, _, pj in passed:
            pj.unlink()
        passed = []
        path.unlink()
    left = None
    if long and long > begin + seconds + 1:
        left = {"at": round(begin + seconds, 2), "why": f"it's looked through for {seconds / 60:g} min at most"}
        log(f"beta: {url}: left at {begin + seconds:.0f} s of {long:.0f}: {left['why']}")
    if video.parent == tmp:
        video.unlink()
    shutil.rmtree(tmp, ignore_errors=True)
    return {"times": times, "everyone": everyone, "sizes": sizes, "views": views, "touching": touching, "close_at": close_at, "looked": looked,
            "shown": shown, "posed": posed, "dozed": dozed, "seconds": seconds, "left": left}


def judge(url: str, times: list[float], everyone: list[list[dict]], mesh: Mesh, placed: dict[str, dict], sizes: dict[str, tuple[int, int]],
          views: dict, metres_per_unit: float | None, log: Log) -> dict:
    """Of everyone seen in a video, who its climber is and which holds they used: all of analyse_video()'s that takes
    neither the video nor a model, so that it can be done again from what was seen (judge_again()).

    Args:
        times: when each frame gone through was.
        everyone: the people in each, as look_through() or from_seen() gives them (changed in place).
        placed, sizes: the video's frames placed in the mesh, their cameras.json entries and sizes, by name.
        views: Mesh.view()s of them already made, by name; those made here are added.

    Returns:
        analyse_video()'s, but for what it says of the look and of hands close up.
    """
    import numpy as np
    used = {}
    min_frames = max(2, int(round(HOLD_SECONDS * FPS)))
    # who the climber is: of everyone followed through it, whoever's hands went furthest over feet that left the ground
    follow(everyone)
    rejoin(everyone)
    away = behind(everyone, metres_per_unit)
    if away:
        log(f"beta: {url}: {len(away)} of those followed were off the rock, in front of it (their hands and feet's points behind them)")
    by_who: dict[int, list[dict]] = {}
    for here in everyone:
        for one in here:
            by_who.setdefault(one["who"], []).append(one)
    up = mesh.ground + (UP_M / metres_per_unit if metres_per_unit else UP * mesh.size)
    score = {who: -1.0 if who in away else climbing(seen, mesh.size, min_frames, up) for who, seen in by_who.items()}
    picked = chosen(everyone, score, {who for who, seen in by_who.items() if footed(seen)}, away, heights(by_who))
    tracks = {limb: [] for limb in LIMBS}
    poses, seen = [], 0
    for t, one in zip(times, picked):
        for limb in LIMBS:
            tracks[limb].append((t, one["points"][limb] if one is not None else None))
        if one is None:
            continue
        seen += 1
        if one["ref"] is not None:
            used[one["ref"]] = used.get(one["ref"], 0) + 1
        poses.append({"t": round(t, 2), "kp": [[round(float(a), 1), round(float(b), 1)] for a, b in one["kp"]],
                      "sc": [round(float(x), 3) for x in one["sc"]], "ref": one["ref"],
                      "H": None if one["H"] is None else [round(float(x), 7) for x in np.asarray(one["H"]).ravel()],
                      "who": one["who"]})
    climbers = sorted(who for who, far in score.items() if far > 0)
    log(f"beta: {url}: {len(by_who)} people followed, {len(climbers)} of them climbing")
    by_t = {p["t"]: p for p in poses}
    found = {limb: contacts(off_body(tr, by_t, limb), still_of(mesh.size, metres_per_unit), min_frames) for limb, tr in tracks.items()}
    centre = centre_track(mesh, placed, sizes, poses, views)
    result = settled(holds(found, HOLD_RADIUS * mesh.size, mesh.ground, GROUND * mesh.size), centre)
    reference = max(used, key=used.get) if used else None
    # each limb's points as they're kept
    rows = {limb: [[round(t, 2), *(round(float(x), 5) for x in p)] for t, p in tr if p is not None] for limb, tr in tracks.items()}
    return {"with_climber": seen, "placed_frames": sum(used.values()), "approximate_lens": any(lens(placed[n], sizes[n])[4] for n in used),
            "reference": reference, "holds": result, "tracks": {limb: in_pieces(tr, mesh.size) for limb, tr in rows.items()},
            "short": {limb: short for limb, tr in rows.items() if (short := short_pieces(tr, mesh.size))},
            "centre": centre, "goes": GOES_VERSION, "who": WHO_VERSION, "behind": BEHIND_VERSION, "people": len(by_who), "climbers": len(climbers), "poses": poses,
            "code": codestamp.of("found")}


def _flat_H(H) -> list[float] | None:
    import numpy as np
    return None if H is None else [round(float(x), 7) for x in np.asarray(H).ravel()]


def seen_record(look: dict) -> dict:
    """What a video's frames showed (look_through()'s), before anyone was chosen, to be kept (SEEN_FILE).

    Returns:
        {version, frames: [[t, ref, H, people]] of every frame gone through, H and ref the placed frame it matched and
        the homography into it, or None, and people each [their keypoints, as x, y, x, y..., those's scores, and {limb:
        [x, y, z, far]} where their hands and feet met the mesh, far as behind() reads it or None]; close: [[t, ref, H,
        hands]] of those with a hand close up (matched by themselves), each hand [its fingertips, its box], as
        close_hands() gives them}.
    """
    frames = []
    for t, here in zip(look["times"], look["everyone"]):
        first = here[0] if here else {}
        frames.append([round(t, 3), first.get("ref"), _flat_H(first.get("H")),
                       [[[round(float(x), 1) for xy in one["kp"] for x in xy], [round(float(x), 3) for x in one["sc"]],
                         {limb: [*(round(float(x), 5) for x in X), round(one["far"][limb], 4) if limb in one["far"] else None]
                          for limb, X in one["points"].items() if X is not None}] for one in here]])
    return {"version": SEEN_VERSION, "frames": frames, "close": look["shown"]}


def from_seen(record: dict) -> tuple[list[float], list[list[dict]]]:
    """A video's frames' times and people as look_through() gave them, from what was kept of them (seen_record())."""
    import numpy as np
    times, everyone = [], []
    for t, ref, H, here in record["frames"]:
        times.append(t)
        everyone.append([])
        for flat, sc, at in here:
            for one in people(np.asarray(flat, float).reshape(1, -1, 2), np.asarray(sc, float)[None]):
                on = limb_points(one["kp"], one["sc"])
                one.update(t=t, ref=ref, H=None if H is None else np.asarray(H, float).reshape(3, 3),
                           points={limb: np.asarray(at[limb][:3], float) if limb in at else None for limb in LIMBS},
                           far={limb: x[3] for limb, x in at.items() if x[3] is not None},
                           feet=any(on[limb] is not None for limb, (kind, _, _) in LIMBS.items() if kind == "foot"))
                everyone[-1].append(one)
    return times, everyone


def load_seen(mesh_dir: Path, tag: str) -> dict | None:
    """What was seen in a video of a mesh (seen_record()), or None if it wasn't kept or can't be read. Its entry in
    beta.json says the fingerprint of the code that looked (looked: codestamp's "looked")."""
    try:
        got = json.loads(gzip.decompress((mesh_dir / SEEN_FILE.format(tag=tag)).read_bytes()))
    except (OSError, ValueError, EOFError):
        return None
    return got if got.get("version") == SEEN_VERSION else None


def save_seen(mesh_dir: Path, tag: str, record: dict) -> None:
    path = mesh_dir / SEEN_FILE.format(tag=tag)
    part = path.with_name(path.name + ".part")
    part.write_bytes(gzip.compress(json.dumps(record, separators=(",", ":")).encode(), 6))
    part.replace(path)


def judge_due(record: dict | None) -> list[str]:
    """The videos (their tags) whose beta was found by older code, but looked at as now's would (codestamp's "looked"):
    judge_again() tells theirs again, with no need for the videos."""
    if not record or record.get("status") == "running":
        return []
    return [v["tag"] for v in record.get("videos") or [] if v.get("status") in ("done", "no holds found") and v.get("looked")
            and codestamp.current("looked", v["looked"]) and not codestamp.current("found", v.get("code"))]


def judge_again(mesh_dir: Path, tags: list[str] | None = None, log: Log = lambda s: None) -> int:
    """A mesh's videos' beta told again, as judge() tells it now, from what was seen in them (SEEN_FILE): neither the
    videos nor a model is needed, for a change to who the climber is, or to what's a contact, a hold or a go. What the
    look itself said (hands close up, how far it went) stays, as does the picture drawn of it. Their holds are to be
    grouped by the mesh's size after (regroup()). A video it can't be done for, as what was seen in it can't be read or
    its mesh is too big for here ever to, is no longer said to be so kept (looked): it's looked at again instead.

    Args:
        tags: which videos: judge_due()'s if not given.

    Returns:
        How many were.

    Raises:
        MemoryError: there's no room for it now.
    """
    import meshclean
    record = load(mesh_dir)
    tags = judge_due(record) if tags is None else tags
    if not record or record.get("status") == "running" or not tags:
        return 0
    V, F, origin = geometry_or_copy(mesh_dir)
    need = len(F) * MESH_BYTES
    never = meshclean.READ_MOST is not None and need > meshclean.READ_MOST
    if not never and (why := meshclean.room(need, len(F))):
        raise MemoryError(f"no room to tell its beta again: {why}")
    made: dict[str, dict | None] = {v["url"]: None for v in record["videos"] if v.get("tag") in tags}
    if not never:
        mesh, found = Mesh(V, F), videos(mesh_dir)
        mesh.size = size_of(mesh_dir, V, origin)
        try:
            mpu = json.loads((mesh_dir / "scale.json").read_text()).get("metres_per_unit")
        except (OSError, ValueError):
            mpu = None
        for v in record["videos"]:
            seen, placed = load_seen(mesh_dir, v["tag"]) if v["url"] in made else None, (found.get(v.get("url")) or {}).get("frames") or {}
            sizes = {n: (c["lens"]["width"], c["lens"]["height"]) for n, c in placed.items() if (c.get("lens") or {}).get("width") and c["lens"].get("height")}
            if seen and {f[1] for f in seen["frames"]} <= {None, *sizes}:
                made[v["url"]] = judge(v["url"], *from_seen(seen), mesh, placed, sizes, {}, mpu, log)
    now = load(mesh_dir)    # as it is now: a search may have started meanwhile
    if not now or now.get("status") == "running":
        return 0
    try:
        poses = json.loads((mesh_dir / POSES_FILE).read_text())
    except (OSError, ValueError):
        poses = {}
    n = 0
    for v in now.get("videos") or []:
        if v.get("url") not in made:
            continue
        if got := made[v["url"]]:
            poses[v["url"]] = got.pop("poses")
            v.pop("grouped", None)
            v.update(got, status="done" if got["holds"] else "no holds found")
            n += 1
        else:
            v.pop("looked", None)
    if n:
        (mesh_dir / POSES_FILE).write_text(json.dumps(poses))
    save(mesh_dir, now)
    return n


def analyse_video(url: str, placed: dict[str, dict], photos: Path, mesh: Mesh, tracker, tmp: Path, log: Log,
                  progress: Callable[..., None] = lambda s, frame=None: None, begin: float = 0.0, seconds: float | None = None,
                  hands=None, metres_per_unit: float | None = None) -> dict:
    """The holds a video's climber used on a mesh.

    The video is looked through from begin for up to `seconds`. Its first LEAST_SECONDS are looked at frame by frame,
    as is the rest while someone is placed on the rock (all of them in view: not a head talking in front of it). Once
    nobody has been for IDLE_SECONDS it's dozed through
    (dozes()): one frame every DOZE_SECONDS is looked at, first for whether it shows the rock at all (a match with a
    placed frame, which is quick), then for people. With someone placed on the rock again it's looked at closely
    from the frames passed over since the last one looked at, so that what a go began on isn't missed.

    Args:
        begin: where in the video to start looking, in seconds (begin_at()).
        seconds: how much of it to look through at most (MAX_SECONDS if not given).
        placed: the video's frames placed in the mesh: their cameras.json entries, by file name.
        hands: the hand model (_hand_model()), for hands close up on the rock (touches); None: none looked for.
        metres_per_unit: the mesh's size, if it's known (behind()).
        photos: where those frames are.
        progress: told how far it is, as text, and with frame: (frames done, of how many).

    Returns:
        {frames, posed, dozed, seconds, left, with_climber, placed_frames, approximate_lens, holds, tracks, centre,
        reference, who, people, climbers, poses, touches, touched}: frames is how many were gone through (looked at or dozed past, FPS
        a second from begin), posed how many of them the pose model looked at, dozed the stretches dozed through
        ([[from, to]], seconds into the video), seconds how much could be looked through, left {at, why} if the video
        goes on past that; tracks are each limb's [t, x, y, z] on the mesh, in pieces (in_pieces()), centre the
        climber's (centre_track()), reference the placed frame most matched, people how many were followed through
        it and climbers how many of them climbed (climbing()), who WHO_VERSION, poses the climber in each frame
        they're found in: {t, kp, sc, ref, H, who}, ref and H None where it matched no placed frame, who the person
        they are of those followed (follow()); touches where a hand close up stayed on the rock ([{t0, t1, p}],
        contacts()), whoever's it was, closeups the shots of them (closeups()), and touched TOUCH_VERSION (without
        hands: none of those).
    """
    look = look_through(url, placed, photos, mesh, tracker, tmp, log, progress, begin, seconds, hands)
    times, dozed = look["times"], look["dozed"]
    log(f"beta: {url}: {len(times)} frames gone through, {look['posed']} looked at, {sum(b - a for a, b in dozed):.0f} s dozed through")
    seen = seen_record(look)        # before judge(), which leaves points out
    result = judge(url, times, look["everyone"], mesh, placed, look["sizes"], look["views"], metres_per_unit, log)
    touches = [{"t0": round(c["t0"], 2), "t1": round(c["t1"], 2), "p": [round(x, 5) for x in c["p"]]}
               for c in contacts([(t, look["touching"].get(t)) for t in times], STILL * mesh.size, max(2, int(round(HOLD_SECONDS * FPS))))]
    if touches:
        log(f"beta: {url}: {len(touches)} touch{'' if len(touches) == 1 else 'es'} of a hand close up on the rock")
    return {"frames": len(times), "posed": look["posed"], "dozed": dozed, "seconds": look["seconds"], "left": look["left"], **result, "seen": seen,
            **({"touches": touches, "closeups": closeups(look["close_at"], touches, look["looked"]), "touched": TOUCH_VERSION} if hands is not None else {})}


def annotate(photo: Path, cam: dict, result: dict, out: Path) -> None:
    """Draw a video's tracks and holds on one of its placed frames."""
    import cv2
    im = cv2.imread(str(photo))
    size = (im.shape[1], im.shape[0])
    for limb, tr in result["tracks"].items():
        colour = (235, 235, 235) if LIMBS[limb][0] == "hand" else (60, 200, 255)
        for piece in tr:
            pts = [project(cam, size, p[1:]) for p in piece]
            for a, b in zip(pts, pts[1:]):
                if a and b:
                    cv2.line(im, tuple(map(int, a)), tuple(map(int, b)), colour, max(1, size[0] // 640), cv2.LINE_AA)
    r = max(8, size[0] // 75)     # open rings, as the viewer draws them
    w = max(2, r // 4)
    for h in result["holds"]:
        uv = None if h.get("off") else project(cam, size, h["p"])
        if uv:
            cv2.circle(im, tuple(map(int, uv)), r, (20, 20, 20), w + 3, cv2.LINE_AA)
            cv2.circle(im, tuple(map(int, uv)), r, COLORS[h["role"]], w, cv2.LINE_AA)
    s = 960 / max(size)
    if s < 1:
        im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out), im, [cv2.IMWRITE_JPEG_QUALITY, 85])


# Halpe26's bones, for drawing a climber: arms, shoulders and hips, legs, feet, head
SKELETON = ((5, 7), (7, 9), (6, 8), (8, 10), (5, 6), (11, 12), (18, 5), (18, 6), (18, 19), (19, 11), (19, 12), (11, 13),
            (13, 15), (12, 14), (14, 16), (15, 20), (15, 22), (15, 24), (16, 21), (16, 23), (16, 25), (17, 0), (0, 18),
            (0, 1), (0, 2), (1, 3), (2, 4))


def frames_seen(mesh_dir: Path, tag: str) -> dict | None:
    """One video's beta as it was found frame by frame, to look at beside the video: for the site's owner, to see where
    finding it goes wrong.

    Args:
        tag: the video's tag in beta.json.

    Returns:
        None if the mesh has no video with that tag; else its beta.json entry (holds, tracks, centre...) with FPS,
        max_seconds (how much of it could be looked through: its seconds, or LOOKED_BEFORE for one found before that
        could be told), KP_MIN, SKELETON and LIMBS, and poses: each frame its climber was found in, {t, kp, sc, ref,
        limbs, holds}, in the frame's pixels (as cut for finding it: at most 720 high). limbs is each hand's and foot's
        point of contact (limb_points()), holds [[id, x, y]] where each hold appears in the frame, through the placed
        frame it matched (ref) and the homography into that, reversed: none where it matched none, or that frame's lens
        size wasn't kept.
    """
    import numpy as np
    record = load(mesh_dir)
    v = next((x for x in (record or {}).get("videos", []) if x.get("tag") == tag), None)
    if v is None:
        return None
    try:
        poses = json.loads((mesh_dir / POSES_FILE).read_text()).get(v["url"]) or []
    except (FileNotFoundError, json.JSONDecodeError):
        poses = []
    try:
        cams = {c["name"]: c for c in json.loads((mesh_dir / "cameras.json").read_text())}
    except (FileNotFoundError, json.JSONDecodeError):
        cams = {}
    holds, out = v.get("holds") or [], []
    for f in poses:
        ref, H = f.get("ref"), f.get("H")
        cam = cams.get(ref) if ref and H else None
        lens_ = (cam or {}).get("lens") or {}
        seen = []
        if lens_.get("width") and lens_.get("height"):
            try:
                Hi = np.linalg.inv(np.asarray(H, float).reshape(3, 3))
            except np.linalg.LinAlgError:
                Hi = None
            for h in holds if Hi is not None else ():
                uv = project(cam, (lens_["width"], lens_["height"]), h["p"])
                if uv is None:
                    continue
                q = Hi @ np.array([uv[0], uv[1], 1.0])
                if q[2] > 1e-12:
                    seen.append([h["id"], round(float(q[0] / q[2]), 1), round(float(q[1] / q[2]), 1)])
        points = limb_points(np.asarray(f["kp"], float), np.asarray(f["sc"], float))
        out.append({"t": f["t"], "kp": f["kp"], "sc": f["sc"], "ref": ref if H else None,
                    "limbs": {k: None if p is None else [round(p[0], 1), round(p[1], 1)] for k, p in points.items()},
                    "holds": seen})
    return {**v, "fps": FPS, "max_seconds": v.get("seconds") or LOOKED_BEFORE, "kp_min": KP_MIN, "skeleton": SKELETON,
            "limbs": {k: kind for k, (kind, _, _) in LIMBS.items()}, "poses": out}


# ------------------------------------------------------------------ a mesh
def videos(mesh_dir: Path) -> dict[str, dict]:
    """A mesh's videos with frames placed in it: {url: {tag, title, uploader, climber, frames: {name: camera}, times: {name:
    seconds into the video, or None}}}. YouTube's, and those uploaded to a project (youtube.UPLOAD_URL)."""
    import provenance
    record = provenance.load(mesh_dir)
    cams = mesh_dir / "cameras.json"
    if not record or not cams.exists():
        return {}
    placed = {c["name"]: c for c in json.loads(cams.read_text())}
    out = {}
    for p in record["photos"]:
        if p.get("url") and p["file"] in placed and (p.get("source") == "youtube" or str(p["url"]).startswith("upload:")):
            v = out.setdefault(p["url"], {"tag": hashlib.sha1(p["url"].encode()).hexdigest()[:8], "title": p.get("title"),
                                           "uploader": p.get("credit"), "climber": p.get("climber"), "frames": {}, "times": {}})
            v["frames"][p["file"]] = placed[p["file"]]
            v["times"][p["file"]] = p.get("t")      # seconds into the video, where its harvest kept them
    return out


def save(mesh_dir: Path, record: dict) -> None:
    tmp = mesh_dir / (FILE + ".tmp")
    tmp.write_text(json.dumps(record))
    tmp.replace(mesh_dir / FILE)


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((mesh_dir / FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


_brief: dict[Path, tuple[tuple[int, int, int], dict | None]] = {}   # brief()'s, by the file's mtime, size and inode
BRIEF_KEYS = ("status", "ahead", "queued", "machine_wait", "again", "finished", "at")


def brief(mesh_dir: Path) -> dict | None:
    """The little of a mesh's record that the server's scans of every mesh want (BRIEF_KEYS, and waiting_videos as a
    tuple), read again only once the file has changed: hundreds of whole records, read and parsed on every scan, held
    the server up for most of a minute (Nov 2026)."""
    f = mesh_dir / FILE
    try:
        st = f.stat()
    except FileNotFoundError:
        _brief.pop(mesh_dir, None)
        return None
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _brief.get(mesh_dir)
    if hit and hit[0] == key:
        return dict(hit[1]) if hit[1] is not None else None
    rec = load(mesh_dir)
    out = None if rec is None else {**{k: rec.get(k) for k in BRIEF_KEYS}, "waiting_videos": tuple(rec.get("waiting_videos") or ())}
    _brief[mesh_dir] = (key, out)
    return dict(out) if out is not None else None


def summary(record: dict | None) -> dict | None:
    """For the list of meshes: how far finding it got, and what it found (listed: the videos with holds, which the
    view's list of them shows; again: how many of its videos are still to be looked at again)."""
    if not record:
        return None
    return {"status": record["status"], "progress": record.get("progress"), "at": record.get("at"), "note": record.get("note"),
            "waiting": record.get("waiting"), "videos": len(record["videos"]), "holds": sum(len(v.get("holds") or []) for v in record["videos"]),
            "listed": sum(1 for v in record["videos"] if v.get("holds")),
            "waiting_videos": len(record.get("waiting_videos") or []), "again": len(record.get("again") or [])}


def carry_on(mesh_dir: Path) -> None:
    """Queue again a search that a restart stopped, as finding beta carries on after one."""
    record = load(mesh_dir)
    if record and record["status"] == "running":
        record.update(status="queued", progress=None, at=None, resume=True)
        save(mesh_dir, record)


def progress_at(done: int, videos: int, frame: tuple[int, int] | None, started: float, frac0: float) -> dict:
    """How far a search is, for the page's bar: {done_videos, videos, frame, frames, frac, started, frac0}, frac0 being
    where it started (videos done before a restart), so the time left is from its pace since."""
    i, n = frame or (0, 0)
    frac = (done + (i / n if n else 0.0)) / videos if videos else 1.0
    return {"done_videos": done, "videos": videos, "frame": i, "frames": n, "frac": round(min(frac, 1.0), 4),
            "started": started, "frac0": round(frac0, 4)}


def old_look(v: dict) -> bool:
    """Whether a video's beta was found as videos were looked at before (not WHO_VERSION: 1, the climber chosen without
    their feet or hands close up; none, the largest person followed through its first 300 s), so that looking at it
    again may find otherwise; not one whose video couldn't be looked at again
    (again_failed), which stays as it is. Or one found before behind() whose climber had points behind them, as
    mark_behind() marks them."""
    return v.get("status") in ("done", "no holds found") and (v.get("who") != WHO_VERSION or v.get("behind") == AGAIN) \
        and not v.get("again_failed")


def behind_points(frames: list[dict], tracks: dict, cams: dict[str, dict], metres_per_unit: float | None = None) -> int:
    """Of a video's climber's points on the mesh, as found before behind() was, the most frames in a row of one hand
    or foot it would leave out (as long as a hold takes, and it changes the holds): from beta_poses.json's frames ({t,
    kp, sc, ref, H}), the video's tracks (beta.json's, by limb, in pieces of [t, x, y, z]) and the placed frames'
    cameras (cameras.json's, by name). With no ray cast, so that it's quick: each point's depth is from where it is."""
    import numpy as np
    at = {(limb, round(float(p[0]), 2)): p[1:] for limb, pieces in (tracks or {}).items() for piece in pieces for p in piece}
    qs = []
    for f in frames or []:
        cam, H = cams.get(f.get("ref")), f.get("H")
        L = (cam or {}).get("lens")
        px = bone_scale(f["kp"], f["sc"]) if cam and H and L and L.get("width") else None
        if not px:
            continue
        px *= float(np.sqrt(abs(np.linalg.det(np.asarray(H, float).reshape(3, 3)[:2, :2]))))
        fx = lens(cam, (L["width"], L["height"]))[0]
        for limb in LIMBS:
            X = at.get((limb, round(float(f["t"]), 2)))
            if X is not None:
                qs.append((limb, float(f["t"]), depth(cam, X) * px / fx))
    ref = float(np.percentile([q for *_, q in qs], BEHIND_AT)) if len(qs) >= BEHIND_LEAST else None
    most, run = 0, {}
    for limb, t, q in sorted(qs, key=lambda x: x[1]):
        if ref and q > BEHIND * ref or metres_per_unit and q * metres_per_unit > BEHIND_M:
            was, n = run.get(limb, (None, 0))
            run[limb] = (t, n + 1 if was is not None and t - was <= 1.01 / FPS else 1)
            most = max(most, run[limb][1])
        else:
            run.pop(limb, None)
    return most


def behind_todo(record: dict) -> list[dict]:
    """A record's videos mark_behind() has yet to mark."""
    return [v for v in record.get("videos") or [] if v.get("status") in ("done", "no holds found") and v.get("who") == WHO_VERSION
            and not v.get("behind")]


def mark_behind(mesh_dir: Path, record: dict) -> int:
    """Mark each of a mesh's videos found before behind() was, in the record given (not saved): those whose holds it
    would change (behind_points() BEHIND_SOME or more, or whose frames weren't kept, so there's no telling) AGAIN, to be
    looked at again (old_look()), and the rest as if looked at with it. Those with hands close up placed before
    TOUCH_VERSION 3 (the thumb in every touch's point, Dec 5, 2026) are marked AGAIN too. Returns how many were marked
    AGAIN."""
    todo = behind_todo(record)
    if not todo:
        return 0
    try:
        poses = json.loads((mesh_dir / POSES_FILE).read_text())
        cams = {c["name"]: c for c in json.loads((mesh_dir / "cameras.json").read_text())}
    except (OSError, ValueError):
        return 0
    try:
        mpu = json.loads((mesh_dir / "scale.json").read_text()).get("metres_per_unit")
    except (OSError, ValueError):
        mpu = None
    n = 0
    for v in todo:
        frames = poses.get(v["url"])
        old_touch = bool(v.get("touches")) and (v.get("touched") or 0) < TOUCH_VERSION
        v["behind"] = BEHIND_VERSION if frames and not old_touch and behind_points(frames, v.get("tracks"), cams, mpu) < BEHIND_SOME \
            else AGAIN
        n += v["behind"] == AGAIN
    return n


def find(mesh_dir: Path, photos: Path, log: Log, report: Callable[[str, dict], None] | None = None, seconds: float | None = None) -> dict:
    """Find the beta in each of a mesh's videos, saving beta.json as it goes, so the page can follow it.
    Videos already done by a search that YouTube's refusal or a restart stopped partway aren't done again. Those here
    already go first, and where videos can't be fetched here now (left to volunteers, or YouTube refusing), the rest are
    left until they come: each video's beta is found as soon as it's here, so that it can be offloaded, rather than
    once all of its mesh's are.

    Videos the record lists to look at again (again: their urls, with resume) are done again though they're done: each
    keeps the beta it has until what's found now replaces it, and for good if looking at it again fails (its entry's
    again_failed says why). One not here is waited for like any other.

    Args:
        report: also told how far it is, as the record's progress (text) and at (progress_at()).
        seconds: how much of each video to look through at most (MAX_SECONDS if not given): the admin page's.

    Returns:
        The record saved.

    Raises:
        youtube.Refused: some of its videos aren't here and can't be fetched now; beta.json says "queued", with the
            videos done so far and those it waits for (waiting_videos).
    """
    from climbs import youtube
    found = videos(mesh_dir)
    before = load(mesh_dir) or {}
    kept = [v for v in before.get("videos", []) if before.get("resume") and v["url"] in found and v["status"] in ("done", "no holds found")]
    again = {u for u in before.get("again") or [] if before.get("resume") and u in {v["url"] for v in kept}}
    record = {"status": "running", "started": time.time(), "videos": kept, "progress": None, "at": None, **({"again": sorted(again)} if again else {})}
    if not found:
        record.update(status="done", note="none of its photos are frames of videos, or where they were placed wasn't kept")
        save(mesh_dir, record)
        return record
    save(mesh_dir, record)
    mesh = Mesh.load(mesh_dir)
    try:
        mpu = json.loads((mesh_dir / "scale.json").read_text()).get("metres_per_unit")
    except (OSError, ValueError):
        mpu = None
    tracker = _pose_model(log)
    try:
        hands = _hand_model(log)
    except Exception as e:  # noqa: BLE001 - beta is found without hands close up, as before
        log(f"beta: no hand model: {type(e).__name__}: {e}")
        hands = None
    try:
        poses = {u: p for u, p in json.loads((mesh_dir / POSES_FILE).read_text()).items() if u in {v["url"] for v in kept}}
    except (FileNotFoundError, json.JSONDecodeError):
        poses = {}
    fetchable = youtube.via != "volunteers" and not youtube.refused()
    missing = []
    first = len(kept) - len(again)      # done before this, and staying as they are
    for url, v in sorted(found.items(), key=lambda uv: youtube.cached(uv[0]) is None):     # those here first
        if url in {k["url"] for k in kept} and url not in again:
            continue
        entry = {"url": url, "tag": v["tag"], "title": v["title"], "uploader": v["uploader"], "climber": v.get("climber"), "placed": len(v["frames"])}
        if youtube.UPLOAD_URL.fullmatch(url) and youtube.cached(url) is None:     # uploaded, and its project's gone since
            if url in again:    # it keeps the beta it has
                again.discard(url)
                next(x for x in record["videos"] if x["url"] == url)["again_failed"] = "the uploaded video is no longer kept"
                record["again"] = sorted(again)
                if not again:
                    record.pop("again")
            else:
                record["videos"].append({**entry, "status": "failed: the uploaded video is no longer kept"})
            save(mesh_dir, record)
            continue
        if (not fetchable or url in again) and youtube.cached(url) is None:    # one looked at again comes from the backup, never YouTube
            missing.append(url)
            continue

        def progress(s, frame=None):
            done = len(record["videos"]) - len(again)
            record["progress"] = f"video {done + 1} of {len(found)}: {s}"
            record["at"] = progress_at(done, len(found), frame, record["started"], first / len(found))
            save(mesh_dir, record)
            if report:
                report(record["progress"], record["at"])
        progress("downloading")
        try:
            here = youtube.cached(url)     # how long it is says where one too long to look through is looked at from
            entry["begin"] = begin_at((v.get("times") or {}).values(), seconds or MAX_SECONDS, video_seconds(here) if here else None)
            result = analyse_video(url, v["frames"], photos, mesh, tracker, mesh_dir / "beta_tmp", log, progress, begin=entry["begin"],
                                   seconds=seconds, hands=hands, metres_per_unit=mpu)
            if seen := result.pop("seen", None):
                save_seen(mesh_dir, v["tag"], seen)
                entry["looked"] = codestamp.also("looked")
            poses[url] = result.pop("poses")
            (mesh_dir / POSES_FILE).write_text(json.dumps(poses))
            entry.update(result, status="done" if result["holds"] else "no holds found")
            if result["reference"]:
                annotate(photos / result["reference"], v["frames"][result["reference"]], result, mesh_dir / f"beta_{v['tag']}.jpg")
                entry["image"] = f"beta_{v['tag']}.jpg"
            log(f"beta: {url}: {len(result['holds'])} holds, climber in {result['with_climber']} of {result['frames']} frames, "
                f"{result['placed_frames']} placed")
        except youtube.Refused as e:
            log(f"beta: {e}: waiting")
            record.update(status="queued", progress=None, at=None, waiting=e.state["until"], resume=True)
            save(mesh_dir, record)
            raise
        except Exception as e:
            entry.update(status=f"failed: {type(e).__name__}: {e}")
            log(f"beta: {url} failed: {e}")
        finally:
            shutil.rmtree(mesh_dir / "beta_tmp", ignore_errors=True)
        if url in again:        # looked at again: what's found now in place of what it had, which a failure leaves as it was
            again.discard(url)
            record["again"] = sorted(again)
            if entry["status"].startswith("failed"):
                next(x for x in record["videos"] if x["url"] == url)["again_failed"] = entry["status"]
            else:
                record["videos"] = [x for x in record["videos"] if x["url"] != url] + [entry]
            if not again:
                record.pop("again")
        else:
            record["videos"].append(entry)
        save(mesh_dir, record)
    if missing:     # the rest, once they're here
        state = {"since": time.time(), "until": time.time() + 3600, "level": 0, "volunteers": True,
                 "error": f"{len(missing)} of its videos aren't here yet"}
        log(f"beta: {len(record['videos'])} video(s) done; waiting for {len(missing)} not here yet")
        record.update(status="queued", progress=None, at=None, resume=True, waiting_videos=missing, waiting=state["until"])
        save(mesh_dir, record)
        raise youtube.Refused(state)
    record.update(status="done", progress=None, at=None, finished=time.time())
    save(mesh_dir, record)
    return record


# ---------------------------------------------------------------------------------------------- sets of beta, by hand
# A mesh has any number of sets of beta made by hand: each a name, perhaps the climb it's for, and its holds in order
# (a point on the mesh, in its coordinates, and a role). A new one starts blank, or as a copy of another set or of what
# a video's climber was found to use. They're kept together in SETS_FILE. Before there were sets a mesh had one lot of
# hand-marked holds (HOLDS_FILE): that reads as its first set, and becomes one in SETS_FILE when anything is changed.
SETS_FILE = "betasets.json"
EDITS_FILE = "beta_edits.json"
EDIT_NAME_MAX = 60


def load_edits(mesh_dir: Path) -> dict[str, dict]:
    """Editors' changes to a mesh's beta from videos: {video tag: {name?, hidden?, merged? | into? (merge_videos()), undo? (undo_merge()), holds?: {key: {role} | {drop} |
    {keep}, with p, where the hold is, and near, how far from there one counts as it}}}. A hold is told by where it is
    (edited_holds()), as its id is only its place in the list, which finding beta again changes; grouping its holds
    again moves them, and their changes with them (keep_edits())."""
    try:
        got = json.loads((mesh_dir / EDITS_FILE).read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def put_edit(mesh_dir: Path, tag: str, entry: dict | None) -> dict | None:
    """Make a video's edits entry (None or empty: none), as it is; returns it."""
    edits = load_edits(mesh_dir)
    if entry:
        edits[tag] = entry
    else:
        edits.pop(tag, None)
    _put_edits(mesh_dir, edits)
    return edits.get(tag)


def merged_with(edits: dict[str, dict], tag: str) -> list[str]:
    """The videos merged with one (merge_videos()), itself first if it's the one they're under; [tag] if none."""
    head = (edits.get(tag) or {}).get("into") or tag
    return [head] + [t for t in (edits.get(head) or {}).get("merged") or [] if t != head]


def _put_edits(mesh_dir: Path, edits: dict[str, dict]) -> None:
    tmp = mesh_dir / (EDITS_FILE + ".partial")
    tmp.write_text(json.dumps(edits))
    tmp.replace(mesh_dir / EDITS_FILE)


def merge_videos(mesh_dir: Path, tags: list[str], name: str | None = None, by: str | None = None) -> dict[str, dict | None]:
    """Show several videos as one in the lists of beta (one climber's clips, say): the first of them in the mesh's beta
    is the one the rest are under (its edits entry's merged), each of the rest's entry saying which (into). Any already
    merged with one of them come too. name: given to them all, as a rename would (none: each keeps its own). Returns
    the edits entries changed, {tag: entry}.

    Raises:
        ValueError: a tag not in the mesh's beta, or fewer than two videos.
    """
    order = [v.get("tag") for v in (load(mesh_dir) or {}).get("videos") or []]
    edits = load_edits(mesh_dir)
    if any(t not in order for t in tags):
        raise ValueError("there's no such video in this mesh's beta")
    every = {m for t in tags for m in merged_with(edits, t) if m in order}
    if len(every) < 2:
        raise ValueError("pick two videos or more to merge")
    every = sorted(every, key=order.index)
    name = " ".join(str(name or "").split())[:EDIT_NAME_MAX] or None
    out = {}
    for t in every:
        entry = {k: v for k, v in (edits.get(t) or {}).items() if k not in MERGE_KEYS}
        if name:
            entry["name"] = name
        entry.update({"merged": every[1:]} if t == every[0] else {"into": every[0]}, by=by, at=time.time())
        edits[t] = out[t] = _undoable(entry, edits.get(t), every)
    _put_edits(mesh_dir, edits)
    return out


def split_videos(mesh_dir: Path, tag: str, by: str | None = None) -> dict[str, dict | None]:
    """Show videos merged (merge_videos()) one by one again, each keeping the name it has: those merged with tag.
    Returns the edits entries changed, {tag: entry}: each kept, if only for undo_merge()."""
    edits = load_edits(mesh_dir)
    every = merged_with(edits, tag)
    if len(every) < 2:
        return {}
    out = {}
    for t in every:
        entry = {k: v for k, v in (edits.get(t) or {}).items() if k not in MERGE_KEYS and k not in ("by", "at") and v}
        edits[t] = out[t] = _undoable({**entry, "by": by, "at": time.time()}, edits.get(t), every)
    _put_edits(mesh_dir, edits)
    return out


MERGE_KEYS = ("into", "merged", "undo")
UNDO_MOST = 10


def _undoable(entry: dict, before: dict | None, tags: list[str]) -> dict:
    """entry, as a merge or split of tags makes it from before, with what undo_merge() needs to make it so again."""
    was = {k: v for k, v in (before or {}).items() if k in MERGE_KEYS + ("name",)}
    deep, depth = was, 1
    while deep.get("undo"):         # those before it, to take back in turn: the last UNDO_MOST
        if depth >= UNDO_MOST:
            deep.pop("undo")
            break
        deep["undo"] = {**deep["undo"], "was": dict(deep["undo"]["was"])}
        deep, depth = deep["undo"]["was"], depth + 1
    return {**entry, "undo": {"tags": tags, "was": was, "name": entry.get("name")}}


def undo_merge(mesh_dir: Path, tag: str, by: str | None = None) -> dict[str, dict | None]:
    """Take back the last merge or split (merge_videos(), split_videos()) of the videos tag was in: each as merged, and
    named, as before it, keeping its other edits since (a name given since, too). Returns the edits entries changed,
    {tag: entry or None}.

    Raises:
        ValueError: none to take back, or one of those videos merged or split again since.
    """
    edits = load_edits(mesh_dir)
    tags = ((edits.get(tag) or {}).get("undo") or {}).get("tags") or []
    if not tags or any(((edits.get(t) or {}).get("undo") or {}).get("tags") != tags for t in tags):
        raise ValueError("there's no merge or split of these videos to take back: merged or split again since?")
    out = {}
    for t in tags:
        e = edits[t]
        entry = {k: v for k, v in e.items() if k not in MERGE_KEYS + ("by", "at")}
        if e.get("name") == e["undo"].get("name"):
            entry.pop("name", None)
            entry.update({k: v for k, v in e["undo"]["was"].items() if k == "name"})
        entry.update({k: v for k, v in e["undo"]["was"].items() if k != "name"})
        entry = {k: v for k, v in entry.items() if v}
        if entry:
            edits[t] = out[t] = {**entry, "by": by, "at": time.time()}
        else:
            edits.pop(t, None)
            out[t] = None
    _put_edits(mesh_dir, edits)
    return out


def edited_holds(holds: list[dict], changes: dict[str, dict]) -> dict[str, str]:
    """Which of a video's holds each change editors made (load_edits()'s holds) is to, {hold id: the change's key}: the
    nearest hold within its reach, each hold and change used once, the nearest pairs first."""
    pairs, out, used = [], {}, set()
    for key, c in changes.items():
        for h in holds:
            if c.get("p"):
                far = math.dist(c["p"], h["p"])
                if far <= c.get("near", 0):
                    pairs.append((far, str(h.get("id")), key))
            elif key == str(h.get("id")):      # from before where the hold is was kept
                pairs.append((0.0, key, key))
    for _, hid, key in sorted(pairs):
        if hid not in out and key not in used:
            out[hid] = key
            used.add(key)
    return out


def keep_edits(mesh_dir: Path, before: dict) -> int:
    """Editors' changes to holds kept on them once regroup() has grouped a mesh's holds anew, which can leave a hold
    further than a change's near from where it was, or as several holds. A new hold is the one before whose contacts it
    has most of, by their time: a change that no longer reaches its hold, or not all of what it's now in, is moved to
    where that is, one for each (its to, where it's moved to, for the one with most of it alone). The rest are left be.

    Args:
        mesh_dir: the mesh's folder, with its beta grouped anew.
        before: its beta as it was (load()).

    Returns:
        How many changes were moved.
    """
    def shared(a: dict, b: dict) -> float:
        return sum(max(0.0, min(c["t1"], o["t1"]) - max(c["t0"], o["t0"])) for c in a.get("contacts") or []
                   for o in b.get("contacts") or [] if c["limb"] == o["limb"])
    edits, had, n = load_edits(mesh_dir), {v.get("tag"): v.get("holds") or [] for v in before.get("videos") or []}, 0
    for v in (load(mesh_dir) or {}).get("videos") or []:
        changes, old, new = (edits.get(v.get("tag")) or {}).get("holds") or {}, had.get(v.get("tag")) or [], v.get("holds") or []
        if not changes or not old or old == new:
            continue
        was, now, of = edited_holds(old, changes), edited_holds(new, changes), {}
        for h in new:
            most, k = max((shared(o, h), -i) for i, o in enumerate(old))
            key = was.get(str(old[-k].get("id"))) if most > 0 else None
            if key:
                of.setdefault(key, []).append((most, h))
        for key, its in of.items():
            if all(now.get(str(h.get("id"))) == key for _, h in its):
                continue
            c = changes.pop(key)
            for i, (_, h) in enumerate(sorted(its, key=lambda x: -x[0])):
                one = {k: x for k, x in c.items() if not i or k != "to"}
                if one.keys() - {"p", "near"}:
                    changes.setdefault(hold_id(h["p"]), {**one, "p": h["p"], "near": c.get("near", 0)})
            n += 1
    if n:
        _put_edits(mesh_dir, edits)
    return n


def moved_edits(edits: dict[str, dict], move=None, scale: float = 1.0) -> dict[str, dict]:
    """Editors' changes (load_edits()) for another mesh of the same rock, whose coordinates move(p) gives and whose units
    are scale times as many. With no move, as where a hold is there isn't known: names and hidden videos alone."""
    out = {}
    for tag, e in edits.items():
        one = {k: v for k, v in e.items() if k != "holds"}
        holds = {k: {**c, "p": move(c["p"]), "near": c.get("near", 0) * scale, **({"to": move(c["to"])} if c.get("to") else {})}
                 for k, c in (e.get("holds") or {}).items() if c.get("p")} if move else {}
        if holds:
            one["holds"] = holds
        if one.get("name") or one.get("hidden") or one.get("merged") or one.get("into") or holds:
            out[tag] = one
    return out


HOLD_NEAR = 0.04        # a hold is the one an editor changed within this share of the extent of the mesh's holds (HOLD_NEAR_M, if the size is known)
HOLD_NEAR_M = 0.15


def edit_video(mesh_dir: Path, tag: str, changes: dict, by: str | None = None, near: float | None = None) -> dict | None:
    """Change a video's beta as an editor: {name: its name in lists (null: as found), hidden: bool, hold: {id, ...}}.

    A hold's change is any of role (ROLES), type (holdtypes.TYPES; null: as found), to ([x, y, z] in the mesh's units:
    the hold is where an editor clicked on the rock), drop: true (left out) or keep: true (shown though set aside); or
    reset: true (as found). Each merges into what editors said of the hold before: keep, role, type and to go
    together, while drop takes the hold's keep away and any of the rest its drop. Editors' types are the ground truth
    automatic hold sorting is to be measured against.

    Args:
        mesh_dir: the mesh's folder.
        tag: the video's tag.
        changes: as above.
        by: who made the change.
        near: how far from where a hold is, in the mesh's units, one found later counts as it (by default, by
            HOLD_NEAR).

    Returns:
        The video's edits entry, holds keyed by hold_id() of where each was found ({role, type, to, drop, keep, p:
        where found, near}), or None where nothing is changed any more.

    Raises:
        ValueError: no such video, or not such a change.
    """
    record = load(mesh_dir) or {}
    video = next((v for v in record.get("videos") or [] if v.get("tag") == tag), None)
    if video is None:
        raise ValueError("there's no such video in this mesh's beta")
    entry = dict(load_edits(mesh_dir).get(tag) or {})
    holds = dict(entry.get("holds") or {})
    if "name" in changes:
        name = " ".join(str(changes["name"] or "").split())[:EDIT_NAME_MAX]
        entry["name"] = name or None
    if "hidden" in changes:
        entry["hidden"] = bool(changes["hidden"])
    if "hold" in changes:
        one = changes["hold"] if isinstance(changes["hold"], dict) else {}
        hid, all_holds = str(one.get("id")), video.get("holds") or []
        hold = next((h for h in all_holds if str(h.get("id")) == hid), None)
        if hold is None:
            raise ValueError("there's no such hold in that video's beta")
        change = _hold_change(one)
        if near is None:
            at = [h["p"] for v in record["videos"] for h in v.get("holds") or []]
            near = HOLD_NEAR * max(max(p[k] for p in at) - min(p[k] for p in at) for k in range(3))
        was = holds.pop(edited_holds(all_holds, holds).get(hid), None) or {}
        if change is not None:
            c = {k: v for k, v in was.items() if k not in ("p", "near")}
            if change.get("drop"):
                c.pop("keep", None)
            elif change:
                c.pop("drop", None)
            c.update(change)
            c = {k: v for k, v in c.items() if v is not None and v is not False}
            if c:
                holds[hold_id(hold["p"])] = {**c, "p": hold["p"], "near": near}
    entry["holds"] = holds
    entry = {k: v for k, v in entry.items() if v} or None
    if entry:
        entry.update(by=by, at=time.time())
    return put_edit(mesh_dir, tag, entry)


def _hold_change(one: dict) -> dict | None:
    """What a change to a hold (edit_video()'s) sets: None for reset, else its fields (a None: taken away).

    Raises:
        ValueError: not such a change.
    """
    if one.get("reset"):
        return None
    change = {}
    if one.get("drop"):
        change["drop"] = True
    elif one.get("keep"):
        change["keep"] = True
    if "role" in one:
        if one["role"] not in ROLES:
            raise ValueError("a hold's role: " + ", ".join(ROLES))
        change["role"] = one["role"]
    if "type" in one:
        if one["type"] is not None and one["type"] not in holdtypes.TYPES:
            raise ValueError("a hold's type: " + ", ".join(holdtypes.TYPES) + ", or null")
        change["type"] = one["type"]
    if "to" in one:
        to = one["to"]
        if not (isinstance(to, list) and len(to) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                               and math.isfinite(x) for x in to)):
            raise ValueError("where a hold is moved to: [x, y, z]")
        change["to"] = [float(x) for x in to]
    if not change:
        raise ValueError("a hold's change: role (" + ", ".join(ROLES) + "), type, to, drop, keep or reset")
    return change


def apply_edits(record: dict | None, edits: dict[str, dict], editor: bool = False) -> dict | None:
    """A mesh's beta with editors' changes (load_edits()) made to it, in place: a video renamed (label; its name as
    found kept as found_label), hidden (left out, or for an editor marked hidden), its holds left out (for an editor,
    marked dropped and off: before all else) or else kept though set aside (off no more), their roles changed
    (found_role kept, edited), their types said (type; found_type kept where one was, type_edited) and moved (p; where
    found kept as found_p, moved); and
    videos merged (merge_videos()) marked so where both are left: merged, the tags under one, and into, the one a
    video is under."""
    if not record or not edits:
        return record
    kept = []
    for v in record.get("videos") or []:
        e = edits.get(v.get("tag")) or {}
        if e.get("hidden") and not editor:
            continue
        kept.append(v)
        if e.get("name"):
            v["found_label"], v["label"] = v.get("label"), e["name"]
        if e.get("hidden"):
            v["hidden"] = True
        changes = e.get("holds") or {}
        if changes:
            out, which = [], edited_holds(v.get("holds") or [], changes)
            for h in v.get("holds") or []:
                c = changes.get(which.get(str(h.get("id"))))
                if c and c.get("drop"):
                    if not editor:
                        continue
                    h.update(dropped=True, off=True)
                elif c:
                    if c.get("keep"):
                        h.update(off=False, kept=True)
                    if c.get("role"):
                        h.setdefault("found_role", h.get("role"))
                        h["role"], h["edited"] = c["role"], True
                    if c.get("type"):
                        if h.get("type"):
                            h.setdefault("found_type", h["type"])
                        h["type"], h["type_edited"] = c["type"], True
                    if c.get("to"):
                        h.setdefault("found_p", h["p"])
                        h["p"], h["moved"] = list(c["to"]), True
                out.append(h)
            v["holds"] = out
    record["videos"] = kept
    here = {v.get("tag") for v in kept}
    for v in kept:      # merged (merge_videos()): under the one they're merged into, where it's shown too
        e = edits.get(v.get("tag")) or {}
        if e.get("into") in here and v.get("tag") in ((edits.get(e["into"]) or {}).get("merged") or []):
            v["into"] = e["into"]
        elif e.get("merged"):
            merged = [t for t in e["merged"] if t in here and (edits.get(t) or {}).get("into") == v.get("tag")]
            if merged:
                v["merged"] = merged
    return record
SET_NAME_MAX, SET_AUTHOR_MAX, SETS_MOST, SET_HOLDS_MOST = 60, 40, 60, 100
SETS_PER_USER = 10          # sets of beta one account may have on a mesh


# r_m: how far round its point a hold reaches, in metres: the part of the rock a close capture of it is of, and a
# replica of it is made from. Two large hands side by side at most, one by default.
HOLD_R_M, HOLD_R_LEAST, HOLD_R_MOST = 0.075, 0.03, 0.15


def hold_id(p) -> str:
    """What a hold with no id of its own goes by: from where it is, so the same whenever it's read."""
    return hashlib.sha1(",".join(f"{float(x):.4f}" for x in p).encode()).hexdigest()[:8]


def _checked(marked) -> list[dict]:
    """Holds as they're kept: each a point and a role, with an id (kept if it has one: a hold copied into another set,
    or carried to another mesh, is the same hold) and, if given, how far round it reaches (r_m). Raises ValueError
    otherwise."""
    if not isinstance(marked, list) or len(marked) > SET_HOLDS_MOST:
        raise ValueError(f"holds are a list of at most {SET_HOLDS_MOST}")
    out, seen = [], set()
    for h in marked:
        p, role = (h.get("p"), h.get("role")) if isinstance(h, dict) else (None, None)
        if role not in ROLES or not isinstance(p, list) or len(p) != 3 or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in p):
            raise ValueError("each hold needs p: [x, y, z] and a role: " + ", ".join(ROLES))
        hid = h.get("id")
        if not (isinstance(hid, str) and re.fullmatch(r"[0-9a-f]{6,16}", hid)):
            hid = hold_id(p)
        if hid in seen:     # two holds of a set are two holds
            hid = secrets.token_hex(4)
        seen.add(hid)
        one = {"id": hid, "p": [float(x) for x in p], "role": role}
        r = h.get("r_m")
        if isinstance(r, (int, float)) and not isinstance(r, bool):
            one["r_m"] = round(min(max(float(r), HOLD_R_LEAST), HOLD_R_MOST), 4)
        out.append(one)
    return out


def load_sets(mesh_dir: Path) -> list[dict]:
    """A mesh's sets of beta, in the order they were made: [{id, name, climb, author, created, updated, from, holds}]."""
    try:
        sets = json.loads((mesh_dir / SETS_FILE).read_text()).get("sets")
        return [s for s in sets if isinstance(s, dict) and s.get("id")] if isinstance(sets, list) else []
    except (OSError, ValueError, AttributeError):
        pass
    try:    # from before there were sets
        old = json.loads((mesh_dir / HOLDS_FILE).read_text())
        holds = _checked(old.get("holds") or [])
    except (OSError, ValueError, AttributeError):
        return []
    return [{"id": "marked", "name": "Marked holds", "climb": None, "author": None, "created": old.get("updated"), "updated": old.get("updated"),
             "from": None, "holds": holds}] if holds else []


def save_sets(mesh_dir: Path, sets: list[dict]) -> list[dict]:
    tmp = mesh_dir / (SETS_FILE + ".partial")
    tmp.write_text(json.dumps({"sets": sets, "updated": time.time()}))
    tmp.replace(mesh_dir / SETS_FILE)
    return sets


def _text(value, most: int) -> str | None:
    text = " ".join(str(value).split())[:most] if isinstance(value, str) else ""
    return text or None


def visible(sets: list[dict], user: str | None = None, every: bool = False, friends=()) -> list[dict]:
    """The sets someone may see: those shared, their own, those of accounts that share everything with them (friends:
    accounts.sees()), or (the site's owner) every one."""
    return [s for s in sets if every or s.get("shared", True) or (user is not None and s.get("owner") == user) or
            (s.get("owner") is not None and s.get("owner") in friends)]


def vis_of(one: dict, anon: bool = False) -> str:
    """How a set shows (accounts.BETA_VIS): to its owner alone, to everyone anonymously, or under its author's name. A set
    from before sets said whether they're anonymous is as `anon`, its owner's beta_anon."""
    return "private" if not one.get("shared", True) else "anon" if one.get("anon", anon) else "named"


def vis_fields(vis: str) -> dict:
    """A set's shared and anon, for it to show as vis (accounts.BETA_VIS)."""
    return {"shared": vis != "private", "anon": vis == "anon"}


def new_set(mesh_dir: Path, name=None, climb=None, author=None, source: dict | None = None, owner: str | None = None,
            shared: bool = True, found: dict | None = None, names: str = "uploader", anon: bool = False) -> dict:
    """Add a set of beta to a mesh: blank, or a copy of another of its sets ({"set": id}) or of the holds a video's
    climber was found to use ({"video": its url or tag}).

    Args:
        found: the mesh's beta as it's shown (its record, with the holds off their climbs' lines marked off and the
            rest's roles as the lines give them: betalines.shown()), to copy a video's holds as they're seen; else as
            they were found.
        names: what a copy of a video's holds is named "From …" after: video_name()'s.
        anon: whether others see it as anonymous-N, not under its author's name.

    Returns:
        The set made.

    Raises:
        ValueError: there's no such set or video to copy, or the mesh has SETS_MOST sets already, or its owner (an
            account's id; None for the site's own) SETS_PER_USER.
    """
    sets = load_sets(mesh_dir)
    if owner is not None and sum(s.get("owner") == owner for s in sets) >= SETS_PER_USER:
        raise ValueError(f"you have {SETS_PER_USER} sets of beta on this mesh already: delete one first")
    if len(sets) >= SETS_MOST + (SETS_PER_USER if owner is not None else 0):
        raise ValueError(f"this mesh has as many sets of beta as it can hold")
    holds, came, like = [], None, None
    if isinstance(source, dict) and source.get("set"):
        other = next((s for s in sets if s["id"] == source["set"]), None)
        if other is None:
            raise ValueError("there's no such set to copy")
        holds, came, like = [dict(h) for h in other["holds"]], {"set": other["id"]}, f"{other['name']} (copy)"
        climb = climb if climb is not None else other.get("climb")
    elif isinstance(source, dict) and source.get("video"):
        video = next((v for v in (found or load(mesh_dir) or {}).get("videos", []) if source["video"] in (v.get("url"), v.get("tag"))), None)
        if video is None:
            raise ValueError("there's no such video's beta to copy")
        holds = _checked([{"p": h["p"], "role": h.get("role")} for h in video.get("holds") or [] if h.get("role") in ROLES and not h.get("off")])
        came, like = {"video": video.get("url")}, f"From {video_name(video, names) or 'a video'}"
    taken = {s["name"] for s in sets}
    base = _text(name, SET_NAME_MAX) or _text(like, SET_NAME_MAX) or "Beta"
    label, n = base, 1
    while label in taken:       # "Beta", "Beta 2", "Beta 3"
        n += 1
        label = f"{base[:SET_NAME_MAX - 4]} {n}"
    now = time.time()
    made = {"id": secrets.token_hex(4), "name": label, "climb": _text(climb, 80), "author": _text(author, SET_AUTHOR_MAX), "created": now, "updated": now,
            "from": came, "holds": holds[:SET_HOLDS_MOST], "owner": owner, "shared": bool(shared), "anon": bool(anon)}
    save_sets(mesh_dir, sets + [made])
    return made


def video_name(video: dict, names: str = "uploader") -> str | None:
    """What a video's beta is called, by the admin page's beta.names: with names "uploader", an editor's name for it
    (its label), else its climber's where its source said (climbing-history.org), else its uploader's (its YouTube
    channel's); with "title", its title. Each falls back to the others; None if it has none of them."""
    order = ("title", "label", "climber", "uploader") if names == "title" else ("label", "climber", "uploader", "title")
    return next((video[k] for k in order if video.get(k)), None)


CAPTURE_SET_NAME = "Marked on the phone"


HOLDS_SET_NAME = "Holds added to the gym's library"
GYM_SET_NAME = "New to the gym's library"


def capture_set_name(record: dict) -> str:
    """What the set of a capture's holds marked on the phone is called: a gym climb's (its record's "gym", its holds
    found by their colour) after that colour, "Yellow climb (gym)"; one taken to add holds to a gym's library (mode
    "holds"), HOLDS_SET_NAME; else CAPTURE_SET_NAME."""
    if isinstance(record, dict) and record.get("mode") == "holds":
        return HOLDS_SET_NAME
    gym = record.get("gym") if isinstance(record, dict) else None
    name = gym.get("name") if isinstance(gym, dict) else None
    return f"{_text(name, 20).capitalize()} climb (gym)" if isinstance(name, str) and name.strip() else CAPTURE_SET_NAME


def gym_set(mesh_dir: Path, gym: str, holds: list[dict], owner: str | None = None, author: str | None = None) -> dict | None:
    """The set of a gym capture's mesh's holds that its gym's library doesn't know all round (gyms.wanted()),
    GYM_SET_NAME: what a capture of hold closeups on the mesh is then for. It's the server's own, made again each time
    the mesh is looked over: its holds are replaced by those given (each {p, r_m}, a hand; SET_HOLDS_MOST at most, the
    first), whatever anyone changed of them, and it goes when there are none.

    Returns:
        The set, or None if there are no such holds.
    """
    sets = load_sets(mesh_dir)
    one = next((s for s in sets if (s.get("from") or {}).get("gym") == gym), None)
    if not holds:
        if one is not None:
            save_sets(mesh_dir, [s for s in sets if s is not one])
        return None
    now = time.time()
    if one is None:
        taken = {s["name"] for s in sets}
        name = GYM_SET_NAME if GYM_SET_NAME not in taken else f"{GYM_SET_NAME} ({secrets.token_hex(2)})"
        one = {"id": secrets.token_hex(4), "name": name, "climb": None, "author": _text(author, SET_AUTHOR_MAX), "created": now, "from": {"gym": gym},
               "owner": owner, "shared": True}
        sets.append(one)
    one.update(holds=_checked([{"p": [float(x) for x in h["p"]], "role": "hand", "r_m": h.get("r_m")} for h in holds[:SET_HOLDS_MOST]]), updated=now)
    save_sets(mesh_dir, sets)
    return one


def capture_set(mesh_dir: Path, capture: str, holds: list[dict], owner: str | None = None, author: str | None = None,
                name: str = CAPTURE_SET_NAME, vis: str = "named") -> dict:
    """The set of beta of the holds marked on a phone in a capture (its project's id), made the first time it's asked
    for, with each hold a hand until its maker says, showing as vis (its owner's beta_vis). Asked again (a mesh made
    again, or approved later), it's the set made before, as it now is: whatever its owner has changed of it stays.

    Raises:
        ValueError: as new_set().
    """
    one = next((s for s in load_sets(mesh_dir) if (s.get("from") or {}).get("capture") == capture), None)
    if one is not None:
        return one
    made = new_set(mesh_dir, name, author=author, owner=owner, **vis_fields(vis))
    sets = load_sets(mesh_dir)
    one = next(s for s in sets if s["id"] == made["id"])
    one.update({"from": {"capture": capture}, "holds": _checked([{"p": h["p"], "role": h.get("role") or "hand"} for h in holds][:SET_HOLDS_MOST])})
    save_sets(mesh_dir, sets)
    return one


def update_set(mesh_dir: Path, sid: str, changes: dict) -> dict:
    """Change a set's name, climb, author, holds, whether it's shared or whether it's anonymous (those given). Returns it.
    Raises ValueError: no such set, or bad holds."""
    sets = load_sets(mesh_dir)
    one = next((s for s in sets if s["id"] == sid), None)
    if one is None:
        raise ValueError("there's no such set")
    if "holds" in changes:
        one["holds"] = _checked(changes["holds"])
    if "name" in changes:
        one["name"] = _text(changes["name"], SET_NAME_MAX) or one["name"]
    for field in ("shared", "anon"):
        if field in changes:
            one[field] = bool(changes[field])
    for field, most in (("climb", 80), ("author", SET_AUTHOR_MAX)):
        if field in changes:
            one[field] = _text(changes[field], most)
    one["updated"] = time.time()
    save_sets(mesh_dir, sets)
    return one


def delete_set(mesh_dir: Path, sid: str) -> bool:
    sets = load_sets(mesh_dir)
    kept = [s for s in sets if s["id"] != sid]
    if len(kept) == len(sets):
        return False
    save_sets(mesh_dir, kept)
    return True


def load_holds(mesh_dir: Path) -> dict:
    """The holds of a mesh's first set of beta: what "the holds marked by hand" were before there were sets."""
    sets = load_sets(mesh_dir)
    return {"holds": sets[0]["holds"], "updated": sets[0].get("updated")} if sets else {"holds": []}


def save_holds(mesh_dir: Path, marked: list) -> dict:
    """Keep holds marked by hand as a mesh's first set of beta (made if it has none), checking each is a point and a role."""
    holds = _checked(marked)
    sets = load_sets(mesh_dir)
    if sets:
        return {"holds": update_set(mesh_dir, sets[0]["id"], {"holds": holds})["holds"], "updated": time.time()}
    now = time.time()
    save_sets(mesh_dir, [{"id": secrets.token_hex(4), "name": "Marked holds", "climb": None, "author": None, "created": now, "updated": now, "from": None, "holds": holds}])
    return {"holds": holds, "updated": now}
