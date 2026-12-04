#!/bin/sh
# Give a machine's running job more (or fewer) cores, while it runs: ./deploy/rethread.sh <container> <cores>
#
# Raises (or lowers) the container's CPU quota (docker update --cpus), and writes the number to its work folder's
# threads file (pipeline.THREADS_FILE), which the image's patched TextureMesh reads every 2 s between its parallel
# stretches (patches/openmvs-texture.patch). Other tools keep the threads they started with: only texturing, often a
# job's longest step, follows. The job's later steps still take their threads from the quota they find when they start.
# Containers are named bmw-<job id> (`docker ps`).
set -eu
if [ $# -ne 2 ]; then
    echo "usage: $0 <container> <cores>" >&2
    exit 2
fi
container=$1
cores=$2
case $cores in
    ''|*[!0-9]*) echo "cores must be a whole number" >&2; exit 2 ;;
esac
job=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/job"}}{{.Source}}{{end}}{{end}}' "$container")
if [ -z "$job" ] || { [ ! -d "$job/work" ] && [ ! -d "$job/scene" ]; }; then
    echo "no job folder mounted at /job in $container" >&2
    exit 1
fi
docker update --cpus "$cores" "$container" > /dev/null
for d in "$job/work" "$job/scene"; do     # a mesh's job textures in work/, a texture test in scene/
    if [ -d "$d" ]; then printf '%s\n' "$cores" > "$d/threads"; fi
done
echo "$container: $cores cores; TextureMesh follows within seconds of its next stretch"
