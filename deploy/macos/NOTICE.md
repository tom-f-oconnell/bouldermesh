# What's in this folder

BoulderMesh's tools for an Apple Silicon Mac, built by `deploy/macos/build-tools.sh` of
[BoulderMesh](https://boulderme.sh)'s repository. `tools.json` says which versions. Each part is someone else's work,
under its own licence:

| Part | Where | Licence |
|---|---|---|
| COLMAP 4.2.1, with BoulderMesh's patch (`experiments/mapper/patch_colmap.py`) | `bin/colmap4`, and pycolmap in `python/` | BSD 3-Clause |
| OpenMVS (develop), with BoulderMesh's patches (`patches/openmvs-develop/`) | `bin/InterfaceCOLMAP`, `DensifyPointCloud`, `ReconstructMesh`, `TextureMesh` | AGPL 3 |
| ffmpeg and ffprobe, as Homebrew builds them | `bin/ffmpeg`, `bin/ffprobe` | GPL (Homebrew's build includes GPL parts) |
| Libraries those load (Ceres, Boost, OpenImageIO, CGAL, SuiteSparse, OpenMP's runtime and others), from Homebrew | `lib/` | each its own; Homebrew's formula for each names it |
| Python, from python-build-standalone | `python/` | PSF licence |
| Python packages (PyTorch, torchvision, NumPy, SciPy, OpenCV, Pillow, OpenCLIP, rtmlib, ONNX Runtime, VGGT, xatlas and what they need) | `python/lib/` | each its own, in its `*.dist-info` folder; VGGT's is in [its repository](https://github.com/facebookresearch/vggt) |
| SAM 3D Body's code (Meta), without its weights | `sam-3d-body/` | SAM License (`sam-3d-body/LICENSE`) |
| DINOv3's code (Meta), without its weights | `dinov3/` | DINOv3 License (`dinov3/LICENSE.md`) |
| Node.js | `bin/node` | MIT, with others' parts (`node-LICENSE`) |
| playwright-core, and the Chromium it downloads | `playwright-core/`, `ms-playwright/` | Apache 2.0; Chromium's BSD-style licence and its parts' |

The source of the parts built here is fetched by the build script, at the versions it names: COLMAP's from
<https://github.com/colmap/colmap>, OpenMVS's from <https://github.com/cdcseacave/openMVS>, and BoulderMesh's patches to
both from its own repository. Homebrew's formulas name the source of ffmpeg and of each library.
