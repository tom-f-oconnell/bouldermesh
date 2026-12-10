#!/bin/bash
# Moves two folders of the server's data that come and go or can be had again from the Volume onto the server's own
# (system) disk, keeping their paths: data/compute/jobs (jobs' inputs and results on their way to and from machines:
# ~16 GB on Dec 9, 2026) and data/cache/models (models' weights, downloaded again if lost: ~4 GB). Each is a folder of
# /srv/bouldermesh-system bind-mounted at its old path, so the site, deploy.sh and the backup (which leaves both out)
# need no change, and the Volume has that much more room. The admin page's Room for data then counts them under the
# system disk, with its own cap (storage.system_cap_gb); the server also keeps its floor (storage.system_floor_gb, 15 GB) free there.
#
#     deploy/to-system-disk.sh       on the server, from the repo's folder (ssh -t: it asks questions)
#
# 1. copies both to /srv/bouldermesh-system while the site runs;
# 2. stops the site, now or once what's in progress has finished (as deploy.sh's [a]), copies what changed meanwhile,
#    puts the old folders aside as <folder>.before-move, and mounts the copies at their paths (and in /etc/fstab, so
#    they're there after a reboot, after the Volume's own mount);
# 3. starts the site again, checks it sees the mounts, and asks before deleting the .before-move folders.
#
# The empty folders under the mounts are made immutable, so that if a mount is ever missing the site can't write there
# onto the Volume unnoticed. Asks before stopping. deploy/cache-to-system-disk.sh did the same for data/cache (Nov 24,
# undone Nov 29 by deploy/cache-to-volume.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
here=$(pwd)
dest=/srv/bouldermesh-system
moves="compute/jobs:jobs cache/models:models"      # <folder under data/>:<its folder under $dest>
mountpoint -q data || { echo "./data isn't a mount point (the Volume): this expects deploy/data-to-volume.sh's layout" >&2; exit 1; }
need=0
for m in $moves; do
    src=data/${m%%:*}
    ! mountpoint -q "$src" || { echo "$src is already a mount point: nothing to do" >&2; exit 1; }
    [ ! -e "$src.before-move" ] || { echo "$src.before-move is there already: move it away first" >&2; exit 1; }
    mkdir -p "$src"
    need=$(( need + $(du -s --block-size=1 "$src" | cut -f1) ))
done
free=$(df --output=avail -B1 / | tail -1)
[ "$free" -gt $(( need + 25 * 2**30 )) ] || { echo "/ has $(( free / 2**30 )) GB free; the folders need $(( need / 2**30 )) GB and 25 GB to spare" >&2; exit 1; }

echo "== 1. copying data/compute/jobs and data/cache/models ($(( need / 2**30 )) GB) to $dest, with the site running"
sudo mkdir -p "$dest" && sudo chown "$(id -u):$(id -g)" "$dest"
for m in $moves; do
    mkdir -p "$dest/${m#*:}"
    # 24: a job's file came or went meanwhile (step 2 copies what changed with the site stopped)
    nice -n 19 ionice -c3 rsync -aH --info=progress2 "data/${m%%:*}/" "$dest/${m#*:}/" || [ $? = 24 ]
done

read -r -p "== 2. stop the site, copy what changed and switch to the system disk's copies: [a]fter what's in progress finishes (taking no new work meanwhile, as deploy.sh's [a]), [n]ow, or [c]ancel? " go
case "$go" in
    a*|A*) mode=after ;;
    n*|N*) mode=now ;;
    *) echo "stopped there: run it again to carry on (the copies so far are kept and only topped up)"; exit 0 ;;
esac
cli() { docker compose exec -T bouldermesh python3 cli.py "$@"; }
if [ "$mode" = after ]; then
    cli deploy-drain > /dev/null
    trap 'cli deploy-drain --off > /dev/null; echo; echo "cancelled: taking work again, nothing switched"; exit 130' INT HUP TERM
    echo "taking no new work, and stopping once what's in progress has finished (Ctrl-C cancels)"
    while true; do
        left=$(cli deploy-check --brief 2>&1) && break
        echo "$(date +%H:%M:%S) $left"
        cli deploy-drain > /dev/null 2>&1 || true     # renewed: the drain lasts 5 min unless it is
        sleep 30
    done
    trap - INT HUP TERM
    echo "$(date +%H:%M:%S) nothing in progress that a stop would lose: stopping"
fi
sudo systemctl stop bouldermesh
for m in $moves; do
    src=data/${m%%:*} to=$dest/${m#*:}
    rsync -aH --delete "$src/" "$to/"
    mv "$src" "$src.before-move"
    mkdir "$src" && sudo chattr +i "$src"
    grep -qF "$here/$src " /etc/fstab || echo "$to $here/$src none bind,nofail,x-systemd.requires-mounts-for=$here/data 0 0" | sudo tee -a /etc/fstab > /dev/null
done
sudo systemctl daemon-reload
undo="sudo umount data/X; sudo chattr -i data/X; rmdir data/X; mv data/X.before-move data/X (for compute/jobs and cache/models), take their lines out of /etc/fstab, then sudo systemctl start bouldermesh"
for m in $moves; do
    sudo mount "$here/data/${m%%:*}"
    mountpoint -q "data/${m%%:*}" || { echo "the mount of data/${m%%:*} didn't work: the .before-move folders have everything; undo with: $undo" >&2; exit 1; }
done

echo "== 3. starting the site"
sudo systemctl start bouldermesh
for _ in $(seq 60); do
    docker compose exec -T bouldermesh true 2>/dev/null && break
    sleep 2
done
seen=$(docker compose exec -T bouldermesh python3 -c 'import os; d = os.stat("/data").st_dev; print(all(os.stat(p).st_dev != d for p in ("/data/compute/jobs", "/data/cache/models")))' 2>/dev/null || echo "?")
[ "$seen" = True ] || { echo "the site doesn't see both folders on another disk ($seen): leaving the .before-move folders; see docker compose logs bouldermesh" >&2; exit 1; }
df -h / data | sed 's/^/   /'
read -r -p "== the site runs on the moved folders. Delete data/compute/jobs.before-move and data/cache/models.before-move ($(( need / 2**30 )) GB on the Volume) now? [y/N] " go
if [ "$go" = y ]; then
    rm -rf data/compute/jobs.before-move data/cache/models.before-move
    df -h data | sed 's/^/   /'
else
    echo "kept: delete them later with rm -rf $here/data/compute/jobs.before-move $here/data/cache/models.before-move"
fi
echo "done. Then set the system disk's cap on the admin page's Room for data (about 40 GB leaves the disk 15 GB to spare)."
