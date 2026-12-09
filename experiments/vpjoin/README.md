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

## Lessons

- A loose search window with a loose ratio test lets a far-off camera "fit" everything (many mosaic features onto one
  real feature): matches must be one-to-one, and a placing sane against what was expected.
- The pipeline extracts features at 2400 px, so wide photos lose the fine features that close-ups' coarse ones match.
- An add doesn't retry photos an earlier solve left out.

## Running

In the worker image, with `/work` holding the two models unpacked (`unpacked/`, `rest-unpacked/`: `reconstruction.unpack()`)
and the main mesh's `database.db` (`reconstruction.full_database()`), `/j/t` these scripts, `/j/mainphotos` and `/vp/photos`
the two sets of photos: `s0.py`, `s1b.py s0.json`, `s2.py sim3-rough.json s2a.json 0.9`, then `s2.py` again from the
similarity of the placed photos, and `s5.py`.
