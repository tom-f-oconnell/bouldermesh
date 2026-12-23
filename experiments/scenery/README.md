# Scenery round meshes from web video (Nov 28-29, 2026)

What the videos found for the hardest boulders can give for scenery round a mesh, and three things tried with it. The
backdrop that came of it is `backend/bowl.py` (design.md, "A backdrop from the placed photos"); the rest is here.

## What the videos hold (`census.py`)

47 cached videos (8.3 hours) found for 22 of the list's climbs, each shot classed by how the camera moved (ORB matches
between frames half a second apart: still, explained by a homography, or not) and what a frame of it shows (CLIP,
zero-shot).

| Footage | Share of time |
|---|---|
| Wide on the climb, camera hand-held and following | 33% |
| Wide on the climb, from a tripod | 20% |
| Close on the climber, hands or feet | 21% |
| Talking, gyms, title cards, indoors | 20% |
| Scenery alone | 1.1% |
| Shots under 2 s | 5% |

- No shot goes round a boulder, and none turns on the spot.
- The scenery-only shots (46, in 10 of the 22 climbs' videos) are 3 to 6 s cutaways of the valley, the forest from a
  drone, a village. Only one ends on the boulder: nothing ties the rest to a mesh.
- The 52 meshes placed a median of 118 photos; 33 placed 100 or more.

## A splat against the backdrop, on photos neither was made from (`heldout.py`)

Some placed photos are held out, the backdrop and a splat (`backend/splat.py`, 7,000 steps, as it is) are made from
the rest, and each held-out photo is drawn from its own camera both ways. The score is the mean difference from the
photo, 0 to 255, outside the mesh, people and the photo's edges, after fitting each drawing's colours to the photo's.
One run each: splats' fitting is random, so small differences mean nothing.

| Held out | Photos scored | Backdrop | Splat over it | Splat better in |
|---|---|---|---|---|
| Every 8th photo (neighbours a frame or two away): Tsunami, Soudain Seul | 33 | 32 | 25 | 76% |
| A 60 degree wedge of the ring of cameras: five meshes | 293 | 45 | 45 | 50% |
| ... 10 to 20 degrees round the rock from the nearest photo used | 44 | 50 | 42 | 59% |
| ... 20 to 30 degrees | 116 | 45 | 47 | 50% |
| ... 30 to 45 degrees | 86 | 47 | 48 | 50% |

Beside the photos it was fitted to, the splat is clearly better. A little way round the rock it's no better than the
blurred backdrop, and in the site's viewer, from the view a mesh opens in, it's shards and smears over the backdrop
(crash pads fitted as ground among them). So splats of web photos stay off.

## Denser frames from the shots already tied to the mesh (`dense.py`)

Between two placed frames of one shot, where the camera moved between them, more frames are taken (2 a second) and
placed against the mesh's kept model with `incremental.add()`, each matched only with its video's frames within 12 s.

On Tsunami (one video, 154 placed frames): 153 of 160 new frames were placed in 290 s (26 s of features, 24 s matching
1,713 pairs rather than the 40,400 every photo would make, 239 s registering). The kept model is in the mesh's own
coordinates already.

Fitted with them too, the splat drew the same held-out photos no better: better in 49% of the wedge's 68 and 50% of
every 8th's 16, the median unchanged. The new frames are from where the placed ones already were, so they add no new
sides, which is what the splat lacks.

## Whole videos chained in by time, on an uploader's own (`pans.py`, Dec 3)

Johnny can't lead (52bb12db4c0b): Rye's 11 phone videos (13 min), 207 frames placed by the mesh. Frames at 2 a second
from the whole of each video (1,373), placed against the kept model, each matched only with its video's frames within
6 s, so a pan could be followed frame to frame. All 1,373 were placed (2 h of registering on atlas's 3060; matching on
the CPU needed over 32 GB). None looks further off the rock than the placed ones did:

| Off the rock | Placed before | New |
|---|---|---|
| 0-15 deg | 164 | 877 |
| 15-30 deg | 82 | 435 |
| 30-45 deg | 32 | 61 |
| 45-90 deg | 7 | 0 |

The videos are all of the wall and the climber: chaining works, but there was nowhere new to chain to.

Backdrop seen (`pans_bowl.py`): 28.6% as made now (thinned to 160 photos), 35.9% from all 285 placed, 37.1% with the
new frames too.

Held out (`pans_near.py`, `pans_run.sh`, `heldout.py --extra`), mean error 0-255:

| Held out | Fitted from | Backdrop | Splat over it | Splat better in |
|---|---|---|---|---|
| 60 deg wedge (64 scored, 23 deg from used) | 285 placed | 47.8 | 43.7 | 91% |
| | + 1,373 frames | 52.1 | 44.8 | 72% |
| Every 8th (14 scored) | 285 placed | 35.8 | 22.3 | 71% |
| | + 1,373 frames | 37.2 | 23.9 | 93% |

The new frames don't make the splat better (one run each). Unlike the web photos above, a splat of an uploader's own
photos beat the backdrop on 91% of photos in the held-out wedge. The backdrop "+ frames" is worse because its 160 are
then mostly video frames.

## Should smeared frames count less? (`smeared.py`, Dec 22, 2026)

Since that day the apps' walks take a frame however smeared once one is overdue. Tried on frames of one capture
(269e810c928f, a Pixel 6), all sharp, fitted by themselves with 7,000 steps: its walk (131 frames, a median 0.5 m and 18
degrees apart), and 240 of its photos in a row as a denser one (0.13 m apart). About 40% of those fitted were smeared in
a line by 10 to 45 px (of 1920), either 6 in a row, as over a pan ("runs"), or here and there ("mixed"). Scored on every
6th frame, held back sharp: PSNR in dB, one run each, about 0.2 either way being chance.

| Smeared frames | Walk, runs | (those in runs) | Walk, mixed | Dense, runs | (those in runs) | Dense, mixed |
|---|---|---|---|---|---|---|
| None smeared at all | 19.07 | 19.11 | 19.07 | 19.00 | 18.65 | 19.00 |
| Count as sharp ones | 18.93 | 19.18 | 18.98 | 18.91 | 18.38 | 19.08 |
| Compared coarsely | 18.84 | 19.00 | 18.88 | 18.88 | 18.42 | 18.85 |
| Count less (at least 0.1) | 18.46 | 18.47 | 18.18 | 18.75 | 17.70 | 18.88 |
| Left out | 17.99 | 16.82 | 17.37 | 18.62 | 17.25 | 18.42 |

- Counting them less was worse on the walk, most where only they looked. On the denser one it was worse there too, and
  overall about as far below as chance. SSIM said much the same.
- Counting them less only as far as sharp frames near by show the same (not kept) was no better: 18.23, 18.35, 18.88, 18.49.
- The smear itself cost little: 0.1 dB. A splat this soft draws 8 to 16% of a held-back frame's fine detail anyway.
- Less weight made the drawings a little crisper on the dense walk (9% of the detail, against 8%).

So every fit counts them as sharp ones (`splat.BLUR`, least 1), and the admin page's *Splat fits* tries other settings on
one capture. Real smears may do worse than these, which are straight and have sharp frames' places.

## To run

    python3 experiments/scenery/census.py <video> <frames dir> <out.json>
    # in the machines' image (gsplat, COLMAP, pycolmap), with the repo mounted:
    python3 experiments/scenery/heldout.py <mesh dir> <photos> <masks> <work dir> [--mode every|wedge] [--extra <dense cameras.json>]
    python3 experiments/scenery/dense.py <mesh dir> <project dir> <video> <work dir>
    python3 experiments/scenery/smeared.py <project dir> <out dir> [--scenes runs mixed] [--only less coarse] [--seeds 2]
    python3 experiments/scenery/pans.py <mesh dir> <project dir> <work dir> [--fps 2] [--gpu]   # then pans_run.sh
