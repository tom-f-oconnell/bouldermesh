# How still a phone has to be for a capture's photos

Started Nov 29, 2026, when holding still enough for the apps proved hard up a pole, hanging off the wall and on a
gym's soft mats. Two questions: do the apps turn away photos that were fine, and what does a mesh lose when its photos
are smeared by the phone's motion? The apps' *Steady* (strict, relaxed, off) came of it.

## What the first nine captures' logs say (`logs.py`)

573 photos, four captures on an iPhone 13 and five on a Pixel 6.

- 108 (19%) weren't kept for "the phone was moving". By the apps' own measure of a photo's pixels they were as sharp
  as the kept ones: 0.98 to 1.06 of their capture's usual (medians, by how much smear was expected).
- That measure does fall for a real smear (`sensitivity.py`, on the same captures' photos): to 0.84 of a photo's own
  at 1 pixel, 0.73 at 1.5, 0.62 at 2, 0.52 at 3, 0.44 at 4, and no lower after.
- 80 photos on the Pixel were taken while 1.5 to over 4 pixels were expected. None measured under 0.74 of usual, so
  none was smeared by much over 1.5.
- Why: the motion was read at the wrong moment. A Pixel 6's frame is 0.18 s old when the app handles it, and the
  gyroscope's reading was the latest (after a tap on Take had jolted the phone); the speed was the phone's as the photo
  was judged, half a second on. On the iPhone the same, 0.1 to 0.17 s late. Fixed with *Steady*.
- 68 photos (43 of the one outdoor boulder's 102) weren't kept for "too bright": more than 5% blown out, which was sky
  and sunlit ground behind the rock. Auto took them 10 to 17 in a row. Now only the picture's middle counts.

| Smear expected as the photo was asked for | Photos | Sharpness of the capture's usual: median | tenth lowest | lowest |
|---|---|---|---|---|
| up to 0.5 px | 207 | 1.00 | 0.83 | 0.68 |
| 0.5 to 1 | 264 | 1.00 | 0.81 | 0.65 |
| 1 to 1.5 | 22 | 1.03 | 0.90 | 0.81 |
| 1.5 to 2.5 | 44 | 1.02 | 0.90 | 0.78 |
| 2.5 to 4 | 26 | 1.02 | 0.85 | 0.80 |
| over 4 | 10 | 1.07 | 0.89 | 0.74 |

## What a smear costs a mesh (`smear.py`, `run.py`, `compare.py`)

Three captures' photos, copied with every photo smeared along a line of its own by 2, 4 and 8 pixels (`s2`, `s4`,
`s8`), every other photo by 4 (`mix4`), and as they are, twice (`s0`, `s0b`: two runs of the same photos say how much
two meshes differ anyway). `k2` and `k4` are smeared and also skewed by three times as much from one side of the
picture to the other, as a camera that reads its picture out a line at a time (over some 25 ms) bends it while the
phone turns. Each set is meshed by the app's own pipeline as it meshes a capture.

Each run's cameras are lined up with where the phone's tracking had them, which is in metres, so the meshes share a
frame: "surface" is how far `s0`'s surface is from the set's (median and 90th percentile, mm), "missing" the share of
it over 10 mm away. "Texture" is the apps' sharpness measure of the textured mesh, drawn from where five of the photos
were taken, as a share of `s0` and `s0b`'s.

In both captures below a smear of 2 or 4 pixels on every photo leaves the shape where two runs of the same photos
leave it; the texture is about a tenth less sharp at 2 pixels and a quarter at 4. At 8 the shape goes too.

The skew costs the shape far more than the smear does. What counts is the angle the picture is bent by: 6 pixels
across the iPhone's 4032 (2 thousandths of a radian) cost little; 12 across it, or 6 across the Pixel's 1920 (4
thousandths), left a sixth to a quarter of the surface over 10 mm out. At a read-out of 25 ms those are a phone
turning at 0.08 and 0.16 rad/s, whatever its shutter: hence relaxed's limit on turning, 0.09 rad/s. The read-out time
is a guess for both phones, and neither's lens stabilising is in this, so it wants checking against real captures:
their logs now have each photo's turning rate, to set beside how well meshing placed it.

(The boulder's runs were still going when this was written.)

### Books on a nightstand, indoors (iPhone 13, 19 photos of 4032 x 3024, 1/120 s)

| Set | Placed | Surface, median mm | 90th | Missing | Texture |
|---|---|---|---|---|---|
| s0b (same photos again) | 19 | 1.0 | 2.9 | 0.9% | 0.96 (s0: 1.04) |
| s2 | 19 | 1.3 | 4.2 | 1.7% | 0.91 |
| s4 | 19 | 1.2 | 3.7 | 1.4% | 0.77 |
| s8 | 19 | 3.3 | 10.8 | 11.3% | 0.63 |
| mix4 | 19 | 1.1 | 3.4 | 1.1% | 0.81 |
| k2 (2 px, bent by 6) | 19 | 1.6 | 6.0 | 3.9% | 0.79 |
| k4 (4 px, bent by 12) | 19 | 4.6 | 13.7 | 17% | 0.75 |

### A gym wall (Pixel 6, 34 photos of 1920 x 1080, 1/60 s)

| Set | Placed | Surface, median mm | 90th | Missing | Texture |
|---|---|---|---|---|---|
| s0b (same photos again) | 34 | 3.2 | 7.4 | 4.7% | 1.04 (s0: 0.96) |
| s2 | 34 | 3.5 | 8.4 | 7.3% | 0.91 |
| s4 | 34 | 3.5 | 8.4 | 7.3% | 0.76 |
| s8 | 34 | 12.2 | 38.5 | 58% | 0.74 |
| mix4 | 34 | 3.6 | 8.8 | 8.0% | 0.95 |
| k2 (2 px, bent by 6) | 34 | 6.6 | 21.0 | 26% | 0.85 |
| k4 (4 px, bent by 12) | 34 | 12.8 | 36.6 | 61% | 0.79 |

## What isn't in this

- Real motion isn't one straight line a photo, and the skew sets take one read-out time (25 ms, unmeasured) for every
  phone and the same bend for every photo, where most real photos are taken well inside the limit.
- Nothing here is a capture taken unsteadily on purpose: the logs' shoot and shot lines have each photo's smear in
  its parts (turning, moving) since Nov 29, for the next captures to say how well the expectation holds on each phone.

## Running it

    P=<a folder for the sets>; C=<a capture's project id>
    docker run --rm --user $(id -u):$(id -g) -v <its photos>:/in:ro -v $P:/steady -v $PWD:/exp:ro \
        --entrypoint python3 bouldermesh:gpu /exp/smear.py /in /steady/$C
    ./run_all.sh $P/$C                 # or ./run_sets.sh $P/$C k2 k4
    docker run --rm --user $(id -u):$(id -g) -v $P:/steady -v <its capture.json's folder>:/cap:ro -v $PWD:/exp:ro \
        --entrypoint python3 bouldermesh:gpu /exp/compare.py /steady/$C /cap/capture.json
