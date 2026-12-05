# OpenMVS develop (upstream's tip, past v2.4.0) built as upstream's CI builds it, with vcpkg, for comparing with the
# image's v2.4.0 before switching (experiments/openmvs-develop/README.md). develop needs libraries Ubuntu doesn't have
# (halfmesh, PoseLib, TinyEXIF, ...), so vcpkg builds them all, statically: the tools need only the C++ runtime and,
# for the CUDA build, the NVIDIA driver. Its tools go to /opt/mvs-OFF and /opt/mvs-ON, as the image's stage does.
FROM nvidia/cuda:12.9.1-devel-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    git cmake build-essential ninja-build ca-certificates curl zip unzip tar pkg-config python3 \
    autoconf autoconf-archive automake bison libtool libltdl-dev nasm gfortran libgl-dev libglu1-mesa-dev \
    libavcodec-dev libavformat-dev libavutil-dev libswscale-dev libswresample-dev \
    xorg-dev libglu1-mesa-dev libwayland-dev libxkbcommon-dev wayland-protocols \
 && rm -rf /var/lib/apt/lists/*
ARG VCPKG_COMMIT=9eec002df1cd109f8f104cd966a763daf9751489
RUN git clone https://github.com/microsoft/vcpkg.git /opt/vcpkg && git -C /opt/vcpkg checkout -q $VCPKG_COMMIT \
 && /opt/vcpkg/bootstrap-vcpkg.sh -disableMetrics
ENV VCPKG_ROOT=/opt/vcpkg VCPKG_MAX_CONCURRENCY=8 CMAKE_BUILD_PARALLEL_LEVEL=8
ARG OPENMVS_COMMIT=8dad1e7
RUN git clone https://github.com/cdcseacave/openMVS.git /opt/openMVS && git -C /opt/openMVS checkout -q $OPENMVS_COMMIT
COPY patches/ /opt/patches/
RUN for p in /opt/patches/*.patch; do [ -e "$p" ] || continue; git -C /opt/openMVS apply "$p" || exit 1; done
RUN for cuda in OFF ON; do \
      cmake -S /opt/openMVS -B /opt/openMVS/build-$cuda -G Ninja -DCMAKE_BUILD_TYPE=Release -DVCPKG_TARGET_TRIPLET=x64-linux \
        -DOpenMVS_USE_CUDA=$cuda -DCMAKE_CUDA_ARCHITECTURES=all-major -DOpenMVS_USE_PYTHON=OFF -DOpenMVS_BUILD_VIEWER=OFF \
        -DOpenMVS_USE_BREAKPAD=OFF -DOpenMVS_ENABLE_TESTS=OFF -DOpenMVS_USE_SIFTGPU=OFF -DCMAKE_INSTALL_PREFIX=/opt/mvs-$cuda \
   && cmake --build /opt/openMVS/build-$cuda && cmake --install /opt/openMVS/build-$cuda || exit 1; \
    done \
 && rm -rf /opt/vcpkg/buildtrees /opt/vcpkg/downloads
