#!/bin/bash
# Moves the server's data/cache (fetched videos, downloaded photos, the web cache: ~29 GB on Nov 29, 2026) back from
# the server's own (system) disk onto the Volume with the rest of its data, undoing deploy/cache-to-system-disk.sh: for
# once the Volume has the room. Its path stays ./data/cache, so the site, deploy.sh and the backups need no change. The
# videos then have the Volume's room, not what the system disk has above its floor (OTHER_DISK_FLOOR_GB), which is what
# held up bringing videos back from the backup to look at them again (server.beta_again_step()).
#
#     deploy/cache-to-volume.sh       on the server, from the repo's folder
#
# 1. copies data/cache to a folder beside the Volume's data (not in it, where a backup would copy it too) while the
#    site runs;
# 2. stops the site, now or once what's in progress has finished (as deploy.sh's [a]), copies what changed meanwhile,
#    unmounts the system disk's folder from data/cache (and takes its line out of /etc/fstab, keeping the file as it
#    was beside it), and puts the copy there in its place;
# 3. starts the site again, checks it sees data/cache on the data's own disk, and asks before deleting the system
#    disk's copy (/srv/bouldermesh-cache).
#
# Asks before stopping. Until the last question the system disk's copy is whole, and mounting it again undoes it.
set -euo pipefail
cd "$(dirname "$0")/.."
here=$(pwd)
src=/srv/bouldermesh-cache
mountpoint -q data || { echo "./data isn't a mount point (the Volume): this expects deploy/data-to-volume.sh's layout" >&2; exit 1; }
mountpoint -q data/cache || { echo "data/cache isn't a mount point: it's on the Volume already" >&2; exit 1; }
[ "$(findmnt -n -o FSROOT -T "$here/data/cache")" = "$src" ] || { echo "data/cache isn't $src mounted there, as deploy/cache-to-system-disk.sh leaves it" >&2; exit 1; }
# the Volume itself, and its folder that's mounted at ./data: the copy is made, and put in place, by the Volume's own
# path, as a rename from one mount of a disk to another of the same disk is refused
dev=$(findmnt -n -o SOURCE -T "$here/data" | sed 's/\[.*//')
inner=$(findmnt -n -o FSROOT -T "$here/data")
vol=$(findmnt -rn -S "$dev" -o TARGET,FSROOT | awk '$2 == "/" { print $1; exit }')
[ -n "$vol" ] && [ -d "$vol$inner" ] && [ "$(stat -c %d:%i "$vol$inner")" = "$(stat -c %d:%i data)" ] \
    || { echo "couldn't find where the Volume itself is mounted (./data is $inner of $dev)" >&2; exit 1; }
stage=$vol/bouldermesh-cache.to-volume
need=$(du -s --block-size=1 data/cache | cut -f1); free=$(df --output=avail -B1 data | tail -1)
[ "$free" -gt $(( need + 20 * 2**30 )) ] || { echo "the Volume has $(( free / 2**30 )) GB free; data/cache needs $(( need / 2**30 )) GB and 20 GB to spare" >&2; exit 1; }

echo "== 1. copying data/cache ($(( need / 2**30 )) GB) to $stage, with the site running"
sudo mkdir -p "$stage" && sudo chown "$(id -u):$(id -g)" "$stage"
nice -n 19 ionice -c3 rsync -aH --info=progress2 data/cache/ "$stage/"

read -r -p "== 2. stop the site, copy what changed and switch to the Volume's copy: [a]fter what's in progress finishes (taking no new work meanwhile, as deploy.sh's [a]), [n]ow, or [c]ancel? " go
case "$go" in
    a*|A*) mode=after ;;
    n*|N*) mode=now ;;
    *) echo "stopped there: run it again to carry on (the copy so far is kept and only topped up)"; exit 0 ;;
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
rsync -aH --delete data/cache/ "$stage/"
undo="sudo mount $src $here/data/cache; sudo systemctl start bouldermesh (and put its line back in /etc/fstab, from /etc/fstab.before-cache-to-volume)"
sudo cp -p /etc/fstab /etc/fstab.before-cache-to-volume
sudo umount "$here/data/cache" || { echo "data/cache couldn't be unmounted (something has files open there: sudo lsof +f -- $here/data/cache): nothing switched, and the site is started again" >&2; sudo systemctl start bouldermesh; exit 1; }
! mountpoint -q "$vol$inner/cache" || sudo umount "$vol$inner/cache"     # the same mount, as seen by the Volume's own path
! mountpoint -q data/cache || { echo "data/cache is still mounted: nothing switched; carry on by hand, or undo with: $undo" >&2; exit 1; }
sudo sed -i "\|^$src $here/data/cache |d" /etc/fstab
sudo systemctl daemon-reload
# what was under the mount: the empty folder cache-to-system-disk.sh made immutable
sudo chattr -i data/cache
rmdir data/cache || { echo "data/cache, under the mount, isn't empty: left as it is, with the copy in $stage; undo with: sudo chattr +i data/cache; $undo" >&2; exit 1; }
sudo mv "$stage" "$vol$inner/cache"       # sudo: out of the Volume's top folder, which is root's
! mountpoint -q data/cache && [ -d data/cache/videos ] \
    || { echo "the copy isn't in place at data/cache: $src still has everything; undo with: $undo" >&2; exit 1; }

echo "== 3. starting the site"
sudo systemctl start bouldermesh
for _ in $(seq 60); do
    docker compose exec -T bouldermesh true 2>/dev/null && break
    sleep 2
done
seen=$(docker compose exec -T bouldermesh python3 -c 'import os; print(os.stat("/data").st_dev == os.stat("/data/cache").st_dev)' 2>/dev/null || echo "?")
[ "$seen" = True ] || { echo "the site doesn't see data/cache on the data's own disk ($seen): leaving $src; see docker compose logs bouldermesh" >&2; exit 1; }
df -h / data | sed 's/^/   /'
read -r -p "== the site runs on the Volume's copy. Delete /srv/bouldermesh-cache ($(( need / 2**30 )) GB on the system disk) now? [y/N] " go
if [ "$go" = y ]; then
    sudo rm -rf /srv/bouldermesh-cache
    df -h / | sed 's/^/   /'
else
    echo "kept: delete it later with sudo rm -rf /srv/bouldermesh-cache"
fi
echo "done. The data's cap (the admin page's Room for data) counts the cache as before; how much comes back from the backup at once is now by the Volume's room and the cap's offloading %."
