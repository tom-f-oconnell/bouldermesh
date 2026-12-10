#!/bin/bash
# Builds what an Apple Silicon Mac needs to run BoulderMesh's jobs without Docker (backend/native.py), into one folder
# that works wherever it's put, and packs it:
#     deploy/macos/build-tools.sh            # on an Apple Silicon Mac with Homebrew and Xcode's command line tools
# What the machines' image holds (the Dockerfile), built for macOS:
# - COLMAP 4.2.1 with our patch (experiments/mapper/patch_colmap.py), on Homebrew's Ceres, without CUDA: bin/colmap4.
# - pycolmap from the same patched source, for adding photos to a mesh's kept model (backend/incremental.py).
# - OpenMVS's develop at the image's commit with our TextureMesh patches (patches/openmvs-develop), built as upstream's
#   CI builds it for macOS (vcpkg's libraries, linked statically), with OpenMP and its Metal backend, which makes depth
#   maps on the Mac's GPU: bin/InterfaceCOLMAP, DensifyPointCloud, ReconstructMesh, TextureMesh.
# - Python (python-build-standalone's, which runs from any folder) with the packages jobs import: torch (whose macOS
#   build has MPS, the Mac's GPU), OpenCV, CLIP, rtmlib on onnxruntime, VGGT, xatlas: python/.
# - node (meshes' copies for viewing) with playwright-core and its Chromium (their pictures), ffmpeg and ffprobe.
# Every library those load that macOS doesn't have itself is copied to lib/ and found from there, and everything is
# signed ad hoc, as Apple Silicon runs nothing unsigned. Then deploy/macos/verify_tools.py checks the folder, and fails
# the build over anything missing: a tool that doesn't start, a library still found outside the folder, OpenMVS without
# OpenMP or Metal, torch without MPS.
# OUT: the folder made (./bouldermesh-tools). WORK: where it builds (./build-macos-tools); a step finished there isn't
# done again. JOBS: compiles at once. VCPKG_CACHE: where vcpkg keeps the libraries it has built, for the next run.
# TRIPLET: vcpkg's (arm64-osx-release, which leaves out debug builds of each library).
# The first build takes 1 to 2 hours, most of it vcpkg's libraries and COLMAP.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
OUT=${OUT:-$PWD/bouldermesh-tools}
WORK=${WORK:-$PWD/build-macos-tools}
JOBS=${JOBS:-$(sysctl -n hw.ncpu)}
TRIPLET=${TRIPLET:-arm64-osx-release}
VCPKG_CACHE=${VCPKG_CACHE:-$WORK/vcpkg-cache}

COLMAP_TAG=4.2.1
OPENMVS_COMMIT=8dad1e7                                      # the Dockerfile's mvsdev stage's
VCPKG_COMMIT=9eec002df1cd109f8f104cd966a763daf9751489       # as upstream's CI at that commit
PYTHON=3.12                                                 # Ubuntu 24.04's, as the image
TORCH=2.14.1                                                # the Dockerfile's TORCH_VERSION
NUMPY=1.26.4                                                # Ubuntu 24.04's: VGGT and rtmlib want numpy below 2
OPENCV=4.10.0.84                                            # the last opencv-python-headless that takes numpy 1.26
VGGT=a288dd0f14786c93483e45524328726ab7b1b4ce               # the Dockerfile's
PLAYWRIGHT=1.48.2                                           # the Dockerfile's
NODE_LINE=v22                                               # the newest of this line, by its SHASUMS256.txt

