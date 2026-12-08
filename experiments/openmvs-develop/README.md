# OpenMVS develop vs the image's v2.4.0

The image builds OpenMVS v2.4.0 (Dockerfile's `mvs24` stage), with patches: a sampling fix upstream made after 2.4.0,
and `patches/openmvs-texture.patch` (progress, live thread count, quicker seam levelling and merging). Upstream's
develop (here 8dad1e7, Dec 2026) has ~300 commits since. Among them are LBP view labelling in O(labels) (#1314), the
halfmesh patch packer, Interface v8 and smoothness coupling in the GPU PatchMatch (#1333). Before switching to it, and
before sending our texture fixes upstream against it, check that it makes meshes no worse and no slower.

## Building it

`Dockerfile` here builds develop the way upstream's CI does, with vcpkg (pinned to CI's commit), statically. develop
needs libraries Ubuntu 24.04 doesn't have (halfmesh, PoseLib, TinyEXIF, TinyNPY, nanoflann's newer API). It makes a
CPU build (`/opt/mvs-OFF`) and a CUDA build (`/opt/mvs-ON`), as the image's stage does. The first build takes about 1-2
h on 8 cores (vcpkg compiles OpenCV, Ceres, CGAL's dependencies, Boost); later ones are cached.

    docker build -t bm-mvs-develop:8dad1e7 experiments/openmvs-develop

This folder's Dockerfile applies the patches in `patches/` here, if any: ours have moved to the repo's
`patches/openmvs-develop/`, which the image's `mvsdev` stage applies.

## What to compare

For each test project, run from the same undistorted COLMAP model (pipeline's `dense/`, so COLMAP plays no part):

| Step | Tool | Measure |
|---|---|---|
| Depth maps + fusion | DensifyPointCloud (CUDA) | time, points, GPU memory |
| Mesh | ReconstructMesh | time, faces |
| Texture | TextureMesh (CPU) | time per stage (`-v 3`), patches, textures |

Then compare the meshes' shapes (the site's compare page, two GLBs laid over each other and coloured by distance)
and their textures (renders from fixed views, on the admin page's Dev tab).

- **Projects:** the A/B set (server `AB_DEFAULT`: Drifter's 240 photos, Caveman, Double Orifice and two more) for
  ordinary meshes; The Crack V4 (texture test set `the-crack-v4`) for the largest.
- **TextureMesh alone** can be compared with the texture tests on the admin page, with develop's TextureMesh and its
  libraries copied out of this image into the server's `data/texturetests/builds/develop/`.
- **Densify and meshing** need a GPU and the projects' dense/ folders: on hal, one project at a time.

## If develop is switched to

Meshes made from then on would differ in their depth maps and so their shape (#1333). That alone doesn't call for
raising `MESH_RULES`: older meshes stay as they are unless the comparison finds develop's clearly better.

## Results (Dec 4, five A/B projects on hal)

| project | densify ours/dev (s) | mesh ours/dev (s) | texture ours/dev (s) | faces ours/dev |
|---|---|---|---|---|
| d917abd870b7 | 19 / 13 | 12 / 8 | 14 / 11 | 360k / 365k |
| 9fc4f1472128 | 16 / 9 | 10 / 7 | 10 / 8 | 340k / 347k |
| 9f3b4b740847 | 61 / 42 | 64 / 47 | 46 / 55 | 1.61M / 1.80M |
| ce7571e0a4a3 | 47 / 41 | 64 / 46 | 77 / 82 | 1.58M / 1.55M |
| cf58448c395a | 155 / 55 | 117 / 78 | 103 / failed | 3.47M / - |

Develop's densify and meshing were quicker on every project. Its TextureMesh was slower on the two big ones (ours has
our speedups) and failed on cf58 only because it lacks our `--patch-packing-heuristic 300`: the patch must be ported
first. Renders of each from the same views are on the Dev tab ("OpenMVS develop vs ours: same photos, same views"):
develop's meshes have raggeder edges and more holes on some.

**Why develop's meshes have holes (Dec 5).** It's develop's ReconstructMesh, not its depth maps: our 2.4.0 point
cloud meshed by develop's ReconstructMesh has the same holes, while `--fusion-filter 2`, `--postprocess-dmaps` 0/3/7
and develop built without #1333 change nothing. Of ReconstructMesh's new defaults (`--adaptive-sigma`,
`--canonical-rescale`, `--smooth 10`, `--max-edge-scale 2`), only `--max-edge-scale` matters: it removes long-edged
faces with surface close behind them ("lids over cavities"), and on rock that tears real surface out.

| project | kept surface (m²), ours / develop / develop with `--max-edge-scale 0` | open-edge length per √area |
|---|---|---|
| 9f3b4b740847 | 51.9 / 44.6 / 52.1 | 21.3 / 26.4 / 9.2 |
| d917abd870b7 | 91.7 / 78.2 / 92.3 | 4.9 / 6.7 / 5.4 |
| ce7571e0a4a3 | 76.8 / 59.1 / 70.5 | 11.5 / 8.3 / 6.0 |

So when switching, `MVS24_MESH` gets `--max-edge-scale 0`. Renders: Dev tab, "OpenMVS develop: the holes come from its
lid removal".

## Our patches on develop (patches/openmvs-develop/, applied by the Dockerfile)

Ported from `patches/openmvs-texture.patch` (v2.4.0) on Dec 4, as commits on 8dad1e7 (branch `bouldermesh-develop` in
~/src/openMVS):

1. progress of the long atlas stages at verbosity 3;
2. local seam levelling visits only each patch's own seam vertices (8.1 s to 1.3 s on a 740k-face scene);
3. contained patches merged view by view, from each view's patches sorted by their left edge;
4. `OPENMVS_THREADS_FILE`: a running TextureMesh's thread count, read between blocks of work.

1-3 were sent upstream on Dec 8 as cdcseacave/openMVS#1337, #1338 and #1339, reworked to its style. The patches here
are those final versions (branch `bouldermesh-develop` again), with 4 on top. The merge no longer prints progress (it
takes about a second), so TextureMesh prints no "Merged overlapping patches" lines under develop. On a 1.8M-face mesh,
single-threaded, seam levelling's output was byte-identical to develop's and took 2m 9s instead of 8m 35s.

Not ported: the LBP labelling's O(views) messages (upstream since 610562a) and the one-pass packing
(`--patch-packing-heuristic 300`): develop packs patches' masks in spatial groups instead, and has no such option, so
the pipeline mustn't pass it to develop. On the 740k-face scene the ported build's textures match unpatched develop's
(median colour difference 0.5 of 255) and it took 36 s against 39 s.

Rebuilding after changing them needn't take hours: run the built image (bm-mvs-develop:8dad1e7), copy the changed
sources into /opt/openMVS, `cmake --build` and `cmake --install` each of build-OFF and build-ON, and `docker commit` it
(as bm-mvs-develop:8dad1e7-bm, which `bundle.sh <dir> 8dad1e7-bm` takes).

**The Crack V4 (25.7M faces, 907 photos) on hal, 12 threads, Dec 4:** textured in 18 min (our v2.4.0 build: 35 min on a
16-vCPU r6a), peak 47 GB. The view choice took 14 min of it; seam levelling 2 min; merging 0.2 s; develop's packing
(spatial groups of masks) 4 min for 709k patches into 30 textures of 4096, so our one-pass packing isn't needed there.


## Switched (Dec 5)

The image builds develop with these patches (the Dockerfile's `mvsdev` stage, deploy/build.sh's default `MVS=dev`).
pipeline.py tells develop by ReconstructMesh's `--max-edge-scale` (`mvs_develop()`): it gives it `--gpu-device`, `--max-edge-scale 0`
(`MVS_DEV_MESH`), no `--patch-packing-heuristic`, and takes the Y-up turn develop puts in its GLBs' node back out
(`plain_glb()`). Its texturing was judged by eye on Dec 5 (largely as good or better; the sky-coloured rims both had
are now masked: skymask.py). `MESH_RULES`, `PIPELINE_VERSION` and `TEXTURE_VERSION` weren't raised; the pipeline
record says `openmvs_develop`.
