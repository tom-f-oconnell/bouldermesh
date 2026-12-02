# Finer holds from the photos already in hand

A test of whether the holds beta marks can be given finer meshes from the web photos their rock's mesh was made of, as
a stand-in for close-ups: by the app's own dense step at the photos' full size, by a video's frames laid over each
other, or by VGGT. They can't: the photos don't hold the relief. What they do hold, and the meshes lose, is the
picture. Nothing in the app uses any of this.

## What it found (2026-12-01)

Six web meshes (Chuckawalla, Meadows, Wave, Lizzie and JBMF boulders, Emerald City), 8 regions each: hand holds
within 12 cm of each other taken as one region, 15 to 40 cm across. Two more meshes made from video filmed close to the
rock were the check that the measure sees real detail when there is some.

### Where the meshes are now

Over all 507 hand-hold regions of the six meshes:

- **A triangle's edge at a hold is 9.2 mm** (median; middle half 7.0 to 12.6), 4.3 pixels of the best photo there.
- **The dense step doesn't work at a quarter size.** `--resolution-level 2` asks for it, but OpenMVS won't shrink a
  photo under 640 pixels (`--min-resolution`): a 1080p frame is worked at half size (`holddetail.py appscale`: depth
  maps of 960 x 540). Only photos 2,560 pixels or more on their longer side are quartered.
- **482 of 509 regions are seen by 8 or more photos from over 10 degrees apart**, past the rock itself and past people.

### The relief: none of the variants finds more

Each variant meshes a region by itself from windows cut out of the photos that see it (24 at most, 6 of a video), three
times: from all of them, and from two halves with no source in common. What the halves agree on is real; the rest is
each half's own noise. Agreement is the correlation of the two surfaces' heights in a band of wavelengths (1 = the
same relief, 0 = unrelated); medians over the regions:

| | regions | triangle edge | seconds a region | 45 mm | 32 mm | 23 mm | 16 mm |
|---|---|---|---|---|---|---|---|
| the site's mesh | 48 | 7.9 mm | | | | | |
| `now`: windows shrunk as the app shrinks photos | 48 | 12.8 mm | 7 | 0.24 | 0.03 | 0.03 | 0.01 |
| `full`: windows at the photos' own size | 48 | 6.8 mm | 21 | 0.13 | 0.04 | 0.02 | 0.02 |
| `x2`: windows enlarged twice | 24 | 3.7 mm | 115 | 0.20 | 0.08 | 0.04 | 0.02 |
| `fused`: as x2, video frames replaced by 60 fused | 11 | 2.8 mm | 132 | 0.08 | 0.02 | 0.05 | 0.04 |
| `vggt`: VGGT's depth for the windows | 46 | 2 mm grid | 15 | 0.12 | 0.05 | 0.03 | 0.00 |
| `vggtw`: VGGT on windows 3.5 radii wide | 45 | 2 mm grid | 16 | -0.01 | -0.01 | 0.00 | 0.00 |

- **No variant's halves agree on relief under about 5 cm**, and finer windows don't raise the agreement: of 30 regions,
  `full` beat `now` at 45 mm in 12 and lost in 12. The triangles get smaller and what fills them is noise.
- **With the same sources on both sides** (every other photo: an easier test, which shared mistakes pass), `full` does
  a little better than `now`: 0.46 against 0.34 at 45 mm, 0.18 against 0.11 at 32 mm, 0.09 against 0.04 at 23 mm. Still
  nothing reaches 0.5.
- **Sliding one half over the other** to where their 5 to 6 cm relief matches best (they sit 7 to 15 mm apart
  sideways, as the cameras of different sources are only placed that well) raises 45 mm to 0.30 to 0.43, and
  nothing finer above 0.2.
- **VGGT's surfaces are smooth and in the wrong place.** Its depth for a window, laid on the site's mesh by a scale, a
  shift and a tilt, still sits 11 mm from it (median; 5 to 20), 17 mm for the wide windows, where the OpenMVS
  variants sit 3 mm from it. It can't tell how narrow a window is: in the one region looked at it gave focal
  lengths of 2,600 to 3,400 pixels where they were 2,300 to 5,100. 24 windows take 8 s and 12 GB on a 3090.
