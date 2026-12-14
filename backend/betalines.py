"""One line for each climb on a mesh, along where the hands of the climbers in its videos went: drawn on the rock with
the climb's name, as a guidebook's topo has them.

A line is where hands went on goes at the climb (betagoes.py), not where the climber's middle was cast onto the mesh,
which is whatever is behind them: under a roof that's the ground below, and between goes it's wherever they walk. In
make():

  1. a first line, before goes can be told: each stretch someone at the rock was followed through gives a run of the
     middle of the two holds their hands were on (hand_runs(), betagoes.stretch_ways()), and of the climb's own
     videos' runs (those of no other climb on the mesh) the one that other videos keep near for longest is the line
     (climb_line()). A video that agrees with nothing isn't used, which is most of what's off: whole videos (another
     climb, frames matched to the wrong side of the rock)
  2. goes are told along that, where the videos' holds bear it out and their hands go forward along it, else by how
     high holds are (by_goes())
  3. the line is laid along the goes (lines_of_goes()): each go's hands' way from the holds it began on to the last
     it held, only where it got further along (betagoes.way()). A send's is the climb, start to finish, and is kept
     whole; else the go others keep near for longest, cut back towards where they agree. A climb nobody had a go at
     in any video has no line; one whose goes can't be told keeps the first
  4. each of the line's points is moved to the middle of where the videos near it went, so that no one video's wobble
     shows, and the line is smoothed along its length; runs are kept to the rock (on_surface())
  5. it's carried on to the last holds its videos' hands reach past its end, and on while they go further, a clip of
     the top half of a highball included (to_the_top())
  6. it's laid on the mesh, on what of it shows: each point moved onto the surface nearest it, with the surface's
     normal there, which the viewer draws it flat against
  7. goes are told again, along the line as it now is: that's what's kept

lines() and runs() still make a line of centre tracks, as they did until Nov 29, 2026, for what gives them those.

Which of a video's holds are its climb's, and which of those its start and finish, is told by its goes at the climb
and every other video's (betagoes.py, by_goes() here): who was climbing, where each go began and how far it got. A
climb's line is what "how far along the climb" is measured along, where its videos' holds bear it out (borne_out())
and their hands go forward along it; else it's how high. A hold further than a reach (REACH_M) from the line isn't
the climb's: it's a ray past the rock's edge, or the climber was somewhere else then (walking in, off the top, on
another climb). Where neither says which way the climb goes, a video keeps its holds as found, but none is a start
or a finish.

A video of two climbs or more on the mesh is still told by the lines alone (holds_by_lines()), there being no telling
whose a go is: a hold beyond a reach of every line that speaks for it is off, and the rest get roles by when each was
held. A line checks itself first: if a third of its own videos' holds are beyond a reach of it (astray()), it and they
disagree, and it says nothing of holds.

A line can also be drawn by hand, in the viewer, as points clicked on the rock from the climb's start to its top
(DRAWN_FILE, {climb id: {p, by, at}}). It then is the climb's line, whatever its videos say and whether it has any,
laid on the mesh between its points like the rest, and it speaks for all its climb's videos' holds.

lines.json  {key, lines: {climb id: {p: [[x, y, z]], n: [[x, y, z]], at, videos, agree, astray}}, holds: {video url:
            {off: [hold id], tries: [hold id], roles: {hold id: role}, goes: [...]}}, zones: {climb id: {start, finish, videos, falls}}}: p the line's points on the mesh (in its coordinates, as
            beta.json's), n the surface's unit normal at each, at the index of the point its name goes by (the one
            furthest from the mesh's other lines), videos how many of the climb's videos had a run, agree how many of
            those the line keeps near (itself included), astray the share of those videos' holds beyond a reach of
            it, and drawn: true for one drawn by hand (videos and agree 0); holds has the videos with a hold off or
            given another role (shown() applies it to a beta record), and for a video told by its goes, those
            (betagoes.given(): {t0, t1, ended, sent, shown, begin, reach, held, last}, held and last hold ids); zones
            is where each climb starts and finishes, in metres along what that's measured by (by: "line", or
            "height" where its videos' hands don't go forward along its line: betagoes.climb()), and how often its
            climbers fell from each hand hold (betagoes.falls(): [{p, fell, went, videos}]); key is what it was made from (key())
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

FILE = "lines.json"
NAMELESS = ""           # the climb a mesh of no climb's videos are told as: their holds are, but no line or zones are kept
DRAWN_FILE = "lines_drawn.json"
DRAWN_MOST = 200        # points a line drawn by hand may have
VERSION = 9             # raised when lines, or what they say of holds, would come out differently, so that they're made again
UNIT_M = 5.5            # metres: every length here but a reach is a share of this, where a mesh's scale is known (unit())
STEP = 0.02             # between a line's points, as a share of UNIT_M, or of the rock's size where its scale isn't known
                        # (as every length here)
SMOOTH_SECONDS = 1.0    # a track is smoothed over about this long either side
CHAIN_SECONDS = 4.0     # pieces of a track this close in time,
CHAIN_JUMP = 0.15       # and this close in place, are one run: the tracker lost the climber for a moment
JOIN_SECONDS = 10.0     # as are pieces up to this long apart,
JOIN_JUMP = 0.3         # and this far, where the next is on the way the track was going (TURN) and goes on that way
JOIN_BACK = 3.0         # the way a track was going where it breaks: over its last seconds
MIN_RUN = 0.12          # a run that ends up less than this from where it started isn't a climb
NEAR = 0.08             # videos within this of each other agree
AGREE = 0.25            # a line is cut back towards where videos agree only if they do over this share of it
AHEAD = 0.25            # the way a line is going at a point: from this far back along it
TURN = 0.5              # past where videos agree, a run is kept while it goes on within this cosine of the line's way
DOWN = 0.3              # a run that mostly goes down counts this much: climbs go up, or along
HOOK = 0.15             # an end that doubles back for less than this share of the line is cut off
SMOOTH = 0.04           # a line is smoothed along its length over about this
ROUNDS = 2              # times a line's points are moved to the middle of the videos near them
PATCH = 0.025           # the surface a point is laid on is fitted to the mesh's vertices this near it
LABEL = (0.3, 0.8)      # a line's name goes by a point this far along it
REACH_M = 1.75          # metres: a hold further than this from its climb's line isn't one of the climb's
REACH = 0.3             # the same where a mesh's size in metres isn't known, as a share of the rock's size
ROCK_M = (1.0, 300.0)   # metres: a scale that makes the rock smaller or bigger than this is far out, not gone by (trusted())
ASTRAY = 1 / 3          # a line this share of whose own videos' holds are beyond a reach of it says nothing of holds
PARTWAY = 1 / 3         # a video that first shows its climber further than this along the line has no start holds
OFF = 0.4               # of a reach: a hands' run is cut where it's further than this from the mesh (on_surface())
GROUND_CELL_M = 0.5     # metres: the squares across a mesh whose lowest points its ground is fitted to (Ground)
GROUND_LOW = 0.2        # each square's height is this quantile of its vertices' (Ground)
GROUND_SEEN = 0.5       # a mesh has ground if this share of the squares it's fitted to face up,
GROUND_HELD = 0.5       # and no more than this share of the holds found on it are on it (of 106 meshes with holds on Dec 13,
                        # 2026, every other had 5% or fewer; Boulder of the Gods' 100%: placed with its lenses' middles far
                        # off, it was made a sheet tilted 24 degrees, its face's foot the lowest of it)
GROUND_M = 0.3          # a point within this many metres above the ground, where the mesh faces up, is on it
FLAT_M = 0.15           # the mesh within this many metres of a point says how flat it is there,
FLAT = 0.7              # flat being within this (a cosine) of facing up
TOP_STEPS = 8           # times a line is carried on to where its videos' hands go past its end, at most (to_the_top())
LEVEL = 0.06            # holds within this share of a reach of a hand's furthest along the line are as far: the last held is its finish


# ------------------------------------------------------------------ runs
def _smoothed(x, P, width: float):
    """Points P, each at x (a time, or how far along a path), smoothed over about `width` of x either side: each is
    where a straight line fitted to those near it (a Gaussian's weights) puts it, rather than their average, which
    would pull a path's ends in, having points on one side only."""
    import numpy as np
    dx = x[None, :] - x[:, None]
    w = np.exp(-0.5 * (dx / width) ** 2)
    s0, s1, s2 = w.sum(axis=1), (w * dx).sum(axis=1), (w * dx * dx).sum(axis=1)
    t0, t1 = w @ P, (w * dx) @ P
    det = s0 * s2 - s1 * s1
    flat = det < 1e-9 * np.maximum(s0 * s2, 1e-300)      # all its weight at one x: the average
    det = np.where(flat, 1.0, det)
    return np.where(flat[:, None], t0 / s0[:, None], (s2[:, None] * t0 - s1[:, None] * t1) / det[:, None])


def _lengths(P):
    """How far along a path each of its points is."""
    import numpy as np
    return np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]


