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

## To run

    python3 experiments/scenery/census.py <video> <frames dir> <out.json>
    # in the machines' image (gsplat, COLMAP, pycolmap), with the repo mounted:
    python3 experiments/scenery/heldout.py <mesh dir> <photos> <masks> <work dir> [--mode every|wedge] [--extra <dense cameras.json>]
    python3 experiments/scenery/dense.py <mesh dir> <project dir> <video> <work dir>
