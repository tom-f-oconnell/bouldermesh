# Joining two models of one boulder (Vanishing Point, Dec 9, 2026)

Vanishing Point's upload (366 phone photos) is mostly close-ups in bursts, 5% of the scene's size from the rock, with
web photos and a few wide shots 7-30x farther. COLMAP split it: the main mesh `e1f873bd9707` (286 photos, close-ups of
the lower face's cracks, plus 3 web photos), the left-out side `6e8659cd2ca8` (84: other bursts, wide shots, web
frames). Could the two be joined? Offline only; nothing here is in the pipeline.

## What was measured

| Route | Result |
|---|---|
| The add's registration (`incremental.add()`'s loop) on the 105 left-out photos | 0 placed |
| 3D points both models have (`ties.py`) | 12, no one similarity fits |
| Photos placed in the other model with a 3D point at every matched pixel, depth from the photo's nearby points (`s0.py`) | 7, agreeing to 5-10 degrees only |
| Close-ups shrunk 4/8/12x against 1360 px tiles of wide photos (`small_run.sh`), where both show the same rock | 4-6x the pipeline's inliers across a 4-6x gap; 2 of 30 tied that the pipeline hadn't |
| The same on the main mesh's close-ups against the left-out side's ten widest phone photos | 0 pairs: those don't show the main mesh's rock (0.2% of its points in view, `s1b.py`) |
| Render-and-match (`s2.py`): the main close-ups warped into a web photo's view, matched with it near where expected | 3 web photos placed in the main model on 35-74 inliers |
| The join those three give, each held out (`s5.py`) | 2 degrees, 4-5% of the camera's distance to the rock, scale 1.48-1.63 |

Only web photos see the main mesh's rock from afar, at 25-30x smaller scale; that carries the join, and it is too
loose for one seamless mesh (about 20 cm at 4-5 m), though enough to show where the close-ups sit on the boulder.

## With a learned matcher (ALIKED + LightGlue)

Through the LightGlue package in PyTorch (`lgA.py`, `lgB.py`): the worker image's COLMAP 4.2.1 is built with
`ONNX_ENABLED=OFF`, so its own ALIKED can't run there.

| | SIFT | ALIKED + LightGlue |
|---|---|---|
| Web photos placed in the main model through the mosaic (`lgA.py`) | 3, on 35-74 inliers | 4, on 361-731 (128-244 with no hint of where to look) |
| The join, each photo held out (`s6.py`: its 3D point pairs against the others' similarity) | about 20 cm (5% of the camera's distance) | a median 4-5 cm, 90th percentile 15-20 cm; scale 1.457-1.467 |
| The three YouTube cameras' rotations between the models | 2 degrees apart | 0.4-0.7 degrees apart |

On ordinary pairs (`lgB.py`: all 3,486 pairs of the left-out side's 84 photos, ALIKED at 1600 px with 4,096 keypoints
against the pipeline's GPU SIFT at 2400 px with about 9,800, both counted as matches agreeing with the model's
cameras; `results/pairs-sift-vs-lightglue.txt`):

| Pairs | Tied by SIFT | Tied by LightGlue | Median agreeing matches (SIFT, LightGlue) |
|---|---|---|---|
| one photo up to 1.5x closer (1,058) | 325 | 350 | 432, 662 |
| 1.5-3x closer (885) | 67 | 70 | 213, 277 |
| 3-6x closer (676) | 35 | 4 | 58, 0 |
| 6-12x closer (347) | 4 | 0 | |
| two web photos (105) | 40 | 61 | 65, 425 |
| a phone photo and a web photo (1,035) | 35 | 8 | |

LightGlue took 37 ms a pair on hal's shared 3090 (extraction 0.4 s a photo). It is better at the same scale and far
better across videos' lighting, and gives out past a 3x difference in distance, where SIFT still ties some pairs.

## One mesh from both (Dec 9)

The join made tight enough to mesh, and meshed:

1. **The join from two kinds of evidence** (`both.py`). The tie points in three YouTube frames pin it along the face
   (4-5 px); the main model's sparse points lying on the left-out side's mesh pin it across the face (a median 6.6 mm,
   from 20 mm by the ties alone). Either alone is worse: the ties alone leave it 2 cm off the surface (`join.py`), and
   the surfaces alone slide along the flat face and in scale (`surf.py`: scale 1.59 where the ties say 1.43-1.47, ties
   16-21 px off). Each photo's ties held out, the rock moves 0-3 mm; the weighting varied 10x each way, 1.0-1.4 cm.
   The Mountain Project photo is left out: its own camera in the left-out model is off (its ties 18-20 px off whatever
   is fitted).
