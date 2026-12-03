#!/bin/sh
# After pans.py: the backdrop's coverage three ways, then a splat against the backdrop on held-out photos, with and
# without the new frames, both ways of holding out. In the machines' image with the repo at /repo and the test at /w.
set -e
cd /repo
python3 experiments/scenery/pans_bowl.py /w/mesh /w/project /w/work
python3 experiments/scenery/pans_near.py /w/mesh /w/project /w/work
for mode in wedge every; do
  python3 experiments/scenery/heldout.py /w/mesh /w/work/bowl-photos /w/work/bowl-masks /w/work/splat-placed --mode $mode
  python3 experiments/scenery/heldout.py /w/mesh /w/work/bowl-photos /w/work/bowl-masks /w/work/splat-pans --mode $mode --extra /w/work/pans/cameras-near.json
done