[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || { echo "this builds for Apple Silicon Macs, on one" >&2; exit 1; }
command -v brew > /dev/null || { echo "it needs Homebrew (https://brew.sh)" >&2; exit 1; }
VERSION=$(sed -nE 's/^MAC_TOOLS = ([0-9]+).*/\1/p' "$REPO/backend/native.py")
[ -n "$VERSION" ] || { echo "backend/native.py doesn't say MAC_TOOLS" >&2; exit 1; }
# everything built here runs on this macOS or newer, as Homebrew's libraries do
export MACOSX_DEPLOYMENT_TARGET="$(sw_vers -productVersion | cut -d. -f1).0"
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 HOMEBREW_NO_ENV_HINTS=1
mkdir -p "$OUT/bin" "$OUT/lib" "$WORK" "$VCPKG_CACHE"
say() { printf '\n== %s (%s)\n' "$*" "$(date +%H:%M:%S)"; }
done_() { [ -e "$WORK/.done-$1" ]; }
mark() { touch "$WORK/.done-$1"; }

# A tool's libraries that macOS doesn't have itself, copied to lib/ and found from there (by where the tool is: every
# tool is in bin/, so one prefix serves them all and the libraries that load each other), and Homebrew's own search
# paths taken out. dylibbundler asks at the terminal for a library it can't find: with none, it fails instead.
# They're gathered in a folder of the tool's own, and only those lib/ lacks are moved in: a library there already is
# the same one (a library's copy differs by nothing the tool that needed it decides), and a file macOS has run once
# mustn't change underneath it, which remembers the signature it had.
bundle() {
    local bin=$1 name gathered f d
    shift
    name=$(basename "$bin")
    gathered="$WORK/gathered-$name"
    local search=()
    for d in "$@"; do search+=(-s "$d"); done
    dylibbundler -od -b -x "$bin" -d "$gathered" -p "@executable_path/../lib/" ${search[@]+"${search[@]}"} \
        < /dev/null > "$WORK/bundle-$name.log" 2>&1 \
        || { tail -30 "$WORK/bundle-$name.log" >&2; echo "couldn't gather $name's libraries" >&2; exit 1; }
    for f in "$bin" "$gathered"/*; do
        [ -e "$f" ] || continue
        once "$f"
        [ "$f" = "$bin" ] || [ -e "$OUT/lib/$(basename "$f")" ] || mv "$f" "$OUT/lib/"
    done
}
# A file's search paths (LC_RPATH), and each of them left in it once: dylibbundler makes every one a library had the
# same path (lib/), and macOS 15.4 on loads nothing that names a search path twice ("duplicate LC_RPATH").
rpaths() { otool -l "$1" | awk '/LC_RPATH/{getline; getline; print $2}'; }
once() {
    local f=$1 r n
    rpaths "$f" | sort | uniq -d | while IFS= read -r r; do
        n=$(rpaths "$f" | grep -c -x -F -- "$r" || true)
        while [ "$n" -gt 1 ]; do
            install_name_tool -delete_rpath "$r" "$f" 2> /dev/null || { echo "couldn't take a repeated search path out of $f" >&2; exit 1; }
            n=$((n - 1))
        done
        codesign --force --sign - "$f" > /dev/null 2>&1 || { echo "couldn't sign $f" >&2; exit 1; }
    done
}
# The libraries a file names in lib/ that aren't there.
lacking() {
    otool -L "$1" | awk 'NR > 1 {print $1}' | grep '^@executable_path/\.\./lib/' | while IFS= read -r n; do
        [ -e "$OUT/lib/${n##*/}" ] || echo "    $(basename "$1") names ${n##*/}, which lib/ lacks"
    done || true
}
# A tool just gathered starts (starts <tool> <what it prints, a pattern> <arguments>), or this says what dyld said and
# what's wrong with what it names. The build goes on, to say what else is wrong, and fails at its end.
rm -f "$WORK/not-starting"
starts() {
    local bin="$OUT/bin/$1" words=$2 out
    shift 2
    out=$("$bin" "$@" 2>&1 < /dev/null || true)
    grep -q -E -- "$words" <<< "$out" && return 0
    basename "$bin" >> "$WORK/not-starting"
    (
        set +e +o pipefail
        echo "$(basename "$bin") DOESN'T START:"
        head -12 <<< "$out"
        named=$(sed -nE 's/.*Library not loaded: .*\/([^/ ]+)$/\1/p' <<< "$out" | head -1)
        for f in "$bin" ${named:+"$OUT/lib/$named"}; do
            echo "-- $f"
            ls -la "$f"
            file -b "$f"
            codesign --verify --verbose=2 "$f" 2>&1 | head -4
            otool -l "$f" | grep -A2 LC_RPATH | grep path
            otool -L "$f" | head -70
        done
        echo "-- named, and not in lib/:"
        for f in "$bin" "$OUT"/lib/*; do lacking "$f"; done
        echo "-- lib/:"
        ls "$OUT/lib" | tr '\n' ' '
        echo
        echo "-- what gathering said:"
        grep -n -i -E -B2 -A2 'error|cannot|not found|does not exist' "$WORK/bundle-$(basename "$bin").log" | head -80
    ) >&2
}
brew_prefix=$(brew --prefix)
unbrew() {      # a file's search paths (LC_RPATH) under Homebrew or the build, which another Mac hasn't
    local f=$1 rpath
    rpaths "$f" | while IFS= read -r rpath; do
        case "$rpath" in "$brew_prefix"/*|"$WORK"/*|/usr/local/*) install_name_tool -delete_rpath "$rpath" "$f" 2> /dev/null || true ;; esac
    done
}

if ! done_ brew; then
    say "Homebrew's packages"
    # COLMAP's, as its own macOS build installs them (but Qt and GLEW: no window here), OpenMVS's as its CI does, and
    # ffmpeg, dylibbundler and uv (which fetches the Python)
    brew install cmake ninja boost eigen openimageio curl metis glog googletest ceres-solver cgal sqlite3 libomp \
        automake autoconf autoconf-archive libtool pkg-config dylibbundler ffmpeg uv
    brew link --force libomp || true
    mark brew
fi
export OpenMP_ROOT="$(brew --prefix libomp)"

# ---- Python, first: pycolmap is built against it
PY="$OUT/python/bin/python3"
if ! done_ python; then
    say "Python $PYTHON"
    rm -rf "$WORK/py" "$OUT/python"
    uv python install "$PYTHON" --install-dir "$WORK/py"
    pydir=$(find "$WORK/py" -maxdepth 1 -type d -name "cpython-$PYTHON.*" | head -1)
    [ -n "$pydir" ] || { ls -la "$WORK/py" >&2; echo "uv didn't install a Python $PYTHON there" >&2; exit 1; }
    cp -R "$pydir" "$OUT/python"
    rm -f "$OUT/python/lib/python$PYTHON/EXTERNALLY-MANAGED"
    "$PY" -c "import sys, ssl, sqlite3; print('python', sys.version)"
    mark python
fi
pip() { "$PY" -m pip install --no-cache-dir --disable-pip-version-check "$@"; }

if ! done_ packages; then
    say "Python's packages"
    "$PY" -m ensurepip --upgrade > /dev/null 2>&1 || true
    pip "numpy==$NUMPY" scipy pillow "opencv-python-headless==$OPENCV"
    pip "torch==$TORCH" torchvision
    pip open_clip_torch
    # as the Dockerfile: rtmlib and VGGT without their declared dependencies, which would replace numpy and OpenCV
    pip --no-deps rtmlib onnxruntime
    pip flatbuffers protobuf coloredlogs humanfriendly sympy packaging tqdm einops safetensors huggingface_hub
    pip --no-deps "https://github.com/facebookresearch/vggt/archive/$VGGT.zip"
    pip xatlas==0.0.11
    "$PY" -c "import numpy, scipy, cv2, PIL, torch, torchvision, open_clip, rtmlib, onnxruntime, vggt.models.vggt, xatlas
assert numpy.__version__ == '$NUMPY', numpy.__version__
print('numpy', numpy.__version__, 'opencv', cv2.__version__, 'torch', torch.__version__, 'onnxruntime', onnxruntime.__version__)"
    mark packages
fi

# ---- SAM 3D Body's code and DINOv3's, for climbers' bodies (backend/body.py): as the Dockerfile has them, at its
# commits. Their weights aren't here: the server hands those to approved machines.
SAM_COMMIT=b5c765a0d89d789985e186d396315e7590887b94
DINOV3_COMMIT=6876159a11b4df116f30f667f8c9888617df0751
if ! done_ body; then
    say "SAM 3D Body's code"
    pip pytorch-lightning==2.6.6 roma==1.8.0 timm==1.0.31 yacs==0.1.8 omegaconf==2.3.1 hydra-core==1.3.8 braceexpand==0.1.7 termcolor==3.3.0
    rm -rf "$OUT/sam-3d-body" "$OUT/dinov3"
    curl -fsSL "https://github.com/facebookresearch/sam-3d-body/archive/$SAM_COMMIT.tar.gz" | tar xz -C "$OUT"
    mv "$OUT/sam-3d-body-$SAM_COMMIT" "$OUT/sam-3d-body"
    curl -fsSL "https://github.com/facebookresearch/dinov3/archive/$DINOV3_COMMIT.tar.gz" | tar xz -C "$OUT"
    mv "$OUT/dinov3-$DINOV3_COMMIT" "$OUT/dinov3"
    test -f "$OUT/sam-3d-body/LICENSE" && test -f "$OUT/sam-3d-body/notebook/images/dancing.jpg" && test -f "$OUT/dinov3/hubconf.py"
    # the packages above mustn't have replaced numpy or torch with others
    "$PY" -c "import sys, numpy, torch
assert numpy.__version__ == '$NUMPY' and torch.__version__.split('+')[0] == '$TORCH', (numpy.__version__, torch.__version__)
sys.path.insert(0, '$OUT/sam-3d-body')
from sam_3d_body import SAM3DBodyEstimator, load_sam_3d_body
import scipy.optimize, scipy.spatial, scipy.spatial.transform
torch.hub.load('$OUT/dinov3', 'dinov3_vits16', source='local', pretrained=False)
print('SAM 3D Body and DINOv3 import')"
    mark body
fi

# ---- COLMAP
if ! done_ colmap; then
    say "COLMAP $COLMAP_TAG"
    rm -rf "$WORK/colmap"
    git clone -q --depth 1 --branch "$COLMAP_TAG" https://github.com/colmap/colmap.git "$WORK/colmap"
    "$PY" "$REPO/experiments/mapper/patch_colmap.py" "$WORK/colmap"
    cmake -S "$WORK/colmap" -B "$WORK/colmap/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=-O3 \
        -DCMAKE_INSTALL_PREFIX="$WORK/colmap-install" \
        -DCUDA_ENABLED=OFF -DONNX_ENABLED=OFF -DGUI_ENABLED=OFF -DOPENGL_ENABLED=OFF -DMVS_ENABLED=OFF -DTESTS_ENABLED=OFF \
        -DCASPAR_ENABLED=OFF -DDOWNLOAD_ENABLED=OFF -DCCACHE_ENABLED=OFF
    cmake --build "$WORK/colmap/build" -j "$JOBS"
    rm -rf "$WORK/colmap-install" && cmake --install "$WORK/colmap/build" > /dev/null     # its libraries, for pycolmap to link
    cp "$WORK/colmap/build/src/colmap/exe/colmap" "$OUT/bin/colmap4"
    bundle "$OUT/bin/colmap4"
    starts colmap4 "COLMAP $COLMAP_TAG" -h
    mark colmap
fi

if ! done_ pycolmap; then
    say "pycolmap, from the same source"
    rm -rf "$WORK/wheels" "$WORK/wheels-own" "$WORK/pycolmap-build"
    pip scikit-build-core "pybind11==3.0.4" delocate
    # pycolmap links the COLMAP installed above, found by its CMake package
    colmap_dir=$(dirname "$(find "$WORK/colmap-install" -name colmap-config.cmake | head -1)")
    [ -f "$colmap_dir/colmap-config.cmake" ] || { echo "COLMAP's install has no colmap-config.cmake" >&2; exit 1; }
    (cd "$WORK/colmap" && CMAKE_BUILD_PARALLEL_LEVEL="$JOBS" "$PY" -m pip wheel --no-cache-dir --no-build-isolation --no-deps \
        -w "$WORK/wheels" . -Ccmake.define.GENERATE_STUBS=OFF -Ccmake.define.CCACHE_ENABLED=OFF -Cbuild-dir="$WORK/pycolmap-build" \
        -Ccmake.define.colmap_DIR="$colmap_dir" \
        -Ccmake.define.CUDA_ENABLED=OFF -Ccmake.define.ONNX_ENABLED=OFF -Ccmake.define.CASPAR_ENABLED=OFF \
        -Ccmake.define.DOWNLOAD_ENABLED=OFF -Ccmake.define.GUI_ENABLED=OFF -Ccmake.define.OPENGL_ENABLED=OFF \
        -Ccmake.define.CMAKE_BUILD_TYPE=Release -Ccmake.build-type=Release)
    # its libraries into the wheel itself, as delocate does for every macOS wheel on PyPI
    "$PY" -m delocate.cmd.delocate_wheel -w "$WORK/wheels-own" "$WORK"/wheels/pycolmap-*.whl
    pip --no-deps --force-reinstall "$WORK"/wheels-own/pycolmap-*.whl
    "$PY" -c "import pycolmap; assert pycolmap.__version__.startswith('$COLMAP_TAG'), pycolmap.__version__; print('pycolmap', pycolmap.__version__)"
    mark pycolmap
fi

# ---- OpenMVS
if ! done_ openmvs; then
    say "OpenMVS develop ($OPENMVS_COMMIT), its libraries by vcpkg"
    if [ ! -x "$WORK/vcpkg/vcpkg" ]; then
        rm -rf "$WORK/vcpkg"
        git clone -q https://github.com/microsoft/vcpkg.git "$WORK/vcpkg"
        git -C "$WORK/vcpkg" checkout -q "$VCPKG_COMMIT"
        "$WORK/vcpkg/bootstrap-vcpkg.sh" -disableMetrics
    fi
    export VCPKG_ROOT="$WORK/vcpkg" VCPKG_BINARY_SOURCES="clear;files,$VCPKG_CACHE,readwrite"
    rm -rf "$WORK/openMVS"
    git clone -q https://github.com/cdcseacave/openMVS.git "$WORK/openMVS"
    git -C "$WORK/openMVS" checkout -q "$OPENMVS_COMMIT"
    for p in "$REPO"/patches/openmvs-develop/*.patch; do git -C "$WORK/openMVS" apply "$p"; done
    for sign in patchSeamOffsets 'remove the joined patches' 'Leveled patch borders'; do
        grep -q "$sign" "$WORK/openMVS/libs/MVS/SceneTexture.cpp" || { echo "our TextureMesh patches didn't all apply ($sign)" >&2; exit 1; }
    done
    grep -rq OPENMVS_THREADS_FILE "$WORK/openMVS/libs/MVS/" || { echo "the OPENMVS_THREADS_FILE patch didn't apply" >&2; exit 1; }
    # static, so each tool holds OpenMVS's own libraries (its build then leaves whole-program optimisation to us: off,
    # as in upstream's shared build, the image's: a static link with it takes more memory than GitHub's runners have)
    cmake -S "$WORK/openMVS" -B "$WORK/openMVS/make" -G Ninja -DCMAKE_BUILD_TYPE=Release -DVCPKG_ROOT="$VCPKG_ROOT" \
        -DVCPKG_TARGET_TRIPLET="$TRIPLET" -DBUILD_SHARED_LIBS=OFF -DOpenMVS_ENABLE_IPO=OFF -DOpenMVS_USE_CUDA=OFF \
        -DOpenMVS_USE_PYTHON=OFF -DOpenMVS_BUILD_VIEWER=OFF -DOpenMVS_USE_BREAKPAD=OFF -DOpenMVS_ENABLE_TESTS=OFF \
        -DOpenMVS_USE_SIFTGPU=OFF -DCMAKE_INSTALL_PREFIX="$WORK/openMVS/installed" 2>&1 | tee "$WORK/openmvs-configure.log"
    grep -q "Found OpenMP" "$WORK/openmvs-configure.log" || { echo "OpenMVS was configured without OpenMP: every step would run on one core" >&2; exit 1; }
    grep -q "Enabling Metal compute backend" "$WORK/openmvs-configure.log" || { echo "OpenMVS was configured without Metal: depth maps would never use the GPU" >&2; exit 1; }
    rm -rf "$WORK/vcpkg/buildtrees" "$WORK/vcpkg/downloads"
    cmake --build "$WORK/openMVS/make" -j "$JOBS"
    cmake --install "$WORK/openMVS/make" > /dev/null
    for t in InterfaceCOLMAP DensifyPointCloud ReconstructMesh TextureMesh; do
        f=$(find "$WORK/openMVS/installed" -type f -name "$t" | head -1)
        [ -n "$f" ] || { echo "OpenMVS's build made no $t" >&2; exit 1; }
        cp "$f" "$OUT/bin/$t"
        strip -x "$OUT/bin/$t"
        bundle "$OUT/bin/$t" "$WORK/openMVS/installed/lib" "$WORK/openMVS/installed/lib/OpenMVS" "$OpenMP_ROOT/lib"
        starts "$t" "working-folder|Generic options" --help
    done
    mark openmvs
fi

# ---- node, Chromium, ffmpeg
if ! done_ node; then
    say "node, playwright-core $PLAYWRIGHT and its Chromium"
    sums=$(curl -fsSL "https://nodejs.org/dist/latest-$NODE_LINE.x/SHASUMS256.txt")
    name=$(printf '%s\n' "$sums" | awk '/-darwin-arm64\.tar\.gz$/ {print $2}')
    want=$(printf '%s\n' "$sums" | awk '/-darwin-arm64\.tar\.gz$/ {print $1}')
    [ -n "$name" ] || { echo "nodejs.org lists no $NODE_LINE for darwin-arm64" >&2; exit 1; }
    curl -fsSL -o "$WORK/$name" "https://nodejs.org/dist/latest-$NODE_LINE.x/$name"
    [ "$(shasum -a 256 "$WORK/$name" | cut -d' ' -f1)" = "$want" ] || { echo "$name isn't the file nodejs.org lists" >&2; exit 1; }
    rm -rf "$WORK/node" && mkdir -p "$WORK/node" && tar -xzf "$WORK/$name" -C "$WORK/node" --strip-components=1
    cp "$WORK/node/bin/node" "$OUT/bin/node"
    cp "$WORK/node/LICENSE" "$OUT/node-LICENSE"
    rm -rf "$OUT/playwright-core" "$OUT/ms-playwright" && mkdir -p "$OUT/playwright-core"
    curl -fsSL "https://registry.npmjs.org/playwright-core/-/playwright-core-$PLAYWRIGHT.tgz" | tar -xz -C "$OUT/playwright-core" --strip-components=1
    PLAYWRIGHT_BROWSERS_PATH="$OUT/ms-playwright" "$OUT/bin/node" "$OUT/playwright-core/cli.js" install chromium
    mark node
fi

if ! done_ ffmpeg; then
    say "ffmpeg and ffprobe, Homebrew's"
    for t in ffmpeg ffprobe; do
        cp "$(brew --prefix ffmpeg)/bin/$t" "$OUT/bin/$t"
        chmod u+w "$OUT/bin/$t"
        bundle "$OUT/bin/$t"
        starts "$t" "^$t version" -version
    done
    mark ffmpeg
fi

# ---- as one folder: one OpenMP, nothing found through Homebrew or the build's folders, everything signed
# torch's wheel and pycolmap's each hold a copy of OpenMP's runtime (libomp), and a process that loads two stops
# ("OMP: Error #15"): a job imports both. Every copy in the Python becomes a link to lib/'s, Homebrew's, the one
# COLMAP and OpenMVS were built with, which dyld then loads once.
say "One OpenMP"
"$PY" - "$OUT" <<'PYEOF'
import os
import sys
from pathlib import Path

out = Path(sys.argv[1])
one = out / "lib" / "libomp.dylib"
assert one.is_file() and not one.is_symlink(), f"{one} isn't there"
for f in sorted((out / "python").rglob("libomp*.dylib")):
    if not f.is_symlink():
        f.unlink()
        f.symlink_to(os.path.relpath(one, f.parent))
    print(f"{f.relative_to(out)} -> {os.readlink(f)}")
PYEOF

# Each is changed and signed as a copy, then put in the place of the one it was: macOS remembers the signature of a
# file it has run (the build starts every tool once), and stops a program whose file changed underneath it.
say "Signing"
rm -rf "$WORK/signing" && mkdir -p "$WORK/signing"
find "$OUT/bin" "$OUT/lib" -type f | while IFS= read -r f; do
    if file -b "$f" | grep -q "Mach-O"; then
        t="$WORK/signing/$(basename "$f")"
        cp -p "$f" "$t"
        chmod u+w "$t"
        unbrew "$t"
        codesign --force --sign - "$t" > /dev/null 2>&1 || { echo "couldn't sign $f" >&2; exit 1; }
        mv -f "$t" "$f"
    fi
done

ceres_config="$(brew --prefix ceres-solver)/include/ceres/internal/config.h"
has() { grep -qx "// #define CERES_NO_$1" "$ceres_config" 2> /dev/null && echo true || echo false; }    # as the Dockerfile reads it
cat > "$OUT/tools.json" <<EOF
{
 "version": $VERSION,
 "platform": "macos-arm64",
 "macos": "$MACOSX_DEPLOYMENT_TARGET",
 "path": ["bin", "python/bin"],
 "env": {"COLMAP4_BIN": "bin/colmap4", "OPENMVS_BIN": "bin", "PLAYWRIGHT_CORE": "playwright-core",
         "PLAYWRIGHT_BROWSERS_PATH": "ms-playwright", "SAM3D_CODE": "sam-3d-body", "DINOV3_CODE": "dinov3"},
 "built": {"commit": "$(git -C "$REPO" rev-parse HEAD 2> /dev/null || echo unknown)", "on": "macOS $(sw_vers -productVersion)",
           "colmap": "$COLMAP_TAG", "openmvs": "$OPENMVS_COMMIT", "vcpkg": "$VCPKG_COMMIT", "triplet": "$TRIPLET",
           "ceres": "$(brew list --versions ceres-solver | awk '{print $2}')",
           "ceres_suitesparse": $(has SUITESPARSE), "ceres_accelerate_sparse": $(has ACCELERATE_SPARSE),
           "torch": "$TORCH", "numpy": "$NUMPY", "playwright": "$PLAYWRIGHT",
           "sam3d": "$SAM_COMMIT", "dinov3": "$DINOV3_COMMIT",
           "node": "$("$OUT/bin/node" --version)", "ffmpeg": "$(brew list --versions ffmpeg | awk '{print $2}')"}
}
EOF
cp "$REPO/deploy/macos/NOTICE.md" "$OUT/NOTICE.md"

say "Checking the folder"
checked=0
"$PY" "$HERE/verify_tools.py" "$OUT" "$REPO" || checked=$?

# packed whatever the checks said: a build that failed them can then be looked at, and checked again without building
say "Packing"
tarball="$(dirname "$OUT")/bouldermesh-tools-macos-arm64-v$VERSION.tar.gz"
tar -czf "$tarball" -C "$OUT" .
shasum -a 256 "$tarball" | cut -d' ' -f1 > "$tarball.sha256"
du -sh "$OUT" "$tarball"
echo "built $tarball ($(cat "$tarball.sha256"))"
if [ "$checked" != 0 ] || [ -s "$WORK/not-starting" ]; then
    echo "its checks failed (above$([ -s "$WORK/not-starting" ] && echo "; didn't start when gathered: $(tr '\n' ' ' < "$WORK/not-starting")")): not one to publish" >&2
    exit 1
fi
