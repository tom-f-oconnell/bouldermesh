# Surface lost between a mesh's versions (Dec 9, 2026)

Why meshes made again with more photos came out with less surface (Vanishing Point Boulder, Johnny can't lead, TB1),
measured on the server's meshes and by running the dense and mesh steps again on hal from their kept cameras. What came
of it is in the app: `backend/lostsurface.py`, `camalign.py`, `densecloud.py`, and the two lists `census.py` and
`shown.py` made (`backend/lost_before.json`, `backend/shown_before.json`).

## The scripts

| Script | What it does |
| --- | --- |
| `lost.py OLD NEW m_per_unit tol_m [out.npz]` | An older mesh's shown surface the newer one lacks, the two lined up by the cameras both placed and then ICP; split into hidden by cleanup and not in the GLB. Folders need `mesh.glb`, `cleanup.json`, `cleanup_faces.bin`, `cameras.json`. |
| `census.py ALL pairs.json out.jsonl part parts` | The same over many pairs, as the server judges it (`backend/lostsurface.py`). |
| `shown.py ALL census.jsonl out.json` | From a census, the pieces of current meshes that the cleanup rule hides and an older version showed. |
| `seen.py OLD NEW out.npz` | How many cameras of each version have the lost and the kept surface in frame. |
| `run_kept.py` (in the machines' image) | The dense and mesh steps from a mesh's kept cameras, optionally with only some of them. |
| `densify.py` (in the image) | DensifyPointCloud as the pipeline runs it, with extra arguments (`--view-neighbors-file`). |
| `mvsply.py`, `holes.py` | OpenMVS's dense cloud with each point's views; whether lost surface has dense points near it. |
| `tomesh.py`, `meshsub.py` | Lost surface against an OpenMVS mesh; how much of one mesh another lacks. |
| `union.py` | A dense cloud with another's points added wherever it has none within r, its views renumbered. |
| `piecepx.py MESH` | Each piece's triangle size in the pixels of the photo that sees it largest, against the cleanup rule's density. |
| `view.py` | Pictures of surface points from one of a mesh's cameras, red where lost. |

## What was measured

**Cameras.** A remake places every photo again and keeps the largest model.
- Vanishing Point Boulder: 24 web photos placed before, 286 after an upload of 366; 2 in both. 76% of the old surface is
  gone (15 cm). COLMAP made 3 models (286, 88, 26 photos); the 88's own mesh failed
  ("no record of a model 1": its job started 0.26 s after `rest.json` was first written).
- Of 164 current meshes made from photos an older version lacked, 18 place under 75% of what an older version that
  passed its check placed; 7 share no camera with it (`placement-regressions-2026-12-09.txt`).
- `add.json` exists for 3 meshes of 1,103. The two adds that grew (202 to 279 photos, 115 to 165) lost 0.2% of the
  older version's faces; remakes from scratch lost 3 to 8% (The Falcon, Master Boulder, Johnny can't lead).

**Dense cloud.** From the same cameras it comes out the same to the point (TB1 on hal's 3090: 11,747,023 points and
8,044,859 faces, as on disco's GTX 1080).
- TB1, 12 photos added to 192, cameras the same: 0.02% of the old cloud's points have none of the new within 3 cm.
  Its 2% of lost surface comes from the cameras having been placed again (0.1 to 0.2 degrees apart).
- Johnny can't lead, 207 video frames added to 78 photos, cameras the same: 2.5% of the photos' points have none within
  5 cm, and 2.5% of the photos-only mesh's faces none of the new mesh within 10 cm (12.9% of its surface). 91% of
  those faces have no dense point near them: depth maps that disagree by over 1% of depth knock each other out in
  fusion.
- Photos' neighbour views held as they were (`--view-neighbors-file`): 1.3% in place of 2.5%.
- The photos-only cloud's points added where the new cloud has none within 2 cm (`union.py`), then meshed: 0.16% of
  faces lost in place of 2.5% (1.4% of surface in place of 12.9%), and 0.09% of the new mesh's own.

**Cleanup.** The rule hides pieces by their faces and density against the main piece's, which more photos raise.
- Vanishing Point: 405 of 407 pieces hidden, 5.8 m2, densities 0.003 to 0.04 of the main piece's; their triangles are
  10 to 16 px across in their best photo against the main piece's 6.5.
- Johnny can't lead: 54% of the old surface the new one doesn't show is in its GLB, hidden by the rule.

## The census (all 331 older-version pairs, with `backend/lostsurface.py`)

Older versions' meshes were read from the backup's mount (485 GLBs, 23 GB on hal), each lined up with the current mesh
by the cameras both placed (`camalign.py`, then a bounded ICP), and the share of its shown surface with none of the
current one within 3% of the mesh's size counted (`census.py`).
- 197 of 331 pairs gave a number; 134 didn't: 2 or fewer shared cameras that agree, or cameras not placed alike. Of
  the 197, six current meshes' were of an older mesh that isn't where its cameras' record says (the same cameras, and
  70 to 100% of its surface nowhere near): `compare()` now says such a pair can't be told.
- 10 current meshes that place 90% or more of an older version's photos lack 5 to 25% of its surface: the tier
  *Restore lost surface* (`backend/lost_before.json`, with Johnny can't lead and The Falcon, seen by eye; not TB1,
  whose loss came from its cameras placed again, which a remake from them wouldn't undo).
- 5 current meshes hide pieces an older version showed, by the cleanup rule (`shown.py`, `backend/shown_before.json`):
  Johnny can't lead's two (5% of its old surface), Drifter/Smoking Boulder's (2.6%), All Nice On Ice's (4.9%).

**The cleanup rule was not made absolute.** Judging pieces by their triangles' size in their best photo's pixels
(under 10 px, 2,000 faces or more) would show pieces in 71 of 140 meshes scanned, a median 20% of the main piece's area
and up to 6 times it: far scenery is as fine in its photos as the rock. Pieces are shown where the mesh before showed
that surface instead (`lostsurface.compare(show=True)`).

**The carry in the pipeline** (`pipeline._carry_cloud()`), on Johnny can't lead in the machines' image: its 78 photos
densified alone in 2 min, 269,182 of their 3,882,339 points carried over to the 285 photos' 10,906,909 (1,934 left
out as new photos see past them); 0.11% of the photos-only mesh's faces have none of the new mesh within 10 cm, where
2.5% had. The same from a kept cloud, in 90 s. The kept cloud is 139 MB (12.5 bytes a point).