- **The regions' own meshes are no match for the site's**, which has every photo: with 8 or 9 photos a region, much of
  one comes out as flat fill.

### The check: video filmed close

*Flower of Sulphur* (mesh 8b6789dc2f0b) is made of two videos filmed close, moving round the holds: their frames'
pixels are 0.2 to 1.1 mm on its holds. Its regions' halves (every other frame: there are only two sources) agree down
to a few millimetres in some, and there the full size does matter:

| region | best photo's pixel | `now`: agreement at 23, 16, 11, 8 mm | finest agreed | `full`: at 23, 16, 11, 8 mm | finest agreed |
|---|---|---|---|---|---|
| r01 | 0.16 mm | 0.99, 0.99, 0.98, 0.95 | 2.6 mm | (a half failed) | |
| r03 | 0.47 mm | 0.90, 0.79, 0.61, 0.42 | 9.2 mm | 0.93, 0.89, 0.77, 0.63 | 6.2 mm |
| r05 | 0.67 mm | 0.05, -0.01, 0.01, 0.01 | none | 0.94, 0.84, 0.68, 0.48 | 8.3 mm |
| r00 | 0.93 mm | 0.54, 0.48, 0.29, 0.10 | none | 0.54, 0.45, 0.34, 0.20 | 19 mm |

The other four regions (0.4 to 1.1 mm a pixel) agree on little; why wasn't looked into. So the measure finds relief
where the photos hold it, and the regions where they do have pixels of 0.7 mm or finer, against the web meshes' 1.7 mm
(best photo, median). *The Big Slamm* (0922910a82d0), the other one tried, was no use: its marked holds fall on plants
and clothing in its photos.

### The picture: the meshes keep less of it than the photos have

For each region, the site's mesh was drawn with its texture from a photo's own camera and compared with that photo,
band by band, the two slid over each other first (`picture.py texture`):

- **A texel is 2.9 mm at a hold, the best photo's pixel 1.7 mm**: 1.56 times as coarse (middle half 1.4 to 2.0). The
  texture isn't taken from the finest photo: the photo it agrees with most has pixels 1.34 times the best one's.
- **Against that photo, the texture shows its detail down to 10 mm wavelengths** (median of 47 regions): 3.6 of that
  photo's pixels, where 2 is the least a picture can carry. Agreement is 0.54 at 11 mm, 0.38 at 8 mm, 0.22 at 5.7 mm.
- **What's wrong shows**: streaks where a patch is stretched over noisy triangles, speckle (TextureMesh sharpens the
  texture, noise and all: `--sharpness-weight` is 0.5 unless told; turning it off wasn't tried), seams across a hold,
  and grey triangles.
- **The best photo of a marked hold often has the climber on it** (the hold was found from a hand or foot). The people
  masks do mark them (14 to 42% of the window in eight such photos looked at; this test let a photo in with up to 40%
  of a region hidden): a patch for a hold has to be taken from a photo clear of people, not only a fine one.

### A video's frames laid over each other

`fuse.py` finds each placed frame in its video, fits the frames within a second of it to it (ECC, affine, in a window
round the hold) and takes their median at twice the size. `picture.py gain` then compares the second before a frame
with the second after: the frames fused, and one frame of each.

| wavelength, in the frame's pixels | 8 | 5.7 | 4 | 2.8 | 2 | 1.5 |
|---|---|---|---|---|---|---|
| one frame against another (camera moving: 36 frames, 4 videos) | 0.88 | 0.82 | 0.73 | 0.61 | 0.42 | 0.26 |
| up to 30 frames fused against the next 30 | 0.91 | 0.88 | 0.82 | 0.75 | 0.60 | 0.39 |

- **Fusing takes a frame's repeatable detail from 2.1 pixels' wavelength to 1.7**, about a fifth finer, and makes what
  was there surer. It is an upper bound: frames of one second share the codec's predictions, so some of what repeats
  is the codec's.