def _resampled(P, step: float):
    """A path with its points `step` apart along it (as near as divides it evenly), ends kept."""
    import numpy as np
    s = _lengths(P)
    n = max(2, int(round(s[-1] / step)) + 1)
    at = np.linspace(0.0, s[-1], n)
    return np.stack([np.interp(at, s, P[:, k]) for k in range(3)], axis=1)


def _thinned(P, step: float):
    """A path without the points less than step from the last one kept: where a climber stays put, their track's
    wobble would otherwise count as going somewhere. Its last point is kept."""
    import numpy as np
    keep = [0]
    for i in range(1, len(P)):
        if np.linalg.norm(P[i] - P[keep[-1]]) >= step:
            keep.append(i)
    if keep[-1] != len(P) - 1:
        keep.append(len(P) - 1)
    return P[keep]


def _reach(P) -> float:
    """How far a path gets from where it starts, or ends: the most of either."""
    import numpy as np
    return float(max(np.linalg.norm(P - P[0], axis=1).max(), np.linalg.norm(P - P[-1], axis=1).max()))


def _went(P) -> float:
    """How far a run ends up from where it starts: less (DOWN) if that's mostly down."""
    import numpy as np
    d = P[-1] - P[0]
    far = float(np.linalg.norm(d))
    return far * (DOWN if d[1] < -0.5 * far else 1.0)


def _joins(chain: list, piece: list, size: float) -> bool:
    """Whether a piece of a track carries on the stretch before it ([[t, x, y, z]], both): it starts close after in
    time and place (the tracker lost the climber for a moment), or further off (JOIN_SECONDS, JOIN_JUMP) but on the
    way the track was going, and itself goes on that way. A climber lost for some seconds on the way up is found
    again further up; after a fall, or setting off down, they're found the other way."""
    import numpy as np
    last, first = np.asarray(chain[-1], float), np.asarray(piece[0], float)
    wait, jump = first[0] - last[0], first[1:] - last[1:]
    far = float(np.linalg.norm(jump))
    if wait <= CHAIN_SECONDS and far <= CHAIN_JUMP * size:
        return True
    if wait > JOIN_SECONDS or far > JOIN_JUMP * size:
        return False
    back = next((r for r in reversed(chain) if last[0] - r[0] >= JOIN_BACK), chain[0])
    way = last[1:] - np.asarray(back[1:], float)
    on = np.asarray(piece[-1][1:], float) - first[1:]
    if np.linalg.norm(way) < STEP * size or np.linalg.norm(on) < STEP * size:      # no saying which way either goes
        return False
    cos = lambda a, b: float(a @ b) / max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-12)  # noqa: E731
    return cos(on, way) >= TURN and (far < STEP * size or cos(jump, way) >= TURN)


def top_holds(P, videos: list[dict], far: float) -> list:
    """Where a line's videos' hands go on past its last point: for each video with any, the middle of its hand
    holds that are nearest the line at its end, ahead of it the way it's going, and within `far` (a reach) of it.

    Args:
        P: the line's points, in the order climbed.
        videos: those the line keeps near, each with its holds ([{p, contacts}]).
    """
    import numpy as np
    import beta
    S = _lengths(P)
    way = P[-1] - P[max(0, len(P) - 1 - max(1, int(round(AHEAD / STEP / 2))))]
    way = way / max(float(np.linalg.norm(way)), 1e-12)
    out = []
    for v in videos:
        past = []
        for h in [h for h in v.get("holds") or [] if not h.get("stray")]:
            p = np.asarray(h["p"], float)
            if any(beta.LIMBS[c["limb"]][0] == "hand" for c in h["contacts"]) and (p - P[-1]) @ way > 0 \
                    and np.linalg.norm(p - P[-1]) <= far and _along(p, P, S) >= S[-1] - 1e-9:
                past.append(p)
        if past:
            out.append(np.mean(past, axis=0))
    return out


def to_the_top(P, videos: list[dict], far: float, step: float):
    """A line carried on to where its videos' hands go past its end. A line is where the climber's middle went, which
    stops an arm's length short of the last holds, and sooner where the camera loses them at the top. Carried on to
    the middle of top_holds(), where two of its videos have some (or its only one does), and on again from there
    while they go further (TOP_STEPS at most): a highball filmed in parts, whose top is in clips of its own that
    begin where the others leave off (Johnny can't lead's, Dec 4, 2026, whose line stopped at 5.5 m of 9.5).

    Args:
        videos: the climb's videos (not only those the line keeps near: a clip of its top half is near none of it).

    Returns:
        The line, with points on to there (`step` apart) if it's carried on.
    """
    import numpy as np
    for _ in range(TOP_STEPS):
        tops = top_holds(P, videos, far)
        if len(tops) < min(2, len(videos)) or not tops:
            return P
        end = np.mean(tops, axis=0)
        n = int(np.linalg.norm(end - P[-1]) / step)
        if n < 1:
            return P
        P = np.vstack([P, [P[-1] + (end - P[-1]) * k / n for k in range(1, n + 1)]])
    return P


def runs(centre: list, size: float) -> list:
    """A video's climber's way over the rock, as runs.

    Args:
        centre: its centre track, in pieces (beta.centre_track()): [[[t, x, y, z]]].
        size: what lengths here are shares of (unit()): the rock's size where its scale isn't known.

    Returns:
        [points, an array n x 3], in time order: each a stretch the climber was followed through, smoothed, its points
        STEP apart; those that end up nowhere (MIN_RUN) left out.
    """
    import numpy as np
    chains: list[list] = []
    for piece in sorted((p for p in centre or [] if len(p) >= 2), key=lambda p: p[0][0]):
        if chains and _joins(chains[-1], piece, size):
            chains[-1] = chains[-1] + list(piece)
        else:
            chains.append(list(piece))
    out = []
    for chain in chains:
        a = np.asarray(chain, float)
        if len(a) < 3:
            continue
        P = _resampled(_thinned(_smoothed(a[:, 0], a[:, 1:], SMOOTH_SECONDS), STEP * size / 2), STEP * size)
        if np.linalg.norm(P[-1] - P[0]) >= MIN_RUN * size:
            out.append(P)
    return out


# ------------------------------------------------------------------ a climb's line
def _near(P, Q, radius: float):
    """For each of P's points, whether any of Q's is within radius."""
    import numpy as np
    if not len(Q):
        return np.zeros(len(P), bool)
    d2 = ((P[:, None, :] - Q[None, :, :]) ** 2).sum(axis=2)
    return d2.min(axis=1) <= radius * radius


def _carries_on(P, way) -> int:
    """How many of a run's points past P[0], the last one other videos come near, to keep: those that carry on the
    way the line was going there (within TURN of it, as the crow flies from P[0]). A climber seen for longer in one
    video goes on up the climb; one walking in to its start comes from the side."""
    import numpy as np
    way = np.asarray(way, float)
    length = np.linalg.norm(way)
    if length < 1e-12:
        return 0
    way = way / length
    keep = 0
    for j in range(1, len(P)):
        chord = P[j] - P[0]
        if chord @ way >= TURN * np.linalg.norm(chord):
            keep = j
        elif j >= 3:
            break
    return keep


def _unhooked(P):
    """A line without a short end that doubles back: cut at the point furthest from its other end, where what's past
    it is under HOOK of the line. A track often turns back on itself where the climber stops."""
    import numpy as np
    for _ in range(2):      # its last end, then (turned round) its first
        far = int(np.argmax(np.linalg.norm(P - P[0], axis=1)))
        s = _lengths(P)
        if far < len(P) - 1 and far >= 2 and s[-1] - s[far] < HOOK * s[-1]:
            P = P[:far + 1]
        P = P[::-1]
    return P


def _smooth_along(P, width: float):
    """A path smoothed along its length, over about `width` either side."""
    return _smoothed(_lengths(P), P, width)


def held(run, holds: list, far: float) -> bool:
    """Whether a run is where its own video's holds are: fewer than ASTRAY of them are further than `far` (reach())
    from it, as astray() asks of a finished line. True for a video with no holds, which says nothing either way.

    Args:
        run: its points, n x 3; holds: the video's holds' points, without the stray ones.
    """
    import numpy as np
    return not len(holds) or float(np.mean([_from_line(p, run) > far for p in holds])) < ASTRAY


