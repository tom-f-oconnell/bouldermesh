#!/bin/sh
# Copy develop's OpenMVS tools out of its image (bm-mvs-develop:<tag>, built by this folder's Dockerfile) into <dir>,
# for compare.py in the site's image: <dir>/cpu and <dir>/cuda hold a wrapper per tool, which runs the real one
# (<dir>/*/real/) with develop's own libraries (<dir>/*/lib/) and leaves every other program's libraries alone; it also
# renames 2.4.0's --cuda-device, which the pipeline gives, to develop's --gpu-device.
#
#   bundle.sh <dir> [tag]
set -eu
dir=$1
tag=${2:-8dad1e7}
mkdir -p "$dir"
docker run --rm --memory 2g --memory-swap 2g --pids-limit 64 -u "$(id -u):$(id -g)" -v "$(realpath "$dir")":/out \
  --entrypoint sh "bm-mvs-develop:$tag" -c '
set -eu
for b in OFF:cpu ON:cuda; do
  src=/opt/mvs-${b%%:*}; out=/out/${b#*:}
  mkdir -p $out/real $out/lib
  export LD_LIBRARY_PATH=$src/lib/OpenMVS
  for t in InterfaceCOLMAP DensifyPointCloud ReconstructMesh TextureMesh; do
    cp $src/bin/OpenMVS/$t $out/real/
    # its libraries, CUDA runtime included, but the C runtime (the GPU driver comes from the host)
    ldd $src/bin/OpenMVS/$t | awk "/=> \\//{print \$3}" \
      | grep -v -E "/(libc|libm|libdl|libpthread|librt|libstdc\\+\\+|libgcc_s|ld-linux[^/]*)\\.so" \
      | while read -r f; do cp -L --update=none "$f" $out/lib/; done
    printf "#!/bin/sh\nd=\$(dirname \"\$0\")\nfor a; do shift; [ \"\$a\" = --cuda-device ] && a=--gpu-device; set -- \"\$@\" \"\$a\"; done\nLD_LIBRARY_PATH=\$d/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH} exec \$d/real/%s \"\$@\"\n" $t > $out/$t
    chmod +x $out/$t
  done
done'
du -sh "$dir"/cpu "$dir"/cuda
