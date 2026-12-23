#!/bin/bash
# Twelve streams of the chosen photos, read on the server (its disk, and its mount of the storage box) and written to img/.
# Run in the data folder (README.md).
one() {
    ssh -o BatchMode=yes -o ControlMaster=no -o ControlPath=none bouldermesh "nice -n 19 tar -C ~/$2 --ignore-failed-read -cf - -T -" < "$1" 2>"$1.err" | tar -xf - -C img
    echo "$1 done $(date +%T)" >> fetch.log
}
for i in 0 1 2 3 4 5; do
    one list-vol-$i bouldermesh/data/projects &
    one list-box-$i storagebox/bouldermesh-backups/current/data/projects &
done
wait
echo all >> fetch.log
