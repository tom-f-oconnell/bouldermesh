"""Goes at a climb: which of what beta followed through a video was someone climbing it, where each go began, how far
it got and how it ended; and, from every video of a climb together, where the climb starts and where it finishes.

Finding beta (beta.py) follows one person a frame and calls wherever a hand or foot stays still a hold. What it
follows isn't always the climber on the climb: a talking head with the boulder behind, a close-up of a hand on a hold,
a spotter, the whole boulder taken for a person in a wide shot. And one video is rarely one clean ascent: goes that
start partway, goes that end in a fall, an ascent cut together from several shots, the climber lost for half a minute
on the way up. So a video's own first and last holds say little of where its climb starts and finishes. Here:

  1. followed()   each frame's person, and whether they could be a climber on the rock: all of them in the frame,
     at_rock()    and the size the climb's climbers are where their hands and feet meet the rock (not someone nearer
                  the camera: a talking head, a spotter standing out from the wall)
  2. stretches()  the frames run together where the same person is followed without a jump; a stretch ends in a fall
                  (they come down fast, or are next seen below where they were), or with them lost
  3. held()       what each stretch's hands and feet held; forward(): whether hands go on along the climb's line, or
                  else up, which says what "how far along the climb" can be measured by, if anything
     goes()       stretches joined into goes: the next carries a go on if it starts no lower than the go had got to,
                  whatever the camera did meanwhile (a cut to another angle, the climber lost and found); one that
                  starts back down is another go, and so is one after the hands were off every hold a while, on the
                  climber's body (hanging on a rope). A hold touched for a moment before a fall wasn't held
  4. zones()      over every go of every video of the climb: it starts where the most videos' goes begin (one
                  climber's clips merged into one ascent counting once, by their lowest), and finishes at the
                  furthest any got; hand holds far from all the rest (apart()) count for neither
  5. given()      a video's holds by that: a go that began at the climb's start and got to its finish is a send, and
                  a video with one shows that go's holds alone; one with none, the fewest goes that together get as
                  far as any did (covering()). Start holds are only those a go began on at the
                  climb's start; finish holds only those at the climb's finish. Holds touched by nobody on a go are
                  off

How far along a climb a hold is (Along) is by the climb's line (betalines.py) where it has one that its videos' hands
go forward along, else by how high it is. Lengths are in metres, by the mesh's scale where it's known (per_m: the
mesh's units a metre). Nothing here looks at a video or the mesh: only at what beta.py kept (beta.json, and each
frame's person in beta_poses.json), so it's done again whenever any of this changes (VERSION), with no video needed.

What it can't tell, as one person a frame is all that's kept: a spotter or someone watching who is followed in place
of the climber, standing near the rock, is only told from a climber by their feet (feet_went()).
"""
from __future__ import annotations

CLOSE = 1.0             # a person whose limbs make them taller than this share of the frame's longer side isn't all in view:
                        # a close-up (its height until Dec 6, 2026: Big Slamm's climber, stretched across a wide frame, was one)
TALL_M = (1.3, 2.1)     # metres tall a climb's climbers come out at the rock (tall_m()) at least and most: a mesh's scale is that far out
TALL = (0.6, 1.3)       # and a person this many times that isn't one of them: taller, they're nearer the camera than the rock
LOOK = 0.5              # seconds between frames looked at (beta.FPS)
GAP_SECONDS = 1.5       # a person not found for longer than this isn't followed through it
JUMP_M = 1.5            # nor one who is this far from where they were a frame before, on the rock: someone else
GROWN = 1.6             # or this many times the size they were, in the frame
FALL_M = 1.0            # coming down this far within FALL_SECONDS, or next seen this far below within FALL_AFTER seconds
FALL_SECONDS = 1.5      # (and within FALL_NEAR_M of where they were, across), is a fall
FALL_AFTER = 4.0
FALL_NEAR_M = 2.5
SEEN_TALL_M = 1.7       # a go that ends with the climber lost (not carried on by a later stretch) ended in a fall if within
                        # FALL_AFTER they're seen FALL_M lower (dropped()), where they are told from the camera by how tall
                        # they look, taken as this: most falls are lost in a blur, out of view or to a cut, and the
                        # fallen are often off the mesh, on a pad in front of it (Dec 7, 2026: 4-6 of 20 such goes, by eye)
DROP_GROWN = 1.3        # (no bigger in the frame than this many times: someone nearer the camera, a spotter walking in, isn't them;
DROP_SLACK_M = 0.5      # nor anyone lower than falling could take them in the time, with this to spare: a spotter below)
DROP_EYE_M = 0.5        # from placed frames' cameras this near each other (one camera, no cut), the way to them goes down by
DROP_SIGHT = 0.5        # this many of their heights, as seen: their looking smaller (further) along a ray up isn't a drop
OUT_TOP = 0.25          # a person last seen with their hips within this share of the frame's height of its top went out of
                        # it upwards (over the top of the rock, the camera not tilting up): whoever is followed lower after
                        # them is someone else, a spotter below (Dec 7, 2026: so were all 6 of 10 such "falls" of sends looked at,
                        # their hips 0.00-0.10 down the frame when last seen; 36 falls looked at, 0.34 or more)
OUT_SECONDS = 1.0       # (their hips found this long before at most)
HANDS_OFF = 5.0         # seconds with neither hand on a hold end a go ("off"): hanging on the rope, lowered, or stood back
                        # on the ground, which a stretch can follow on through (Dec 6, 2026: Johnny can't lead's goes ran
                        # 2-28 s into hanging)
HELD_SECONDS = 1.5      # a hand's contact shorter than this that ends within LET_GO seconds of a fall wasn't held
LET_GO = 1.5
CHAIN_SECONDS = 90.0    # a stretch carries a go on if it starts within this long of the go's last,
BACK_M = 0.75           # no further back along the climb than this from where the go had got to,
PACE = 0.5              # and no further on than an arm, and this many metres a second since: no one climbs faster
ARM_M = 1.9             # a hand's hold this far from those held just before and after it isn't one: no arms span it
WENT_M = 0.5            # a go gets at least this far along the climb, on two hand holds or more; else it's not a go
PLANTED_M = 0.25        # on a go the feet move at least this far along the climb, and are on the mesh in FEET_ON or more of the
FEET_ON = 0.1           # frames they're found in (where they're found in FEET_SEEN of the go's frames: else there's no telling).
FEET_SEEN = 0.3         # Hands that go up over feet that stay put, or that are on ground the mesh hasn't, are a spotter's
FORWARD = 0.4           # what "how far along a climb" is measured by: its videos' hands get on along it this much more than back (forward())
ZONE_M = 0.75           # goes that begin (or get) within this of each other along the climb begin (get to) the same place
FINISH_SHARE = 0.25     # a finish hold is within ZONE_M of the climb's finish, or this share of the climb's length if less (on
                        # The Falcon, 1.5 m long, a lip hold half way up was one)
FEET_FAR = 1.3          # reaches from its climb's line a hold only feet were on can be (reach_of()): the line is where hands went
SEEN = 0.5              # a hand's or foot's keypoints this sure are in view: less, and it may be hidden, its place guessed
STEADY_SECONDS = 1.0    # a hand or foot on a hold this long, then out of view, is taken as still on it (carried()),
CARRY_SECONDS = 10.0    # for this long at most, and into the next stretch only if it began within CUT_SECONDS (a cut)
CUT_SECONDS = 2.0
FEET_AROUND = 4.0       # a hand's contact within this many seconds of which feet were found in FEET_FOUND of the frames,
FEET_FOUND = 0.5        # and on the rock in none, was by someone standing on the ground (standing())
FLANK_SECONDS = 5.0     # a stretch with no foot on the rock, this far from any that has one, is a lone shot (lone())
APART_M = 3.8           # a few hand holds (APART_MOST) this far from all the rest of a climb's are somewhere else (apart()):
APART_MOST = 2          # a shot of another place, placed on the rock by mistake (Big Slamm's night clip, 5 m off)
AGREE_M = 0.25          # a hold within this of another video's is borne out by it (agreed(), stitches())
BRIEF_SECONDS = 1.0     # a hand still for less than this on a hold (two frames) needs another video to bear it out,
AGREE_LEAST = 5         # where the others held this many holds or more between them (agreed())
VERSION = 10            # raised when any of this would come out differently: every mesh's holds are told again (betalines.key())


