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

Each run's cameras are lined up with `s0`'s own, photo for photo (less the few a run placed somewhere else: photos
meshing ties on weakly land differently each run, smeared or not), and `s0`'s with where the phone's tracking had
them, which is in metres. "Surface" is how far `s0`'s surface is from the set's (median and 90th percentile, mm),
"missing" the share of it over 10 mm away. "Texture" is the apps' sharpness measure of the textured mesh, drawn from
where four or five of the photos were taken, as a share of `s0` and `s0b`'s.

**Smear alone hardly touches the shape.** At 2 and 4 pixels on every photo, all three captures' surfaces are where two
runs of the same photos leave them; at 8 the boulder's still is, the gym wall's is a little off and the nightstand's
clearly. **The texture pays:** a tenth to a fifth less sharp at 2 pixels, a quarter to a third at 4.

**The skew costs the shape far more.** What counts is the angle the picture is bent by, from one side to the other:

| Bent by | Surface over 10 mm off (and with the same photos unbent) |
|---|---|
| 2 thousandths of a radian (6 px of the iPhone's 4032) | nightstand 6% (1%), boulder 2.4% (0.5%) |
| 4 (12 px of the iPhone's, 6 of the Pixel's 1920) | nightstand 16%, boulder 9%, gym wall 23% (5%) |
| 9 (12 px of the Pixel's) | gym wall 53% |

At a read-out of 25 ms, 2 and 4 thousandths are a phone turning at 0.08 and 0.16 rad/s, whatever its shutter: hence
the limit on turning, 0.09 rad/s, relaxed's and (since Nov 30) strict's too, whose pixel of smear holds turning to
that at an indoor shutter but lets two (the iPhone) to four (the Pixel) times it through at 1/500 s. The read-out time is a guess for both phones, and neither's lens stabilising
is in this, so it wants checking against real captures: their logs now have each photo's turning rate, to set beside
how well meshing placed it.

### A boulder out of doors (iPhone 13, 55 photos of 4032 x 3024, 51 placed, 1/250 to 1/500 s)

| Set | Placed | Surface, median mm | 90th | Missing | Texture |
|---|---|---|---|---|---|
| s0b (same photos again) | 51 | 0.8 | 3.0 | 0.5% | 0.99 (s0: 1.01) |
| s2 | 51 | 0.9 | 2.5 | 0.5% | 0.78 |
| s4 | 51 | 0.8 | 2.3 | 0.4% | 0.69 |
| s8 | 51 | 0.9 | 2.4 | 0.6% | 0.70 |
| mix4 | 50 | 0.9 | 3.3 | 0.5% | 0.77 |
| k2 (2 px, bent by 6) | 49 | 1.1 | 4.6 | 2.4% | 0.77 |
| k4 (4 px, bent by 12) | 49 | 1.6 | 9.2 | 9.3% | 0.73 |

### A gym wall (Pixel 6, 34 photos of 1920 x 1080, 1/60 s)

| Set | Placed | Surface, median mm | 90th | Missing | Texture |
|---|---|---|---|---|---|
| s0b (same photos again) | 34 | 3.2 | 7.5 | 4.8% | 1.04 (s0: 0.96) |
| s2 | 34 | 3.6 | 8.6 | 7.7% | 0.91 |
| s4 | 34 | 3.5 | 8.4 | 7.2% | 0.76 |
| s8 | 34 | 4.0 | 10.0 | 10% | 0.74 |
| mix4 | 34 | 3.6 | 8.8 | 8.0% | 0.95 |
| k2 (2 px, bent by 6) | 34 | 6.0 | 16.1 | 23% | 0.85 |
| k4 (4 px, bent by 12) | 34 | 10.7 | 35.4 | 53% | 0.79 |

### Books on a nightstand, indoors (iPhone 13, 19 photos of 4032 x 3024, 1/120 s)

| Set | Placed | Surface, median mm | 90th | Missing | Texture |
|---|---|---|---|---|---|
| s0b (same photos again) | 19 | 1.0 | 2.9 | 1.0% | 0.96 (s0: 1.04) |
| s2 | 19 | 1.3 | 4.4 | 1.9% | 0.91 |
| s4 | 19 | 1.2 | 3.8 | 1.4% | 0.77 |
| s8 | 19 | 3.3 | 10.8 | 11% | 0.63 |
| mix4 | 19 | 1.1 | 3.2 | 1.0% | 0.81 |
| k2 (2 px, bent by 6) | 19 | 1.6 | 7.1 | 6.1% | 0.79 |
| k4 (4 px, bent by 12) | 19 | 4.5 | 12.7 | 16% | 0.75 |

Lined up through the phone's tracking alone (as this was first done), two of the boulder's runs and the gym's `s8`
looked far worse than they are: the tracking's places are only good to a centimetre or five, and one or two photos
that landed elsewhere pulled the whole fit.

## What isn't in this

- Real motion isn't one straight line a photo, and the skew sets take one read-out time (25 ms, unmeasured) for every
  phone and the same bend for every photo, where most real photos are taken well inside the limit.
- Nothing here is a capture taken unsteadily on purpose: the logs' shoot and shot lines have each photo's smear in
  its parts (turning, moving) since Nov 29, for the next captures to say how well the expectation holds on each phone.

## The read-out time and the lenses' stabilising (Nov 30)

Both phones' main cameras are stabilised: the Pixel 6's lens moves, the iPhone 13's sensor. Neither's read-out time
was found published for the pictures the apps take.

- **Pixel 6:** Android's camera says both of each frame, and ARCore passes them on: since Nov 30 a capture's log has
  them with each photo (`photo_ms`: readout_ms, ois, eis). ARCore's own figures for the lens are one set a capture
  (the same centre for every photo), so they say nothing of where the lens was.
- **iPhone 13:** iOS says neither. But ARKit's centre of the picture moves from photo to photo, by 4 to 12 pixels of
  4032 over a capture (0.4 to 2 a photo, standard deviation) in the four captures here, as a sensor being moved to
  steady the picture would have it; so the stabilising looks to be on, and a slow turn's bend partly taken out. Its
  sensor reads 4K at 60 a second, 2268 lines in under 17 ms: at that rate a still's 3024 are under 22 ms, so 25 is on
  the long side for it, if stills are read as fast. To measure it: a photo at a short shutter under a light that
  flickers with the mains is banded, and the bands in its height over 120 (the flicker's rate, here) are its read-out.

## Running it

    P=<a folder for the sets>; C=<a capture's project id>
    docker run --rm --user $(id -u):$(id -g) -v <its photos>:/in:ro -v $P:/steady -v $PWD:/exp:ro \
        --entrypoint python3 bouldermesh:gpu /exp/smear.py /in /steady/$C
    ./run_all.sh $P/$C                 # or ./run_sets.sh $P/$C k2 k4
    docker run --rm --user $(id -u):$(id -g) -v $P:/steady -v <its capture.json's folder>:/cap:ro -v $PWD:/exp:ro \
        --entrypoint python3 bouldermesh:gpu /exp/compare.py /steady/$C /cap/capture.json     # --geometry: all but the drawing, again