- **It did nothing for the meshes** (`fused` above), and needs the videos: 10 of the 60 these regions' frames came from
  were still cached.
- **With the camera on a tripod** (7 frames, 3 videos) every frame agrees with every other at all sizes, which says
  nothing: the codec copies what doesn't move.

## What that means

- **Relief finer than the site's meshes have isn't in web photos**, at 1 to 5 mm a pixel, from sources placed against
  each other to about a centimetre. No dense setting and no model gets it out; a finer mesh from them is a noisier one.
- **Close photos do hold it**, and then the full-size step is worth its time. That is the close-up plan
  (`../mapper/incr/details.py`, [design.md](../../design.md#what-that-means-for-the-apps-close-ups-of-a-sets-holds))
  as it stood, with a first number for how close: 0.7 mm a pixel or finer, from one mesh.
- **The picture is where web photos have more than the meshes show**: a patch of texture a hold, from the finest photo
  that is clear of people (its frames fused where its video is to hand), on the mesh as it is, would be about 1.6
  times finer than now and without the stretching and speckle. Not built.
- **VGGT is no help for this.** It is for placing photos COLMAP can't (`backend/vggt_place.py`), which it does well.

## How it measures, and what it can't say

- **Agreement** (`score.py`): each mesh as heights over the region's plane on 0.5 mm cells; each band a difference of
  Gaussians taken twice, so a patch's large shape can't leak into the fine bands (a first try by Fourier rings read
  0.8 at 1 mm from leakage alone); the correlation over the cells well inside both surfaces.
- **It is repeatability, not truth**: there is no measured hold to hold a mesh against. Halves share the model's
  cameras, so a mistake in those passes. Halves by source share nothing else; halves by every other photo share
  viewpoints and light.
- **Each half has half the photos**, so it is noisier than a mesh of all of them. At an agreement of 0.24 the whole
  would stand at about 0.39 by the usual correction (2r / (1 + r)): still under a half.
- **Sideways slides** are only good to about 3 mm (the relief they're read from is 5 cm wide).
- **Holes**: the windows start from points on the site's mesh (OpenMVS chooses neighbours and depth ranges from a
  model's points), different ones a half.
- **Not tried**: models that take known cameras (MapAnything, Depth Anything 3), learned normals, the texture patch
  itself, real close-ups from a phone.

## Running it

Data lives outside the repository (`HOLDDETAIL`, by default /data/tom/bm-holddetail-1201): for each mesh,
`src/<mesh>/` with `photos/` and `masks/` (the project's), `cameras.json`, `beta.json`, `scale.json` (the mesh's),
`sources.json` (the project's), `packed/mesh.full.glb` and `tex/smaller/*-4096.jpg` (the mesh's), copied off the
server; `videos/<YouTube id>.*` for `fuse.py`. OpenMVS and VGGT run in the app's image (`bouldermesh:gpu`); the rest
in a venv:

    uv venv --python 3.12 venv
    VIRTUAL_ENV=venv uv pip install numpy opencv-python-headless open3d scipy pillow trimesh

    node unpack.mjs <src>/<mesh>/packed/mesh.full.glb <src>/<mesh>/mesh      # the packed mesh as plain arrays
    python holddetail.py prepare <mesh>...           # regions and the photos that see each
    python holddetail.py build now|full|x2 <mesh>... [--parts all,a,b,c,d]
    python holddetail.py run now|full|x2 <mesh>... --jobs 3 --threads 4
    python fuse.py <mesh>... && python holddetail.py build fused <mesh> && python holddetail.py run fused <mesh>
    docker run --rm --gpus all ... bouldermesh:gpu python3 vggt_run.py <list of full-* or wide-* run folders>
    python vggt_fuse.py [--wide] <mesh>...
    python score.py scores <mesh> && python score.py table
    python score.py sheets <folder>                  # pictures of each region
    python picture.py texture <folder> && python picture.py gain <mesh>...

A region of 24 windows takes 7 s (`now`), 21 s (`full`) or about 2 minutes (`x2`, `fused`) on 4 threads, three times
over with its halves; scoring a mesh's 8 regions takes 5 to 10 minutes.
