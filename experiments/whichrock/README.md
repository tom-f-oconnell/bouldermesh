# Which rock is in this photo?

Whether image vectors can shortlist the rock an unlabelled photo shows, among every rock with a mesh on boulderme.sh,
for the same-rock check (SIFT, `backend/climbs/relevance.py`) to settle. Only a test: nothing in the app uses it.

Dec 23, 2026: 10,212 photos of 472 rocks (Mountain Project's, web photos the filter kept, up to 14 video frames a
rock; no one's uploads). Held out: 685 page photos of 382 rocks, up to two a rock, each looked for among all the other
photos less page photos likely put up with it (their numbers on Mountain Project within 1,500), the same file, and
near-copies SIFT finds (178, of 125 held-out photos and frames). Also a frame each of 406 rocks, less its whole video
and its channel's others.

| | first 1 | first 10 | first 50 | same area: first 1 | first 10 | first 50 |
|---|---|---|---|---|---|---|
| CLIP ViT-B/32 (the app's) | 10% | 32% | 57% | 15% | 49% | 83% |
| DINOv2 ViT-B/14 | 43% | 69% | 86% | 47% | 77% | 93% |
| MegaLoc | 72% | 87% | 93% | 72% | 90% | 96% |
| MegaLoc, no web photos to find | 68% | 85% | 93% | 69% | 88% | 95% |
| MegaLoc, the 473 photos a mesh placed | 84% | 96% | 99% | 84% | 98% | 99% |
| MegaLoc, video frames | 80% | 90% | 95% | 81% | 92% | 96% |

A rock's score is its best photo's. "Same area" is the 582 photos of areas with 13 to 144 rocks (302 of the frames),
looked for in their own area only. By resampling rocks, MegaLoc's 87% is 85 to 90% and its 93% is 91 to 95%.

**The SIFT check on MegaLoc's shortlist** (16 inliers over 5% of the photo, as the filter has it; the best-matched
rock wins):

| of 685 photos | right | another rock | none | pairs a photo |
|---|---|---|---|---|
| first 10 rocks, 3 photos of each | 328 (48%) | 28 | 329 | 30 |
| first 50 rocks, 3 photos of each | 329 (48%) | 34 | 322 | 150 |

- It misses half, and going from 10 rocks to 50 finds one more. Against every fetched photo of its own rock it ties
  401 of the 685 (59%). Where it says nothing over the first 10, MegaLoc's first rock is right for 175 of 329.
- By eye, of the 39 photos it matched best to another rock (or as well), 16 are the same rock after all, or a photo
  filed under both; 2 are unclear; 21 are wrong. 16 of those 21 match by the captions and lines drawn on topo photos
  by the same hand (up to 59 inliers), 4 by the mountains behind.
- MegaLoc's own score: at 0.45 or more, 252 photos (37%), the first rock is right for 93%; at 0.4, 386 (56%), 90%.
  With the photo's own rock taken out of the index, 6% still reach 0.45 and 17% reach 0.4.
- What it can't do: rock from above, a hand on a hold, the far side of a rock no other photo shows.

**Cost.** On hal's 3090 (shared): MegaLoc 5 ms a photo, DINOv2 12, CLIP 1; SIFT matching about 3 ms a pair. On a CPU
(hal busy): MegaLoc 2.1 s a photo on 2 threads with 2.5 GB, SIFT 0.3 s a pair on one core (0.15 when quiet), so about
9 s for 30 pairs and 44 s for 150. MegaLoc's 8,448 numbers cut to 512 (PCA, fitted on these photos) find as much:
71/87/93%.

**Licences.** DINOv2's weights are Apache 2.0. MegaLoc's code and weights are MIT, built on DINOv2, but it was trained
on GSV-Cities, MSLS, MegaScenes, ScanNet and SF-XL, whose own terms weren't checked.

**Limits.** Every held-out photo is of a rock that has a mesh, from a climb's page, so of climbing, and mostly from
areas in California. Rocks were told apart by Mountain Project's pages and the photos already matched, and some are
filed twice, which counts against every model.

## What MegaLoc misses and CLIP doesn't

Very little, and adding CLIP to it doesn't help (`discord.py`):

| | both | only MegaLoc | only CLIP | neither |
|---|---|---|---|---|
| 685 page photos, right rock in the first 10 | 210 | 387 | 7 | 81 |
| 685 page photos, in the first 50 | 383 | 253 | 9 | 40 |
| 406 video frames, in the first 10 | 158 | 208 | 0 | 40 |
| 406 video frames, in the first 50 | 273 | 112 | 0 | 21 |

The mesh placed only 1 of the 7. By eye, most show a side or part of the rock that none of its other photos do (from
above, a hand on a hold): CLIP seems to have them by their surroundings, or by the climber's clothes, not the rock. A
list of 10 with CLIP's first 2 and MegaLoc's first 8 has the right rock for 86.1%, against 87.2% for MegaLoc's 10;
with DINOv2's first 2, 86.9%.

## Links between an area's climbs (`relevance.nearest()`)

Whether two climbs of one lowest area share a rock is worked out by matching 6 photos of each, and where an area has 10 or
more climbs with photos, each is compared only with the 8 whose photos CLIP finds most alike. Every pair was compared here,
in all 36 such areas (498 climbs, 3,623 pairs), which found 375 links; how many of them would 8 nearest have found?

| nearest by | links found | missed | groups they make (of 267) | pairs compared |
|---|---|---|---|---|
| CLIP (as now) | 352 (94%) | 23 | 273 | 2,513 |
| DINOv2 | 356 (95%) | 19 | 273 | 2,477 |
| MegaLoc | 368 (98%) | 7 | 267 | 2,510 |
| chance | 263 (70%) | 112 | 305 | 2,218 |

- 19 links only MegaLoc's 8 would find, 3 only CLIP's, 4 neither. All 3 of CLIP's are known already, from COLMAP.
- In the 5 areas that aren't one boulder (85 climbs), where every new climb is compared so, CLIP misses none of the 25.
  The other 31 are one boulder each, compared only where the boulder's own mesh fell short.
- So changing the model there would gain little: 8 of about 14 climbs is most of them. Rocks filed twice are in different
  lowest areas (above), and those are never compared.
- "Links" are SIFT's, so a few may be captions matching.

## Running it

In an empty folder on a machine with a GPU, with torch, open_clip_torch, timm, opencv-python-headless 4.6 (the app's)
and numpy < 2; `R` is this folder. About 25 minutes, most of it fetching (3-5 GB) and embedding.

    ssh bouldermesh python3 - < $R/pull_db.py > db.pkl
    ssh bouldermesh nice python3 - < $R/pull_manifest.py > manifest.pkl
    python3 $R/rocks.py; mkdir img; python3 $R/choose.py; bash $R/fetch.sh     # which photos are of which rock; get them
    python3 $R/embed.py; cp index.json index-sift.json; python3 $R/sift.py     # vectors; the filter's SIFT features
    python3 $R/queries.py; python3 $R/copies.py; python3 $R/rank.py            # held out; near-copies; the first table
    for p in 0 1 2; do python3 $R/shortlist.py $p; done                        # the SIFT check on MegaLoc's shortlists
    python3 $R/verdicts.py; python3 $R/policies.py; python3 $R/times.py
    python3 $R/sheets.py; python3 $R/wrongs.py                                 # contact sheets to judge by eye
    python3 $R/discord.py

    python3 $R/leaves.py; bash $R/fetch.sh; cd links; ln -s ../img img         # links between an area's climbs
    python3 $R/embed.py; cp index.json index-sift.json; python3 $R/sift.py
    for p in 0 1 2; do python3 $R/allpairs.py $p 3; done; python3 $R/links.py