def climb_line(own: list[list], others: list[list], size: float, sure: list[list[bool]] | None = None, whole: bool = False) -> dict | None:
    """Where a climb goes, from its videos' runs.

    Args:
        own: each of the climb's own videos' runs (runs()): those of videos of no other climb on the mesh.
        others: the same for its videos that are also of other climbs there: they can agree with a line, not start one.
        size: what lengths are shares of (unit()).
        sure: for each of own's videos, whether each of its runs is where the video's holds are (held()). A run that
            isn't is only the line if none is. All are, if not given.
        whole: a sure run that the line starts as is kept whole, not cut back towards where videos agree: a send's
            hands' way (lines_of_goes()), which is the climb from its start to its finish whoever else got how far.

    Returns:
        {points: n x 3, videos, agree, near}, or None with no run to go by: videos is how many had a run, agree how
        many of them the line keeps near (itself included), and near which: indices into own followed by others, as
        given.
    """
    import numpy as np
    given = [k for k, v in enumerate(list(own) + list(others)) if v]     # where each video with a run was in those given
    sure = [list(ok) for v, ok in zip(own, sure) if v] if sure is not None else [[True] * len(v) for v in own if v]
    own = [v for v in own if v]
    others = [v for v in others if v]
    if not own:
        return None
    clouds = [np.vstack(v) for v in own + others]       # each video's points, whichever run they're of
    R, step = NEAR * size, STEP * size
    best = None     # (score, video, run, which of its points other videos come near)
    for i, video in enumerate(own):
        rest = [c for j, c in enumerate(clouds) if j != i]
        for run, ok in zip(video, sure[i]):
            seen = np.zeros(len(run), int)
            for c in rest:
                seen += _near(run, c, R)
            score = (ok, int((seen > 0).sum()), int(seen.sum()), _went(run))
            if best is None or score > best[0]:
                best = (score, i, run, seen > 0)
    (kept, *_), i, line, agreed = best
    if not agreed.any() and len(clouds) > 1:    # no two of its videos agree: the one that ends up furthest
        (kept, _), i, line = max((((ok, _went(run)), j, run) for j, v in enumerate(own) for run, ok in zip(v, sure[j])), key=lambda x: x[0])
        agreed = np.zeros(len(line), bool)
    if agreed.mean() >= AGREE and not (whole and kept):
        whole, on = line, np.flatnonzero(agreed)
        a, b = int(on[0]), int(on[-1])
        back = max(1, int(round(AHEAD / STEP)))
        a -= _carries_on(whole[a::-1], whole[a] - whole[min(b, a + back)])
        b += _carries_on(whole[b:], whole[b] - whole[max(a, b - back)])
        line = whole[a:b + 1]
        if len(line) < 3 or _reach(line) < MIN_RUN * size:
            line = whole
    rest = [c for j, c in enumerate(clouds) if j != i]
    near = [j for j, c in enumerate(clouds) if j == i or _near(line, c, R).mean() >= AGREE]
    for _ in range(ROUNDS if rest else 0):
        moved = line.copy()
        for k, p in enumerate(line):
            middles = [p]
            for c in rest:
                d = np.linalg.norm(c - p, axis=1)
                close = d < R
                if close.any():
                    w = np.exp(-0.5 * (d[close] / (R / 2)) ** 2)
                    middles.append((w[:, None] * c[close]).sum(axis=0) / w.sum())
            moved[k] = np.mean(middles, axis=0)
        line = _resampled(_smooth_along(moved, SMOOTH * size), step)
    line = _resampled(_smooth_along(_unhooked(line), SMOOTH * size), step)
    if len(line) < 3 or _reach(line) < MIN_RUN * size:
        return None
    return {"points": line, "videos": len(clouds), "agree": len(near), "near": [given[j] for j in near]}


def lines(videos: list[dict], of: dict[str, list[str]], size: float, far: float | None = None, ran: dict | None = None) -> dict[str, dict]:
    """A line for each of a mesh's climbs that its videos give one.

    Args:
        videos: beta.json's, each with its url, centre track and holds.
        of: each climb's videos' urls, by its id: every climb on the mesh.
        size: what lengths are shares of (unit()).
        far: reach(), for telling the runs their own videos' holds are along (held()); the mesh's size's, if not given.
        ran: each video's runs, by url, where they aren't its centre track's (runs()): its hands' (hand_runs()).

    Returns:
        {climb id: {points, videos, agree, near}}, as climb_line() gives them, near being the urls of the videos the
        line keeps near; for the climbs with a line.
    """
    climbs_of: dict[str, set] = {}
    for cid, urls in of.items():
        for u in urls:
            climbs_of.setdefault(u, set()).add(cid)
    ran = {v["url"]: ran.get(v["url"]) or [] if ran is not None else runs(v.get("centre") or [], size) for v in videos if v.get("url") in climbs_of}
    far = reach(size) if far is None else far
    holds = {v["url"]: [h["p"] for h in v.get("holds") or [] if not h.get("stray")] for v in videos if v.get("url") in ran}
    sure = {u: [held(run, holds[u], far) for run in ran[u]] for u in ran}
    out = {}
    for cid, urls in of.items():
        mine = [u for u in dict.fromkeys(urls) if ran.get(u)]
        own, others = [u for u in mine if len(climbs_of[u]) == 1], [u for u in mine if len(climbs_of[u]) > 1]
        one = climb_line([ran[u] for u in own], [ran[u] for u in others], size, [sure[u] for u in own])
        if one:
            out[cid] = {**one, "near": [(own + others)[k] for k in one["near"]]}
    return out


def hand_run(way: list, size: float):
    """A go's hands' way (betagoes.way()) as a run, like runs() makes of a centre track: its points STEP apart,
    smoothed along its length, as the hands' middle steps from hold to hold. None for one that ends up nowhere
    (MIN_RUN)."""
    import numpy as np
    P = np.asarray([p[1:] for p in way], float)
    if len(P) < 2 or _lengths(P)[-1] < MIN_RUN * size:
        return None
    P = _resampled(P, STEP * size)
    if len(P) >= 3:
        P = _resampled(_smooth_along(P, SMOOTH * size), STEP * size)
    return P if len(P) >= 3 and np.linalg.norm(P[-1] - P[0]) >= MIN_RUN * size else None


def on_surface(run, surface: "Surface | None", off: float, size: float) -> list:
    """A hands' run's pieces that are on the rock: cut where its points are further than `off` from the mesh's surface.
    The hands' middle between two holds is a chord of the rock, a little inside or outside it; where a go's hands were
    next found on another rock, or the ground, metres away, it's in the air between, and no line goes there. Pieces
    that end up nowhere (MIN_RUN) are left out. Without a surface to go by, the run as it is."""
    import numpy as np
    if surface is None:
        return [run]
    on = surface.close(run, off / 2)
    out, piece = [], []
    for p, ok in zip(run, on):
        if ok:
            piece.append(p)
        else:
            out.append(piece)
            piece = []
    out.append(piece)
    return [np.asarray(x) for x in out if len(x) >= 3 and np.linalg.norm(x[-1] - x[0]) >= MIN_RUN * size]


def hand_runs(videos: list[dict], of: dict[str, list[str]], size: float, per_m: float, poses: dict[str, list], cams: dict[str, dict],
              prepared: dict, surface: "Surface | None" = None, off: float = 0.0, ground: "Ground | None" = None) -> dict[str, list]:
    """Each video's runs where its hands went on the rock, stretch by stretch (betagoes.stretch_ways()): {url: [run]},
    in place of runs() of where its climber's middle was cast (lines()). Under a roof that's the ground below, and
    between goes it's wherever they walked; hands are on the climb.

    Args:
        videos: beta.json's, with holds; of: each climb's videos' urls.
        per_m: the mesh's units a metre; poses, cams: as by_goes() takes them.
        prepared: betagoes.prepare() of each climb's own videos, by climb id: filled with those made here, for
            by_goes() to use.
        surface, off: the mesh's surface, and how far from it a run can be (on_surface()), if it's to be kept to it.
        ground: the mesh's ground, if it's known (betagoes.prepare()).
    """
    import betagoes
    climbs_of: dict[str, set] = {}
    for cid, urls in of.items():
        for u in urls:
            climbs_of.setdefault(u, set()).add(cid)
    out: dict[str, list] = {}
    for cid, urls in of.items():
        mine = [v for v in videos if v.get("url") in set(urls) and len(climbs_of[v["url"]]) == 1 and v.get("holds")]
        if mine:
            prepared[cid] = betagoes.prepare(mine, poses, cams, per_m, ground)
            for u, ways in betagoes.stretch_ways(mine, prepared[cid], per_m).items():
                out[u] = [piece for w in ways for run in [hand_run(w, size)] if run is not None for piece in on_surface(run, surface, off, size)]
    for v in videos:     # those of two climbs or more: each by itself
        u = v.get("url")
        if u in climbs_of and u not in out and v.get("holds"):
            ways = betagoes.stretch_ways([v], betagoes.prepare([v], poses, cams, per_m, ground), per_m)[u]
            out[u] = [piece for w in ways for run in [hand_run(w, size)] if run is not None for piece in on_surface(run, surface, off, size)]
    return out


