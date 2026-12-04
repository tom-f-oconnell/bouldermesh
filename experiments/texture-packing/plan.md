# Faster atlas packing in TextureMesh: benchmark plan

TextureMesh (v2.4.0, the image's build) packs patches with MaxRects, bottom-left rule (`--patch-packing-heuristic 3`,
the default). Each placement scores every patch not yet placed against every free rectangle, so time grows with the
square of the patches: about 46 min at 283k patches; probably many hours of The Crack V4's (1.18M, Dec 4, 2026). The
image's patched build logs `Packed patches N (x%)` at verbosity 3, so packing's time is now measured by itself.

## What matters

- **Speed** of packing alone (the patched build's `Packed patches` line, start to close), at 6 threads.
- **Atlas area**: textures made and their total pixels. Meshes of at least `viewer.repack_faces` faces are packed
  again by xatlas afterwards (texrepack.py), so for those OpenMVS's tightness hardly reaches the site. It still sets
  the GLB's size before the repack, and the size of every mesh too small to be repacked.
- **Same pixels**: packing only moves patches, so a textured mesh should look the same. Check it by rendering a few
  fixed views of each result and comparing them with the baseline's (the viewer's headless screenshot, as the Dev
  tab's comparisons do), and that texrepack still takes each result.

## Candidates

| | What | Change needed |
|---|---|---|
| A | MaxRects bottom-left (3): today's | none |
| B | Skyline, "best speed" (`--patch-packing-heuristic 100`) | an argument |
| C | Other built-in heuristics: MaxRects best short side (0), Guillotine (2xx), Skyline min-waste (110) | an argument |
| D | upstream develop's halfmesh `PackRectangles` (two-tier skyline; footprint packing beside it) | port as a patch, or pack in Python after |
| E | MaxRects with patches sorted by size and placed in order (no scan of all left per placement) | a small patch |

## Meshes

- Small, medium, large from recent jobs' kept reconstructions (texture_again's inputs): about 20k, 100k and 300k patches.
- The Crack V4 (1.18M patches): its work folder on hal, `/data/tom/jobs/ab7a2ab1a14c/job/work`, while it's kept.
- To run every candidate on the same patches, texture once and save the patches' rectangles (a small patch to write
  them out), then pack those rectangles alone in a harness. A full TextureMesh run per candidate is the check after.

## Steps

1. Harness: the rectangles of each test mesh's patches, written by the patched build; each candidate packs them;
   time, texture count and pixels recorded (`experiments/texture-packing/results.jsonl`).
2. The two or three best on speed with atlas area within ~10% of A: full TextureMesh runs on the four meshes,
   renders compared with A's, texrepack run on each.
3. Results on the admin page's Dev tab (render comparisons, a table of times and areas), for the user to judge.
4. If one wins: the image's default (`texture_args()`), with which meshes it touches (only new texturing; no remake
   needed, as only texture layout changes).