2. **The two models as one** (`merge.py`): the left-out model moved by that similarity and written into the main
   model's, ids shifted; 370 photos, 322,344 points, each photo's own points still a median 1.3 px off.
3. **The pipeline's steps from undistorting on** (`run_joined.py`, `kept=` as for a dense-steps-only remake): 28.9M
   dense points, 35.4M faces (the main mesh 28.0M, the left-out side's 7.7M), 143 textures; 49 minutes on hal.

What came out (`look.py`, `seam.py`): every vertex of both meshes is within 1 cm of the joined mesh (medians 0.3 and
0.2 mm). Where both cover the same rock (45% of the joined mesh), the joined surface is the close-ups': 99% of it
within 1 mm of the main mesh's, as smooth as the main mesh alone (0.05 mm against 0.04), so nothing is doubled. The two
source surfaces are a median 7.5 mm apart there (90th percentile 2.1 cm), which is the step to expect at the edges of
the detailed patches.

Not done: a bundle adjustment over both models with the ties as real observations (the join stays one rigid move, so
what each model bends by on its own stays); the 14 photos in neither model and the 6 of the third.

## Built into the pipeline (Dec 9)

`backend/joinmodels.py` is this join as a step of every reconstruction whose mapper makes more than one model
(`pipeline._join_models()`); [design.md](../../design.md#models-the-mapper-makes-apart-joined-backendjoinmodelspy-dec-9-2026)
has what it does and its gates. What building it in found:

| Tried on | Result |
|---|---|
| The two models here, from a start knocked 11% off | 3 frames tied by 450-600 points each; a 4th photo (Mountain Project, weak in its own model) tied by 852 and 6 degrees off the rest, left out by the agreement check |
| The same, fitted with the pipeline's own dense cloud of the smaller model (44 s) | scale 1.447, ties 3.0-3.2 px of 1920, surfaces 5 mm apart; 1.9 cm from `sim3-both.json`, each with the same residuals |
| The main model and a model of the 84 left-out photos made from one database, through `_join_models()` | joined in 303 s: ties 0.09% of a photo off, surfaces 0.15% of the scene apart, steady to 0.04% with a frame left out; 370 photos |
| All 391 photos placed again by today's pipeline | models of 324, 68 and 26 photos *sharing* 20 photos pairwise: not this case. Rigidly they don't fit (1.09% of a photo off), so COLMAP's `model_merger` and a bundle adjustment join them (`merge_shared()`): 378 photos, points 1.26 px off as before |

The fit has more than one answer here: starts, clouds and held-out frames land 1-2 cm apart along the face, with the
same residuals. Three tied frames, two of one video, don't say more.

`sheets.py <out> <photos> "label=mesh folder" ... -- <photo> ...` draws meshes side by side from the same photos' cameras,
each in its own frame (shaded, then textured): how the 378-photo mesh was compared with the live one.

## Lessons

- A loose search window with a loose ratio test lets a far-off camera "fit" everything (many mosaic features onto one
  real feature): matches must be one-to-one, and a placing sane against what was expected.
- The pipeline extracts features at 2400 px, so wide photos lose the fine features that close-ups' coarse ones match.
- An add doesn't retry photos an earlier solve left out.

## Running

In the worker image, with `/work` holding the two models unpacked (`unpacked/`, `rest-unpacked/`: `reconstruction.unpack()`)
and the main mesh's `database.db` (`reconstruction.full_database()`), `/j/t` these scripts, `/j/mainphotos` and `/vp/photos`
the two sets of photos: `s0.py`, `s1b.py s0.json`, `s2.py sim3-rough.json s2a.json 0.9`, then `s2.py` again from the
similarity of the placed photos, and `s5.py`. For the learned matcher: LightGlue's repository on `PYTHONPATH` with kornia,
`DUMP=1 s2.py sim3-final.json x.json 0.7` (mosaics with a 3D point a pixel), `lgA.py`, `s6.py lgA.json out.json`; `lgB.py 1600 4096`.