class Along:
    """How far along a climb a point is: along a path, and on past either end of it. Past its last point that's by
    how far from it the point is, whichever way (if it's ahead at all): a line often stops short of its climb's top,
    and the way on from there, over a lip and up a slab, isn't the way it was going."""

    def __init__(self, P):
        import numpy as np
        self.P = np.asarray(P, float)
        d = np.linalg.norm(np.diff(self.P, axis=0), axis=1)
        self.S = np.r_[0.0, np.cumsum(d)]
        unit = lambda v: v / max(float(np.linalg.norm(v)), 1e-12)  # noqa: E731
        k = max(1, len(self.P) // 5)     # an end's way: over its last fifth, as its very end wobbles
        self.first, self.last = unit(self.P[k] - self.P[0]), unit(self.P[-1] - self.P[-1 - k])

    @classmethod
    def up(cls, points) -> "Along | None":
        """Along straight up through a climb's hand holds, from the lowest to the highest, with no line to go by:
        right for most climbs, and for one that goes sideways it says nothing went anywhere, so nothing is changed.

        Args:
            points: hand holds' places, n x 3, +Y up.
        """
        import numpy as np
        X = np.asarray(points, float)
        if len(X) < 2 or np.ptp(X[:, 1]) < 1e-9:
            return None
        mid = np.median(X, axis=0)
        return cls([[mid[0], X[:, 1].min(), mid[2]], [mid[0], X[:, 1].max(), mid[2]]])

    def _nearest(self, p):
        import numpy as np
        A, B = self.P[:-1], self.P[1:]
        AB = B - A
        t = np.clip(((p - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-18), 0.0, 1.0)
        d = np.linalg.norm(A + t[:, None] * AB - p, axis=1)
        i = int(np.argmin(d))
        return float(self.S[i] + t[i] * (self.S[i + 1] - self.S[i])), float(d[i])

    def at(self, p) -> float:
        """How far along p is: negative before the path's start, more than its length past its end."""
        import numpy as np
        p = np.asarray(p, float)
        s, _ = self._nearest(p)
        if s <= 1e-9:
            return min(0.0, float((p - self.P[0]) @ self.first))
        if s >= self.S[-1] - 1e-9:
            past = p - self.P[-1]
            return float(self.S[-1]) + (float(np.linalg.norm(past)) if past @ self.last > 0 else 0.0)
        return s

    def near(self, p, far: float) -> bool:
        """Whether p is near enough the climb to be on it: within `far` of the path, or past its end and ahead of it
        by no more than the path is long (the way on to the top, where the path stops short)."""
        import numpy as np
        p = np.asarray(p, float)
        s, d = self._nearest(p)
        if d <= far:
            return True
        past = p - self.P[-1]
        return bool(s >= self.S[-1] - 1e-9 and past @ self.last > 0 and d <= max(far, float(self.S[-1])))


# ------------------------------------------------------------------ who was followed
def body_px(kp, sc) -> float | None:
    """A person's height in a frame's pixels, by their limbs: the upper quartile of what each one found says (its
    length over its usual share of height, scale.SEGMENTS), as a limb pointing at the camera says too little. None
    with fewer than three found."""
    import numpy as np
    import beta
    import scale
    said = [float(np.linalg.norm(kp[a] - kp[b])) / share for pairs, share, _ in scale.SEGMENTS.values() for a, b in pairs
            if sc[a] >= beta.KP_MIN and sc[b] >= beta.KP_MIN]
    return float(np.percentile(said, 75)) if len(said) >= 3 else None


def tall_m(cam: dict, H, uv, on, px: float, per_m: float) -> float | None:
    """How tall a person would be, in metres, if they were where they meet the mesh: their height in the frame, by
    how much a pixel there covers in the placed frame's camera (its lens as fitted, and the homography's enlargement
    there) at the depth of the nearest of the points of them cast onto the mesh. A climber's hands and feet are on
    the rock, so that's how far off they are (their middle is cast onto whatever's behind them, which under a roof is
    well behind), and they come out a person's height. Someone in front of the camera with the boulder behind comes
    out several times that. None without the camera's lens or the homography.

    Args:
        cam: the placed frame's cameras.json entry; H: the homography into it, 9 numbers.
        uv: their centre in the frame; on: where their centre, hands and feet meet the mesh (those that do);
        px: their height in the frame (body_px()).
    """
    import numpy as np
    import beta
    lens = cam.get("lens") or {}
    if not H or not lens.get("width") or not lens.get("height"):
        return None
    H, size = np.asarray(H, float).reshape(3, 3), (lens["width"], lens["height"])

    def into(q):
        w = H @ np.array([q[0], q[1], 1.0])
        return w[:2] / w[2] if abs(w[2]) > 1e-12 else None
    a, b, c = into(uv), into((uv[0] + 1, uv[1])), into((uv[0], uv[1] + 1))
    if a is None or b is None or c is None:
        return None
    rays = [np.array(beta.normalized(cam, size, q)) for q in (a, b, c)]
    spread = float(np.sqrt(abs(np.linalg.det(np.array([rays[1] - rays[0], rays[2] - rays[0]])))))    # of a frame's pixel, at depth 1
    deep = [z for z in (beta.depth(cam, X) for X in on) if z > 0]
    return px * spread * min(deep) / per_m if deep else None


def _sight(cam: dict, H, kp, sc, px: float):
    """A person as the placed frame's camera sees them (their frame mapped into it by H): where the camera is, the
    unit ray from it through their middle (mesh's coordinates), and the angle their height spans. None with no telling."""
    import numpy as np
    import beta
    lens = cam.get("lens") or {}
    if H is None or not lens.get("width") or not lens.get("height"):
        return None
    uv = beta.centre_point(kp, sc)
    if uv is None:
        ok = sc[:17] >= beta.KP_MIN
        if ok.sum() < 3:
            return None
        uv = tuple(kp[:17][ok].mean(axis=0))
    H, size = np.asarray(H, float).reshape(3, 3), (lens["width"], lens["height"])
    w = H @ np.array([uv[0], uv[1], 1.0])
    if abs(w[2]) < 1e-12:
        return None
    eye, d = beta.camera_ray(cam, size, w[:2] / w[2])
    spread = np.sqrt(abs(np.linalg.det(H[:2, :2] - np.outer(w[:2] / w[2], H[2, :2])))) / abs(w[2])   # of a pixel, into the placed frame's
    high = px * spread / beta.lens(cam, size)[0]
    return (eye, d, high) if high > 1e-6 else None


def seen_at(seen: dict, i: int, per_m: float):
    """Where the person of frame i of followed() is (their middle), on the mesh or off it (on a pad in front, in the
    air), which casting onto the mesh can't tell: along the ray to them, as far as someone SEEN_TALL_M tall is who
    looks as tall as they do over that frame and the two either side of it (one alone is noisy). None with no telling."""
    import numpy as np
    if "high" not in seen or np.isnan(seen["high"][i]):
        return None
    high = seen["high"][max(0, i - 1):i + 2]
    return seen["eye"][i] + seen["ray"][i] * SEEN_TALL_M * per_m / float(np.nanmedian(high))


def followed(video: dict, poses: list[dict] | None, cams: dict[str, dict], per_m: float) -> dict:
    """Who a video's beta followed, frame by frame, and whether they could be a climber on the rock.

    Args:
        video: its beta.json entry: centre and tracks, in pieces of [t, x, y, z].
        poses: its beta_poses.json frames ({t, kp, sc, ref, H}), or None if they weren't kept: then every frame with
            the centre on the rock counts, there being nothing to tell by.
        cams: the mesh's placed frames' cameras.json entries, by name.
        per_m: the mesh's units a metre.

    Returns:
        {t, ok, bad, c, centre, px, tall, foot, found, idle, limbs: {limb: n x 3}}, arrays over the frames a person was found in,
        in time order: ok where they could be a climber at the rock (they met the mesh, and aren't bad), bad where
        they're a close-up (CLOSE; at_rock() adds those too tall or short to be at the rock), c their centre on the
        mesh (the middle of their hands and feet on it where the centre wasn't found and two of those were; nan with
        neither; centre is it without that), px their height in the frame and tall in metres at the rock (tall_m();
        nan unknown), foot whether a foot of theirs was found in the frame (limbs has where each hand and foot met
        the mesh, nan where it didn't: a foot found that isn't on the mesh is on the ground in front of it, or in the
        air; found has, by limb, whether it was surely in view: its keypoints SEEN or more sure, or with no pose kept
        for the frame, on the mesh; idle where a hand was on the person's own body, or may have been hidden, beta.on_body():
        hanging on a rope, at the harness, chalking); eye, ray and high the camera's place, the way to their middle
        from it and the angle their height spans (_sight(): nan with no telling), for where they are on the mesh or
        off it (seen_at()); hips how far down the frame their hips were (0 its top, 1 its bottom; nan not found).
    """
    import numpy as np
    import beta
    C = {round(r[0], 2): r[1:] for piece in video.get("centre") or [] for r in piece}
    L = {limb: {round(r[0], 2): r[1:] for piece in tr for r in piece} for limb, tr in (video.get("tracks") or {}).items()}
    times = sorted({round(p["t"], 2) for p in poses}) if poses else sorted(C)
    by_t = {round(p["t"], 2): p for p in poses or []}
    n = len(times)
    out = {"t": np.array(times, float), "ok": np.zeros(n, bool), "bad": np.zeros(n, bool), "c": np.full((n, 3), np.nan),
           "px": np.full(n, np.nan), "tall": np.full(n, np.nan), "limbs": {limb: np.full((n, 3), np.nan) for limb in beta.LIMBS},
           "foot": np.zeros(n, bool), "found": {limb: np.zeros(n, bool) for limb in beta.LIMBS}, "idle": np.zeros(n, bool),
           "eye": np.full((n, 3), np.nan), "ray": np.full((n, 3), np.nan), "high": np.full(n, np.nan), "hips": np.full(n, np.nan)}
    feet = [limb for limb, (kind, _, _) in beta.LIMBS.items() if kind == "foot"]
    for i, t in enumerate(times):
        if t in C:
            out["c"][i] = C[t]
        for limb in beta.LIMBS:
            if t in L.get(limb, ()):
                out["limbs"][limb][i] = L[limb][t]
        p = by_t.get(t)
        if p is None:
            continue
        kp, sc = np.asarray(p["kp"], float), np.asarray(p["sc"], float)
        out["foot"][i] = any(q is not None for limb, q in beta.limb_points(kp, sc).items() if limb in feet)
        for limb, (kind, a, b) in beta.LIMBS.items():     # surely in view: a hidden one's keypoints are guessed, less surely
            out["found"][limb][i] = (min(sc[a], sc[b]) if kind == "hand" else max(sc[a], sc[b])) >= SEEN
        out["idle"][i] = any(beta.on_body(kp, sc, limb) for limb in ("lh", "rh"))
        if min(sc[11], sc[12]) >= beta.KP_MIN:     # Halpe26's hips
            tall = float(((cams.get(p.get("ref")) or {}).get("lens") or {}).get("height") or 720.0)
            out["hips"][i] = (kp[11][1] + kp[12][1]) / 2 / (tall * min(1.0, 720.0 / tall))
        px = body_px(kp, sc)
        if px is None:
            continue
        out["px"][i] = px
        cam = cams.get(p.get("ref")) or {}
        sight = _sight(cam, p.get("H"), kp, sc, px)
        if sight is not None:
            out["eye"][i], out["ray"][i], out["high"][i] = sight
        lens = cam.get("lens") or {}
        high = float(lens.get("height") or 720.0)
        wide = float(lens.get("width") or high)
        if px > CLOSE * max(high, wide) * min(1.0, 720.0 / high):    # beta cuts frames to 720 high at most
            out["bad"][i] = True
            continue
        uv = beta.centre_point(kp, sc)
        on = [C[t]] + [L[limb][t] for limb in beta.LIMBS if t in L.get(limb, ())] if t in C else []
        tall = tall_m(cam, p.get("H"), uv, on, px, per_m) if uv is not None and on and cam else None
        if tall is not None:
            out["tall"][i] = tall
    # where the centre isn't found (the hips or shoulders hidden, as from below at a top-out): the middle of the hands
    # and feet that are, if two or more
    every = np.stack(list(out["limbs"].values()))
    there = ~np.isnan(every[:, :, 0])
    posed = np.array([t in by_t for t in times], bool)
    for k, limb in enumerate(out["limbs"]):       # with no pose kept for a frame, on the mesh is found
        out["found"][limb] |= there[k] & ~posed
    out["centre"] = out["c"].copy()
    lost = np.isnan(out["c"][:, 0]) & (there.sum(axis=0) >= 2)
    out["c"][lost] = (np.where(there[:, :, None], every, 0.0).sum(axis=0) / np.maximum(there.sum(axis=0), 1)[:, None])[lost]
    out["ok"] = ~out["bad"] & ~np.isnan(out["c"][:, 0])
    return out


def at_rock(seen: list[dict]) -> float | None:
    """Mark the frames of a climb's videos whose person isn't at the rock (bad, and so not ok), in place: those who'd be
    under TALL[0] or over TALL[1] times as tall there as the climb's climbers come out. That's the middle, over the
    videos, of each one's lower quartile of how tall its people come out (tall_m()): nobody is behind the rock, so
    the shortest in a video are those at it, and the rest (spotters, people watching, whoever walks past the camera)
    are nearer. It's kept within TALL_M, so that a climb whose only video follows a spotter throughout doesn't take
    the spotter for its climber. Measured against the videos rather than a person's usual height because a mesh's
    scale is itself found from its climbers, and is some way out.

    Args:
        seen: followed() of each of the climb's videos.

    Returns:
        How tall its climbers come out, in metres, or None with no frame measured (then nothing is marked).
    """
    import numpy as np
    low = [float(np.percentile(one["tall"][~np.isnan(one["tall"])], 25)) for one in seen if (~np.isnan(one["tall"])).sum() >= 4]
    if not low:
        return None
    usual = min(max(float(np.median(low)), TALL_M[0]), TALL_M[1])
    for one in seen:
        with np.errstate(invalid="ignore"):
            one["bad"] |= (one["tall"] < TALL[0] * usual) | (one["tall"] > TALL[1] * usual)
        one["ok"] &= ~one["bad"]
    return usual


def _moved(seen: dict, i: int, j: int) -> tuple[float, float, float] | None:
    """How a person moved between frames i and j, by the points found on the mesh in both (their centre, each hand
    and foot): (how far, the middle of what each point moved; how far down, the least any of them came down; how
    far across, the middle again). None with no point in both, or with only one hand or foot: no telling. Points
    are compared each with itself, as the middle of whichever were found jumps when one comes or goes."""
    import numpy as np
    both = [(P[i], P[j]) for P in [seen["centre"], *seen["limbs"].values()] if not (np.isnan(P[i][0]) or np.isnan(P[j][0]))]
    if not both or (len(both) < 2 and (np.isnan(seen["centre"][i][0]) or np.isnan(seen["centre"][j][0]))):
        return None
    d = np.array([b - a for a, b in both])
    return float(np.median(np.linalg.norm(d, axis=1))), float(-d[:, 1].max()), float(np.median(np.hypot(d[:, 0], d[:, 2])))


def out_top(seen: dict, j: int) -> bool:
    """Whether the person followed in frame j went out of the top of the frame next (OUT_TOP): by where their hips
    were last found, within OUT_SECONDS before."""
    import numpy as np
    hips, t = seen.get("hips"), seen["t"]
    if hips is None:
        return False
    found = [k for k in range(j, -1, -1) if t[j] - t[k] <= OUT_SECONDS and not np.isnan(hips[k])]
    return bool(found) and bool(hips[found[0]] <= OUT_TOP)


def dropped(seen: dict, j: int, per_m: float) -> bool:
    """Whether the person followed in frame j, then lost, was seen FALL_M lower within FALL_AFTER seconds, and within
    FALL_NEAR_M across: by their middle on the mesh, or where they're seen (seen_at(); from the same camera, only if
    the way to them went down DROP_SIGHT of their height too, as looking smaller says they're nearer). Up to someone
    too near the camera to be at the rock (bad), or bigger in the frame by DROP_GROWN, or further below than falling
    could take them in the time (DROP_SLACK_M to spare): who's followed then is a spotter. And not if they're seen back
    up there (within a quarter of FALL_M) within twice FALL_AFTER, from the same camera: whoever was lower was someone
    else, standing below; nor if they went out of the top of the frame (out_top()). Their going out of view in a
    blur, or the next shot being a talking head, says nothing."""
    import numpy as np
    t, px, c, bad = seen["t"], seen["px"], seen["centre"], seen["bad"]
    if out_top(seen, j):
        return False
    was = seen_at(seen, j, per_m)

    def one(m):     # seen from the same camera as frame j: no cut between
        return bool(np.linalg.norm(seen["eye"][m] - seen["eye"][j]) <= DROP_EYE_M * per_m)

    def at(m, falling=True):      # (where they were in frame j, where they are in frame m) by each means there is
        out = [(c[j], c[m])] if not (bad[m] or np.isnan(c[j][0]) or np.isnan(c[m][0])) else []
        now = seen_at(seen, m, per_m)
        if was is not None and now is not None:
            down = np.arcsin(seen["ray"][j][1]) - np.arcsin(seen["ray"][m][1])
            if not falling or not one(m) or down >= DROP_SIGHT * seen["high"][j]:
                out.append((was, now))
        return out

    fell = None
    for k in range(j + 1, len(t)):
        if t[k] - t[j] > FALL_AFTER or px[k] > DROP_GROWN * px[j]:
            break
        most = (4.9 * (t[k] - t[j]) ** 2 + DROP_SLACK_M) * per_m      # free fall, g/2 t^2
        pairs = at(k)
        if any(a[1] - b[1] > most for a, b in pairs):
            return False
        if any(a[1] - b[1] >= FALL_M * per_m and np.hypot(*(b - a)[[0, 2]]) <= FALL_NEAR_M * per_m for a, b in pairs):
            fell = k
            break
    if fell is None:
        return False
    return not any(b[1] >= a[1] - FALL_M * per_m / 4 for m in range(fell + 1, len(t)) if t[m] - t[j] <= 2 * FALL_AFTER and one(m)
                   for a, b in at(m, False))


def stretches(seen: dict, per_m: float) -> list[dict]:
    """The stretches of a video one person is followed through.

    Args:
        seen: followed().

    Returns:
        [{t0, t1, ended, frames}], in time order: when each began and ended, the frames of it (indices into seen's
        arrays), and how it ended: "fell" (they came down FALL_M within FALL_SECONDS, or were next seen that far
        below within FALL_AFTER seconds, near where they'd been, and didn't go out of the top of the frame:
        out_top()), "lost" (not found, or someone else was), or "end"
        (the video's last frame looked at); dropped, for one lost, whether they were seen lower soon after (dropped()):
        a fall, if nothing later carries their go on.
    """
    import numpy as np
    t, px = seen["t"], seen["px"]
    ok = np.flatnonzero(seen["ok"])
    out, run = [], []

    def fell(a, b):     # between frames a and b, later
        m = _moved(seen, a, b)
        return m is not None and m[1] >= FALL_M * per_m and m[2] <= FALL_NEAR_M * per_m

    def close(why):
        out.append({"t0": float(t[run[0]]), "t1": float(t[run[-1]]), "ended": why, "frames": [int(i) for i in run],
                    **({"dropped": dropped(seen, run[-1], per_m)} if why == "lost" else {})})

    for i in ok:
        if run:
            j = run[-1]
            wait = t[i] - t[j]
            m = _moved(seen, j, i)
            if any(fell(k, i) for k in run[-4:] if t[i] - t[k] <= FALL_SECONDS) and not out_top(seen, j):
                close("fell")
                run = []
            elif wait > GAP_SECONDS or m is None or m[0] > JUMP_M * per_m * min(max(wait / LOOK, 1.0), 2.0) \
                    or (px[i] > 0 and px[j] > 0 and max(px[i] / px[j], px[j] / px[i]) > GROWN):
                close("fell" if not out_top(seen, j) and any(fell(j, k) for k in ok if t[j] < t[k] <= t[j] + FALL_AFTER) else "lost")
                run = []
        run.append(i)
    if run:
        close("end" if run[-1] == len(t) - 1 else "lost")
    return out


# ------------------------------------------------------------------ goes
def _hand(limb: str) -> bool:
    import beta
    return beta.LIMBS[limb][0] == "hand"


def reach_of(hold: dict, far: float) -> float:
    """How far from its climb's line a hold can be and be the climb's: `far` (betalines.reach()), and FEET_FAR of that
    for one only feet were on. The line is where hands went: at a start reached up for, the feet are a body below."""
    return far * (1.0 if any(_hand(c["limb"]) for c in hold.get("contacts") or []) else FEET_FAR)


def feet_on_rock(seen: dict, ground=None) -> "np.ndarray":
    """Whether, in each frame, a foot was on the rock: found on the mesh, and not on the ground there (ground(), if
    the mesh's ground is known)."""
    import numpy as np
    import beta
    out = np.zeros(len(seen["t"]), bool)
    for limb, (kind, _, _) in beta.LIMBS.items():
        if kind != "foot":
            continue
        P = seen["limbs"][limb]
        on = ~np.isnan(P[:, 0])
        if ground is not None and on.any():
            on[on] = ~np.asarray(ground(P[on]), bool)
        out |= on
    return out


def carried(video: dict, seen: dict, runs: list[dict], per_m: float) -> list[tuple]:
    """Hands and feet taken as still on their holds while out of view: hidden behind an arete or the climber's body,
    or not yet found after a cut to another angle. A limb that was on a hold for STEADY_SECONDS or more, and then
    isn't surely in view (followed()'s found: its keypoints guessed), is on it in each frame after where the climber
    is followed at the rock within an arm of the hold, for up to CARRY_SECONDS: until the limb is in view again
    (anywhere: it's moved, if not to the same hold), the climber is somewhere else, they fell, or the stretch ended
    other than in a cut (the next began more than CUT_SECONDS later).

    Args:
        video: its beta.json entry; seen, runs: followed() and stretches() of it.

    Returns:
        [(t0, t1, limb, hold's index)]: the times each was carried, a piece for each stretch it was carried into.
    """
    import numpy as np
    t, ok, centre = seen["t"], seen["ok"], seen["c"]
    arm = ARM_M * per_m
    which = np.full(len(t), -1)
    for r, run in enumerate(runs):
        which[run["frames"]] = r
    by_limb: dict[str, list] = {}
    for k, h in enumerate(video.get("holds") or []):
        for x in h["contacts"]:
            by_limb.setdefault(x["limb"], []).append((x["t0"], x["t1"], k))
    out = []
    for limb, cs in by_limb.items():
        cs.sort()
        found = seen["found"][limb]
        for c in cs:
            if c[1] - c[0] < STEADY_SECONDS - 1e-6:
                continue
            p = np.asarray(video["holds"][c[2]]["p"], float)
            start = int(np.searchsorted(t, c[1] + 1e-6))
            last = int(np.searchsorted(t, c[1] - 1e-6, side="right")) - 1     # the contact's last frame
            if last < 0:
                continue
            pieces: dict[int, list] = {}
            for i in range(start, len(t)):
                if t[i] > c[1] + CARRY_SECONDS or found[i]:
                    break
                if not ok[i]:
                    continue
                if np.linalg.norm(centre[i] - p) > arm:
                    break
                if which[i] != which[last] and (which[last] < 0 or runs[which[last]]["ended"] == "fell"
                                                or t[i] - runs[which[last]]["t1"] > CUT_SECONDS):
                    break
                pieces.setdefault(int(which[i]), []).append(float(t[i]))
            for r, ts in pieces.items():
                begin = c[1] if r == which[last] else ts[0]
                if ts[-1] > begin:
                    out.append((begin, ts[-1], limb, c[2]))
    return out


def held(video: dict, seen: dict, runs: list[dict], extra: list[tuple] = (), keep=None) -> list[tuple]:
    """What was held in each of a video's stretches.

    Args:
        video: its beta.json entry, for its holds ([{p, contacts: [{limb, t0, t1}]}]).
        seen, runs: followed() and stretches() of it.
        extra: more contacts, as (t0, t1, limb, hold's index): those carried().
        keep: if given, whether a contact (t0, t1, limb, hold's index) of a stretch counts: those that don't are left out.

    Returns:
        [(stretch, hands, feet)], for the stretches with any: each hand's and foot's contacts in it, in time order, as
        (t0, t1, limb, hold's index). A contact is a stretch's if its middle is within a second of it, and isn't
        anyone's if more than half of it was by someone who isn't a climber at the rock (seen's bad).
    """
    t, bad = seen["t"], seen["bad"]
    every = [(x["t0"], x["t1"], x["limb"], k) for k, h in enumerate(video.get("holds") or []) for x in h["contacts"]] + list(extra)
    out = []
    for run in runs:
        mine = []
        for x in every:
            if not run["t0"] - 1.0 <= (x[0] + x[1]) / 2 <= run["t1"] + 1.0:
                continue
            during = (t >= x[0] - 1e-6) & (t <= x[1] + 1e-6)
            if bad[during].sum() * 2 <= during.sum() and (keep is None or keep(run, x)):
                mine.append(x)
        if mine:
            out.append((run, sorted(x for x in mine if _hand(x[2])), sorted(x for x in mine if not _hand(x[2]))))
    return out


def screened(video: dict, seen: dict, runs: list[dict], extra: list[tuple], rock_feet, grounded, per_m: float) -> list[tuple]:
    """held(), without the contacts that aren't climbing: a hand or foot on a hold on the ground (grounded); a hand on
    a hold while its person stood on the ground (standing()); and a hand in a lone shot (lone()).

    Args:
        video, seen, runs: as held() takes them; extra: carried().
        rock_feet: feet_on_rock() of each frame, with the feet carried() on holds too.
        grounded: for each of the video's holds, whether it's on the ground.
    """
    import numpy as np
    footed = [bool(rock_feet[run["frames"]].any()) for run in runs]
    alone = lone(runs, footed)
    keep_hand = {}

    def keep(run, x):
        if grounded[x[3]]:
            return False
        if not _hand(x[2]):
            return True
        if standing(seen, rock_feet, run, x[0], x[1]):
            return False
        return not alone[id(run)] or keep_hand.get(x[3], False)
    if any(alone.values()):      # a lone shot's hand holds count where climbing gets there from both sides
        climbing = held(video, seen, [r for r in runs if not alone[id(r)]], extra,
                        lambda run, x: not grounded[x[3]] and (not _hand(x[2]) or not standing(seen, rock_feet, run, x[0], x[1])))
        P = [np.asarray(video["holds"][x[3]]["p"], float) for _, hs, _ in climbing for x in hs]
        for k, h in enumerate(video.get("holds") or []):
            keep_hand[k] = stitches(np.asarray(h["p"], float), P, per_m)
    return held(video, seen, runs, extra, keep)


def standing(seen: dict, rock_feet, run: dict, t0: float, t1: float) -> bool:
    """Whether a hand's contact from t0 to t1 was by someone standing on the ground: in the stretch's frames within
    FEET_AROUND seconds of it, their feet were found in FEET_FOUND of them or more, and on the rock in none."""
    import numpy as np
    t = seen["t"]
    i = np.asarray(run["frames"])
    i = i[(t[i] >= t0 - FEET_AROUND) & (t[i] <= t1 + FEET_AROUND)]
    if not len(i) or rock_feet[i].any():
        return False
    feet = seen["foot"][i] | np.any([seen["found"][limb][i] for limb in seen["found"] if not _hand(limb)], axis=0)
    return bool(feet.sum() >= FEET_FOUND * len(i))


def lone(runs: list[dict], footed: list[bool]) -> dict[int, bool]:
    """Which stretches are lone shots, by id(): with no foot on the rock in any of their frames (a close-up of a hand on
    a hold), in a video that does show feet on the rock elsewhere, and with no stretch that does within FLANK_SECONDS
    either side. A video that never shows feet on the rock has no telling."""
    if not any(footed):
        return {id(r): False for r in runs}
    out = {}
    for r, run in zip(runs, footed):
        if run:
            out[id(r)] = False
            continue
        out[id(r)] = not any(f and o["t0"] - FLANK_SECONDS <= r["t1"] and r["t0"] <= o["t1"] + FLANK_SECONDS for o, f in zip(runs, footed))
    return out


def stitches(p, P: list, per_m: float) -> bool:
    """Whether a hold held only in lone shots is needed to join up climbing's hand holds P: none of those is within
    AGREE_M of it (else it's one of them), and some are within an arm of it both below and above."""
    import numpy as np
    if not P:
        return False
    Q = np.asarray(P, float)
    d = np.linalg.norm(Q - p, axis=1)
    if d.min() <= AGREE_M * per_m:
        return False
    near = Q[d <= ARM_M * per_m]
    return bool((near[:, 1] < p[1]).any() and (near[:, 1] > p[1]).any())


def agreed(videos: list[dict], parts: dict[str, list], per_m: float) -> dict[str, list]:
    """parts without hand contacts shorter than BRIEF_SECONDS on holds no hand held longer in the video, where the
    climb's other videos say nothing there was held: none of their hands held a hold within AGREE_M of it for BRIEF_SECONDS
    or more, while together they held AGREE_LEAST such holds or more (else there's no telling). A brush past a hold,
    or a hand stopped a moment on the way, is as still for two frames as a hand on a hold."""
    import numpy as np
    sure = {}
    for v in videos:
        sure[v["url"]] = [np.asarray(v["holds"][x[3]]["p"], float) for _, hs, _ in parts[v["url"]] for x in hs if x[1] - x[0] >= BRIEF_SECONDS - 1e-6]
    out = {}
    for v in videos:
        u = v["url"]
        others = [p for w in videos if w["url"] != u for p in sure[w["url"]]]
        if len(others) < AGREE_LEAST:
            out[u] = parts[u]
            continue
        Q = np.asarray(others, float)
        longest: dict[int, float] = {}
        for _, hs, _ in parts[u]:
            for x in hs:
                longest[x[3]] = max(longest.get(x[3], 0.0), x[1] - x[0])
        brief = {k for k, d in longest.items() if d < BRIEF_SECONDS - 1e-6
                 and np.linalg.norm(Q - np.asarray(v["holds"][k]["p"], float), axis=1).min() > AGREE_M * per_m}
        kept = [(run, [x for x in hs if x[3] not in brief], fs) for run, hs, fs in parts[u]]
        out[u] = [one for one in kept if one[1] or one[2]]
    return out


def forward(parts: list[list[tuple]], wheres: list[list[float]]) -> float:
    """How far a climb's videos' hands go on along it, rather than back: of how far each hand got along it in each
    stretch (from its first hold in the stretch to its last), the share that's onward less the share that's back, from
    -1 to 1. Along where a climb really goes it's near 1, a hand ending a stretch further on than it began; along a
    line that's somewhere else, or the wrong way round, or with whoever was followed not climbing, it's near 0 or
    below. Moves gone up and down again within a stretch, as someone working a move or feeling holds does, cancel out
    (until Dec 2, 2026 each move counted, and a climb worked a lot, as a roof often is, wasn't told).

    Args:
        parts: each video's held().
        wheres: for each video, how far along the climb each of its holds is.
    """
    on = back = 0.0
    for video, where in zip(parts, wheres):
        for _, hands, _ in video:
            first: dict[str, int] = {}
            last: dict[str, int] = {}
            for x in hands:
                first.setdefault(x[2], x[3])
                last[x[2]] = x[3]
            for limb, k in first.items():
                d = where[last[limb]] - where[k]
                on, back = on + max(d, 0.0), back + max(-d, 0.0)
    return (on - back) / (on + back) if on + back > 0 else 0.0


def _ladder(hands: list[tuple], places: list, arm: float) -> list[tuple]:
    """A stretch's hand contacts without those a ray past the rock gave, or that someone else's hand did: on a hold
    further than an arm's span from the hand holds held just before and just after it (from the only one, for the
    first or last). places: where each hold is."""
    import numpy as np
    out = []
    for i, x in enumerate(hands):
        before = next((y[3] for y in reversed(hands[:i]) if y[3] != x[3]), None)
        after = next((y[3] for y in hands[i + 1:] if y[3] != x[3]), None)
        beside = [places[k] for k in (before, after) if k is not None]
        if beside and all(np.linalg.norm(np.subtract(places[x[3]], p)) > arm for p in beside):
            continue
        out.append(x)
    return out


def feet_went(seen: dict, along: Along, t0: float, t1: float) -> float | None:
    """How far along a climb someone's feet moved in a stretch of time: between where they were at their least and
    most far along (the 10th and 90th percentiles of each frame's feet found, together), which a climber's do even
    where they trail the hands to the last (under a roof, until the lip). 0 if their feet were found in the frames
    and in under FEET_ON of those were on the mesh: they weren't on the rock at all, but on ground the mesh hasn't,
    in front of it. None if a foot was found in under FEET_SEEN of the frames: no telling.

    Args:
        seen: followed(); along: how far along the climb a point is; t0, t1: the stretch of time.
    """
    import numpy as np
    import beta
    feet = np.stack([seen["limbs"][limb] for limb, (kind, _, _) in beta.LIMBS.items() if kind == "foot"])
    there = ~np.isnan(feet[:, :, 0])
    during = np.flatnonzero(seen["ok"] & (seen["t"] >= t0 - 1.0) & (seen["t"] <= t1 + 1.0))
    found = seen["foot"][during] | there[:, during].any(axis=0)
    if len(during) < 6 or found.sum() < FEET_SEEN * len(during):
        return None
    on = [i for i in during if there[:, i].any()]
    if len(on) < FEET_ON * found.sum():
        return 0.0
    at = [float(np.mean([along.at(feet[k][i]) for k in range(len(feet)) if there[k][i]])) for i in on]
    return float(np.percentile(at, 90) - np.percentile(at, 10))


def hands_seen(seen: dict, t0: float, t1: float) -> bool:
    """Whether a hand was on its person's own body (followed()'s idle) in most of the frames from t0 to t1 where they
    were followed: hanging on the rope, at the harness; not with both out of the frame on holds above it (Johnny can't
    lead, Dec 6, 2026: 58-100% of the frames of hanging, 25% of hands lost over the frame's top)."""
    i = (seen["t"] > t0 + 1e-6) & (seen["t"] < t1 - 1e-6) & seen["ok"]
    return bool(i.any() and seen["idle"][i].mean() >= 0.5)


def goes(parts: list[tuple], where: list[float], places: list, per_m: float, near: list[bool] | None = None, feet_up=None,
         seen_off=None) -> list[dict]:
    """A video's goes at a climb.

    Hand contacts are gone through in time order, stretch by stretch. A stretch carries on the latest go that ended
    with the climber lost (not in a fall) within CHAIN_SECONDS before, if its hands start no further back along the
    climb than BACK_M from where that go's had got to, and no further on than could be climbed since (PACE): the
    camera cut to another angle, or the climber wasn't found for a while, or someone on the ground was followed in
    between. A stretch with only feet on holds (a walk up the slab at the top) carries one on likewise, by its feet,
    an arm lower. A go ends, and another begins, where the hands come back down the climb by more than BACK_M (a
    reset to the start, a downclimb, holds felt from the ground before setting off), measured between the two hands,
    as the lower hand is often further than that below the upper.

    Args:
        parts: held() of the video.
        where: how far along the climb each of its holds is (Along.at()); places: where each is.
        near: for each hold, whether it's near enough the climb to be its (all, if not given).
        feet_up: how far along the climb the feet moved in a stretch of time (t0, t1), or None for no telling
            (feet_went()); not given, nothing is asked of the feet.
        seen_off: whether hands were in view from t0 to t1 (hands_seen()), for a go to end where neither held a hold
            for HANDS_OFF ("off"); not given, they're taken to be.

    Returns:
        [{t0, t1, ended, begin, reach, hands, feet, starts, loose}], in time order, for the goes that went somewhere
        (WENT_M on two hand holds or more, the feet PLANTED_M, where they can be told): begin and reach how far along the climb its first hand hold and the
        furthest it held are (the mesh's units), ended "fell", "lost" or "end" as its last stretch did ("fell" too where it
        was lost and seen lower soon after, dropped(), its holds kept as they were), "down" if
        the hands came back down, or "off" if neither hand held a hold for HANDS_OFF (t1 then the last held), hands and feet its contacts as (t0, t1, limb, hold's index, how far along), starts
        the indices of the holds it began on (its first hand's, and the other's if that was on before the first moved
        off, within an arm of it), and loose the holds only touched for a moment before a fall.
    """
    back, arm = BACK_M * per_m, ARM_M * per_m
    placed = lambda xs: [(*x, where[x[3]]) for x in xs if near is None or near[x[3]]]  # noqa: E731
    made: list[dict] = []     # goes as they're built: {hands, feet, at: each hand's place, got, top, ended, t1}

    def begin(x):
        made.append({"hands": [x], "feet": [], "at": {x[2]: x[4]}, "got": x[4], "top": x[4], "ended": None, "t1": x[1], "held": x[1]})

    def carries_on(run, lead):     # the latest go that a stretch starting with its hands (or feet, an arm up) at lead carries on
        return next((g for g in reversed(made) if g["ended"] == "lost" and 0 <= run["t0"] - g["t1"] <= CHAIN_SECONDS
                     and g["got"] - back <= lead <= g["top"] + arm + PACE * per_m * (run["t0"] - g["t1"])), None)

    for run, hands, feet in parts:
        hands, feet = _ladder(placed(hands), places, arm), placed(feet)
        if not hands:
            on = carries_on(run, max(f[4] for f in feet) + arm) if feet else None
            if on is not None:
                on["feet"] += feet
                on["ended"], on["t1"], on["dropped"] = run["ended"], run["t1"], run.get("dropped", False)
            continue
        on = carries_on(run, max(next(x[4] for x in hands if x[2] == limb) for limb in {x[2] for x in hands}))
        if on is not None:
            made.remove(on)
            made.append(on)     # the go this stretch carries on, last
            on["at"] = {}       # where its hands are now isn't known
            on["held"] = max(on["held"], run["t0"])     # (the time between isn't their hands off)
        carried = on is not None
        here: list[tuple] = []      # the goes this stretch's hands were on, and from when
        for x in hands:
            go = made[-1] if made else None
            if go is not None and go["ended"] is None and x[0] - go["held"] > HANDS_OFF and (seen_off is None or seen_off(go["held"], x[0])):
                go["ended"], go["t1"] = "off", go["held"]
                begin(x)
                here.append((x[0], made[-1]))
                continue
            if go is None or not (carried or go["ended"] is None):
                begin(x)
                here.append((x[0], made[-1]))
                carried = True      # the rest of this stretch is the go just begun, until its hands come back down
                continue
            at = {**go["at"], x[2]: x[4]}
            body = sum(at.values()) / len(at)
            if body < go["got"] - back:
                go["ended"] = "down"
                begin(x)
                here.append((x[0], made[-1]))
                continue
            if not here or here[-1][1] is not go:
                here.append((x[0], go))
            go["hands"].append(x)
            go["at"], go["got"], go["top"], go["ended"] = at, max(go["got"], body), max(go["top"], x[4]), None
            go["held"] = max(go["held"], x[1])
        go = made[-1]
        off = run["t1"] - go["held"] > HANDS_OFF and (seen_off is None or seen_off(go["held"], run["t1"]))
        go["ended"], go["t1"] = ("off", go["held"]) if off else (run["ended"], run["t1"])
        go["dropped"] = not off and run.get("dropped", False)
        # each foot to the go its hands were on when it stepped on (until Dec 4, 2026 all of a stretch's feet went to
        # its last go: a go that came back down kept none, and its footholds were set aside)
        for f in feet:
            on_go = next((g for t, g in reversed(here) if f[0] >= t - 1.0), None)
            if on_go is not None:
                on_go["feet"].append(f)
    out = []
    for go in sorted(made, key=lambda g: g["hands"][0][0]):
        fell = go["t1"] if go["ended"] == "fell" else None
        hands, loose = [], set()
        for x in go["hands"]:
            if fell is not None and x[1] >= fell - LET_GO and x[1] - x[0] < HELD_SECONDS and hands:
                loose.add(x[3])
            else:
                hands.append(x)
        loose -= {x[3] for x in hands}
        first = hands[0]
        other = next((x for x in hands if x[2] != first[2]), None)
        moved = next((x[0] for x in hands if x[2] == first[2] and x[3] != first[3]), None)
        both = other and (moved is None or other[0] <= moved + 1.0) and abs(other[4] - first[4]) <= arm
        starts = {first[3]} | ({other[3]} if both else set())
        ended = "fell" if go["ended"] == "lost" and go.get("dropped") else go["ended"]   # lost, nothing carried it on, and seen lower
        one = {"t0": float(hands[0][0]), "t1": float(max(go["t1"], hands[-1][1])), "ended": ended, "begin": float(first[4]),
               "reach": float(max(x[4] for x in hands)), "hands": hands, "feet": go["feet"], "starts": starts, "loose": loose}
        if len({x[3] for x in hands}) < 2 or one["reach"] - one["begin"] < WENT_M * per_m:
            continue
        up = feet_up(one["t0"], one["t1"]) if feet_up else None
        if up is None or up >= PLANTED_M * per_m:
            out.append(one)
    return out


def way(go: dict, places: list, forward: bool = True) -> list[list[float]]:
    """Where a go's hands went, on the rock: the middle of the holds its hands were on, each time one took a hold.

    A climb's line is laid along these (betalines.lines_of_goes()), not where the climber's middle was cast onto the
    mesh: that's whatever is behind them, which under a roof is the ground, and it goes wherever they walk between
    goes. Their hands are on the climb.

    Args:
        go: one of goes(), for its hands' contacts (and the holds it began on); or {hands} alone, of a stretch.
        places: where each of the video's holds is.
        forward: only where the hands' middle got further along the climb than it had been (by how far along each
            contact is, its fifth value): a line doesn't go back and forth as someone feeling holds does.

    Returns:
        [[t, x, y, z]], in time order: where the hands' middle was from each t. It begins at the middle of the holds
        the go began on.
    """
    import numpy as np
    hands = sorted(go["hands"])
    at, far = {}, {}
    for k in go.get("starts") or ():      # both hands' first holds, where it began with both on
        first = next((x for x in hands if x[3] == k), None)
        if first is not None and first[2] not in at:
            at[first[2]], far[first[2]] = np.asarray(places[k], float), first[4]
    out, got = [], None
    for x in hands:
        at[x[2]], far[x[2]] = np.asarray(places[x[3]], float), x[4]
        mid, body = np.mean(list(at.values()), axis=0), sum(far.values()) / len(far)
        if out and (np.linalg.norm(mid - np.asarray(out[-1][1:])) <= 1e-9 or (forward and body <= got)):
            continue
        out.append([float(x[0]), *(float(c) for c in mid)])
        got = body if got is None else max(got, body)
    return out


def prepare(videos: list[dict], poses: dict[str, list], cams: dict[str, dict], per_m: float, ground=None) -> dict:
    """What climb() first works out of a climb's videos, which doesn't depend on what's measured along: who was
    followed in each and whether they could be a climber at the rock (followed(), at_rock()), and what was held in
    each stretch that was climbing (screened(), with hands and feet out of view carried() on their holds, and brief
    touches the other videos don't bear out left out: agreed()). {seen, parts, raw, every}, by url: for climb() and
    stretch_ways() to share, and to be made once where a climb is told twice (betalines.make()); raw is the holds
    held in its stretches before any was left out, and every those held climbing at any time, in a stretch or not
    (for a video whose goes can't be told: its holds are those).

    Args:
        ground: whether each of some points (n x 3) is on the ground, if the mesh's ground is known (betalines.Ground).
    """
    import numpy as np
    seen = {v["url"]: followed(v, poses.get(v["url"]), cams, per_m) for v in videos}
    at_rock(list(seen.values()))
    parts, raw, every = {}, {}, {}
    for v in videos:
        one = seen[v["url"]]
        runs = stretches(one, per_m)
        raw[v["url"]] = {x[3] for _, hs, fs in held(v, one, runs) for x in hs + fs}
        extra = carried(v, one, runs, per_m)
        rock = feet_on_rock(one, ground)
        for t0, t1, limb, _ in extra:
            if not _hand(limb):
                rock |= (one["t"] >= t0 - 1e-6) & (one["t"] <= t1 + 1e-6)
        holds = v.get("holds") or []
        grounded = np.asarray(ground(np.asarray([h["p"] for h in holds], float)), bool) if ground is not None and holds else np.zeros(len(holds), bool)
        parts[v["url"]] = screened(v, one, runs, extra, rock, grounded, per_m)
        whole = [{"t0": float("-inf"), "t1": float("inf"), "ended": "end", "frames": list(range(len(one["t"])))}]
        every[v["url"]] = {x[3] for _, hs, fs in screened(v, one, whole, extra, rock, grounded, per_m) for x in hs + fs}
    return {"seen": seen, "parts": agreed(videos, parts, per_m), "raw": raw, "every": every}


def stretch_ways(videos: list[dict], prepared: dict, per_m: float) -> dict[str, list]:
    """Where the hands went in each stretch of each video (way()): {url: [way]}, for the stretches with two hand
    holds or more. Before anything says how far along a climb a hold is, these are what a first line is laid along
    (betalines.make()): where hands were on the rock. How far along is, for these, along the way the stretch's holds
    mostly lie, in the direction they were held in over time: someone feeling holds, or going up and down a move,
    doesn't make the way go back and forth."""
    import numpy as np
    arm, out = ARM_M * per_m, {}
    for v in videos:
        places = [h["p"] for h in v.get("holds") or []]
        ways = []
        for _, hs, _ in prepared["parts"][v["url"]]:
            hands = _ladder([(*x, 0.0) for x in hs], places, arm)
            if len({x[3] for x in hands}) < 2:
                continue
            P, t = np.asarray([places[x[3]] for x in hands], float), np.asarray([x[0] for x in hands], float)
            along = (P - P.mean(axis=0)) @ np.linalg.svd(P - P.mean(axis=0), full_matrices=False)[2][0]
            if (t - t.mean()) @ along < 0:
                along = -along
            ways.append(way({"hands": [(*x[:4], float(a)) for x, a in zip(hands, along)]}, places))
        out[v["url"]] = ways
    return out


# ------------------------------------------------------------------ a climb's start and finish
def zones(by_video: dict[str, list[dict]], per_m: float, ascent: dict[str, str] | None = None) -> dict | None:
    """Where a climb starts and finishes, along it, from the goes of all its videos.

    It starts where goes of the most of its videos begin (within ZONE_M of each other), and of places as many videos'
    do, at the lowest: a climb's start is the same whoever climbs it, so one video's go that begins somewhere else
    began partway, or with holds felt from the ground, and doesn't move it. It finishes at the furthest any go of
    any of them got: the highest holds found are its only finish holds, and a go that stops short of them (by more
    than ZONE_M) fell, was cut, or was lost on the way. So one video followed further than the rest, up the slab
    over a lip, leaves the rest without finish holds: missing, which is better than wrong.

    One climber's clips of one ascent (merged by an editor: ascent) are one video here, and only their lowest go says
    where the climb starts: the rest of them began where the climber got back on after a rest on the rope (Johnny
    can't lead's start was 4.4 m up by those, Dec 6, 2026).

    Args:
        by_video: each video's goes().
        ascent: the url of the video each video was merged into, if any.

    Returns:
        {start, finish, videos}, or None with no go: how far along the climb each is, and how many videos had a go.
    """
    import numpy as np
    having = {u: gs for u, gs in by_video.items() if gs}
    if not having:
        return None
    near = ZONE_M * per_m
    lowest: dict[str, tuple] = {}
    for u, gs in having.items():
        k = (ascent or {}).get(u, u)
        for g in gs:
            if k not in lowest or g["begin"] < lowest[k][0]:
                lowest[k] = (g["begin"], k)
    one = {k for k in lowest if any((ascent or {}).get(u) == k for u in having)}     # the ascents of merged clips
    begins = sorted([(g["begin"], u) for u, gs in having.items() if (ascent or {}).get(u, u) not in one for g in gs]
                    + [lowest[k] for k in one])
    most, start = 0, begins[0][0]
    for b, _ in begins:     # lowest first, so of places as many videos begin, the lowest is kept
        by = {u for x, u in begins if abs(x - b) <= near}
        if len(by) > most:
            most, start = len(by), float(np.median([x for x, _ in begins if abs(x - b) <= near]))
    return {"start": start, "finish": max(g["reach"] for gs in having.values() for g in gs), "videos": len(having)}


def began(go: dict, zone: dict, per_m: float) -> bool:
    """Whether a go began at its climb's start (zones())."""
    return abs(go["begin"] - zone["start"]) <= ZONE_M * per_m


def sent(go: dict, zone: dict, per_m: float) -> bool:
    """Whether a go began at its climb's start and got to its finish (zones()), and didn't end in a fall."""
    return began(go, zone, per_m) and go["reach"] >= zone["finish"] - ZONE_M * per_m and go["ended"] != "fell"


def covering(found: list[dict], zone: dict, per_m: float) -> list[dict]:
    """The fewest of a video's goes that together go from its climb's start as far as any of them got: one set of
    holds for a video with no send, rather than every try's. From the go that began at the start (or else the lowest)
    and got furthest, each next is the one that began no further on than the last had got (within ZONE_M) and got
    furthest past it (by more than ZONE_M: else it got to the same place); where none began that low, the one that
    began nearest, leaving a gap rather than the rest of the climb out. Of goes as far, the later: a video's later
    tries are its better ones."""
    near = ZONE_M * per_m
    low = [g for g in found if began(g, zone, per_m)] or [g for g in found if g["begin"] <= min(x["begin"] for x in found) + near]
    chosen = [max(low, key=lambda g: (g["reach"], g["t0"]))] if low else []
    while chosen and chosen[-1]["reach"] < zone["finish"] - near:
        at = chosen[-1]["reach"]
        further = [g for g in found if g["reach"] > at + near]
        if not further:
            break
        on = [g for g in further if g["begin"] <= at + near]
        if not on:      # none from where the last got to: the gap's left, and the next is the one that began nearest it
            on = [g for g in further if g["begin"] <= min(x["begin"] for x in further) + near]
        chosen.append(max(on, key=lambda g: (g["reach"], g["t0"])))
    return sorted(chosen, key=lambda g: g["t0"])


def given(video: dict, found: list[dict], zone: dict | None, per_m: float, level: float = 0.0) -> tuple[list[str], set[int], list[dict], set[int]]:
    """A video's holds' roles, and which are off, by its goes and its climb's start and finish.

    A video with a send shows that go's holds alone: the rest of the video is tries, and whatever else was followed.
    Of several, the last is the one: a video's send comes after its tries, and an earlier go that looks like one is
    more likely made of two tries, the second carried on from where the first got to. With none it shows the holds
    of the fewest goes that together get as far as any did (covering()), not every try's.
    A hold is a start hold if a go shown began on it at the climb's start, a finish hold if it's a hand's furthest
    along on a go shown that got to the climb's finish, and is itself there (within FINISH_SHARE of the climb's length,
    on a short climb; of holds within `level` of a hand's furthest, the last held); else a hand hold, or a foot hold if only feet were on it.

    Args:
        video: its beta.json entry, for its holds.
        found: goes() of it.
        zone: zones() of its climb.
        level: how much nearer than a hand's furthest hold another may be and count as as far.

    Returns:
        (a role for each hold, in order; the indices of those off; its goes as kept: {t0, t1, ended, sent, shown,
        begin, reach, held, last} with begin and reach in metres along the climb, held the holds its hands held and
        last the one they took last (fell from, in a fall); of those off, the indices of the holds held on
        its other goes, the tries: real holds of the climb, not the send's or furthest go's).
    """
    holds = video.get("holds") or []
    near = ZONE_M * per_m
    sends = [g for g in found if zone and sent(g, zone, per_m)]
    best = max(sends, key=lambda g: g["t0"], default=None)
    shown = [best] if best else covering(found, zone, per_m) if zone else found
    starts, finishes, handed, on = set(), set(), set(), set()
    for g in shown:
        handed |= {x[3] for x in g["hands"]}
        on |= handed | {x[3] for x in g["feet"]}
        if zone and began(g, zone, per_m):
            starts |= g["starts"]
        if zone and g["reach"] >= zone["finish"] - near and g["ended"] != "fell":     # a fall from the last move didn't finish
            for limb in {x[2] for x in g["hands"]}:
                mine = [x for x in g["hands"] if x[2] == limb]
                top = max(x[4] for x in mine)
                last = max((x for x in mine if x[4] >= top - level), key=lambda x: x[1])
                if last[4] >= zone["finish"] - min(near, FINISH_SHARE * max(zone["finish"] - zone["start"], 0.0)):
                    finishes.add(last[3])
    finishes -= starts
    roles = ["start" if k in starts else "finish" if k in finishes else "hand" if k in handed else "foot" for k in range(len(holds))]
    kept = [{"t0": round(g["t0"], 2), "t1": round(g["t1"], 2), "ended": g["ended"], "sent": any(g is x for x in sends), "shown": any(g is x for x in shown),
             "begin": round(g["begin"] / per_m, 2), "reach": round(g["reach"] / per_m, 2), "held": sorted({x[3] for x in g["hands"]}),
             "last": max(g["hands"], key=lambda x: (x[0], x[4]))[3]} for g in found]
    tried = {x[3] for g in found if not any(g is x for x in shown) for x in g["hands"] + g["feet"]} - on
    return roles, set(range(len(holds))) - on, kept, tried


def falls(videos: list[dict], kept: dict[str, list[dict]], zone: dict | None, per_m: float) -> list[dict]:
    """How often a climb's climbers fell from each of its hand holds, from its videos' goes (given()'s kept).

    A go fell from the hold its hands took last, if it ended "fell", at the finish too (the last move: someone who
    went out of the top of the frame didn't fall, out_top()). It went on from every other hold it held, and from its
    last too if it got to the finish (within ZONE_M) without falling. A go that ended otherwise short of the finish
    (lost, off, down, end) says nothing of its last hold: about half the falls end "lost" (Dec 7, 2026). Holds of
    different videos within AGREE_M of each other are one.

    Args:
        videos: the climb's videos' beta.json entries (url, holds).
        kept: given()'s kept goes of each, by url.
        zone: zones() of the climb, in the mesh's units (None: nothing is said).

    Returns:
        [{p, fell, went, videos}] for each hold some go fell from or went on from, p its place (the mean of those
        pooled), fell and went how many goes, and videos how many videos they were in.
    """
    import numpy as np
    if not zone:
        return []
    near, top = AGREE_M * per_m, zone["finish"] - ZONE_M * per_m
    groups: list[dict] = []     # {P: places, fell, went, videos}
    for v in videos:
        holds = v.get("holds") or []
        for g in kept.get(v["url"]) or []:
            if not g.get("held"):
                continue
            fell_off, at_top = g["ended"] == "fell", g["sent"] or g["reach"] * per_m >= top
            for k in g["held"]:
                if k == g["last"] and not at_top and not fell_off:
                    continue
                fell = k == g["last"] and fell_off
                p = np.asarray(holds[k]["p"], float)
                one = min(groups, key=lambda x: np.linalg.norm(np.mean(x["P"], axis=0) - p), default=None)
                if one is None or np.linalg.norm(np.mean(one["P"], axis=0) - p) > near:
                    one = {"P": [], "fell": 0, "went": 0, "videos": set()}
                    groups.append(one)
                one["P"].append(p)
                one["fell" if fell else "went"] += 1
                one["videos"].add(v["url"])
    return [{"p": [round(float(x), 5) for x in np.mean(x["P"], axis=0)], "fell": x["fell"], "went": x["went"], "videos": len(x["videos"])}
            for x in groups]


def apart(videos: list[dict], parts: dict[str, list], per_m: float) -> dict[str, set]:
    """The hand holds of a climb's videos that are apart from the rest: groups of APART_MOST or fewer (holds an arm,
    ARM_M, from each other are one group) that are APART_M or more from the biggest group. By url, each video's
    holds' indices."""
    import numpy as np
    held = [(v["url"], x[3]) for v in videos for _, hs, _ in parts[v["url"]] for x in hs]
    held = list(dict.fromkeys(held))
    if len(held) <= APART_MOST:
        return {}
    by_url = {v["url"]: v for v in videos}
    P = np.asarray([by_url[u]["holds"][k]["p"] for u, k in held], float)
    D = np.linalg.norm(P[:, None] - P[None], axis=2)
    group, g = -np.ones(len(P), int), 0
    for i in range(len(P)):
        if group[i] >= 0:
            continue
        todo, group[i] = [i], g
        while todo:
            j = todo.pop()
            for k in np.flatnonzero((D[j] <= ARM_M * per_m) & (group < 0)):
                group[k] = g
                todo.append(int(k))
        g += 1
    sizes = np.bincount(group)
    big = int(np.argmax(sizes))
    out: dict[str, set] = {}
    for k in range(g):
        if k != big and sizes[k] <= APART_MOST and D[np.ix_(group == k, group == big)].min() >= APART_M * per_m:
            for i in np.flatnonzero(group == k):
                out.setdefault(held[i][0], set()).add(held[i][1])
    return out


# ------------------------------------------------------------------ a climb's videos together
def climb(videos: list[dict], poses: dict[str, list], cams: dict[str, dict], per_m: float, line=None, far: float | None = None,
          level: float = 0.0, prepared: dict | None = None, ascent: dict[str, str] | None = None) -> dict | None:
    """Every video of a climb's goes, the climb's start and finish from them, and each video's holds by that.

    How far along the climb a hold is is by the climb's line, if the videos' hands go forward along it (forward(),
    FORWARD); else by how high it is (Along.up()), if they go forward up that; else there's no telling, and nothing
    is said of the climb. A line can be where no climb is, or the wrong way round, and a climb can go sideways.

    Args:
        videos: the climb's videos' beta.json entries (url, holds, centre, tracks).
        poses: beta_poses.json's, by url; a video not in it is taken as followed() takes one without.
        cams: the mesh's placed frames' cameras.json entries, by name.
        per_m: the mesh's units a metre.
        line: the climb's line's points (n x 3), if it has one to go by.
        far: with a line, how far from it a hold can be and be the climb's (betalines.reach()).
        level: as given().
        prepared: prepare() of these videos, if it's been made already.
        ascent: as zones() takes it.

    Returns:
        {zone: zones(), by: "line" or "height", forward, videos: {url: {roles: [role for each hold], off: [hold
        indices], goes: [as given() keeps them], ways: [way() of each of those goes]}}}, or None where there's no
        telling how far along anything is.
    """
    prepared = prepared or prepare(videos, poses, cams, per_m)
    seen, parts = prepared["seen"], prepared["parts"]
    by_url = {v["url"]: v for v in videos}
    ways = []       # what to measure along, best first: (name, Along, each video's holds near it or None)
    if line is not None and len(line) >= 2:
        along = Along(line)
        ways.append(("line", along, {v["url"]: [along.near(h["p"], reach_of(h, far)) for h in v.get("holds") or []] if far else None for v in videos}))
    hands = [v["holds"][x[3]]["p"] for v in videos for _, hs, _ in parts[v["url"]] for x in hs]
    if Along.up(hands) is not None:
        ways.append(("height", Along.up(hands), {v["url"]: None for v in videos}))
    away = apart(videos, parts, per_m)
    for name, along, near in ways:
        near = {u: [(n is None or n[k]) and k not in away.get(u, ()) for k in range(len(by_url[u].get("holds") or []))]
                if (n is not None or away.get(u)) else None for u, n in near.items()}
        where = {v["url"]: [along.at(h["p"]) for h in v.get("holds") or []] for v in videos}
        kept = {u: [(run, [x for x in hs if near[u] is None or near[u][x[3]]], fs) for run, hs, fs in parts[u]] for u in parts}
        went = forward([kept[v["url"]] for v in videos], [where[v["url"]] for v in videos])
        if went < FORWARD:
            continue
        places = {v["url"]: [h["p"] for h in v.get("holds") or []] for v in videos}
        found = {u: goes(parts[u], where[u], places[u], per_m, near[u], lambda t0, t1, u=u: feet_went(seen[u], along, t0, t1),
                         lambda t0, t1, u=u: hands_seen(seen[u], t0, t1)) for u in parts}
        zone = zones(found, per_m, ascent)
        out = {}
        for v in videos:
            roles, off, told, tried = given(v, found[v["url"]], zone, per_m, level)
            out[v["url"]] = {"roles": roles, "off": sorted(off), "tries": sorted(tried), "goes": told,
                             "ways": [way(g, places[v["url"]]) for g in found[v["url"]]]}
        return {"zone": zone and {"start": round(zone["start"] / per_m, 2), "finish": round(zone["finish"] / per_m, 2), "videos": zone["videos"],
                                  "falls": falls(videos, {u: x["goes"] for u, x in out.items()}, zone, per_m)},
                "by": name, "forward": round(went, 2), "videos": out}
    return None
