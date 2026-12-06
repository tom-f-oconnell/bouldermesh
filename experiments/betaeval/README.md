# Beta checked by eye

Beta's hold grouping, goes and lines (`backend/beta.py`, `betagoes.py`, `betalines.py`), run on four videos' kept
tracks and scored against what was seen in them by eye on Dec 5-6, 2026: Kyle Murphy on The Falcon, George (`GB_`)
and Taylor (`TS_`) on Johnny can't lead, and Elias on Big Slamm.

```
./fetch.sh                                  # once: the frozen inputs, from the server into out/
../../venv/bin/python evalbeta.py           # --verbose for each labelled span
```

Compare with `expected.txt` (as of b31cc8a). The `FALSE` frames are hand contacts where no hand was on a hold
(hanging on the rope, chalking, clipping, hands hidden at the chest), `REAL` where one was: a change to beta should
lower the first without losing the second. Each video's goes, and its start and finish holds, are printed too; what
they should be is in design.md ("Checked by eye against four videos").

It only covers beta found from kept tracks, not finding the tracks in the videos, nor bodies (`body.py`). Labels are
in `evalbeta.py`'s `FALSE` and `REAL`: add more as more videos are checked.
