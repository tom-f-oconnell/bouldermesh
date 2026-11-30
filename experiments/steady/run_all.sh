#!/bin/bash
# Every set of a capture meshed in turn: run_all.sh <root with the sets> [image]
# GPU steps take turns with the workers' jobs on this machine (GPU_LOCK); 6 cores and 24 GB each.
root=$1; image=${2:-bouldermesh:gpu}; here=$(cd "$(dirname "$0")" && pwd)
for s in s0 s0b s2 s4 s8 mix4; do
    [ -f "$root/$s/done.json" ] && continue
    timeout 3h docker run --rm --init --name "steady-$(basename "$root")-$s" --user "$(id -u):$(id -g)" --log-driver none \
        --memory 24g --memory-swap 24g --pids-limit 512 --cpus 6 --tmpfs /tmp:exec,size=4g -e HOME=/tmp \
        -v /data/tom/gpu.lock:/gpu.lock -e GPU_LOCK=/gpu.lock --device nvidia.com/gpu=all \
        -v "$root:/steady" -v "$here:/exp:ro" --entrypoint nice "$image" -n 10 python3 /exp/run.py "/steady/$s" \
        || echo "$s failed ($?)"
done