def lines_of_goes(ways: dict[str, list], of: dict[str, list[str]], size: float, surface: "Surface | None" = None,
                  off: float = 0.0) -> dict[str, dict | None]:
    """A line for each climb whose videos were told by their goes (by_goes()), along where the hands went on those.

    A send's way is the climb, start to finish, and what the line starts as if there is one (of several, the one
    other videos' goes keep nearest for longest), kept whole; else the go that others keep near for longest, cut back
    to where they agree as climb_line() does. A video with no go gives nothing: nobody in it was on the climb.

    Args:
        ways: {url: [(sent, way)]} for the videos told by their goes: each go's betagoes.way(), and whether it was a send.
        of: each climb's videos' urls, by its id.
        size: what lengths are shares of (unit()).
        surface, off: the mesh's surface, and how far from it a run can be (on_surface()), if they're to be kept to it.

    Returns:
        {climb id: {points, videos, agree, near} or None}, for the climbs with a video told by its goes: None where
        none of them has a go, which is then no line at all. One whose goes' hands went too short a way to lay a line
        along isn't given: its line is where its videos' hands went otherwise (lines()), as The Crack's would have
        been, with four goes (Dec 13, 2026).
    """
    out: dict[str, dict | None] = {}
    for cid, urls in of.items():
        mine = [u for u in dict.fromkeys(urls) if u in ways]
        if not mine:
            continue
        ran = {u: [(piece, bool(sent)) for sent, w in ways[u] for run in [hand_run(w, size)] if run is not None
                   for piece in on_surface(run, surface, off, size)] for u in mine}
        went = [u for u in mine if ways[u]]
        mine = [u for u in mine if ran[u]]
        one = climb_line([[r for r, _ in ran[u]] for u in mine], [], size, [[ok for _, ok in ran[u]] for u in mine], whole=True) if mine else None
        if one:
            out[cid] = {**one, "near": [mine[k] for k in one["near"]]}
        elif not went:
            out[cid] = None
    return out


# ------------------------------------------------------------------ holds by the lines
def unit(size: float, metres_per_unit: float | None = None) -> float:
    """What the lengths here given as shares of "the rock's size" are of: UNIT_M where the mesh's size in metres is
    known, so that how long a climb must be, or how near videos must be to agree, is the same on any rock; else the
    rock's size (beta.rock_size())."""
    return UNIT_M / metres_per_unit if metres_per_unit else size


def reach(size: float, metres_per_unit: float | None = None) -> float:
    """How far from its climb's line a hold can be and still be the climb's, in the mesh's units: REACH_M where its
    scale is known (scale.py; trusted(), else not); else REACH of the rock's size."""
    if not metres_per_unit or metres_per_unit <= 0:
        return REACH * size
    return REACH_M / metres_per_unit


def trusted(size: float, metres_per_unit: float | None) -> float | None:
    """A mesh's scale, if it makes its rock (size, beta.rock_size()) between ROCK_M's sizes; else None, it being far
    out. A reach was once kept to between 8% and 50% of the rock's size for this, but a mesh of a whole hillside is
    50-180 m across, and 8% of that was a reach of 4-15 m, and its climbs had no lines (Dec 13, 2026)."""
    if not metres_per_unit or metres_per_unit <= 0:
        return None
    return metres_per_unit if ROCK_M[0] <= size * metres_per_unit <= ROCK_M[1] else None


