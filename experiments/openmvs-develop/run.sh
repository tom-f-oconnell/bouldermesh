#!/bin/sh
# Mesh projects with the image's OpenMVS and develop's (compare.py), one after the other on this machine's GPU:
# fetches each project's photos (and masks) from the server, and leaves <root>/<project>/summary.json.
#
#   run.sh <root> <bundle> <project>...       (bundle: bundle.sh's folder)
set -eu
root=$1; bundle=$2; shift 2
here=$(dirname "$(realpath "$0")")
for p in "$@"; do
  job=$root/$p
  mkdir -p "$job"
  if [ ! -f "$job/summary.json" ]; then
    for part in photos masks; do
      ssh -o BatchMode=yes bouldermesh "test -d ~/bouldermesh/data/projects/$p/$part" &&
        rsync -a "bouldermesh:bouldermesh/data/projects/$p/$part/" "$job/$part/"
    done
    docker run --rm --init --name "bm-omvsdev-$p" --gpus all --memory 48g --memory-swap 48g --pids-limit 4096 \
      --cpus 12 -u "$(id -u):$(id -g)" -e HOME=/tmp -e DATA_DIR=/data -v /data/tom/data:/data -v "$(realpath "$job")":/job -v "$(realpath "$bundle")":/develop:ro \
      -v "$here":/exp:ro --entrypoint nice bouldermesh:gpu -n 10 python3 /exp/compare.py /job --internet \
      > "$job/compare.log" 2>&1 || echo "$p: compare.py failed (see $job/compare.log)"
  fi
  echo "== $p"; cat "$job/summary.json" 2>/dev/null || tail -5 "$job/compare.log"
done