def _from_line(p, P) -> float:
    """How far a point is from a line (its points P, joined)."""
    import numpy as np
    p, A, B = np.asarray(p, float), P[:-1], P[1:]
    AB = B - A
    t = np.clip(((p - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-18), 0.0, 1.0)
    return float(np.linalg.norm(A + t[:, None] * AB - p, axis=1).min())


def _along(p, P, S) -> float:
    """How far along a line (its points P, joined, each S along it) the point of it nearest p is."""
    import numpy as np
    p, A, B = np.asarray(p, float), P[:-1], P[1:]
    AB = B - A
    t = np.clip(((p - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-18), 0.0, 1.0)
    i = int(np.argmin(np.linalg.norm(A + t[:, None] * AB - p, axis=1)))
    return float(S[i] + t[i] * (S[i + 1] - S[i]))


def partway(centre: list, P, near: float) -> bool:
    """Whether a video first shows its climber well along a line (over PARTWAY of it): where its centre track
    (in pieces) is first within `near` of the line, over its first four points there."""
    import numpy as np
    S = _lengths(P)
    first = []
    for row in sorted((r for piece in centre or [] for r in piece), key=lambda r: r[0]):
        if _from_line(row[1:], P) <= near:
            first.append(_along(row[1:], P, S))
            if len(first) == 4:
                break
    return bool(first) and float(np.median(first)) > PARTWAY * S[-1]


def roles_by_line(holds: list[dict], P, far: float, started_partway: bool = False) -> list[str]:
    """Each hold's role by its climb's line, for a video's holds within a reach of it.

    As beta.roles(), but for what a line can tell that when a hold was held can't. A hand's finish hold is the one
    furthest along the line, not the last it held: of those within LEVEL of a reach of the furthest, the last held.
    And a video that starts partway up has no start holds: each hand's first is then a hand hold like any other.

    Args:
        holds: [{p, contacts: [{limb, t0, t1}]}].
        P: the line's points (n x 3).
        far: a reach (reach()).
        started_partway: partway() of the video's centre track.

    Returns:
        A role for each hold, in order.
    """
    import beta
    S = _lengths(P)
    hands = [(c["t0"], c["t1"], c["limb"], i) for i, h in enumerate(holds) for c in h["contacts"] if beta.LIMBS[c["limb"]][0] == "hand"]
    along = {i: _along(holds[i]["p"], P, S) for i in {x[3] for x in hands}}
    starts, finishes = set(), set()
    for limb in ("lh", "rh"):
        mine = [x for x in hands if x[2] == limb]
        if not mine:
            continue
        if not started_partway:
            starts.add(min(mine)[3])
        top = max(along[x[3]] for x in mine)
        finishes.add(max((x for x in mine if along[x[3]] >= top - LEVEL * far), key=lambda x: x[1])[3])
    handed = {x[3] for x in hands}
    return ["start" if i in starts else "finish" if i in finishes else "hand" if i in handed else "foot" for i in range(len(holds))]


def astray(videos: list[dict], laid: dict[str, dict], far: float) -> dict[str, float]:
    """For each line, the share of the holds of the videos it keeps near that are further than `far` from it. Mostly
    a few in a hundred. Where it's a third or more, the line and its own videos' holds disagree: it stops short of the
    climb's top, or is somewhere the climb isn't, or the holds are mostly stray; there's no telling which from here.

    Args:
        videos, laid, far: as holds_by_lines().

    Returns:
        {climb id: share}, 0 for a line whose videos have no holds.
    """
    import numpy as np
    holds = {v.get("url"): [h for h in v.get("holds") or [] if not h.get("stray")] for v in videos}
    out = {}
    for cid, one in laid.items():
        P = np.asarray(one["p"], float)
        off = [_from_line(h["p"], P) > far for u in one["near"] for h in holds.get(u, ())]
        out[cid] = float(np.mean(off)) if off else 0.0
    return out


def holds_by_lines(videos: list[dict], of: dict[str, list[str]], laid: dict[str, dict], far: float, near: float = 0.0) -> dict[str, dict]:
    """Which of each video's holds its climbs' lines leave out, and the roles of those they keep.

    A line speaks for a video's holds if it's agreed by two videos or more, or it came from that video; a line from
    one video alone says nothing of the climb's other videos, which may be the ones that are right. Nor does a line
    speak for any if too many (ASTRAY) of its own videos' holds are beyond a reach of it (astray()): then the line
    itself is in doubt. A hold is off if it's further than `far` from every line that speaks for its video (a little
    further for one only feet were on: betagoes.reach_of()). The rest
    are given roles again, as if the holds that are off had never been found: by the line (roles_by_line()) where one
    line speaks for the video, and by when each was held alone (beta.roles()) where two do, as a video of two climbs
    has two starts and two finishes, and there's no telling which hold is of which.

    Args:
        videos: beta.json's, each with its url, holds ([{id, role, p, contacts}]) and centre track.
        of: each climb's videos' urls, by its id.
        laid: each climb's line, {p: its points (n x 3), near: the urls of the videos it keeps near, agree}.
        far: reach().
        near: how near a line a climber's centre is on it (NEAR of the rock's size), for partway().

    Returns:
        {url: {off: [hold id], roles: {hold id (as text, as JSON keeps it): role}}}: the videos with a hold off, or one
        whose role is no longer the one found; roles has only those that changed.
    """
    import numpy as np
    import beta
    import betagoes
    doubt = astray(videos, laid, far)
    sure = {cid: one for cid, one in laid.items() if doubt[cid] < ASTRAY}
    out = {}
    for v in videos:
        u, holds = v.get("url"), [h for h in v.get("holds") or [] if not h.get("stray")]   # stray: beta.by_goes()
        by = [np.asarray(one["p"], float) for cid, one in sure.items() if u in of.get(cid, ()) and (one["agree"] >= 2 or u in one["near"])]
        if not holds or not by:
            continue
        off = [h["id"] for h in holds if min(_from_line(h["p"], P) for P in by) > betagoes.reach_of(h, far)]
        kept = [h for h in holds if h["id"] not in off]
        if len(by) == 1:
            given = roles_by_line(kept, by[0], far, partway(v.get("centre") or [], by[0], near))
        else:
            given = beta.roles([h["contacts"] for h in kept])
        changed = {str(h["id"]): role for h, role in zip(kept, given) if role != h.get("role")}
        if off or changed:
            out[u] = {"off": off, "roles": changed}
    return out


def borne_out(P, videos: list[dict], far: float) -> bool:
    """Whether a climb's videos' holds are where its line is: fewer than ASTRAY of them are away from it
    (betagoes.Along.near(): over `far` from it, other than on past its end, where a line often stops short of its
    climb's top). Else there's no saying how far along the climb anything is by it.

    Args:
        P: the line's points (n x 3); videos: the climb's, each with its holds.
    """
    import numpy as np
    import betagoes
    along = betagoes.Along(P)
    away = [not along.near(h["p"], far) for v in videos for h in v.get("holds") or []]
    return not away or float(np.mean(away)) < ASTRAY


def by_goes(videos: list[dict], of: dict[str, list[str]], laid: dict[str, dict], far: float, poses: dict[str, list],
            cams: dict[str, dict], ways: dict | None = None, prepared: dict | None = None,
            ascent: dict[str, str] | None = None) -> tuple[dict[str, dict], dict[str, dict], list[str]]:
    """Which of each video's holds are off, and the roles of the rest, by its goes at its climb and those of the
    climb's other videos (betagoes.climb()): for the videos of one climb on the mesh.

    How far along a climb a hold is is by the climb's line, if it has one that was drawn by hand, or that two of its
    videos agree on (or the only one that went anywhere gave) and that its videos' holds bear out (borne_out()), and
    that their hands go forward along; else by how high it is, if they go forward up that; else there's no telling
    (betagoes.forward()).

    Args:
        videos: beta.json's, each with its url, holds, tracks and centre track.
        of: each climb's videos' urls, by its id.
        laid: each climb's line, {p: its points (n x 3), agree, drawn}.
        far: reach().
        poses: beta_poses.json's, by url; cams: cameras.json's entries, by name.
        ways: if given, filled with each told video's goes' hands' ways, for lines_of_goes(): {url: [(sent, way)]}.
        prepared: betagoes.prepare() of each climb's videos, by climb id, where it's been made (hand_runs()).
        ascent: videos merged into one ascent (ascents()): the url of the one each was merged into.

    Returns:
        ({url: {off: [hold id], tries: [hold id], roles: {hold id (as text): role}, goes}}, {climb id: {start, finish, videos, by,
        forward}}, {url: [hold id]}): every video told by its goes is in the first, with only the roles that aren't the
        one found, and its goes as betagoes.given() keeps them; a climb's start and finish are in metres along what
        they're measured by ("line" or "height"); last, the videos of climbs there's no telling for, each with the
        holds that weren't held climbing (betagoes.prepare()'s parts and every), which are off.
    """
    import betagoes
    per_m = far / REACH_M
    climbs_of: dict[str, set] = {}
    for cid, urls in of.items():
        for u in urls:
            climbs_of.setdefault(u, set()).add(cid)
    out, zones, untold = {}, {}, {}
    for cid, urls in of.items():
        mine = [v for v in videos if v.get("url") in set(urls) and len(climbs_of[v["url"]]) == 1 and v.get("holds")]
        if not mine:
            continue
        one, line = laid.get(cid), None
        if one is not None and (one.get("drawn") or ((one.get("agree", 0) >= 2 or one.get("videos") == 1 or len(mine) == 1)
                                                      and borne_out(one["p"], mine, far))):
            line = one["p"]
        told = betagoes.climb(mine, poses, cams, per_m, line, far, LEVEL * far, (prepared or {}).get(cid), ascent)
        if told is None:
            ready = (prepared or {}).get(cid) or {}
            for v in mine:      # a hold held in its stretches, but not climbing (betagoes.screened(), agreed()), is off
                parts, raw = (ready.get("parts") or {}).get(v["url"]), (ready.get("raw") or {}).get(v["url"]) or set()
                every = (ready.get("every") or {}).get(v["url"])
                on = {x[3] for _, hs, fs in parts or [] for x in hs + fs}
                untold[v["url"]] = [h["id"] for k, h in enumerate(v["holds"]) if (k in raw and k not in on) or (every is not None and k not in every)] \
                    if parts is not None else []
            continue
        if told["zone"]:
            zones[cid] = {**told["zone"], "by": told["by"], "forward": told["forward"]}
        for v in mine:
            t = told["videos"][v["url"]]
            off = set(t["off"])
            if ways is not None:
                ways[v["url"]] = [(g["sent"], w) for g, w in zip(t["goes"], t["ways"])]
            tried = set(t.get("tries") or [])
            out[v["url"]] = {"off": [h["id"] for k, h in enumerate(v["holds"]) if k in off],
                             "tries": [h["id"] for k, h in enumerate(v["holds"]) if k in off and k in tried],
                             "roles": {str(h["id"]): t["roles"][k] for k, h in enumerate(v["holds"]) if k not in off and t["roles"][k] != h.get("role")},
                             "goes": [{**g, "held": [v["holds"][k]["id"] for k in g["held"]], "last": v["holds"][g["last"]]["id"]} for g in t["goes"]]}
    return out, zones, untold


def shown(record: dict | None, kept: dict | None) -> dict | None:
    """A mesh's beta as it's shown: its record (changed in place, and returned) with each hold its lines and goes leave
    out marked off (and try, for one held on a go that isn't the one shown: a real hold of the climb, shown faint), and each they give another role given it (its own kept as found_role). A video told by its goes
    (by_goes()) has them too (attempts: beta.json's own "goes" is the version its roles were found by), and only the
    holds they leave out are off, whatever was marked off as found.

    Args:
        record: beta.json's.
        kept: lines.json's, made from that record (the caller's to check: key()); None changes nothing.
    """
    changes = (kept or {}).get("holds") or {}
    for v in (record or {}).get("videos") or []:
        one = changes.get(v.get("url"))
        if not one:
            continue
        off, given, went, tried = set(one.get("off") or []), one.get("roles") or {}, "goes" in one, set(one.get("tries") or [])
        if went:
            v["attempts"] = one["goes"]
        for h in v.get("holds") or []:
            if went:
                h.pop("off", None)
                h.pop("stray", None)
                h.pop("try", None)
            if h.get("id") in off:
                h["off"] = True
                if h["id"] in tried:
                    h["try"] = True
            elif str(h.get("id")) in given:
                h["found_role"], h["role"] = h.get("role"), given[str(h["id"])]
    return record


# ------------------------------------------------------------------ on the mesh
class Surface:
    """The vertices of a mesh's faces, filed in a grid so that those near a point are quick to find, and their normals
    where they're asked for."""

    def __init__(self, V, F, cell: float):
        """F: the faces to go by (those that show); cell: the grid's, about as far as is usually looked from a point."""
        import numpy as np
        V = np.asarray(V, np.float32)
        used = np.zeros(len(V), bool)
        used[F.ravel()] = True
        self.V = V = V[used]
        self._F, self._index = F, np.cumsum(used) - 1      # its faces, by the vertices as numbered here
        self.N, self._box, self._coarse = None, None, None
        self.cell, self.low = float(cell), V.min(axis=0).astype(float)
        ijk = np.floor((V - self.low) / self.cell).astype(np.int64)
        self.dims = ijk.max(axis=0) + 1
        keys = (ijk[:, 0] * self.dims[1] + ijk[:, 1]) * self.dims[2] + ijk[:, 2]     # a column's cells (z) are in a row
        self.order = np.argsort(keys, kind="stable")
        self.keys = keys[self.order]

    def normals_in(self, lo, hi) -> None:
        """Work out the normals (N) of the vertices in the box from lo to hi: each its triangles' normals together, the
        bigger counting more, and not unit. The rest have none: most of a mesh is nowhere near its lines."""
        import numpy as np
        V = self.V
        self._box = (np.asarray(lo, float), np.asarray(hi, float))
        inside = ((V >= np.asarray(lo, np.float32)) & (V <= np.asarray(hi, np.float32))).all(axis=1)
        F = self._index[self._F]
        F = F[inside[F].any(axis=1)]
        a = V[F[:, 0]]
        fn = np.cross(V[F[:, 1]] - a, V[F[:, 2]] - a)
        self.N = np.zeros((len(V), 3), np.float32)
        for corner in range(3):
            for k in range(3):
                self.N[:, k] += np.bincount(F[:, corner], fn[:, k], len(V)).astype(np.float32)

    def within(self, p, h: float):
        """The vertices in the cube reaching h either way from p: their indices. None if the cube is too many of the
        grid's cells to be worth going through one by one."""
        import numpy as np
        p = np.asarray(p, float)
        lo = np.maximum(np.floor((p - h - self.low) / self.cell).astype(np.int64), 0)
        hi = np.minimum(np.floor((p + h - self.low) / self.cell).astype(np.int64), self.dims - 1)
        if (hi < lo).any():
            return np.zeros(0, np.int64)
        if (hi[0] - lo[0] + 1) * (hi[1] - lo[1] + 1) > 400:
            return None
        ix, iy = np.meshgrid(np.arange(lo[0], hi[0] + 1), np.arange(lo[1], hi[1] + 1), indexing="ij")
        column = (ix.ravel() * self.dims[1] + iy.ravel()) * self.dims[2]
        starts, ends = np.searchsorted(self.keys, column + lo[2], "left"), np.searchsorted(self.keys, column + hi[2], "right")
        some = np.concatenate([self.order[a:b] for a, b in zip(starts, ends)])
        return some[(np.abs(self.V[some] - p) <= h).all(axis=1)]

    def nearest(self, p, h: float) -> int:
        """The vertex nearest p: looked for within h of it, then as much further as it takes."""
        import numpy as np
        while True:
            some = self.within(p, h)
            if some is None:
                return int(np.argmin(((self.V - np.asarray(p, np.float32)) ** 2).sum(axis=1)))
            if some.size:
                d = np.linalg.norm(self.V[some] - p, axis=1)
                if d.min() <= h:    # none outside the cube can be nearer
                    return int(some[int(np.argmin(d))])
                h = float(d.min()) * 1.0001
            else:
                h *= 2

    def near(self, P):
        """For each of the points P, whether any vertex is in its cell of the grid or one beside it: so within a cell
        or two of it."""
        import numpy as np
        P = np.asarray(P, float).reshape(-1, 3)
        ijk = np.floor((P - self.low) / self.cell).astype(np.int64)
        out = np.zeros(len(P), bool)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    c = ijk + (dx, dy, dz)
                    inside = ((c >= 0) & (c < self.dims)).all(axis=1)
                    keys = (c[:, 0] * self.dims[1] + c[:, 1]) * self.dims[2] + c[:, 2]
                    at = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
                    out |= inside & (self.keys[at] == keys)
        return out

    def close(self, P, far: float):
        """For each of the points P, whether a vertex is within about `far` of it: in its cell of a grid that coarse
        (made the first time it's asked of), or one beside it, so within one to two times `far`."""
        import numpy as np
        if self._coarse is None or self._coarse[0] != far:
            ijk = np.floor((self.V - self.low) / far).astype(np.int64)
            dims = ijk.max(axis=0) + 1
            self._coarse = (far, dims, np.unique((ijk[:, 0] * dims[1] + ijk[:, 1]) * dims[2] + ijk[:, 2]))
        _, dims, keys = self._coarse
        P = np.asarray(P, float).reshape(-1, 3)
        ijk = np.floor((P - self.low) / far).astype(np.int64)
        out = np.zeros(len(P), bool)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    c = ijk + (dx, dy, dz)
                    inside = ((c >= 0) & (c < dims)).all(axis=1)
                    k = (c[:, 0] * dims[1] + c[:, 1]) * dims[2] + c[:, 2]
                    at = np.minimum(np.searchsorted(keys, k), len(keys) - 1)
                    out |= inside & (keys[at] == k)
        return out

    def drape(self, P, size: float):
        """A line's points laid on the mesh.

        Args:
            P: its points, near the surface.
            size: what lengths are shares of (unit()).

        Returns:
            (points, normals): each point moved onto the flat patch fitted to the vertices within PATCH of the vertex
            nearest it, with that patch's unit normal; a point whose patch has none takes its neighbour's.
        """
        import numpy as np
        P = np.asarray(P, float)
        r = PATCH * size
        lo, hi = P.min(axis=0) - 4 * r, P.max(axis=0) + 4 * r
        if self._box is None:
            self.normals_in(lo, hi)
        elif (lo < self._box[0]).any() or (hi > self._box[1]).any():     # further than the normals worked out so far
            self.normals_in(np.minimum(lo, self._box[0]), np.maximum(hi, self._box[1]))
        out, normals = P.copy(), np.zeros_like(P)
        for i, p in enumerate(P):
            nearest = self.V[self.nearest(p, r / 4)].astype(float)
            some = self.within(nearest, r)
            patch = some[((self.V[some] - nearest) ** 2).sum(axis=1) <= r * r]
            n = self.N[patch].astype(float).sum(axis=0)
            length = np.linalg.norm(n)
            if length < 1e-12:
                out[i] = nearest
                continue
            n /= length
            out[i] = p - ((p - self.V[patch].astype(float).mean(axis=0)) @ n) * n
            normals[i] = n
        known = np.flatnonzero(np.linalg.norm(normals, axis=1) > 0)
        for i in np.flatnonzero(np.linalg.norm(normals, axis=1) == 0):
            normals[i] = normals[known[np.argmin(np.abs(known - i))]] if known.size else (0.0, 1.0, 0.0)
        return out, normals


NEIGHBOURS = [(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)]


class Ground:
    """Where a mesh's ground is, and whether points are on it: a plane fitted to the low parts of the mesh in each
    GROUND_CELL_M square across (each square's GROUND_LOW quantile of height, so that a thin fringe hanging under the
    ground doesn't count; squares well above the plane are rock, the top of a boulder or a roof with the ground under
    it unseen, and are left out as it's fitted again), and in each square that is the ground, that height. A point is
    on the ground if it's within GROUND_M above it and the mesh there faces up (flat()). Where under GROUND_SEEN of the
    squares it was fitted to face up, the mesh has no ground (a roof's underside, with the ground under it unseen, is
    its lowest part), and nothing is on it; so too where over GROUND_HELD of the holds found on it are on it: what it was
    fitted to is the face climbed (a mesh made wrongly, its face tilted back, with no ground below it made)."""

    def __init__(self, V, F, per_m: float, held=None):
        """V, F: the mesh's vertices (+Y up) and faces; per_m: its units a metre; held: where holds were found on it
        (n x 3), if any were."""
        import numpy as np
        V = np.asarray(V, float)
        self.V, self.per_m = V, per_m
        self.cell = GROUND_CELL_M * per_m
        self.lo = V[:, [0, 2]].min(axis=0)
        ij = np.floor((V[:, [0, 2]] - self.lo) / self.cell).astype(np.int64)
        self.dims = ij.max(axis=0) + 1
        key = ij[:, 0] * self.dims[1] + ij[:, 1]
        order = np.lexsort((V[:, 1], key))
        k = key[order]
        starts = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
        counts = np.diff(np.r_[starts, len(k)])
        low = order[starts + (GROUND_LOW * (counts - 1)).astype(np.int64)]
        X, Y, Z = V[low, 0], V[low, 1], V[low, 2]
        use = Y <= np.median(Y)
        A = np.c_[X, Z, np.ones_like(X)]
        self.plane = np.array([0.0, 0.0, float(np.percentile(V[:, 1], 2))])
        for _ in range(8):
            if use.sum() < 3:
                break
            self.plane = np.linalg.lstsq(A[use], Y[use], rcond=None)[0]
            use = Y - A @ self.plane <= GROUND_M * per_m
        self.floor = {int(c): float(y) for c, y, u in zip(k[starts], Y, use) if u}
        F = np.asarray(F)
        fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        self.N = np.zeros_like(V)
        for c in range(3):
            np.add.at(self.N, F[:, c], fn)
        g = np.floor((V - V.min(axis=0)) / (FLAT_M * per_m)).astype(np.int64)     # vertices by cube FLAT_M across, for flat()
        self._g0, self._gdims = V.min(axis=0), g.max(axis=0) + 1
        gk = (g[:, 0] * self._gdims[1] + g[:, 1]) * self._gdims[2] + g[:, 2]
        self._order = np.argsort(gk, kind="stable")
        self._key = gk[self._order]
        cells = np.zeros((int(self.dims[0] * self.dims[1]), 3))     # each square's normal, of the mesh at its height
        floor = np.full(len(cells), -np.inf)
        floor[list(self.floor)] = list(self.floor.values())
        low = np.abs(V[:, 1] - floor[key]) <= GROUND_M * per_m
        np.add.at(cells, key[low], self.N[low])
        up = [cells[c][1] / max(float(np.linalg.norm(cells[c])), 1e-12) >= FLAT for c in self.floor]
        self.seen = bool(up) and float(np.mean(up)) >= GROUND_SEEN      # else what it was fitted to isn't ground
        if self.seen and held is not None and len(held):
            self.seen = float(np.mean(self(held))) <= GROUND_HELD

    def height(self, P):
        """How high each of the points P is above the ground under it, in metres."""
        import numpy as np
        P = np.asarray(P, float).reshape(-1, 3)
        ij = np.floor((P[:, [0, 2]] - self.lo) / self.cell).astype(np.int64)
        key = ij[:, 0] * self.dims[1] + ij[:, 1]
        inside = ((ij >= 0) & (ij < self.dims)).all(axis=1)
        under = np.c_[P[:, 0], P[:, 2], np.ones(len(P))] @ self.plane
        floor = np.array([self.floor.get(int(c), u) if i else u for c, u, i in zip(key, under, inside)])
        return (P[:, 1] - floor) / self.per_m

    def flat(self, p) -> bool:
        """Whether the mesh within FLAT_M of p, its faces' normals together (the bigger counting more), faces up within
        FLAT: not the underside of a roof, which with the ground under it unseen can be the lowest of a mesh."""
        import numpy as np
        p = np.asarray(p, float)
        c = np.floor((p - self._g0) / (FLAT_M * self.per_m)).astype(np.int64) + NEIGHBOURS
        c = c[((c >= 0) & (c < self._gdims)).all(axis=1)]
        key = (c[:, 0] * self._gdims[1] + c[:, 1]) * self._gdims[2] + c[:, 2]
        a, b = np.searchsorted(self._key, key, "left"), np.searchsorted(self._key, key, "right")
        some = np.concatenate([self._order[x:y] for x, y in zip(a, b)] or [np.zeros(0, np.int64)])
        some = some[np.linalg.norm(self.V[some] - p, axis=1) <= FLAT_M * self.per_m]
        n = self.N[some].sum(axis=0)
        length = float(np.linalg.norm(n))
        return length > 0 and float(n[1]) / length >= FLAT

    def __call__(self, P):
        """For each of the points P, whether it's on the ground."""
        import numpy as np
        P = np.asarray(P, float).reshape(-1, 3)
        if not self.seen:
            return np.zeros(len(P), bool)
        out = self.height(P) < GROUND_M
        for i in np.flatnonzero(out):
            out[i] = self.flat(P[i])
        return out


def label_at(P, others: list) -> int:
    """The index of the point a line's name goes by: of those LABEL along it, the one furthest from the other lines,
    so that the names of lines close together sit apart; the middle one with no other lines."""
    import numpy as np
    n = len(P)
    a = int(LABEL[0] * (n - 1))
    b = max(int(LABEL[1] * (n - 1)), a)
    if not others:
        return (a + b) // 2
    Q = np.vstack(others)
    d2 = ((P[a:b + 1, None, :] - Q[None, :, :]) ** 2).sum(axis=2).min(axis=1)
    return a + int(np.argmax(d2))


# ------------------------------------------------------------------ a mesh's
def shown_faces(mesh_dir: Path, faces: int):
    """Which of a mesh's faces show: not those of the pieces its cleanup hides (meshclean.py). None if they all do, or
    its cleanup isn't of the mesh as it's read here (`faces` of them, in its GLB's order)."""
    import numpy as np
    import meshclean
    record = meshclean.load(mesh_dir)
    if not record or record.get("deleted") or not record.get("removed") or record.get("faces") != faces:
        return None
    try:
        labels = meshclean._read_labels(mesh_dir, record)
    except (OSError, KeyError, ValueError):
        return None
    if len(labels) != faces:
        return None
    keep = np.ones(len(record["pieces"]), bool)
    keep[record["removed"]] = False
    return keep[labels]


def shown_stamp(mesh_dir: Path) -> str:
    """What says a mesh's cleanup is as it was: when it was last written, and how long it is."""
    import meshclean
    try:
        st = (mesh_dir / meshclean.JSON_FILE).stat()
    except OSError:
        return ""
    return f"{st.st_mtime_ns}:{st.st_size}"


def on_rock(centre: list, surface: Surface) -> list:
    """A centre track without its points away from the surface (of the mesh's faces that show: Surface.near()): on a
    piece that's hidden. Its pieces are cut where points go."""
    import numpy as np
    out = []
    for piece in centre or []:
        if not piece:
            continue
        run: list = []
        for row, near in zip(piece, surface.near(np.asarray(piece, float)[:, 1:])):
            if near:
                run.append(row)
            else:
                out.append(run)
                run = []
        out.append(run)
    return [r for r in out if len(r) >= 2]


def load_drawn(mesh_dir: Path) -> dict[str, dict]:
    """The lines drawn by hand on a mesh: {climb id: {p: [[x, y, z]], by, at}}."""
    try:
        got = json.loads((mesh_dir / DRAWN_FILE).read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def draw(mesh_dir: Path, climb: str, points, by: str | None = None, now: float | None = None) -> dict[str, dict]:
    """Keep a climb's line as drawn by hand, in place of any before; with no points, forget it, and its videos'
    line is the climb's again.

    Args:
        points: [[x, y, z]] on the mesh, in its coordinates, from the climb's start to its top: 2 to DRAWN_MOST.
        by: who drew it.

    Returns:
        load_drawn(), after.

    Raises:
        ValueError: they aren't such points.
    """
    import math
    import time
    drawn = load_drawn(mesh_dir)
    if points:
        ok = isinstance(points, list) and 2 <= len(points) <= DRAWN_MOST and all(
            isinstance(p, list) and len(p) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in p)
            for p in points)
        if not ok:
            raise ValueError(f"a line is 2 to {DRAWN_MOST} points on the mesh, each [x, y, z]")
        drawn[climb] = {"p": [[round(float(x), 5) for x in p] for p in points], "by": by, "at": time.time() if now is None else now}
    else:
        drawn.pop(climb, None)
    tmp = mesh_dir / (DRAWN_FILE + ".tmp")
    tmp.write_text(json.dumps(drawn))
    tmp.replace(mesh_dir / DRAWN_FILE)
    return drawn


def put_drawn(mesh_dir: Path, climb: str, one: dict | None) -> dict[str, dict]:
    """Put a climb's line drawn by hand back as it was (one, as load_drawn() gives it), or with None, as none drawn."""
    drawn = load_drawn(mesh_dir)
    if one is None:
        drawn.pop(climb, None)
    else:
        drawn[climb] = one
    tmp = mesh_dir / (DRAWN_FILE + ".tmp")
    tmp.write_text(json.dumps(drawn))
    tmp.replace(mesh_dir / DRAWN_FILE)
    return drawn


def drawn_stamp(mesh_dir: Path) -> str:
    """What says a mesh's hand-drawn lines are the same ones, and its videos merged by editors into one ascent are:
    their points, by climb; the merges (ascents())."""
    drawn, merged = load_drawn(mesh_dir), ascents(mesh_dir)
    said = sorted((c, one.get("p")) for c, one in drawn.items())
    if merged:
        said = [said, sorted(merged.items())]
    return hashlib.sha1(json.dumps(said).encode()).hexdigest()[:12] if drawn or merged else ""


def ascents(mesh_dir: Path, record: dict | None = None) -> dict[str, str]:
    """Videos an editor merged (beta.merge_videos(): one climber's clips of one ascent), by url: the url of the video
    they were merged into. A video merged into none isn't in it."""
    import beta
    edits = beta.load_edits(mesh_dir)
    into = {tag: e["into"] for tag, e in edits.items() if isinstance(e, dict) and e.get("into")}
    if not into:
        return {}
    record = record if record is not None else beta.load(mesh_dir) or {}
    url = {v.get("tag"): v.get("url") for v in record.get("videos") or []}
    return {url[tag]: url[to] for tag, to in into.items() if url.get(tag) and url.get(to)}


def tracks(record: dict | None) -> str:
    """What says a mesh's beta's centre tracks and holds are the same ones: not when beta.json was written, which is
    every few seconds while beta is found."""
    said = hashlib.sha1()
    for v in sorted((record or {}).get("videos") or [], key=lambda v: str(v.get("url"))):
        said.update(json.dumps([v.get("url"), v.get("centre"), v.get("holds")]).encode())
    return said.hexdigest()


def key(tracked: str, of: dict[str, list[str]], shown: str = "", metres_per_unit: float | None = None, drawn: str = "") -> str:
    """What a mesh's lines are made from, to tell when they need making again: its videos' centre tracks and holds
    (tracks()), which videos are of which climb, which of its pieces show (shown_stamp()), its scale (a hold's reach
    is in metres), the lines drawn on it by hand (drawn_stamp()), and VERSION, betagoes.VERSION and the code that makes
    them (codestamp: any change to it makes them again)."""
    import betagoes
    import codestamp
    scale = round(float(metres_per_unit), 4) if metres_per_unit else None
    said = json.dumps([VERSION, betagoes.VERSION, codestamp.of("lines"), tracked, sorted((c, sorted(set(u))) for c, u in of.items()), shown, scale, drawn])
    return hashlib.sha1(said.encode()).hexdigest()[:16]


def load(mesh_dir: Path) -> dict | None:
    try:
        return json.loads((mesh_dir / FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _kept(path: Path, default):
    """A JSON file's contents, or default if it isn't there or can't be read."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def make(mesh_dir: Path, of: dict[str, list[str]], record: dict | None = None, metres_per_unit: float | None = None) -> dict:
    """Make a mesh's lines, and what they say of its videos' holds, and keep them (FILE). The mesh is only read if its
    beta has tracks; if it can't be, it has no lines.

    Args:
        of: each climb's videos' urls, by its id: every climb on the mesh. A mesh of no climb may have its videos as
            one climb, NAMELESS: their holds are told by their goes, but no line or zones of it are kept.
        record: its beta.json, if it's been read already.
        metres_per_unit: its scale, if it's known (reach()).

    Returns:
        The record kept: {key, lines, holds, zones}.
    """
    import numpy as np
    import beta
    record = record if record is not None else beta.load(mesh_dir) or {}
    made_from = key(tracks(record), of, shown_stamp(mesh_dir), metres_per_unit, drawn_stamp(mesh_dir))     # before the mesh is read: a change meanwhile makes them again
    drawn = {cid: one for cid, one in load_drawn(mesh_dir).items() if cid in of and len(one.get("p") or []) >= 2}
    out, changes, zones = {}, {}, {}
    wanted = {u for urls in of.values() for u in urls}
    videos = [v for v in record.get("videos") or [] if v.get("url") in wanted and v.get("holds")]
    try:
        V, F, origin = beta.geometry_or_copy(mesh_dir) if videos or drawn else (None, None, None)
    except ValueError:      # no mesh here that can be read: no lines, rather than trying again each time they're asked for
        V = None
    if V is not None:
        rock = beta.size_of(mesh_dir, V, origin)
        scale = trusted(rock, metres_per_unit)
        far, size = reach(rock, scale), unit(rock, scale)
        shown = shown_faces(mesh_dir, len(F))
        if origin is not None:      # a copy's faces: shown as the GLB's they come from are
            import meshclean
            whole = shown_faces(mesh_dir, (meshclean.load(mesh_dir) or {}).get("faces") or 0)
            shown = whole[origin] if whole is not None and int(origin.max()) < len(whole) else None
        surface = Surface(V, F if shown is None else F[shown], PATCH * size)
        poses, cams = _kept(mesh_dir / beta.POSES_FILE, {}), {c["name"]: c for c in _kept(mesh_dir / "cameras.json", [])}
        told = record.get("videos") or []
        if shown is not None:      # a hold on a piece that's hidden is a ray past the rock's edge: nobody held it
            told = [{**v, "holds": [h if on else {**h, "contacts": []}
                                    for h, on in zip(v["holds"], surface.near(np.asarray([h["p"] for h in v["holds"]], float)))]}
                    if v.get("holds") else v for v in told]
            videos = [v for v in told if v.get("url") in wanted and v.get("holds")]
        # first along where hands went in each stretch they were on the rock, whatever the order: for telling goes by
        prepared: dict[str, dict] = {}
        ground = Ground(V, F if shown is None else F[shown], far / REACH_M, np.asarray([h["p"] for v in videos for h in v["holds"]], float))
        found = {cid: one for cid, one in lines(videos, of, size, far, hand_runs(videos, of, size, far / REACH_M, poses, cams, prepared,
                                                                               surface, OFF * far, ground)).items() if cid not in drawn}
        by_url = {v.get("url"): v for v in told}
        for cid, one in found.items():      # each carried on to its videos' last holds
            one["points"] = to_the_top(one["points"], [by_url[u] for u in of.get(cid) or [] if u in by_url], far, STEP * size)
        for cid, one in drawn.items():      # as drawn, which speaks for every video of its climb
            found[cid] = {"points": _resampled(np.asarray(one["p"], float), STEP * size), "videos": 0, "agree": 0, "near": [], "drawn": True}
        # then, for a climb whose videos' goes can be told by that (or by how high holds are), along where their
        # hands went on those, a send's from start to finish; one nobody had a go at in any of them has none
        ways: dict[str, list] = {}
        by_goes(told, of, {cid: {**one, "p": one["points"], **({"agree": 2} if one.get("drawn") else {})} for cid, one in found.items()},
                far, poses, cams, ways, prepared)
        for cid, one in lines_of_goes(ways, of, size, surface, OFF * far).items():
            if cid in drawn:
                continue
            if one is None:
                found.pop(cid, None)
                continue
            one["points"] = to_the_top(one["points"], [by_url[u] for u in of.get(cid) or [] if u in by_url], far, STEP * size)
            found[cid] = one
        if found:
            every = np.vstack([one["points"] for one in found.values()])
            surface.normals_in(every.min(axis=0) - 4 * PATCH * size, every.max(axis=0) + 4 * PATCH * size)
        laid = {cid: surface.drape(one["points"], size) for cid, one in found.items()}
        for cid, one in found.items():
            P, normals = laid[cid]
            out[cid] = {"p": [[round(float(x), 5) for x in p] for p in P], "n": [[round(float(x), 3) for x in n] for n in normals],
                        "at": label_at(P, [laid[c][0] for c in laid if c != cid]), "videos": one["videos"], "agree": one["agree"],
                        **({"drawn": True} if one.get("drawn") else {})}
        by = {cid: {**found[cid], "p": laid[cid][0], **({"agree": 2} if found[cid].get("drawn") else {})} for cid in found}
        changes = holds_by_lines(record.get("videos") or [], of, by, far, NEAR * size)
        for cid, share in astray(record.get("videos") or [], by, far).items():
            out[cid]["astray"] = round(share, 3)
        went, zones, untold = by_goes(told, of, by, far, poses, cams, prepared=prepared, ascent=ascents(mesh_dir, record))
        changes.update(went)     # a video of one climb is told by its goes, not by the line alone
        for v in record.get("videos") or []:      # and where its goes can't be told, it has no start or finish holds, and
            if v.get("url") in untold:              # only those held climbing (betagoes.prepare()) show
                one = changes.setdefault(v["url"], {"off": [], "roles": {}})
                one["off"] = sorted(set(one["off"]) | set(untold[v["url"]]))
                for h in v.get("holds") or []:
                    role = one["roles"].pop(str(h["id"]), h.get("role"))
                    role = "hand" if role in ("start", "finish") else role
                    if h["id"] not in one["off"] and role != h.get("role"):
                        one["roles"][str(h["id"])] = role
    out.pop(NAMELESS, None)
    zones.pop(NAMELESS, None)
    kept = {"key": made_from, "lines": out, "holds": changes, "zones": zones}
    tmp = mesh_dir / (FILE + ".tmp")
    tmp.write_text(json.dumps(kept))
    tmp.replace(mesh_dir / FILE)
    return kept
