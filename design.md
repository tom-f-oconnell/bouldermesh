# Design notes: which photos, and which pixels, reach a reconstruction

Measured on Midnight Lightning (Big Columbia Boulder, Camp 4) on 2026-10-30, unless noted. Each
run is the real COLMAP + OpenMVS pipeline at 10 threads. COLMAP's results vary a lot between
identical runs, so anything from one or two seeds is only suggestive.

<!-- contents: made by backend/flow.py from the headings; python3 backend/flow.py --write -->
<details open><summary>Contents</summary>

- [Relevance filter (`backend/climbs/relevance.py`)](#relevance-filter-backendclimbsrelevancepy)
- [Which rock a photo shows, by vectors: a test (Dec 23)](#which-rock-a-photo-shows-by-vectors-a-test-dec-23)
- [Filtering again, and on machines (Nov 12)](#filtering-again-and-on-machines-nov-12)
- [Does filtering help the mesh?](#does-filtering-help-the-mesh)
- [The viewpoint check (`backend/climbs/diversity.py`)](#the-viewpoint-check-backendclimbsdiversitypy)
- [When COLMAP can't place the photos (`backend/vggt_place.py`)](#when-colmap-cant-place-the-photos-backendvggt_placepy)
- [Models the mapper makes apart, joined (`backend/joinmodels.py`, Dec 9, 2026)](#models-the-mapper-makes-apart-joined-backendjoinmodelspy-dec-9-2026)
  - [Models that share photos: COLMAP's own merge, then bundle adjustment](#models-that-share-photos-colmaps-own-merge-then-bundle-adjustment)
  - [Models with no photo in common, across a gap in distance](#models-with-no-photo-in-common-across-a-gap-in-distance)
  - [Which meshes are made again](#which-meshes-are-made-again)
- [People (`backend/occlusion.py`)](#people-backendocclusionpy)
  - [Limbs the masker misses (`backend/limbmask.py`, Dec 4)](#limbs-the-masker-misses-backendlimbmaskpy-dec-4)
- [Text over photos (`backend/textmask.py`)](#text-over-photos-backendtextmaskpy)
- [Where the time goes](#where-the-time-goes)
- [The backs of meshes](#the-backs-of-meshes)
- [Textures that won't load](#textures-that-wont-load)
- [Loading meshes quickly (`backend/glbpack.py`)](#loading-meshes-quickly-backendglbpackpy)
- [Textures packed tighter (`backend/texrepack.py`)](#textures-packed-tighter-backendtexrepackpy)
- [How sharp a texture is (`backend/undistort.py`)](#how-sharp-a-texture-is-backendundistortpy)
- [TextureMesh's own patch (`patches/openmvs-texture.patch`)](#texturemeshs-own-patch-patchesopenmvs-texturepatch)
- [Texture tests and machines kept for them](#texture-tests-and-machines-kept-for-them)
- [Restarting without refusing visitors](#restarting-without-refusing-visitors)
- [What a restart does to machines' jobs](#what-a-restart-does-to-machines-jobs)
- [Machines that can't run their jobs (`pullwork.Board._gave_back()`, `_trouble()`; Dec 23, 2026)](#machines-that-cant-run-their-jobs-pullworkboard_gave_back-_trouble-dec-23-2026)
- [Work in the background (`backend/background.py`)](#work-in-the-background-backendbackgroundpy)
- [Placing meshes together (`backend/heading.py`, the viewer's Nearby)](#placing-meshes-together-backendheadingpy-the-viewers-nearby)
- [Where the sun reaches (`backend/sunbake.py`, the viewer's Sun)](#where-the-sun-reaches-backendsunbakepy-the-viewers-sun)
- [The photos' light taken out (`backend/delight.py`, the viewer's Relit)](#the-photos-light-taken-out-backenddelightpy-the-viewers-relit)
- [Which way is down (`backend/orientation.py`)](#which-way-is-down-backendorientationpy)
- [Depth maps on the GPU (not the default yet)](#depth-maps-on-the-gpu-not-the-default-yet)
- [The global mapper (`backend/pipeline.py`, `MAPPER`)](#the-global-mapper-backendpipelinepy-mapper)
  - [What its errors are: a smooth bend, not lost detail](#what-its-errors-are-a-smooth-bend-not-lost-detail)
  - [Small holds](#small-holds)
  - [Would close-up photos of holds fix that?](#would-close-up-photos-of-holds-fix-that)
  - [The simulated close-up test (atlas, Nov 15)](#the-simulated-close-up-test-atlas-nov-15)
  - [What that means for the app's close-ups of a set's holds](#what-that-means-for-the-apps-close-ups-of-a-sets-holds)
  - [Holds from the web photos already in hand: tested, and no (Dec 1)](#holds-from-the-web-photos-already-in-hand-tested-and-no-dec-1)
- [Stray pieces and sheets](#stray-pieces-and-sheets)
- [Meshing a whole area (`backend/server.py`, "campaigns")](#meshing-a-whole-area-backendserverpy-campaigns)
- [Climbs from climbing-history.org, and its lists of the hardest (`backend/climbs/climbinghistory.py`)](#climbs-from-climbing-historyorg-and-its-lists-of-the-hardest-backendclimbsclimbinghistorypy)
- [Frames from videos cut together, long, or linked at a moment (`harvest.extract_frames()`)](#frames-from-videos-cut-together-long-or-linked-at-a-moment-harvestextract_frames)
- [When a job fails (`backend/diagnostics.py`)](#when-a-job-fails-backenddiagnosticspy)
- [Where photos come from, and their licences (`backend/provenance.py`)](#where-photos-come-from-and-their-licences-backendprovenancepy)
- [What each mesh was made from (`backend/meshinputs.py`)](#what-each-mesh-was-made-from-backendmeshinputspy)
- [Uploads and captures in areas' meshes (`run_feed()`, `contribution_projects()`)](#uploads-and-captures-in-areas-meshes-run_feed-contribution_projects)
- [A mesh made again keeps what it had (Dec 9, 2026)](#a-mesh-made-again-keeps-what-it-had-dec-9-2026)
- [Old meshes, made again (`queue_old()`, `retire_covered()`)](#old-meshes-made-again-queue_old-retire_covered)
- [Knowing the backup still holds what was offloaded (`backend/offload.py`)](#knowing-the-backup-still-holds-what-was-offloaded-backendoffloadpy)
- [Videos found by searching, and climbers' sizes (`backend/climbs/youtube.py`)](#videos-found-by-searching-and-climbers-sizes-backendclimbsyoutubepy)
- [Volunteers fetching videos (`backend/volunteers.py`)](#volunteers-fetching-videos-backendvolunteerspy)
  - [Checking what volunteers send (`backend/storyboards.py`)](#checking-what-volunteers-send-backendstoryboardspy)
  - [Asks from the owner's tools (`backend/devasks.py`, `deploy/ask.py`)](#asks-from-the-owners-tools-backenddevaskspy-deployaskpy)
- [Registering, and approving from a phone (`backend/registration.py`, `backend/notify.py`)](#registering-and-approving-from-a-phone-backendregistrationpy-backendnotifypy)
- [Beta: which holds climbers use (`backend/beta.py`)](#beta-which-holds-climbers-use-backendbetapy)
- [Climbs' lines (`backend/betalines.py`)](#climbs-lines-backendbetalinespy)
- [Goes at a climb, and its start and finish (`backend/betagoes.py`)](#goes-at-a-climb-and-its-start-and-finish-backendbetagoespy)
  - [Checked by eye against four videos (Dec 6, 2026)](#checked-by-eye-against-four-videos-dec-6-2026)
  - [What older code made (`backend/codestamp.py`)](#what-older-code-made-backendcodestamppy)
- [How big a boulder is (`backend/scale.py`)](#how-big-a-boulder-is-backendscalepy)
- [Running climbs side by side, and elsewhere (`backend/compute.py`)](#running-climbs-side-by-side-and-elsewhere-backendcomputepy)
- [Jobs on a Mac, without Docker (`backend/native.py`, the worker script's `--native`; Dec 9, 2026)](#jobs-on-a-mac-without-docker-backendnativepy-the-worker-scripts---native-dec-9-2026)
- [Scenes around meshes (`backend/splat.py`)](#scenes-around-meshes-backendsplatpy)
  - [A backdrop from the placed photos (`backend/bowl.py`)](#a-backdrop-from-the-placed-photos-backendbowlpy)
  - [Splats of web photos, measured (Nov 29, 2026)](#splats-of-web-photos-measured-nov-29-2026)
  - [From the apps' own frames](#from-the-apps-own-frames)
  - [The ground by a capture's mesh (`backend/ground.py`)](#the-ground-by-a-captures-mesh-backendgroundpy)
  - [Depth as a guide where few photos look (not built)](#depth-as-a-guide-where-few-photos-look-not-built)
- [Textures from only photos free to copy (`backend/retexture.py`)](#textures-from-only-photos-free-to-copy-backendretexturepy)
- [A model's check of itself (`backend/modelcheck.py`)](#a-models-check-of-itself-backendmodelcheckpy)
- [Climbers' bodies (`backend/body.py`)](#climbers-bodies-backendbodypy)
  - [Contacts found by balance (`body.found()`)](#contacts-found-by-balance-bodyfound)
- [Effort: balance, forces and muscles (`backend/effort.py`)](#effort-balance-forces-and-muscles-backendeffortpy)
- [Threads and memory (`cores.cpu_budget()`, `extract_threads()`)](#threads-and-memory-corescpu_budget-extract_threads)
- [Mesh files cut short (`pipeline.glb_problem()`)](#mesh-files-cut-short-pipelineglb_problem)
- [Downloading ahead (`server.download_ahead()`)](#downloading-ahead-serverdownload_ahead)
- [Made again from its cameras (`server.run_kept()`, `pipeline._use_kept()`)](#made-again-from-its-cameras-serverrun_kept-pipeline_use_kept)
- [Why job logs aren't in the database](#why-job-logs-arent-in-the-database)
- [Exposure: one token, not accounts (`backend/server.py`)](#exposure-one-token-not-accounts-backendserverpy)
- [Links to climbs, boulders and meshes (`backend/links.py`)](#links-to-climbs-boulders-and-meshes-backendlinkspy)
- [Back and the browser's history (`navWrite()` in `frontend/index.html`)](#back-and-the-browsers-history-navwrite-in-frontendindexhtml)
- [Pictures of meshes (`backend/thumbs.py`)](#pictures-of-meshes-backendthumbspy)
- [The page's tabs (`frontend/index.html`)](#the-pages-tabs-frontendindexhtml)
  - [Photos added to a climb (`add_to_climb()` in server.py)](#photos-added-to-a-climb-add_to_climb-in-serverpy)
- [Accounts (`backend/accounts.py`)](#accounts-backendaccountspy)
- [The phone apps (`app/`)](#the-phone-apps-app)
- [Uploads' areas from GPS (`backend/areamatch.py`)](#uploads-areas-from-gps-backendareamatchpy)
- [Gyms: walls and hold libraries (`backend/gyms.py`, `gymwall.py`, `holdlib.py`)](#gyms-walls-and-hold-libraries-backendgymspy-gymwallpy-holdlibpy)
  - [Who sees a new gym, what it's called, and its holds sorted (2026-12-01)](#who-sees-a-new-gym-what-its-called-and-its-holds-sorted-2026-12-01)
  - [Whose hold it is: shapes across gyms, and a makers' catalogue (2026-12-03)](#whose-hold-it-is-shapes-across-gyms-and-a-makers-catalogue-2026-12-03)
- [Replicas of outdoor climbs on a gym's walls (`backend/replica.py`, `grip.py`)](#replicas-of-outdoor-climbs-on-a-gyms-walls-backendreplicapy-grippy)
  - [What a hand gets from a hold (`grip.py`)](#what-a-hand-gets-from-a-hold-grippy)
  - [Coarse meshes](#coarse-meshes)
  - [Holds a gym's photos only partly showed](#holds-a-gyms-photos-only-partly-showed)
  - [Setting (`replica.py`)](#setting-replicapy)
  - [Only some holds, and who sees a plan (2026-12-02)](#only-some-holds-and-who-sees-a-plan-2026-12-02)
  - [On T-nuts (`tnuts.py`, 2026-12-02)](#on-t-nuts-tnutspy-2026-12-02)
  - [Asked for from a mesh's card](#asked-for-from-a-meshs-card)
- [Holds to print or machine (`backend/holdsolid.py`, `holdkit.py`)](#holds-to-print-or-machine-backendholdsolidpy-holdkitpy)
  - [How a solid is made (`holdsolid.solid()`)](#how-a-solid-is-made-holdsolidsolid)
  - [The plane a hold's back is cut on (`walls()`)](#the-plane-a-holds-back-is-cut-on-walls)
  - [Fixing (`fixings()`)](#fixing-fixings)
  - [Printing and wood: what the kit says, and from what](#printing-and-wood-what-the-kit-says-and-from-what)
  - [Where the mesh is too coarse (`look()`)](#where-the-mesh-is-too-coarse-look)
  - [Getting them made](#getting-them-made)
  - [Who, and what isn't handled](#who-and-what-isnt-handled)
- [Boards (`backend/boards.py`)](#boards-backendboardspy)
- [Boards: the pilot (`experiments/boards`)](#boards-the-pilot-experimentsboards)
- [Boards: test models from the pilot's footage (`experiments/boards`)](#boards-test-models-from-the-pilots-footage-experimentsboards)
- [Matching a phone capture's photos near each other (`backend/nearpairs.py`)](#matching-a-phone-captures-photos-near-each-other-backendnearpairspy)
- [Drone flights (`backend/flightplan.py`)](#drone-flights-backendflightplanpy)
  - [Finding the wall and drawn lines (`backend/topoline.py`)](#finding-the-wall-and-drawn-lines-backendtopolinepy)
  - [Holds (`backend/flightholds.py`)](#holds-backendflightholdspy)
  - [Scenery (`backend/flightscenery.py`)](#scenery-backendflightscenerypy)
  - [From a mesh's own photo (`backend/flightmesh.py`)](#from-a-meshs-own-photo-backendflightmeshpy)
  - [Sides, and how near](#sides-and-how-near)
  - [Round a boulder (`backend/flightaround.py`)](#round-a-boulder-backendflightaroundpy)
  - [Following a climber (`backend/flightfollow.py`)](#following-a-climber-backendflightfollowpy)
  - [The flying app (`app/flyer`, `core/fly`)](#the-flying-app-appflyer-corefly)

</details>
<!-- /contents -->

## Relevance filter (`backend/climbs/relevance.py`)

Web search and geotagged sources mostly return other things: trucks, ravens, signs, valley
vistas, climbing gyms, and other boulders, which are the hard case. Scored against hand labels:
27 clear targets and 71 clear non-targets (8 of them other boulders) from web and Commons
results, with 18 too ambiguous to score, plus the 72 photos and frames from the climb's page
and videos.

| Method | Web targets kept | Non-targets rejected | Other boulders rejected |
|---|---|---|---|
| CLIP zero-shot alone | 27/27 | 52/71 | 0/8 |
| SIFT, anchors = page + videos | 24/27 | 70/71 | 8/8 |
| SIFT, anchors = 9 page photos | 24/27 | 70/71 | 8/8 |
| SIFT, no anchors (largest matching group) | 24/27 | 70/71 | 8/8 |
| SIFT + CLIP, anchors = page + videos | 24/27 | 70/71 | 8/8 |

So the geometric check does the work and needs only OpenCV. CLIP is safe but can't tell boulders
apart, and on top of SIFT it only saves some time, so it stays an optional extra. It may still
be worth having for videos with off-topic stretches, as trusted sources skip the geometric check.
The one non-target kept is a stock photo, linked through another with the same watermark.

**Verification details matter.** Plain ratio-test matches + MAGSAC let a climbing gym score 49
inliers and a flyer 35, because many of their points matched the same few points on the rock
(6 and 5 distinct ones). Mutual matches + a 1 px classic RANSAC drop the highest non-target score
to 12, with 23 of 27 targets above it, hence `MIN_INLIERS = 16`. On a second boulder (Lucid
Dreaming, Grandpa Peabody Boulder, only 2 anchors, no videos) noise also stopped at 12 and real
matches started at 22, though that set isn't hand-labelled: it was checked by eye.

**Chaining.** Confirmed web photos become anchors for the rest. Without it the filter kept 19/27
targets (14/27 with only the 9 page photos) and rejected 71/71, and the second boulder kept 8 of
66 photos rather than 13. It failed with the weak matcher, when false matches spread, but noise
this far below the threshold doesn't propagate.

**Ideas that didn't earn a place:** EXIF GPS (present in 1 of about 190 photos); "rock-like"
colour and texture (targets median 0.76, non-targets 0.62, other boulders 0.66).

The no-anchor case only works because the target dominates these results. It picks the largest
group that matches, whatever that shows, and a pair of photos of the same truck could form one.

**What it rejects in an area (Nov 8).** Over the 400 latest harvests, almost all from the Joshua Tree and
Tramway areas, DuckDuckGo gave 42,419 photos and the filter kept 9%: per climb a median of 3 web photos
kept and 104 rejected, against a median of 1 anchor (149 climbs had none). The rejected weren't near
misses: 25,584 had 8-11 SIFT inliers and 11,109 none, all noise. CLIP's boulder prompts called 57% of
3,000 of them bouldering (a median of 64% per climb), so most are of climbing, not junk. But LoFTR
(kornia, outdoor weights), which found about 10 times SIFT's inliers between the photos the filter kept and
their anchors (Swing Dance's: 160-672, against 16-67), matched only 5 of 379 rejected photos from 4 climbs
to their anchors, with noise at 13-18. So most are of other
boulders nearby: Swing Dance's search found other Tramway boulders, swing dancers and a college. A learned
matcher would add about 1% for the price of a GPU (LoFTR took 18 s a pair on 8 CPU threads, DISK and
LightGlue 3.8 s), and looser thresholds would let in what sits just below them.

What helps is the boulder. 1,565 of 1,808 problems share one, with a median of 1 page photo each but 4
between a boulder's problems. Areas meshed each boulder once, but harvested each problem alone until one
was meshed: 248 boulders had no mesh after 2 or more of their problems were each skipped, from 811 harvests,
and 117 skipped climbs were on a boulder meshed later, never linked (Swing Dance, 4th, and Line Dance,
11th, before Square Dance, 66th). So for a while a harvest pooled what the boulder's earlier harvests
found, those boulders could be tried again from all of it, and skipped climbs were linked once their
boulder had a mesh. CLIP runs first in the image now, so that what didn't match is the plausible half,
listed apart.

**Each climb its own mesh, and each boulder one too (Nov 9).** By then 141 of 199 meshes were linked to more
than one climb (473 links "same boulder as" another), and on the 142 meshed boulders with two or more
climbs, 320 of their 619 climbs had been linked without ever being harvested: not even their pages had
been read, so none of their photos or videos were in any mesh, and a mesh made from the photos of a problem
on one side of a rock was shown as the mesh of problems on the other. Only 18 meshes held pooled photos (459
of the 8,115 photos behind them). Areas now harvest and mesh every climb from its own photos (the boulder's
other harvests only anchor the filter), and a boulder gets a mesh of its own from all of them, apart from
its climbs' meshes, with each climb placed on it by its own page photos and video frames.

**Brute force or FLANN (Nov 10).** Same-rock matching is most of a harvest's time on the 2-vCPU public server (Dripper:
565 s of filtering against ~40 s for the rest), at ~150 ms a pair on one core, nearly all of them junk tried against
every anchor. FLANN's approximate nearest neighbours (4 trees, 32 checks), in place of brute force for both directions
of the mutual check, was 1.6 times as fast over 12 of hal's harvests with both matches and junk (421 s against 262 s, 12
threads), and agreed on 1149 of 1160 search photos, but rejected 10 of the 101 brute force kept (and kept one it
rejected): photos just over the 16 inliers, which an approximate neighbour leaves just under. More checks didn't close
the gap (128: 7 lost, as slow as brute force; 8 trees and 256 checks: 6 lost, twice as slow). The matched search photos
are the ones that add viewpoints, so brute force stays the default; the bigger saving is keeping what's matched
(relevance.sqlite), so that a harvest again only matches what's new. A cheaper first pass on 500 features was 16 times
as fast but missed 3 of 4 real matches among a climb's own photos.

## Which rock a photo shows, by vectors: a test (Dec 23)

Could image vectors shortlist the rock an unlabelled photo shows, for the same-rock check to settle? Of 685 photos from
climbs' pages, each looked for among 10,212 photos of all 472 rocks with a mesh, less its own upload session and
near-copies (`experiments/whichrock`, whose README has the rest):

| | right rock first | in the first 10 | in the first 50 |
|---|---|---|---|
| CLIP ViT-B/32 (the filter's) | 10% | 32% | 57% |
| DINOv2 ViT-B/14 | 43% | 69% | 86% |
| MegaLoc (made for place recognition, MIT) | 72% | 87% | 93% |

- **CLIP is the wrong model for telling rocks apart, not vectors as such.** Of the first 10s, MegaLoc's has the right rock
  and CLIP's doesn't for 387 photos, the other way round for 7; a list from both is no better than MegaLoc's.
- **It's good enough in `relevance.nearest()`**, which picks by it the 8 climbs of its area each is compared with
  (`LINK_NEAREST`). Comparing every pair in the 36 areas that limit reaches found 375 links: CLIP's 8 have 352 of them,
  MegaLoc's 368, and in the 5 that aren't one boulder both have all 25. 8 is most of an area's climbs.
- **No rock was found filed under two lowest areas**, whose climbs are never compared: MegaLoc proposed 4,574 pairs of the 472
  rocks, SIFT tied 336, and those looked at (182) were photos of one rock found for another, or what's behind both.
  7 pairs of climbs in the same lowest area look like one rock, their links a match or two short.
- **A mesh can be of another rock altogether**: 12 live ones are and 3 likely are, made of another rock's video or photos
  that a search for a name like "Unnamed" or "Coyote" found, with none of their own climb's page photos placed.
- **SIFT can confirm, but not decide.** On MegaLoc's first 10 rocks (3 photos of each, 30 pairs) it gave the right rock
  for 48%, another for 4%, and nothing for 48%, over half of which MegaLoc's first rock had right.
- **Captions match.** Of 39 photos it tied best to another rock, or as well, 16 were by eye the same rock after all or a
  photo filed under both, and 21 wrong: 16 of those by the captions and lines one person draws on their topo photos, up
  to 59 inliers, far over the filter's 16.

Nothing in the app uses this yet.

## Filtering again, and on machines (Nov 12)

Meshing again the six boulders made before scenes and ties were recorded showed what re-filtering costs. Gunsmoke Wall's
157 pooled photos took over 2.5 hours in the same-rock check on the 2-core server, at 64% after 1 h 44 min, as none of
their pairs were in the server's cache: the first meshes were made on hal. Two changes:
- **An earlier run's verdicts stand** (`filter_photos(prior=)`), from the project's `relevance.json`: kept photos, and
  title cards and photos that aren't of bouldering, which depend only on the photo; a photo it found matching nothing
  is matched only against photos it wasn't then (anchors added since, as page problems adopted for a boulder bring,
  and photos kept since). Not from a run with other settings (`settings_key()`: the thresholds, SIFT, the matcher,
  CLIP and its prompts), nor one that would have rejected every photo and so kept them all, nor one from before
  settings were recorded that rejected none, as it may have been that. What it costs: a re-check only tries old
  rejections against new photos, where a full run would also let photos newly kept in a round vouch for others.
- **Filtering on machines** (`filter_anywhere()`, remote_job.py `--task filter`, worker script 12): the machines mesh in
  minutes what takes the server hours, and sat idle 83% of the time while harvests waited on the server (Nov 11). They
  take a filter before meshing, as the harvest waits; one not taken in 3 minutes is done on the server. The server's
  cache goes with the photos (`export_cache()`) and what the machine worked out comes back into it (`merge_cache()`).
  The viewpoint check after it (`diversity.assess_unique()`, ORB matching of up to 120 photos pairwise) goes with it, as
  it kept one of the 2-core server's cores busy for minutes a harvest and slowed everything else (Nov 19). It's used
  only from a machine with the server's OpenCV version, so that a harvest is judged alike wherever it's checked.

## Does filtering help the mesh?

Not much: web photos do, but filtering them mostly saves time. Times are rough, as these runs
shared a machine at low priority.

| Input | Masks | Seeds | Photos placed | Dense points | Faces | Time |
|---|---|---|---|---|---|---|
| Page + videos (72) | yes | 3 | 25, 35, 36 | 0.56-0.72M | 156-207k | 34-36 min |
| + all web + Commons (188) | no | 2 | 38, 73 | 1.14-2.42M | 339-586k | 62-64 min |
| + all web + Commons (188) | yes | 1 | 67 | 2.08M | 551k | 76 min |
| + filter without chaining (95) | no | 2 | 58, 60 | 1.84-1.88M | 471-475k | 35-51 min |
| + filter without chaining (95) | yes | 2 | 59, 63 | 1.77-2.21M | 509-554k | 35-51 min |
| + filter (105) | yes | 2 | 69, 67 | 1.92-2.10M | 526-554k | 46-55 min |

- **Web photos are where the gain is**: about twice the photos placed and 3x the faces. Google's
  search API is closing, so DuckDuckGo's unofficial endpoint is on by default despite being
  brittle (`HARVEST_DDG=0` turns it off): a failed search only costs its photos.
- **COLMAP rejects junk well by itself**: of the 71 non-targets, one got into one model across all
  these runs. So junk costs matching time (which grows with the square of the photos), not quality.
- **The filter saves about a third of the time**, and may make results steadier (unfiltered placed
  38 and 73 photos), though two runs can't show that. It can also only lose photos: without
  chaining it rejected 7 target photos that the best unfiltered run placed.
- **Chaining placed more photos but no more surface here**, and somewhat more fragments. It's kept
  because it stops the filter depending on how many anchors a climb has, which matters more for
  less photographed boulders. That's inferred from the filter scores above: there are no meshes
  from a poorly anchored boulder.

The whole flow through the app, with web search on and the filter without chaining, took 70 minutes
on 20 CPUs alongside other jobs, placed 63 of 100 photos and made a 592k-face mesh.

## The viewpoint check (`backend/climbs/diversity.py`)

After the filter, ORB features (2,500 at 1,024 px) are matched between every pair of up to 120 photos. A
pair with 40 matches that fit one fundamental matrix is two views of the same thing, unless a 2-D similarity
explains them (a crop, or a fixed camera's frames), and the largest connected group of views estimates how
many photos COLMAP could place. Below 6, a harvest wasn't meshed.

On 219 harvests that went on to COLMAP, it placed a median 1.14 times the estimate, but anywhere from 2 to
24 photos for estimates of 6-7. Below 6 nothing had been tried, so COLMAP's sparse stage, as the pipeline
runs it (with people unmasked), was run on 8 harvests skipped with estimates of 3-5 and at least 15 photos,
out of 25 such: 6 placed 7-43 photos (Slash Boulder, pooled: 43 of 60, estimated 5), and the other two gave
up in 24 and 208 seconds, 3 mapper attempts included. Of 3 skipped with estimates of 0-2 but 65-121 photos,
all web results kept unfiltered as their climbs had no anchors, COLMAP placed 2 photos of each, giving up
in 72-297 seconds, so they stay skipped.

So a set with 3 connected views among at least 10 photos is now marginal, and COLMAP decides: placing fewer
than 6 stops it within minutes, and an area counts that as skipped, not failed. Verdicts are worked out
again from the numbers a harvest kept (`judge()`), so older harvests pass by the new rule too: 24 skipped
area climbs did, besides pooled retries. Of the 1,225 harvests skipped as poor then, 928 had under 10
photos and estimates of 0-2.

## When COLMAP can't place the photos (`backend/vggt_place.py`)

COLMAP's mapper starts from a pair of photos seen from far enough apart, and grows the model from there. When every
photo was taken from about the same place, as with a climb's videos all filmed from one spot, it has no such pair. It
then places none, or a few, or places them wrongly. VGGT (Meta's Visual Geometry Grounded Transformer, the 1B model)
estimates every photo's camera at once, from the photos alone.

So when the mapper places fewer than 6 photos, VGGT is given the photos COLMAP's verified matches link: the largest
linked group, or, of more than fit, those best linked. Its cameras become a COLMAP model with no points. COLMAP then
triangulates its own verified matches from those cameras, and adjusts cameras, points and lenses together, over three
rounds:
- first keeping points up to 8° and 150 px off, as VGGT's cameras are a few degrees off;
- then 3° and 20 px;
- then COLMAP's usual 2° and 4 px.

Points only two photos see count, as with few photos most are. The model that leaves is one more for the largest to be
chosen from, and the pipeline carries on as after the mapper. A mesh made from it has a `placement.json`.

What it did on poor subsets of four climbs with good meshes (`experiments/depth`, test 3; one run each):
- **Where COLMAP had placed nothing, or placed them wrongly:**
  - Monkey Gone to Heaven's 10 video frames came out 0.31% of the rock's size off, covering 79% of what they see.
  - Midnight Lightning's came out 0.33% off, covering 66%.
  - Monkey's 8 side photos drifted to 15° off (0.79%, 29%).
  - Square Dance's 8 had too few matched pairs for OpenMVS to densify.
- **Where COLMAP worked:** about the same, 0.19-0.29% against its 0.10-0.23%.
- **Keeping VGGT's focal lengths:** worse for most when kept through all three rounds. Kept for the first two, they
  helped Monkey's side photos (0.48%, 40%) but cost Square Dance's video (0.65%, 31% against 0.23%, 53%). So they're
  refined from the start for now.
- **VGGT's own route** (its tracks across the photos, then bundle adjustment, with no COLMAP matches): it placed
  Monkey's side photos best (3° off, 0.29%), but covered less everywhere and was worse on four of the others. So
  COLMAP's matches stay.

VGGT's camera head alone is loaded: no depth, point or track heads. On hal's 3090 it took 7.3 GB of GPU memory for 10
photos (1.3 s), 12.1 GB for 60 (13 s) and 15.0 GB for 90 (27 s). So it takes as many photos as fit in the memory free
then, up to 80. It needs a GPU unless `VGGT_CPU=1`. Its weights (4.7 GB) download into `data/cache/models/huggingface`
the first time. For it, the image's torch is now the CUDA build (cu126), which takes the image from 2.5 to 10.4 GB. So
`deploy/build.sh` builds two images: the server's, which meshes nothing itself, keeps torch's CPU build, while hal and
the machines that mesh run the GPU one. The server pulls its image from the registry, moving only changed layers,
rather than being sent the whole image each time. Its disk (75 GB, data capped at 60 GB) couldn't hold two 10 GB
builds while shipping one over another.
`VGGT_FALLBACK=0` turns it off. VGGT-1B's weights are licensed for non-commercial use only, which this hobby project is.

Not covered yet:
- Machines reached over SSH or AWS run each job in a fresh container with no models cache, so they would download
  the weights for each job that needs them. Machines that connect for work keep theirs in their data folder.
- The viewpoint check still skips the harvests it judges too poor before COLMAP or VGGT see them.
- More tests wait for videos: [experiments/depth](experiments/depth/README.md#queued-for-when-videos-are-back).

## Models the mapper makes apart, joined (`backend/joinmodels.py`, Dec 9, 2026)

Vanishing Point's 391 photos (an upload's walk and close-up bursts, 366 photos of one phone, and 25 from the web) have
come out as more than one model each time they were placed, in two different ways. The site then shows several
meshes, none of them the boulder. Each way has its own join, tried in this order by every reconstruction whose mapper
makes more than one model.

### Models that share photos: COLMAP's own merge, then bundle adjustment

Placed again on Dec 9 by the pipeline as it is now, the photos came out as models of 324, 68 and 26 photos, the second
sharing 20 photos with the first and 20 with the third: COLMAP's mapper starts a new model from photos it couldn't
reach, places photos an earlier model has too, and never merges the two.

- **Moved rigidly together they don't fit.** With 11 shared photos agreeing on how the models are turned, the best
  similarity left one photo's points 1.09% of its size off (44 px): the two models bend apart, and each refined the
  phone's lens for itself.
- **COLMAP's `model_merger` and a bundle adjustment of the whole do.** The merger aligns the two by the shared
  photos, joins their tracks, and writes one model; adjusted, each photo's own points are a median 1.26 px off, as in
  the models apart (1.26 and 1.20), and the model's check of itself passes (369 of 372 photos in one agreeing group).
  75 s a merge on 12 cores. All three models: 378 photos in one.
- **The merger's tolerance is raised** from its 64 px to 6.25% of the longest photo (256 px of 4080). At 64 it dropped
  a third of the points before the adjustment could bring them in (200,000 left of 327,000; 321,000 at 256).
- **The mesh made of it** (offline, by the whole pipeline): 35.2M faces from 378 photos, every one of the live mesh's
  286 and its left-out scene's 84 among them, and 8 that neither placed. Fitted surface to surface, the live mesh lies
  a median 3.4 mm from it (2 mm mid-face, about 1 cm at the thinly seen ends); no doubled surface. Its texturing took
  49.5 GB of memory (the live mesh's 28M faces are of the same order).
- **Against the mesh of the other join** (the 370-photo one of the two models moved rigidly together, below): the
  same on the close-ups, fewer holes on the whole face, the two surfaces a median 4-6 mm apart mid-face. At one far
  end, on surface only the wide photos see, they're about 10 cm apart, and 1% apart in scale: the rigid join's scale
  was loose by that much, where this one's comes from the shared photos' tracks in one adjustment. Which is nearer
  the rock there wasn't measured. Taken in as https://boulderme.sh/m/765d64a6786a (Dec 9).
- **Gates:** every photo of both in the result, 80% of their points left, photos' points within 1.3 times their error
  apart, no more photos left with few points, and the model's own check passing (unless the largest alone failed it).
  Refused, the two are tried as below, which on these would refuse them too.

### Models with no photo in common, across a gap in distance

When the mesh on the site was made, the same photos had come out as the close-up bursts in one model (286 photos) and
the walk's wider shots with the web photos in another (84), with no photo in both: SIFT matches hold across about a 3x
gap in distance, and the close-ups are 25-30x smaller in the wide photos.
[experiments/vpjoin](experiments/vpjoin/README.md) worked out a join on those two; this is that.

**What was tried and didn't work**, so that it isn't tried again:
- Placing one model's photos in the other from the database's matches: 0 placed, on loose terms too.
- Matching a close-up shrunk 4-12x against tiles of a wide photo with SIFT: 4-6x the matches within one model, none
  across the two.
- ALIKED + LightGlue on photo pairs as they are: strong across lighting and cameras, and gone past a 3x gap in
  distance like SIFT (ALIKED describes each point at one scale).

**What works** is to close the gap in distance before matching: one model's photos warped into the view of a photo of
the other, as one picture (each by the homography of its own triangulated points, within their hull), and that picture
matched with the real photo by ALIKED + LightGlue. Each match is then a pixel of the photo and a 3D point of the other
model, and the photo is placed in the other model from them (PnP). The warp needs a rough similarity first; that comes
from the database's few matches between the two models' photos, with a 3D point taken at each matched pixel in both
models (depth from the photo's own triangulated points nearby) and the similarity most pairs agree on.

**The fit takes both kinds of evidence.** Ties alone left the two surfaces 2 cm apart on Vanishing Point (three frames
seeing the face from one side say little about depth); the surface alone (one model's points on the other's dense
cloud) slides along a flat face and in scale (1.59 against 1.43-1.47). Together: ties off 3-4 px of a 1920 px frame,
surfaces a median 5-6 mm apart. For the surface, the smaller model is densified alone first (44 s for 84 photos on a
3090), its cloud thinned to cells of 0.2% of the scene.

**What it stays unsure of.** Three tied frames leave the answer loose along the face by 1-2 cm of a 2.3 m scene:
fits from different starts, clouds or with one frame left out land that far apart, each with the same residuals. The
gate on steadiness is set at 1% of the scene for that reason. The models are moved rigidly, not adjusted together, so
whatever each bends by on its own stays.

**A photo weakly placed in its own model ties well and says something else.** A Mountain Project photo hanging on a
few dozen points of the close-up model tied to the other by 852 matches, turned 6 degrees from what the three frames
agreed on, and pulled the first fit 4% off. So tied photos must agree on how the models are turned (within 3 degrees of
most of the others; of two that disagree neither is kept), and each photo's ties weigh alike however many it has.

**Gates** (all as shares of a photo's or the scene's size, as the metric scale isn't known yet): 2 photos tied by 30
points or more (3 where under 300 of the larger model's sampled points lie on the other's cloud), ties within 0.5% of
the photo's longer side, surfaces within 0.5% of the scene, steady to 1% when any one photo is left out. A join that
fails any is refused and the models are meshed apart as before. The joined model is the two written as one: the
smaller's cameras and points moved into the larger's frame, its copy of any photo both place dropped, and a camera
both used given a number of its own for the smaller's photos (in the database too), since each model refined that lens
for itself.

**Why the matcher is carried in `backend/vendor/lightglue/`, not COLMAP's own.** COLMAP 4.2.1 has ALIKED and LightGlue
behind `ONNX_ENABLED`, which our build leaves off. The join needs its own code whichever is used (COLMAP has no step
that matches a made-up picture with a photo and hands back 3D ties), COLMAP's was 6-9x slower a pair and ran out of
memory on a 12 GB card in the Nov 15 benchmark, and three vendored files reach every machine with the job's code,
Macs without Docker included, with no image or tools build. It runs on the GPU where there's one (taking its turn
like other GPU steps) and on the CPU otherwise.

### Which meshes are made again

A join changes which photos a mesh is made from, but only for meshes whose photos the mapper split, and `models.json` says which those are without remaking anything: so they're a tier of their own
("split", `joinmodels.could_join()`), and `MESH_RULES` isn't raised. A mesh made with the step, joined or refused,
isn't in it again.

## People (`backend/occlusion.py`)

Nearly every photo of a boulder problem has a climber or spotter in it (6.6% of the pixels on
average, up to 31%). Options tried, on the 72 page and video photos:

| Variant | Seeds | Photos placed | Faces | Reprojection error | People painted on |
|---|---|---|---|---|---|
| Baseline | 3 | 28, 28, 25 | 135-139k | 1.13 | 0.94%, 0.51%, 0.00% |
| Mask features only (COLMAP) | 2 | 28, 29 | 130-137k | 1.08 | 0.01%, 0.23% |
| **Mask all stages** (COLMAP, densify, texture) | 3 | 25, 35, 36 | 156-207k | **1.03, 1.03, 0.99** | **0.01%, 0.03%, 0.00%** |
| Drop photos over 15% people | 2 | 32, 35 | 164-201k | 1.05, 1.11 | 0.05%, 0.27% |
| Drop + mask all stages | 4 | 31, 32, 33, 28 | 126-169k | 1.03, 1.00, 1.04, 1.08 | 0.01%, 0.20%, 0.00%, 0.11% |
| Require 5 agreeing views (not 3) | 1 | 28 | 108k | 1.13 | 0.00% |

*People painted on* is DeepLab run over the texture atlas, counting only pixels that mesh
triangles use. It's noisy (see the baseline's 0.00%), and its atlas patches aren't natural images,
so it's a rough guide. Don't look at the raw atlas instead: it stores whole rectangles, so it shows
climbers that are never mapped onto the mesh. Running a person detector on rendered views was
worse still: it reported 39% "person" on plain rock.

Masking at every stage is the one to use: lower error in every run, more surface in two of three,
and climbers neatly cut out of the texture. It held up on web photos too: with the filter, masks
took faces from 471-475k to 509-554k, and painted-on people from 0.40% and 0.21% to 0.03% and 0.15%. Dropping photos helped alone, but added nothing on top
of masking. Stricter fusion removes people by removing a fifth of the surface. Overall shape
barely changes in any variant: the limit is which sides of the rock the photos saw.

DeepLabV3 MobileNetV3 was as accurate as Mask R-CNN by eye and 10x faster (0.2 s vs 1.8 s per
photo on a CPU), and found a climber Mask R-CNN missed. It only knows people: crash pads, packs
and shadows stay in. A static-camera motion mask could catch those on video frames, but wasn't
tried, as most of these videos pan.

Masks can't be undistorted by COLMAP along with the photos, so until November 14 they were computed twice: on
the originals for COLMAP, and on the undistorted photos for OpenMVS. Now the second set is the first moved as the
undistorter moved each photo (`occlusion.warp_masks()`, from the model's lens and the undistorted one): given the masks
as if they were the photos, COLMAP's own undistorter gives the same to within a one-pixel line at their edges (at most
0.08% of pixels, on 92 photos of two boulders, lenses with |k| up to 0.92). It halves the masking, and the dense steps
leave out exactly what the features did. The model's own second look differed more from the first than that (IoU 0.97
in the middle, 0.75 at worst, over 39 photos), neither being the truth; a photo with no first mask is still looked
at. The model itself is 0.4 s a photo on 4 CPU threads, 85% of a mask's time, and 0.05 s on a GPU (an RTX 3090, 290 MB
of its memory), where it now runs when torch has CUDA and the GPU has room; its masks there match the CPU's but for
edge pixels (IoU 0.997 at worst over 16 photos).

COLMAP's mapper aborted in 2 of 25 runs (`NumRegImages() >= 2`), both with masks on, out of 16 such
runs against 9 without. That's too few to blame masks, but one of them left only a 5-photo model,
so the pipeline retries with another seed. The retry doesn't repeat matching.

It also retries if a run ends with too few photos, as the result is partly luck. La Migra (25 photos)
placed 23, 18, 14 and 7 on four runs of the same matches, 23 and 7 from the same seed, and 3 on a fifth,
which failed. That fifth grew a model to 21 photos and then lost all of them at once (`Filtered images:
21`) after its points were filtered away. 7 of 31 mapper runs on Joshua Tree lost at least half of a model
like this, every time at 20-21 photos. The others recovered because they had more photos left to start
again from. Retries only happen below the 6 photos a mesh needs: small sets above that still get whatever
the first run gives.

Placing 6 photos doesn't mean there's a mesh. By 2026-11-09, 23 of 231 meshes, all from harvests, had next to
no surface: OpenMVS's mesh from their points had 0 to 7,352 faces, and its cleaning step then removed every
one in 21 of them, which were kept as 136-byte untextured `mesh.ply`s once TextureMesh failed on nothing. The
other two were textured scraps of 513 and 574 faces. The smallest real mesh then had 3,870, and most had
over 50k. So a reconstruction now fails when its mesh has under 1,000 faces (`MIN_FACES`), and an area counts
that as skipped, like too few photos placed.

### Limbs the masker misses (`backend/limbmask.py`, Dec 4)

The masker stops at the knees, or misses a small, dark or backlit climber whole, often enough that shoes and hands were
painted onto the rock. Against the pose model's keypoints (scale.py's `poses.json`, Halpe26 with toes and heels), 16,939
of the site's 47,414 placed photos with people had a foot or wrist it was sure of (score 0.6) outside their mask:
42,700 feet and 7,600 wrists, over 787 meshes.

Texturing now also masks each person's skeleton drawn thick from those keypoints (bones 7% of their height wide, the
torso filled, discs at toes, heels, hands and head). Only texturing: the masks photos are placed and meshed with stay
the masker's, so no shape changes and `MESH_RULES` doesn't move. Poses are found after a mesh is made, so a mesh is
textured again (texture-again, a minute or two) once its scale step has them, and only where they'd mask at least 0.2%
more of one of its placed photos (`server.limbs_check()`). Not caught: shoes or packs lying about with nobody in them.

## Text over photos (`backend/textmask.py`)

YouTube thumbnails and video frames often carry a title, a grade or a channel's logo, and TextureMesh copied these
onto the rock like any other pixels (Nov 20: "LA MARIE-ROSE" on La Marie Rose's main face, "HIDDEN DRAGON" on Crouching
Tiger's). Text is masked like people, but only for texturing: the masks get it after the depth maps are made, so
which photos are placed, and the mesh's shape, don't change. A face a masked photo would have coloured is coloured
from the next best photo that sees it.

- **Masking, not dropping photos:** a thumbnail with a caption still has the best view of some faces, and masking
  only gives up the caption's faces. On La Marie Rose (6 of 38 placed photos with text) masking removed the text,
  and left 0.058% of the surface the empty grey, against 0.065% without it.
- **Detector:** PaddleOCR's PP-OCRv3 English text detector in ONNX (2.4 MB), boxes grown by 0.6 of their height.
  It found every caption by eye on the two meshes' 127 photos, with a few small boxes on plain rock, which cost
  little as other photos cover them. About 0.3-0.6 s a photo on a CPU.
- **Existing meshes:** "Texture again" (`textureagain.py`) masks text too, so meshes with a kept reconstruction
  are fixed without being made again. Older ones without one get it only when remade.
- **Meshes left untextured.** Where TextureMesh failed as a mesh was made (mostly killed for memory: The Crack V4
  takes 47-49 GB for 25.7M faces, more than atlas's 46), the mesh kept is TextureMesh's own input, mesh.ply. Texture
  again takes that as it is, checks only that the GLB back has as many faces (it has no cleanup to carry), moves the
  PLY to texture-before/, names the mesh's file mesh.glb and works out its cleanup as a new mesh's. On machines, every
  texture-again job asks for 2 GB + 2 GB per million faces free, so a big one waits for a machine that can hold it.
  Such a mesh is queued to be textured again as soon as it's made, ahead of a tier's, and again as the server starts
  (until it has failed twice): the viewer can't show it meanwhile, its PLY never being packed (Vanishing Point
  Boulder, 28M faces, waited at a tier's priority behind every body job, Dec 8).
- **Patches no texture fits.** TextureMesh cuts patches as large as a whole photo and ends without a texture where
  one is over 4096 px a side. COLMAP undistorts a Pixel's 3072 x 4080 photos to 3082 x 4108, so a patch the height of
  one did that to Vanishing Point's left-out scene (Dec 9, 2026; twice, once as it was made and once textured
  again). Photos within 5% of the limit are now undistorted to 4064 px on their longer side
  (`pipeline.undistort_fit()`), at under 5% of their size. Far larger ones (a 24 MP phone's 5712 px) are left whole,
  as their patches mostly fit; where one doesn't, texture again does it a second time from photos held to 4064.
- **Mending the mesh it textures.** Texture again rebuilds the mesh TextureMesh colours from its GLB, welding the
  copies of each vertex OpenMVS split along texture seams. Those copies can be a hair apart (on Spots of Time up to
  about a tenth of an edge), so welding only exact matches left cracks (11,700 vertices unjoined on Spots of Time,
  64,000 on Exodia), and where cracks met, faces touching at a single corner; TextureMesh then stopped with
  std::out_of_range after choosing photos, on Spots of Time, Alphane and Exodia alike (Nov 28). Border vertices
  within 0.15 of the median edge of each other are now joined, unless that would bring a face's own corners together
  or leave an edge of more than two faces, and a corner where faces meet only at a point gets a copy for each fan of
  them. The meshes then come within 0.01% of their original vertex counts, with no such edges or corners, and all
  three textured as the pipeline had made them. Meshes whose texture is split into several images come back with
  their faces ordered by image: since Dec 1 their cleanup is put in the new order (below, "How sharp a texture is").

## Where the time goes

One Midnight Lightning job through the app on 2026-10-31: 113 photos, every core of a shared
machine, CPU only, 49 minutes in all. The mapper and matching are over half of it.

| Step | Time |
|---|---|
| Find and download photos | 7 min |
| Video frames | 47 s |
| De-duplicate and filter | 3.8 min |
| Viewpoint check | 41 s |
| Find people (twice) | 35 s |
| Features | 33 s |
| **Matching** | **12.2 min** |
| **Mapper** | **14.9 min** |
| Densify | 2.4 min |
| Mesh | 34 s |
| Texture | 5.2 min |

Mountain Project's photos were already cached in that job. On a new climb its 60 s Crawl-delay adds
about 13 minutes (a page and 12 photos). Matching also shrinks with the square of the photos, so a
less photographed climb looks quite different: White Rastafarian kept 59 and took 31 minutes, of which
21 were the harvest and 10 the reconstruction.

**Matching** tries all 6328 pairs of those photos, and 30% have 15 or more inliers. The app's COLMAP is
now 3.9.1 built with CUDA, Ubuntu's own build having none, which allows a fair test: the job's own
features, the same COLMAP, and only the device changing.

| Matching, from the job's features | Time | Useful pairs |
|---|---|---|
| CPU, guided, all cores (the job) | 12.2 min | 1889 |
| CPU, guided, 12 cores | 25.7 min | 1897 |
| GPU, guided, twice, COLMAP's minimum | 3.0 min | 1814, 1811 |
| GPU, unguided | 2.1 min | 1841 |
| GPU, guided, a minimum of 12 (the app) | 1.9 min | 1971 |

The GPU was also running other people's jobs at full load, with some more room for the last one, and
used about 2.5 GB. COLMAP 4.2.1 took
60 s on it earlier, under a lighter load, but found 1680 pairs from its own different features: most of
that shortfall was the version, not the GPU.

**Why the GPU finds fewer pairs.** It loses 51 (2.8%) of the 1854 pairs that both CPU runs found useful,
while 78 pairs differ between those two CPU runs anyway. The lost pairs are borderline ones: a median
of 17 raw matches on the CPU, against COLMAP's minimum of 15. The GPU has its own SIFT matcher, which
finds about 4% fewer raw matches on a typical pair (why isn't clear), and 38 of the 51 end up below the
minimum, so they're discarded before guided matching, which could have taken one from 16 raw matches to
1035 inliers. They are spread over 54 of the 113 photos, and aren't weak once matched.

So the GPU's minimum is 12, which only affects a run on the GPU:

| GPU's minimum | Useful pairs | Lost, of the 1854 | Extra pairs | Inliers |
|---|---|---|---|---|
| 15 (COLMAP's) | 1814 | 51 | 5 | 1.03M |
| 14 | 1857 | 28 | 19 | 1.04M |
| **12** | 1971 | 7 | 97 | 1.05M |
| 10 | 2097 | 0 | 208 | 1.06M |

The extra pairs do no visible harm. From CPU matches the mapper placed 59 and 72 photos (error 0.98,
1.03); from GPU matches at a minimum of 12, 72 and 77 (1.06, 1.02), in about the same time, going on to
0.98M and 1.05M faces against the job's 1.06M, and looking as coherent by eye. At COLMAP's minimum, 46
and 66. That's two seeds on one boulder, whose results vary a lot, so this shows no harm rather than a
gain. 10 wasn't tried further, as its extra pairs are twice as many for 7 more.

On 29 frames of one video, with the settings for your own photos, CPU and GPU matches are equally good:
317 useful pairs each and 164k inliers, and 3.1 minutes for the whole job rather than 4.4. The mapper
placed 27 photos on all 6 seeds from the CPU's, and on 5 of 6 from the GPU's. The other seed split them
into models of 14 and 13, and it's seed 0, the only one the app tries unless the mapper aborts or places
too few photos.

Turning guided matching off halves CPU time on a 36-photo sample and keeps the useful pairs, but on the
full set leaves 40% fewer inliers (0.60M against 1.01M, where guided GPU matching has 1.03M). Cutting features from 8192 to 4096 saved 37% but
lost 12% of the pairs.

SIFT stays on the CPU however it's built, as COLMAP has no GPU version of the affine shape and
domain-size pooling these settings use. It only takes 33 s.

**The mapper** spends 91% of its time in bundle adjustment (71% in global), and 33% on models that
aren't the largest and so are thrown away. All from the job's own matches:

| Mapper | Threads | Time | Photos placed | Error |
|---|---|---|---|---|
| COLMAP 3.9.1 (the app's settings) | 8 | 34-35 min | 72, 59 | 1.03, 0.98 |
| Global bundle adjustment less often | 8 | 11-13 min | 78, 77 | 1.02, 1.14 |
| COLMAP 4.2.1 `global_mapper`, CPU | 8 | 2.7-3.5 min | 110, 110, 110 | 1.24, 1.30, 1.19 |
| The same from GPU matches | 10 | 3.6 min | 110, 110 | 1.03, 1.02 |

Those runs shared the machine at low priority, so compare them with each other, not with the table
above. "Less often" is `--Mapper.ba_global_images_ratio 1.4 --Mapper.ba_global_points_ratio 1.4
--Mapper.ba_global_max_num_iterations 25`, and it stopped short of a mesh.

The global mapper from GPU matches went on to make meshes of 0.99M and 1.04M faces, with 86-87% of the
surface in one piece, against 1.06M and 74% for the job's. By eye, each is one coherent rock face with
fragments around it, as good as the job's or cleaner. That's only two runs on one boulder. It also
needs work to use, and uses COLMAP 4.2.1, not the app's 3.9.1:

- OpenMVS 2.3 aborts on 4.2.1's models. Writing the model as text and undistorting it with 3.9.1 works.
- It left one photo with camera settings the undistorter wouldn't convert (focal length 1560, likely
  an unrefined guess), and OpenMVS aborts on those too. That photo has to be dropped first.
- It warns that it relies on focal length priors, which most web photos lack.
- The official image's Ceres has no CUDA, so its bundle adjustment stays on the CPU regardless.

**The GPU is shared, so it can't be assumed.** COLMAP aborts outright on a CUDA out-of-memory error,
which happened when other jobs took 23.9 of its 24 GB, so anything using it needs a CPU fallback.

Not tried: downloading from different hosts in parallel, keeping each host's rate limit; choosing
pairs instead of trying all of them.

## The backs of meshes

Many meshes are open sheets, as photos only show part of the rock. From behind, a sheet used to show its
front's photos through it, mirrored, which looked like real rock. The viewer now draws back faces in flat
grey, in its shader, so no mesh had to be rebuilt and the files are unchanged. This relies on faces having
their front towards the photos. On the 19 meshes with saved cameras, a median of 98% of faces have most of
their photos in front (lowest 87%), and at most 3% have under a fifth in front. On all 48 meshes, at most
1.8% of shared edges disagree about which way is front. So a few faces can come out the wrong way round.
Uploaded meshes keep colour on both sides, as their faces may not follow this. The grey matches
`--empty-color`, for faces no photo saw, so grey means no photo of that side either way.

## Textures that won't load

Plain grey everywhere means the viewer got no texture: GLTFLoader only logs one it can't load, and
the viewer gives anything without a texture a grey material. That happened once with Midnight
Lightning's 8192 x 8192 atlas, which takes 270 MB decoded. The cause wasn't caught, as the app's
restart that day lost the server log, so it may have been the browser's memory or that restart.

So new textures are capped at 4096, with larger atlases split: that scene became two 4096 textures
(130 MB) with the same detail, and packing them took 23 s rather than 4 min 19 s. For meshes already
made, the viewer retries at 4096 and 2048, which the server makes on request and keeps. Whatever
happens, the view says what happened and why, having fetched the file again to find out.

## Loading meshes quickly (`backend/glbpack.py`)

Caveman took minutes to open on a phone: its GLB is 35 MB (1.47M faces as plain floats and ints) and its texture an
8192 x 8192 PNG of 54 MB, 89 MB in all, and nothing showed until the last of it came. Now the server keeps copies made
for viewing beside each GLB, in `packed/` and `smaller/`, and the viewer shows a simplified one first:

| Caveman | before | now, first view | now, all of it (desktop) |
|---|---|---|---|
| shape | 35.3 MB | 1.1 MB (150k faces) | 6.9 MB |
| texture | 54.1 MB PNG | 0.8 MB (2048 JPEG) | 8.7 MB (8192 JPEG; 2.9 MB at 4096 on a phone) |

Over 233 meshes on hal, packed copies are a fifth the size of the GLBs (2.19 GB to 0.44 GB; median 1.4 MB, largest
7.7 MB), and 109 large enough for one (300k faces or more) have a preview, median 1.0 MB. Packing took 1003 s of CPU
in all on hal (median 1.6 s, the most 23 s, mostly simplifying); `smaller/` JPEGs at 2048, 4096 and 8192 add about
0.7 GB. Over localhost in headless Chromium with hal's GPU, Caveman showed in 6-8 s rather than 16.5 s, with all of
it in place by 15 s. The gap grows as the connection slows: throttled to 1 Mbit/s, The Man Who Smiled (27 MB of its
own files) showed in 28 s, where its own files would take almost 4 minutes, and Caveman's 89 MB 12 minutes.

- **Compression** is meshoptimizer's (`EXT_meshopt_compression`, which three.js decodes): faces put in the order its
  index codec compresses best (vertex cache order: 8.9 MB of Caveman's faces became 1.7 MB, against 9.0 in their own
  order), positions as floats with 16 bits of mantissa (its exponential filter, so in the same coordinates and no
  node's transform changes: holds, viewpoints and orientation still fit), texture coordinates as 16-bit integers.
  glTF's KHR_mesh_quantization would shrink positions further, but needs a transform on the node. gltfpack does all
  this too, but reorders faces without saying how; the viewer's stray-piece cleanup needs each face's piece.
- **Faces' order.** So each packed copy has `<lod>.faces.bin`: for each of its faces, the face of the GLB it came from,
  and `cleanup_faces.bin?lod=` sends the cleanup's pieces in that order. A preview's faces come from merging corners
  along edges, which never joins two pieces, so each takes the piece of a face at one of its corners.
- **Checked.** glbpack.mjs decodes what it wrote, as a viewer would, and checks every face, position and texture
  coordinate against the GLB before keeping it; three r170's decoder (meshoptimizer 0.18) reads the files identically.
- **Textures** are JPEGs at quality 90. A phone, a tablet (a coarse pointer) or a device saying it has 4 GB or less gets
  4096 at most: an 8192 texture takes 256 MB of graphics memory, and a phone's screen can't show it. A sharper texture
  that the graphics card has no room for (an OUT_OF_MEMORY error when it's uploaded) leaves the one before.
- **A phone's budget of graphics memory.** An iPhone (any browser there, Brave included, is WebKit) drops a page that
  takes more than a few hundred MB and loads it again; with the rest of the detail coming at once, it did the same
  again and again. Exodia (nine textures, 7.8M faces) takes about 1.1 GB at 4096, and on Nov 27 an iPhone lost its view of it
  10 times in 9 minutes; the next largest (about 870 MB) did the same 3 times on Nov 22. So the list's `pack` says each mesh's faces and texture pixels, and the viewer
  reckons 4 bytes a pixel and a third more for mipmaps, and 40 bytes a face. It fetches at once only what fits 256 MB
  on an iPhone or iPad, or 640 MB on another phone or tablet; the rest is on a button, *may be too much for this
  device*. A device that loses its view, or whose page goes while detail comes in (without leaving it), keeps 70% of
  what it had (or was getting) as its budget from then on, and reports it (`gpu-budget`), so a device the defaults
  are too much for finds its own. The first view is fitted too: its textures come at 2048, or at 1024, 512 or 256 if
  that's what fits with the preview's faces; a mesh whose smallest textures don't fit is shown grey, its textures on
  the note's button. A page that goes while the first view loads lowers the budget as one that goes during detail does.
- **Tabs share the budget.** The site's tabs on a device tell each other (a BroadcastChannel) what each holds of the
  graphics memory, and whether it's hidden. The graphics process is one for every tab: when it went on a laptop on Dec 3
  and 5, 2026, every tab's view went at once, and each lowered the budget from what it alone held. So a tab's room is
  the budget less what the others hold (a quarter of it at least). A view lost in a hidden tab teaches nothing; one lost
  in view learns from all the tabs held.
- **Hidden tabs let go.** A hidden tab drops its detail (tiles but the root, grouped textures to 256, a texture to its
  first side) when a tab in view is short of room. It also does at once on an iPhone or iPad, after 30 s on another phone
  or tablet, and after 2 min on another device with a budget. Back in view, the detail comes again from what's kept on
  the device. A tab opened in the background holds its detail back till it's looked at.
- **Each tab's own mark.** The mark of detail on its way (for a page dropped as it came) is kept under the tab's own
  name, from its sessionStorage, which a reload keeps. With one mark for every tab, a tab opened beside another took that
  one's mark for its own: 4 of the 12 drops reported to Dec 9, 2026 were tabs still open, and budgets learnt till then
  were forgotten once.
- **Baked copies.** A copy with a texture of its own (the list's `pack.baked`, per copy: glbpack's bake, for meshes whose
  own textures' seams stop simplifying) can't take the next copy's shapes primitive by primitive, as the shapes' and
  textures' parts differ. The viewer swaps it whole instead (`swapModel()`): the next copy comes with its own textures, at
  the most of them that fits the budget (the full mesh's grouped textures at 256, then sharpened by view, `pack.regions`
  saying there are any before they're loaded).
- **Which devices get what.** Each view reports what its detail came to (every face, the middle copy or only the
  preview, and why no more: more on the button as too much, a slow link's button, the view or page lost as more came),
  with its budget and the device as its browser says: the graphics as named (an iPhone says only "Apple GPU", so its
  screen size tells models apart), system and browser by kind, memory, cores, screen and biggest texture. The admin
  page's Site tab lists devices by views, with how many were stuck and on which meshes; the daily summary has a line
  of it.
- **A middle copy for phones.** A mesh of 1M faces or more (149 of 928 on Nov 28, mostly the hardest climbs') also gets
  one simplified to about 500k faces (`glbpack.MIDDLE_FACES`, moving the surface at most 0.2% of its size), which a
  phone or tablet fetches in place of every face: 20 MB of graphics memory where all of Spots of Time's 3.1M take 124
  MB. It was 1M faces at first (Nov 27),
  which with Exodia's textures only just fitted an iPhone (241 of 256 MB). Every face is on the *More detail* button, and editing stray pieces fetches it first. In headless
  Chromium as a Pixel 7, Spots of Time's page took 62 MB of JavaScript memory with the 1M copy, against 132 MB with
  every face.
- **Simplified copies don't part.** OpenMVS splits a mesh into one primitive per texture image, each with its own
  copies of the vertices along the edges where they meet, often a hair apart. Simplified one primitive at a time,
  every such edge was a border, which each side simplified its own way, so the preview and middle copies of meshes
  with several textures were full of holes: an iPhone showed Exodia's preview riddled with them (Nov 28). Now each
  primitive is first simplified on its own down to 4 times its share, its borders kept where they are, and then all
  of what's left together, with border vertices within 0.15 of a median edge of each other taken as one (for the
  simplifier only: each face keeps its own primitive's vertices). Exodia's preview came out with
  slivers rather than holes; it packs in 32 s rather than 23 s, at 1.4 GB of memory at most rather than 1.1 GB (all of
  it at once, without the first step, took 2.9 GB). The measure of it is how long a
  copy's open edges are beside its source's, hair-apart borders taken as one: 54 of the 55 meshes of several primitives
  measured had previews with 1.12 to 35 times as much, and none of 10 of one had more, so those are simplified as before.
- **And have no holes.** Closing the seams first (live Nov 28 from 35be70f to this) put two corners of a face in one place
  wherever vertices were close together along a seam: near was by the median edge of faces simplified once already, 2-3 times
  the source's, and only each pair joined was looked at, not all they'd been joined to. The simplifier drops such faces: 59,880
  of 1.1M on Exodia, each a hole. Now near is by the source's edges, nearest are joined first, and never so as to squeeze a
  face. Previews' open edges beside their sources' went from 2.4 to 0.8 on Exodia, 1.8 to 0.9 on Spots of Time, 1.9 to 1.0 on
  a550b74d1a6e and 2.4 to 1.0 on 74148a8fee45 (under 1 as a simplified border is shorter).
- **One grid where a primitive's own is coarse.** Positions are kept to 16 bits, so to a step by how far out a primitive
  reaches, and each primitive's is its own. Where they meet they rounded apart, by up to half a face's edge on Spots of
  Time (0.0020 of 0.0036): fine cracks in every copy, that of every face too, seen only close up (and what let the cut tool's
  cuts leak, Nov 27). A mesh of several primitives any of which would be rounded to more than 1/8 of the median edge has them
  all put on one grid of that (1/4 wasn't enough), in as many bits as it takes: Exodia's every-face copy went from 20 times
  its source's open edges to 1.0, in 40 MB rather than 35. The others, and those of one primitive, aren't touched.
- **Crashes.** The server's Node 18 now and then crashes in the simplifier (SIGSEGV), by the old packer as by this one: 3 of 36
  runs on one mesh, in the server's image. A mesh it happened to was left with no copies until its file changed or the
  server restarted (2818667521f4, Nov 28); it's tried again at once now, 3 times in all. Not when it's killed (memory).
- **Cuts and specks.** A mesh edited by hand has the vertices along its cut kept where they are, so that no simplified face
  crosses it, and each goes by a corner off the cut for which side it's on: shown or hidden whole, they made spikes (400 faces
  on Spots of Time). And a simplified face cuts corners off its patch of texture: 7% of what Spots of Time's preview showed was
  texture no face uses, in grey specks. No way of simplifying changed that, so textures' JPEG copies have their unused areas
  filled from round them (`texcopies.filled()`); a machine's copies made without either are refused. Of 11 meshes of one image the most was 1.4% and the rest under 0.5, so only meshes of several have theirs made again.
- **On machines.** A mesh's copies, its textures' and its picture are made by machines that connect here (`--task pack`, `thumb`;
  worker script 35 on), four of each at a time, new meshes' first and the rest after meshing. A picture is drawn from the
  public site's own page. One no machine takes within 60 s (new) or 10 min, that fails there, or whose result isn't
  right (`check_made()`; the mesh changed meanwhile) is done on this server as before, one at a time. They aren't kept over a
  restart: each is short, and what wasn't finished is queued again.
- **Only what changed is made again.** `lacking()` says which of a mesh's copies aren't as they'd be made now, each on its
  own, and `pack()` makes those and leaves the rest. How a copy was made counts only where it made a difference:
  for meshes of one primitive, that's between 2 and the rest. One of several is looked at before it's made again
  (`--check`): its copies stay, files and version and all, if their grid isn't coarse and those simplified have no more open
  edges than 1.02 times the source's. (On a coarse grid the rounding would hide the holes, but then all are made again.) The picture, drawn
  from the preview, is drawn again only if that was made again (`pictured`, `mesh_versions()`). At first (35be70f) every
  simplified copy was marked as old; by how many primitives a mesh has (2c1d702, live Nov 28) those of one that are big
  enough for a new middle copy still had their previews and pictures made again, the previews a little worse.
- **Swapping in more faces.** The new shape's pieces are fetched alongside it, and it's hidden in the frame it's put
  in. They used to be fetched after, so a mesh's stray pieces showed for as long as that took, every time detail came
  in (on 212347b42c3c, 30% of whose faces are hidden, 4% of the view changed for those frames).
- **A visitor's memory.** Hiding pieces needs the copy's own order of faces, each face's piece, and which of them each
  face drawn is; only editing needs them after, so a visitor's page lets them go (18 bytes a face), as it does what
  three's GLTFLoader keeps of a file it's read. Whether a beta hold is on a hidden face is worked out from the faces
  drawn and hidden instead. On Spots of Time (3.1M faces) in headless Chromium with hal's GPU, a visitor's page took
  132 MB of JavaScript memory rather than 201 MB, its renderer 639 MB rather than 700, its GPU process 328 MB rather
  than 402 (one run each). An editor's page keeps them, as before.
- **When.** Each new mesh is packed as it's made, and any mesh the list of meshes shows unpacked is queued, so old
  meshes catch up once someone opens the site; one at a time, at the lowest CPU priority. The admin page sets the
  preview's size (`viewer.preview_faces`, 150,000 by default, 0 for none): a change queues every mesh again, and each
  is shown from its old copies until its new ones are made.
- **Caching.** The viewer adds the mesh's version (`?v=`) to its files' addresses: a hash of how its texture is shown
  and of its served GLB's, cleanup's, splat's and packed copies' sizes and times, so it changes whenever any of what's
  sent would, and a preview and its cleanup always come from the same making. What's at such an address never changes,
  so it's kept a year, by Cloudflare and browsers alike, and Cloudflare's copies need no purging. Textures and splats
  are kept only a day (and need no version, as a texture's own bytes never change): they carry photos, and a mesh
  whose photos turn out not to be free to copy must stop being shown, which a year in caches would defeat. An
  address with a version that isn't current any more is answered with what's there now, marked not to be kept, so a
  page loaded before a change can't fill caches with a mix. node runs glbpack.mjs where
  it's installed, deno (in the Docker image for yt-dlp) where not.
- **Automatically, or on a button.** The rest comes at once unless it would take over 30 s at the speed the preview's
  files came (the browser's own timings of them), or the browser says it's on 2G or 3G or saving data (Chrome on
  Android). Partial display while a file downloads isn't possible with a GLB, as nothing can be drawn until its JSON
  and buffers are all there; the preview is what stands in for that.

## Textures packed tighter (`backend/texrepack.py`)

OpenMVS lays a mesh's texture out in images of up to 4096 pixels a side (`pipeline.MAX_TEXTURE`), each patch of a
photo in a rectangle of its own. On the hardest climbs' meshes faces cover only 26-35% of those images: the rectangles'
corners round irregular patches (their bounding boxes cover 69-91%), and the borders round tens of thousands of
single-face patches (Spots of Time's first image has 70,070 patches, 52% of them single faces). texrepack.py places
the same patches again with xatlas (`add_uv_mesh`: each patch kept at its scale and the right way up), moves each
by a whole number of pixels so its pixels copy across exactly, and copies a border round it from the old image.
Faces and vertices don't change, so a mesh's cleanup, cuts, holds and lines still fit; only texture coordinates and
images do, and the images get new names (textures are cached a day under their own).

Texture memory, as the viewer reckons it, on three of the biggest meshes (Nov 28):

| Mesh | Now | 2-pixel border, fast | 1-pixel, fast | 1-pixel, slow |
|---|---|---|---|---|
| Spots of Time | 268 MB | 220 (82%) | 194 (72%) | 174 (65%) |
| Alphane | 291 MB | 238 (82%) | 211 (72%) | 196 (67%) |
| Exodia | 805 MB | 666 (83%) | 628 (78%) | 596 (74%) |

- **Exact:** no pixel belongs to two patches, and colours at faces' middles come out as they were. Rendered close
  up the 1-pixel version differs from the original by under 0.3 of 255 on average; the server's 2048 copies show
  no seams either. In headless Chromium on hal's GPU, the viewer's graphics memory fell from 476 to 430 MiB on Spots
  of Time, and from 1,079 to 967 MiB on Exodia.
- **Borders:** with 1 pixel between patches, neighbours share it, so smooth sampling at an edge takes some of the
  neighbour's colour. On most textures that's 0.01-0.05% of patch corners by over 10 (of 255), and doesn't show;
  on textures of tiny patches more (Spots of Time's first 0.95%, Exodia's 2.6%), so a texture over 2% (BLEED) gets 2.
- **Slow placement** (xatlas's brute force) takes 5-20 minutes a mesh on one core for 7-9 points; fast, under a
  minute. Copying the pixels takes 2-5 minutes and up to 2.2 GB, too much for the 2-vCPU server.
- **What didn't help:** OpenMVS's options for its own layout: `--virtual-face-images 3` made 4 images of Spots of
  Time's 3 (268,598 patches against 66,693; 70 minutes against 12), `--outlier-threshold 0` 4, `--cost-smoothness-ratio`
  0.03 and 0.01 the same 3 on Spots of Time, Alphane and Exodia, `--patch-packing-heuristic 0` the same 3 in 48
  minutes of packing, `--texture-size-multiple 64` one image 7424 pixels square. Baking into new, larger patches (xatlas
  laying out the surface afresh, colours resampled) reached 58% at one sharpness per image, visibly softer, as faces'
  texture sharpness varies several times over; at each patch's own sharpness 63%, close to the slow repack's 65%,
  lossily and in 45 minutes of xatlas for Spots of Time alone.
- **Where and for which.** The 32 meshes of 2M faces or more were packed by hand on hal (Nov 28: 9.5 GB of PNGs to
  6.5, 21 of 112 images kept as they were, 4.4 hours of CPU, Exodia the longest at 29 minutes and 2 GB). Since then a
  new mesh made here with at least `viewer.repack_faces` faces (2M by default) is packed on a machine that connects
  here (`remote_job.py --task repack`, worker script 34 on), slow placement, after meshing and anything else waiting;
  so is one textured again, and at startup any current mesh that big not packed yet. The admin page sets the size (a
  change queues those it newly covers) and packs any meshes named. Machines with a GPU take it, as do x86-64 ones
  without (the ARM64 image has no xatlas: there's no wheel of it). What comes back is put in place as texturing again
  does (`texrepack.install()`): the old mesh and the textures replaced kept in `texture-before/` (68 meshes' took 4.8
  GB on the server, Nov 28), the replaced ones' JPEG copies dropped, and `texrepack.json` beside the mesh for its
  mesh.glb as it is, so texturing it again makes it due again. A mesh whose textures failed isn't tried again by
  itself until its mesh.glb changes. Nothing about which photos are meshed or placed changes.

**Grouped by place (texrepack VERSION 2, Dec 4).** OpenMVS 2.4.0 fills each texture with patches from all over the
rock: on the Crack's 21, a typical quarter of the rock needed 18 of them, so the viewer had to hold every texture for any
view (about 470 MB of a phone's graphics memory at 2048). `texrepack.regroup()` takes every patch of a mesh whose
textures have more than `GROUP_PIXELS`, parts them by where they are on the rock (halving across the longest side, by
the patches' own pixels), and packs each region into a texture of about `REGION_SIDE` (2048) of its own, its own
primitive. The pixels are copied exactly, as above. A 12-texture mesh became 50 regions, with 2 textures to a quarter of
the rock where it needed 6, at 85% of the pixels.
- **The faces come out in a new order.** `faces-order.bin` comes back with them. `install()` puts the cleanup (and
  what's kept to undo it) in that order, as texturing again does, from the GLBs' JSON alone. Nothing else on the
  server is kept by face.
- **Meshes repacked before.** A version-1 record that `wants_group()` counts as not packed, so those meshes are
  grouped through the same tier. A machine whose image packs per texture is refused for them.
- **The viewer** (`startRegions()` in index.html) shows grouped textures at 256 first, from the 256/512/1024 copies
  added to `texcopies.SHRINK_SIDES`. Each time the view settles, every region in view is fetched at twice its size on
  the screen (the square root of its faces' area, in screen pixels), nearest first, within the device's budget. Those
  out of view drop back to 256 only when the memory is wanted.
- **On a phone with no signal**, the viewer keeps them at 256 and 1024 (`OFFLINE_REGION_SIDES`).

## How sharp a texture is (`backend/undistort.py`)

On a gym capture (mesh 943e99d0d929, Nov 30: 11 photos of 1080 x 1920) one part of a bowl hold's texture was plainly
blurrier than the part beside it. Three things were behind it, measured on that mesh (Dec 1). "Fine detail" below is
the contrast of detail 0.3 to 1 mm across in a straight-on view of the hold.

- **Which photo a patch was cut from.** TextureMesh copies a photo's pixels into the texture at the photo's own
  scale, with no resampling of its own, so a patch is as sharp as its photo. The blurry part came from a photo 78 cm
  away (0.57 to 0.67 mm of surface a pixel), the crisp part from a close-up at 46 cm (0.37 to 0.40).
- **OpenMVS's choice of photo.** OpenMVS 2.4.0 scores a photo for a face by the image's gradient summed over the
  face's pixels, times the squared cosine of the angle between the view and the face. A face-on photo from further
  away so beats a closer one at a slant: two close-ups saw 96% of the blurry part, slanted, and lost.
- **COLMAP's undistortion.** Its image_undistorter resamples each photo bilinearly, which blurs a pixel that falls
  between the photo's own, most at half a pixel. On the hold that kept 0.89 of the photos' finest detail on average,
  under 0.76 on a tenth of the surface and 0.6 in bands. One band was the photos' middle rows, where the hold mostly
  is: 17 rows were trimmed, so the new centre fell half a pixel between rows.

**What changed: the undistortion.** Before TextureMesh, the undistorted photos it will use are made again from the
photos as taken, through COLMAP's own mapping, with Lanczos resampling (`undistort.sharpen()`): the same size, name
and lens, so the scene and the masks still fit. The dense steps keep COLMAP's photos, so a mesh's shape doesn't
change and one textured again is textured as a new one is.

| Fine detail (x1000) | Blurry part | Crisp part | Bowl's rough part | Whole view |
|---|---|---|---|---|
| As made | 70.9 | 84.9 | 84.2 | 65.3 |
| Photos made again | 99.8 | 99.8 | 99.9 | 78.3 |

- **The same photos chosen** for 94% of faces. Making the 11 photos again took 1.2 s of the 17 s texturing it again
  takes.
- **Checked photo by photo.** A photo is only replaced where COLMAP's own undistorted one is what the mapping gives
  with bilinear resampling: 0.22 to 0.39 grey levels apart on average on 141 photos (this capture's, and a web
  video's frames, each with a lens of its own), against 1.05 to 5.3 with the mapping half a pixel out; the limit is
  1.0 (`undistort.CLOSE`). Otherwise it's left as COLMAP made it, and the mesh's record says how many were made again
  (`texture.sharp`).

**On the site's other meshes.** Four of the photos each mesh is textured from, undistorted both ways through their own
lenses, for 390 meshes (1,487 photos, no texturing): the top band of detail (under about 4 pixels across) gains 21% in
the median mesh, 14 to 32% from the 5th to the 95th percentile, and the next band (2 to 6 pixels) 3 to 6%.

- **Web stills gain most:** Mountain Project's and search results' photos have over twice this capture's contrast
  in that band, YouTube frames one and a half times; by it, this capture's mesh is at the 13th percentile.
- **Two meshes of YouTube frames textured again both ways** (Nexus, 3.5M faces from 66 frames, and Muerte por
  Asfixia, 2.1M from 49): close views gained 4, 12 and 15%, and -2, 5 and 6%, against the capture's 16 to 25%. Their
  frames are soft (20th and 17th percentile), and at 3 times a frame's scale the eye barely tells the two apart.
  Making the photos again took 6 s of 511 and 4 s of 167.
- **Every mesh is touched but one:** every placed photo with a lens on record had distortion (all 46,732, of 939
  meshes), and of the 390 measured only a capture whose lens came out with none (k of 0.00006) gains nothing, the
  rest 11% or more of the top band. So no check tells meshes apart, and `TEXTURE_VERSION` went to 3.
- **Which can be textured again.** Of the 409 current meshes with a kept reconstruction, 298 have their texture in one
  image, which keep their faces' order when textured again. The other 111, the biggest, have several, and TextureMesh
  orders faces by image, so theirs come back in another order. The cleanup (the pieces each mesh hides, 11 of those
  111 edited by hand) is the one thing kept by faces' numbers, so it's put in the new order as the mesh is installed:
  - **Matching** (`textureagain.face_order()`): each face by its three corners. On Muerte por Asfixia (2.08M faces,
    three images) 2,078,399 came back where they were to the bit, and 5,900 that the stitching of cracks had moved a
    little were matched to the nearest, one of them past the old tolerance (a chain of joins moved a big face's corner
    0.0042, against 0.0039). 3.3 s on hal. The one face left over is matched to the one old face left, if near
    (`_last()`: The Big Slamm, 1 of 2.99M, Dec 1, textured again after it).
  - **By nearness** (`textureagain.match()`, Dec 2): where more moved than that allows (222k of 3.7M and 238k of
    5.6M faces, Dec 1), each new face takes its nearest old face, by its corners, if every face of either is within
    0.1% of the mesh's size of one of the other's (the shape the same). A cleanup as cleanup found it is then worked
    out again; hand edits (15 of 975 meshes) are carried to the nearest faces, the mesh as it was kept in
    `texture-carried/`, for the admin page's Keep or Put back. 17 s for 200k moved of 980k on hal. Otherwise, or more
    than a quarter moved, nothing is changed (`NotSame`, saying how far).
  - **Reordering** (`meshclean.reorder()`): the pieces' file, the cleanups kept to undo and put back, and the record's
    primitives; the cleaned download is made again. Its 390,711 hidden faces (4 hand edits) were hidden in the same
    places after. `texture-before/` keeps the old order's pieces with the old mesh.
  - **What follows the file** (packed copies, size, skyline, backdrop, the viewer) reads the pieces as they are, or is
    made again as the mesh changed. Beta, lines and holds are kept as places, not faces.
- **Where they're textured again.** On the server (2 cores, 3.8 GB of memory), TextureMesh takes about 5 times a
  machine's: some 30 hours for the 298, against 7.3 hours of the machines' own texture steps. And 15 of them have over
  0.9M faces, where its two tries (1.03M and 1.38M faces, Nov 16) both ended with SIGABRT. So when the server meshes
  nothing itself, Texture again is a job for the machines that connect here (`remote_job.py --task texture`, worker
  script 37 on; `server.run_texture_remote()`), two at a time.
  - **What's sent:** the mesh's GLB, its kept reconstruction, and the photos that placed with their people masks
    (`reconstruction.placed()` reads their names without unpacking the rest). The machine runs the same
    `textureagain.texture_again()`, on its CPU, and sends back the new GLB, its texture and how it was textured.
  - **Checked here before it's used** (`textureagain.checked()`): the GLB's images are the textures beside it, each
    a PNG or JPEG no bigger than a texture can be, and its faces are the mesh's own in the same order and places;
    and the mesh mustn't have changed meanwhile (its textures packed tighter, say). On the capture above that check
    took 0.07 s, and the whole job 18 s in either image.
  - **Order:** a mesh asked for by name goes as the owner's own work; a tier's (or the black-patched) after meshing,
    as packing textures and backdrops do. One a newer mesh replaced while it waited is left.
  - **Only machines with a GPU take it**, though it uses none: the slim image the others run has no COLMAP or
    OpenMVS. One told to take it anyway says what it lacks, and the mesh waits for another.
  - **Restarts:** the meshes asked for and not done are kept (`data/texture-again.json`) and queued again as the
    server starts; a job a machine was on carries on there and is taken up (`pullwork.LASTING`). A mesh no machine
    takes, or whose photos are in the backup, is tried again half an hour later.

**What didn't change: OpenMVS's choice.** With a build patched to try other scores on the same mesh:

| Score | Blurry part from the close-ups | Fine detail there |
|---|---|---|
| 2.4.0's (gradient x cosine squared) | 0% | 70.2 |
| Gradient x cosine | 85% | 81.1 |
| Gradient alone | 89% | 93.1 |
| Visible pixels alone | 92% | 85.1 |

- **Its options don't do it.** `--cost-smoothness-ratio` 0.3 and 1, `--outlier-threshold 0` and
  `--virtual-face-images 3` (the ones OpenMVS's discussion 957 turns on) left the blurry part 72 to 95% from the far
  photo. That thread found no cause; the cosine was in OpenMVS by then (since 2.1.0).
- **Why it was left:** the gradient is what keeps blurred video frames out of outdoor meshes' textures, and no other
  score was tried on one. A join also shows where a crisp patch meets a soft one, and a strip of that hold stays
  soft whatever is chosen, as no photo saw it both close and face-on.
- **To watch.** OpenMVS's develop branch replaced the score with the count of a face's visible pixels (a tenth of it
  where under 90% of the face shows; commit 610562a, Oct 14, 2026) and turned its own sharpening off by default. No
  release has it as of Dec 1 (the latest is 2.4.0). A release has it when `libs/MVS/SceneTexture.cpp` no longer has
  `quality *= SQUARE(cosFaceCam)`; try it on this mesh and a few outdoor ones before taking it.
- **What software can't add:** the capture app's frames are 1080 x 1920. Its full-size stills (a Settings switch, not
  yet tried on a phone) would add more than any of the above.

## TextureMesh's own patch (`patches/openmvs-texture.patch`)

The Crack V4 (Dec 4, 2026: 907 photos, 25.7M faces, 1.18M patches) spent over 7 hours in TextureMesh's atlas stage,
printing nothing. Two parts of it took time growing with the square of the patches, and neither is fixed upstream:

- **Local seam levelling** went through every seam vertex for every patch. Each patch now goes through only its own
  seam vertices, in the same order, so its result is the same.
- **Merging overlapping patches** compared every patch with every other on one thread. It now compares a compact
  array of the patches' views, the same merges in the same order.
- **Checked the same:** single-threaded (so the views' order is fixed), a 2% copy of The Crack (513k faces, 18.6k
  patches) came out byte for byte the same from both builds, local seam levelling taking 2.5 min instead of 5. On
  6 threads it was 29 s against 47 s; the old way grows with the square of the patches, the new one with the patches.
- **Packing** (MaxRects) still tries every patch left for each placement. Faster packers are to be benchmarked
  (`experiments/texture-packing/plan.md`).

The patch also makes every long stage print its progress at verbosity 3 (pipeline.TEXTURE_PHASES reads them), and reads
the thread count again every 2 s from the work folder's `threads` file, between parallel stretches (long loops run in
blocks of patches for this). `deploy/rethread.sh <container> <cores>` writes it and changes the container's CPU quota,
for a big job to take more of a quiet machine, or less of a busy one.

Upstream's develop branch (not in a release as of Dec 4) replaced packing with halfmesh's skyline and footprint packers
and made the view labelling's messages faster, but kept both quadratic loops above.

## Texture tests and machines kept for them

TextureMesh can be timed on a fixed input without remaking anything: a *test set* (an OpenMVS scene, its mesh, the
photos it names and `set.json` with the arguments the mesh was textured with) in the server's
`data/texturetests/sets/`, put there by hand, and optionally a TextureMesh *build* (`bin/` and `lib/`) in
`data/texturetests/builds/` to send instead of the image's. The admin page's Texture tests box runs one on the machine
picked (`remote_job.py --task texturetest`, worker script 44 on). Back come its whole log, each stage's end in seconds,
its peak memory and, if asked, the textured GLB.

- **One machine, picked:** a test job names its machine (`pullwork.Job.on`), so a multi-hour test never lands on a
  volunteer's machine or on hal by chance.
- **Machines kept for some work:** any machine can be kept for some kinds of job only (`Board.reserve()`, the select in
  the machines list, or *Keep it for* when starting an EC2 machine). It's offered nothing else, and isn't counted as
  able to do anything else.
- **Machines without a GPU:** the slim worker image has no OpenMVS, so a test runs in the server's own image
  (`OWN_IMAGE`, which has OpenMVS's CPU build) there (`Job.cpu_image`). That makes a big-memory EC2 instance without a GPU
  (r6i.4xlarge, 128 GB) usable for the biggest meshes. The Crack V4 peaked at 61 GB.
- **Restarts:** a running test carries on over a server restart (`pullwork.LASTING`) and is taken up again by its run.
  *End its machine once done* ends the EC2 or vast.ai machine after it, failed or not.

## Restarting without refusing visitors

Over 13 deploys on Nov 27-28, 2026, the site was down 33-93 s (median 37): the app listened only once all its start was
done, and Caddy was restarted with it. Now:

- `main()` listens after what pages need (the database, links, the saved lists of meshes), and `start_work()` does the
  rest after. Until it's done, changes and the GETs in `START_HELD` wait (`Handler.parse_request()`), and machines' and
  volunteers' ports aren't open. If it fails, the process ends.
- Caddy holds what can't connect (`lb_try_duration`), and tries a GET again whose connection broke.
- The stack runs in the background (`deploy/run.sh`), so that `systemctl reload` can replace the app's container alone.
  It shows the containers' logs with `docker logs`, whose following ends with the container, in every version.
- A stop gives the requests being answered 10 s, while still answering new ones, before it closes the port.
- The page's own files outlast it (`PAGE_ASSETS`), for pages loaded before.

The start itself took 38 s when first measured, 30 of them in three steps that read every mesh's beta record, held back
by the checks of every mesh that run beside it. Those three come after it (`look_over_meshes()`), as they only queue or
carry over: ~6 s is left, on a copy of the server's records with its 2 cores. They write to a record only as it is now,
with no beta worker at it. The pass over climbs' lines, the heaviest of the checks, no longer reads meshes where nothing
it's made from changed (`lines_stamp()`): 2 s of CPU instead of 22.

Where it replaced a container on an empty test site with nine clients asking throughout, none was refused, and the
slowest answer took 2.7 s. A view-only copy of the app running meanwhile would shorten that, but would need a mode
that starts no workers, and memory the server may not have.

Over 16 deploys on Dec 5-6, 2026, pages came back 4-5 s after the stop, and everything 19-31 s after. No visitor got
an error, but a mesh being looked at during one waited: its tiles took 5.6 s while the app was away, then 6-7 s, then
~2 s, until ~35 s after the stop (half a second otherwise). Two changes since:

- **Visitors first** (`backend/pacer.py`): while a request of the site's is answered, the other threads wait at their
  next Python call, but for the last 15% of each quarter second. On the 2 cores, the start's dozens of busy threads
  had each request wait for the interpreter's lock at every read, write and query: in a test of 20 busy threads, a
  request's 30 such waits took 0.2-1.2 s without, a few ms with. The wait is a profile function, on only while there are
  visitors' requests (for their first 5 s); it about halves background work's speed in its turns. Threads answering
  requests (on any port) never wait, nor those making visitors' lists, nor a thread while it holds the database's
  lock, or the accounts' or addresses' (`pacer.Lock`): a visitor would wait for it. The start's log says what the
  start used the CPU for, and how long background work waited (`start_report()`).
- **Meshes' files from Caddy** (`backend/fallback.py`): the app keeps, in `data/fallback`, what a visitor who isn't
  signed in is sent for each address a viewer asks of a mesh anyone may see (its files, packed copies, textures'
  copies, tiles and their labels), worked out by answering each as the site does without a connection (`_Probe`),
  kept again when the mesh's version or what it's shown with changes (`fallback_sig()`). A stop brings it up to date
  (dropping what it can't in 3 s, and first what no one may see now), then writes `AWAY`; while that's there, Caddy
  sends what's kept, and holds the rest for the app as before. The start takes `AWAY` away 10 s after its work. Only
  while away, so that the app still notes who fetches meshes, and nothing out of date is kept by browsers: Caddy sends
  them as `no-cache`.

## What a restart does to machines' jobs

A machine works on through a restart, and what it was doing is taken up after if it's still what would be asked
(`machine_identity()`, `job_identity()`). Three things dropped jobs at the deploy of Nov 28 that needn't have been:

- **A mesh's other records counted.** Size and beta jobs were known by the names of every file beside the mesh, and the server
  adds to those as it starts (`shape.json`), so hal-3's 36 minutes on a mesh's size were done again. Those don't count now.
- **So did beta's videos**, and one had come: 15 minutes on hal-2. A job is taken up whatever its videos, and those that
  came since are looked at next.
- **A waiting job was taken up before any machine had asked** for work, a second after the start, and dropped as if there
  were none (Honey Badger, which waited 18 minutes to mesh). It waits as long for them as a new job does (45 s).

How a job is known can change without dropping those out at the time: where its fingerprint isn't the one wanted, it's
worked out again from the files it was sent (`kept_fingerprint()`).

## Machines that can't run their jobs (`pullwork.Board._gave_back()`, `_trouble()`; Dec 23, 2026)

From the deploy of Dec 18 (3:29 PM) to Dec 23, atlas took a job about once a minute and gave it back two or three
seconds later: 4,595 times, by `data/redone.jsonl`. Nothing on the server said so. Its row read *working*, as its state
only changed when it next asked for work and each ask took a job; `machine_jobs` keeps one machine a job, the last; and
a job given back carried no reason. The only record was the redo log's "released, 0.0 min".

**What stopped it** is the script's own check before a pull: it asked Docker's storage for four times the image's
whole download (24.4 GB for the GPU build's 6.1 GB), and gave the job back and stopped where there was less. But a
deploy's image is the one before with its last few layers changed:

| From | To | Layers new | To download |
| --- | --- | --- | --- |
| `23ece8e-gpu` | `51266ac-gpu` | 5 of 29 | 2.1 MB |
| `51266ac-gpu` | `34b37c2-gpu` (Dec 18) | 5 of 29 | 2.1 MB |
| `9160e83-gpu` | `514efef-gpu` (Dec 23) | 5 of 29 | 2.3 MB |

So a machine with between 6 GB (what jobs' folders need) and 24.4 GB free works until the next deploy, then never
again. The seconds between taking and giving back fit that check, which asks the registry; the script's other stop
there (an image it's told not to run) asks nothing and would be instant. That was inferred from the server's records;
atlas's own journal, read the same afternoon, has it in the script's words: `/var/lib/docker` "has 17.4 GB free, and
ghcr.io/tom-f-oconnell/bouldermesh:9160e83-gpu needs about 24.4 GB (its layers, kept and unpacked)".

Its hint there was wrong too: "docker image prune deletes images nothing uses" reclaimed nothing on atlas, as without
`-a` it deletes only images with no name. The message now points at `docker system df`, and says what `-a` does.

**What changed:**

- **The check counts what isn't there.** The script keeps each pulled image's layers as the registry lists them
  (`layers.json`), and asks room for four times the new image's layers that no image it still has holds, 1 GB at the
  least. For an image pulled by an older script it asks the registry once. A name that moves (`latest-gpu`) is never
  taken for what's there.
- **A job given back says why**, and so does a script that stops itself (`/worker/api/bye`): in the words the script
  logs. Stopped by its owner, it says only that. The server keeps the reason with the job, in the redo log and as the
  machine's state, which is no longer *working*.
- **Three in a row rest it.** With none finished between, it's given nothing for 30 minutes, then one job, and rested
  again if that comes back. The count goes only when it finishes a job: one bounce a rest, not one a minute. A script
  that says no reason is counted only where it had the job under two minutes, as its owner stopping it mid-job looks
  the same otherwise.
- **It's in trouble until it finishes a job**: on its row, on the phone once (and daily while it lasts, and when it's
  over), and its diagnostics asked for at that moment, as the reason scrolls out of its log's last lines within hours.
- **Folders left behind go.** A job's folder is deleted as the job ends, so a script killed mid-job, or a computer
  that went off, left that job's for good, up to 3 GB each: nothing cleared them. As it starts, the script deletes
  those nothing has touched for a week (`clear_left()`), which no job lasts. Whether atlas had any isn't known;
  diagnostics' folder sizes (`used_gb`) say, for any machine.

**Not done:** the script still stops where it has no room, as it did, so a service starts it again each minute; the
rest is what keeps that from taking a job each time. And beyond its own jobs' folders, the room it lacks isn't freed
for it: deleting images or other files on someone's computer is theirs to do.

## Work in the background (`backend/background.py`)

The admin page's Status tab has a bar for each kind of background work, from one of two calls where the work is done:

- **A pass** over a list known when it starts: `for m in background.each("Which way meshes face", rows):`. The time left is
  from the pace of the last minute, as most of a pass may be skipped in an instant.
- **A queue**: `background.queue(key, label, left)`, with how to count what's left, told `.ended(ok)` as each thing ends. Its
  bar is of a batch: what's ended since it was last empty (2 minutes), of that and what's left, kept in `background.json` so
  that a restart carries on the same one. What's only put back to wait (for a machine, or videos) hasn't ended.

A kind of job with no bar gets one by itself when it's first queued, but for those whose project's card shows how far they
are (`JOBS_WITH_CARDS`). `tests/test_background.py` reads which threads server.py starts, and fails for one that uses neither
call and isn't listed there with why, so that something new can't be left without a bar unnoticed.

The tab asks every 5 seconds only while it's open and looked at, apart from the page's own state, and the answer is kept 2
seconds. With 930 meshes and 60 queued for beta it took 70 ms on hal, two thirds of it `beta_queue()`.

## Placing meshes together (`backend/heading.py`, the viewer's Nearby)

Placing meshes around each other needs each one's place, size, which way is up, and which way it faces. On hal's 208
current meshes (Nov 11, 2026), all have Mountain Project's coordinates (hand-entered, often 5-20 m off, and 30 share a
point with another), 183 a size (`scale.py`), and all an up (`orientation.py`). Which way they face, almost none know:
81% of the 6,518 photos placed in them are video frames, with no metadata at all, and of the rest only 12 photos (11
meshes, two at most in one) recorded a compass heading, 16 meshes have a GPS-tagged photo, 58 a timestamped one (16 three
or more), and 17 a time zone. Within 100 m, 147 meshes have another (median 2, at most 12); within 50 m, 119.

So `heading.json` keeps each way of telling, and the viewer uses the best:
1. turned by hand and saved (`edited`);
2. the skyline in its photos (`skyline`, below);
3. the compass readings of its placed photos (`compass`: GPSImgDirection, against where cameras.json puts each
   photo's axis);
4. Mountain Project's text (`text`).

One photo's compass is often 20-30° off, so the compass comes before the skyline only when three or more photos'
agree within 15°.

Some cameras keep that reading from magnetic north (GPSImgDirectionRef "M": Pixels and other Android cameras, some
iPhones' photos), which is where a needle points, not where the map's north is: 11-12° east of it in California, 12.5°
west at the Gunks, 2° east at Fontainebleau. `backend/declination.py` works that out from the World Magnetic Model
(WMM2025, NOAA's and the BGS's, public domain; its 90 coefficients are in the file, and it gives all 100 of NOAA's test
values to 0.005°), and each such reading is turned by it: at the photo's own GPS fix and date if it kept them, else at
the mesh's coordinates, today. The model is for 2025-2030 and is carried back in a straight line for older photos:
against the models before it, that's within 0.35° back to 2010 at ten areas tried, and 1° back to 2015 (1.9° to 2010) at
Rocklands, where the field changes fastest. A new model comes out every five years; tests/test_declination.py fails
in 2035, the last year this one is carried to. Of 1,311 meshes' headings on Dec 20, 2026, 15 had a magnetic reading in them (452
photos: 442 of them one Pixel 6's of Vanishing Point, whose readings are all over the compass, so no correction helps
those, but see below). A reading of exactly 0 is left out: phones that don't know write it (five photos of L'Entre Toit, all 0, had
passed as a compass agreeing within 3°). And where a mesh's photos are away (offloaded), working its heading out again
keeps the compass heading it had.

Those Pixel 6 readings weren't noise. A Pixel's own camera keeps where the phone's top edge pointed, not its lens: the
same thing in a photo looking down, and behind the photographer in one looking up, which most photos of a roof are.
Read by the lens, the 355 photos in one Vanishing Point mesh were spread over 112°, in two clumps half a turn apart
(looking down 20° or more: 18° ± 20°; looking up 10° or more: 181-188°); read by the top of the picture, 168 of them
agree within 13°, as well as the same phone's readings in the app (16° over The Crack's 905, which are of the lens, as
iPhones' own are). So `from_compass()` tries both for each camera's photos in a mesh that aren't an app's: with five or
more readable each way, and the top edge's spread at most 0.7 of the lens's, they're read by the top edge (photos
stored upright whose top is tipped enough to have a bearing; one taken on its side is left out, as which side was the
phone's top isn't kept). And a compass whose photos still disagree by more than 45° isn't counted at all (the user,
Dec 20): of 63 meshes with three or more readings then, 7 did, which showed a facing "by its photos' compasses" that
said nothing.

The text is the climb's description and location, then the last area
it's in, which Mountain Project often names by a face ("Manx Boulders - Southeast Face"): the first face named outside
sentences about getting there or off. A climb's face, so named, points where its photos were taken from: on a
boulder's mesh, its view (views.json); on its own mesh, the side all the photos look from (from the point nearest all
their axes). It's a guess, to start from: on hal, 75 meshes get one from text and 11 from compasses, 84 of 208 in all.
Where both exist, The Boxer Problem's two compass readings and its text agree within 5°, and Monkey Gone to Heaven's
one reading and its text are 69° apart.

That point is on the rock only where the photos close on it. A camera turned where it's held, or one that zooms or
walks in along its own view, has it at or among the photos themselves, behind many of them, and going by it faced the
rock the wrong way round: Pillbox's 75 frames had it behind 53, and its east side was taken to face west (found Dec
23, 2026, when the viewer's sun lit that face in the afternoon). So a photo that doesn't look at the point (it's
more than 45° off the photo's view) counts by its view alone, back along it. Of the 111 listed meshes then faced by
text from their own photos, 57 stayed as they were, 32 turned by under 45°, 8 by 45-135° and 14 by more (about
reversed); of the six that also have a compass reading, the one that was 158° off it came to 21° off, and the others
moved by 2° at most.

The bearing kept is that of the mesh's own -Z axis, with it upright (+Y up, as the viewer stands it): the viewer turns
each mesh by the difference between its heading and the one in view's, and places it by its offset east and north,
in metres, turned by the one in view's heading, at the size scale.py found (else taken as 8 m across), with its
lowest point on the ground. Nearby loads each mesh's preview copy, about 1 MB, and hides its stray pieces.

**The ground** (`backend/terrain.py`) comes from lidar elevation: USGS 3DEP in the US, from its ImageServer, which
answers with the best it has (1 m at Joshua Tree, the Buttermilks, Hueco Tanks, Red Rocks and Yosemite; 1/3 arc-second,
about 10 m, the rest of the US), and IGN's RGE ALTI in France (1 m, from the Géoplateforme's WMS); nowhere else yet
(Copernicus's 30 m would cover the world, but comes as tiled GeoTIFFs to read in parts). A square, 300 m across for 50 m
of Nearby, up to 3000 m at 6 m apart, around a point snapped to 0.0005° (so meshes near each other share one), is
fetched once and kept: at Joshua Tree, 300 x 300 heights in 3 s, with 65 m of relief over 300 m. USGS's service now and
then answers 502, so it's asked up to three times. Both are bare earth, and in Joshua Tree lidar kept the boulders as
ground: the Manx Boulders stand as bumps around their meshes. So the ground under each mesh shown is lowered to the
lowest within 3 m of its point, and each mesh stands at that height; a bump left beside a mesh is usually its rock where
lidar has it, which says how far its coordinates are off. Untextured ground shows its shape poorly in flat light, so it
has a darker line every metre of height (2 or 5 where it rises more than 30 or 80 m).

**The skyline** (`backend/skyline.py`) matches where sky meets distant mountains in a mesh's photos against the
horizon worked out from elevation data at its coordinates. [experiments/skyline](experiments/skyline/README.md) has
the tests:
- **Where it fails:** at Joshua Tree and the Tramway, near domes and trees fill the skyline.
- **Where it works:** in the Buttermilks. Meshes of one boulder, compared through their shared photos, disagreed by
  up to 15° at first.
- **The fix:** fitting each mesh's tilt as well (its up a few degrees off) brought the three with enough skyline within
  2-3° of each other. The fourth, with 3 photos' skylines, is left out.

It runs on every mesh made here, once its size is known (its parallax check is in metres), in the background, one at a
time, at the lowest CPU priority. Each step skips what can't work, cheapest first, so no area needs a setting of its
own:
1. **Its place's horizon** comes from AWS's Terrain Tiles: zoom 14 to 2.5 km and zoom 10 to 50 km, cached in
   `data/cache/terrarium`, about 25-30 tiles (2-3 MB) for each new area. If half of it is within 5 km, it stops. That
   takes about 1 s and looks at no photos. The median distance is 7.4 km in the Buttermilks, against at most 3.3 km at
   Joshua Tree. A flat plain's horizon is about 4.8 km, and has nothing to match anyway.
2. **Six of its photos** go through SegFormer-b0 (ADE20K, ONNX, about 0.3 s a photo on one core, using up to 0.5 GB of
   memory meanwhile). If none shows sky meeting mountain or hill away from the mesh's own outline, it stops. That
   catches forests whose ground is open in the elevation data.
3. **The rest** are its stills and six frames of each video. It keeps only points that photos 8 m or more apart see
   at the same bearing and height. It needs 4 photos and 100 points, then matches over every heading, every 1° of tilt
   up to 4°, and offsets within ±1°. It keeps the result only if the best heading 45° or more away fits at least 2.5
   times worse, and two halves of the photos agree within 10°.

The model (15 MB) is downloaded once and checked against its hash. onnxruntime is already in the image for the pose
models. SegFormer's weights are NVIDIA's, licensed for non-commercial use, as VGGT's are.

On hal, the Buttermilks' Drifter took 47 s on 2 cores and gave 125.5°. East Face Sit and Les Trois Maunets took 5 s
each, and agree with it within 3° through their shared photos. Every Joshua Tree mesh stops at step 1.

Each mesh's `heading.json` keeps the note of how its skyline went (`skyline_note`: why not, how far its horizon is, how
long it took). It's looked at again when skyline.py's VERSION changes, or when it couldn't be then (no size, no
elevation data, its photos offloaded). The admin page turns it off, and shows how many meshes it has looked at and
found a facing for.

Other ways to tell, not built:
- **The sun**, fitted from how bright each part of the rock is against which way it faces, in a photo of known time.
  Perhaps 10-20 meshes would qualify: few photos have a time, fewer a time zone, camera clocks are often hours off, and
  video frames have no time of day.
- **The boulders lidar keeps as bumps,** which [experiments/footprint](experiments/footprint/README.md) fitted meshes
  against. On hal's 182 meshes it agreed with the other sources no better than chance. In the Buttermilks it was
  consistent across meshes of one boulder, but turned half way round. Most meshes are one face, which fits the side of
  many bumps, and a rounded boulder fits nearly as well either way.

USGS 3DEP's 1 m lidar elevation covers Joshua Tree, the Buttermilks, Hueco Tanks, Red Rocks and Yosemite (its 1/3
arc-second, about 10 m, the whole US), from one request a square: 300 m at Joshua Tree came in 9 s as 360 KB of
heights, 65 m of relief (now shown under Nearby, above).

## Where the sun reaches (`backend/sunbake.py`, the viewer's Sun)

The viewer's *Sun* setting lights a mesh as the sun would at a date and time: which parts are in sun, which in shade,
and when that changes. It needs where the mesh is (the sun's place in the sky: `sun_at()`, good to a tenth of a
degree), which way is up, and which way it faces (`heading.py`), and then what's in the sun's way.

**The bake.** What's in the way is worked out once per mesh, for the whole sky rather than for one time: for each of
up to 100,000 points of its surface, which of 900 directions (every 6° of bearing and of height) it sees. A date, a
time or a better facing is then only a lookup, in the browser. Directions are in the mesh's own frame, so a facing
that changes later needs no new bake: the sun's bearing less the facing is the bearing looked up.

The image has no ray caster, so shadows are told as a renderer's shadow map tells them, in numpy (torch for the one
slow step): for each direction, samples all over the surface go into a grid seen from there, each cell keeping the
one nearest the sun, and a point is lit if nothing in its cell is nearer than it by more than a margin. On a test
scene of ground and a wall, 0.13% of points are wrong away from the shadow's edge. The margin grows where the sun
glances along the surface, so at 5° to it nothing within 13 cells casts a shadow: little light falls there anyway.

**Big meshes.** It's made from the lightest copy the viewer has (the preview, 150,000 faces), less the stray pieces
the cleanup hides, and thinned to 100,000 points: a 5 million face wall costs what a small boulder does, 20-30 s
of one of the server's cores and 400 MB, and only its shadows are coarser (a cell is 3 cm on a boulder, more on a long wall). So it
runs on the server, not on machines: in a process of its own at the lowest priority, one at a time. It's made the
first time someone chooses Sun for a mesh (the viewer waits, showing how far it is), not for every mesh ahead of
time, and again when the copy or the cleanup changes. Uploads (no known up) and gyms (inside) have none. The file
(`packed/sun.bin.gz`, 2.5-5 MB for the first four on the server) sits with the copies, which backups leave out.

**In the viewer** (`frontend/sun.js`, fetched when Sun is first chosen). The points go into a grid of cells over the
mesh that its surface looks itself up in, as Coverage does, so whichever copy or tiles are drawn are lit the same.
Each point's light now (the share of the sun reaching it, and how much open sky it sees) is a small texture written
again as the time moves. The rock is drawn plain, lit by that sun and sky alone, because its photos' own sun and
shadows are in its texture; *Photo* puts the texture under the same light, shadows and all. *Relit*, where it's
offered, draws the texture with the photos' own light taken out (the next section).

**How sure.** The sun's bearing moves 8-17° an hour for most of the day here, so a facing 5° off is 20-40 minutes
off for when a wall gains or loses the sun. `heading.sd()` gives a rough figure for each source (5° for a skyline,
several agreeing compasses or a facing set by hand, 25° for one photo's compass, 50° for guidebook text), and the
shadow's edge is spread over that range of bearings, so what's shown as half lit is what may or may not be. A slider
tries other facings. Not counted at all: trees, neighbouring rocks, and the far horizon (`skyline.py` has it, for
later), which matter most early and late.

## The photos' light taken out (`backend/delight.py`, the viewer's Relit)

Sun's *Photo* lights a texture twice: the sun and shade its photos were taken in are in it, and a shadow stays where
the camera saw it while the viewer's sun moves. *Relit* draws the texture as it would be in full light instead, under
the viewer's sun alone. No texture is changed: what's made is a second picture of each texture image the viewer
shows, kept beside the mesh's copies (`packed/delit/`), which only Sun mode draws. The setting `viewer.relit` says
who's offered it: nobody (the default), editors, or everybody.

**What there is to take out.** Two lights, the sun's and the sky's, and what the ground throws back. How deep a
shadow is varies a great deal: Pillbox's Joshua tree shadows are 0.32 of the lit rock beside them and a little bluer
(blue against green 1.3 times), Unnamed V0's at golden hour 0.078 (13 times darker) and much bluer (blue 2.5 times
against its luminance). A shadow's soft edge isn't a mix of the two in colour either: it's redder than one.

**The model, and what's taken from it.** The mesh is drawn from up to 24 views (8 to 13 for the test meshes: its
photos' cameras and rings round it, chosen for how much of its texture each adds), 1536 px each. A single-image
model, Marigold-IID-Lighting (768 px, 4 steps), says what light each view's surface was in. Only the luminance of
its shading is used: its levels are right, its colours aren't to be relied on, and its edges are soft.

So where its shading changes fast (0.025-0.06 log a pixel: the edge of a shadow), the view's own steps are taken as
the light's, and the whole put together again from its steps (a screened Poisson solve, held to the model's levels
beyond 60 px). Sharpening the model's edges by a guided filter instead took the rock's contrast out with the
shade's.

**The light's colour** is read where a cast shadow crosses a flat face, the one place a step in colour is the
light's and not the rock's. Lit pixels are pinned to no change (after an opening of 7 px, as lit specks inside a
shadow zeroed what was round them), and the shade takes its colour against the nearest lit rock. From all views
comes a curve of colour by how dark and which way a surface faces (down, sideways, up), which carries it to shade
with no such edge of its own.

Only light bluer than the sun's is corrected (`skyward()`). Hero Roof's shade read as warmer (red +0.25, blue -0.36,
log), and correcting that washed its orange rock grey: shade lit off sunlit ground can't be told from warmer rock.
So Pillbox's upper block, lit from the slab below it, keeps orange patches.

**Merging.** Each view's level is shifted to agree with the rest's, a view counting less where it's far from them.
Texels no view saw (0.2% of Unnamed V0's) take the light of the nearest seen. Full light is the level 90% of the
surface is under, and a texel's gain what takes it there, between 0.6 and 16. Where the photos were all but black
the gain is held down by their blurred brightness: held down texel by texel it doubled the contrast, and drew
squiggles in Tour de France's alcove.

**A second picture, not gains.** It was first built as a map of gains for each texture, at a reduced size, which the
shader multiplied the texture by. Colour and gain each interpolated and then multiplied overshoot where a lit texel
meets a shaded one, by up to 1.9 times, and the lit lip of a dark crack was a dotted white line in a far view.
Tiles' and baked copies' own textures needed the gains carried over to their layouts as well, sampled a second time.

Now each texture has its delit picture, half its brightness in full light (so what full light makes brighter than
white still fits), at the texture's own size or 2048 a side where it's larger, and at each smaller size the viewer
shows it (256, 512, 1024, sized as `texcopies.py` sizes its copies). Each picture's texels read their light from the
views at their own place on the mesh. The graphics card filters it as one picture, and what's drawn is right at any
distance.

**Finer than the views (`finer()`).** A view's pixel is coarser than a texel, and one that mixes a crack's lit lip
with its dark inside gives both the light between: the lip came out raised with the shade. A texel clearly brighter
than the view made of where it is (0.25-0.6 log), within 3 view pixels of where the light steps, is counted as in
that much more light. Of Pillbox's bright texels within two of a dark one, 14-17% were drawn brighter than white
before, and 1.8-2.0% after.

Only brighter texels: doing the same for darker ones (as in less light) raised dark pits 7 times where it had been
2.2, turned them orange, and moved 3-7% of all texels' gains by a quarter or more. A darker texel may be dark rock
as easily as shade. Correcting it in the texture's own layout instead (each texel's gain the mean of those near it
and like it in brightness) changed 1% of texels by more than 0.1 log: the views' falloff across an edge is 5-10
texels, further than it reached.

**Smaller pictures under sharper textures.** Where the delit picture is the coarser (its next size hasn't come, or
there's no room for it), the shader keeps what the texture has that its own copy at the picture's size hasn't, but
only to a halving or so. An atlas is small pieces from all over the rock, and half of it or more (50-57% in the
test meshes) is padding or pieces that aren't shown: a few halvings down, neighbours that have nothing to do with
each other are mixed, and a picture at 256 under a texture at 2048 drew the rock in blotches the size of its
pieces. Past a halving the picture is drawn alone, soft till a sharper one comes.

**Faces no photo saw.** OpenMVS points them all at one grey pixel, so they have no area in the texture (1.6% of
Unnamed V0's faces, 0.1% of Hero Roof's), and a baked copy's texels on them are that grey (2.8% of V0's preview
atlas). Raised with the shade round them they were a pale yellow rim along the low-detail copy's edges. They're
found from the mesh, among all its faces (a copy is baked from those the cleanup hides too: looked up among shown
faces only, 9% of the grey was still raised), and left as they are. Telling them by their flat grey was tried and
dropped: a gym's wall can be that.

**Made on machines**, as the `delight` task (a GPU of 6 GB or more; not Macs running natively), the first time
someone it's offered to picks Relit for a mesh, as the sun's bake is made on first use: 20 meshes wait at most. The
machines' image has no OpenGL, so the mesh is drawn by torch. The pictures are 4-11 MB a mesh, and are made again
when its file, its tiles, its baked copies or the pieces its cleanup hides change (the views are of what's shown).

| Mesh | Faces | Textures | Views | Time | Memory |
|---|---|---|---|---|---|
| Unnamed V0 | 0.4M | 2 (one a baked copy's) | 13 | 80 s | 5.1 GB |
| Behind the Boil | 0.8M | 2 | 10 | 63 s | 4.7 GB |
| Pillbox | 1.3M | 24 (21 of them its tiles') | 8 | 102 s | 4.6 GB |
| Hero Roof | 1.8M | 5 | 12 | 94 s | 5.2 GB |
| Hero Roof, each face cut in four | 7.6M | 5 | 22 | 123 s | 6.2 GB |

On hal's 3090 while others used it too, most of it the model (3-5 s a view, with drawing the view). torch held
5.3 GB of the GPU at most. A machine is asked for 5.5 GB of memory free and 250 bytes a face.

The model is run by its UNet and VAE alone (`diffusers`, 25 MB more in the image), with the embedding of its empty
prompt kept in the repo, so neither `transformers` nor its text encoder is needed. Its licence is CreativeML Open
RAIL++-M: commercial use is allowed, with restrictions on use.

Each machine fetches 1.9 GB of weights once. The machines' script asks room for them of this kind of job alone: a
machine without that much free beyond what it keeps for its other jobs doesn't take the kind, and goes on with the
rest. Asked of every job, as the other models' room is, it would have stopped a machine short of it from meshing,
for a look that's off until it's turned on.

Not made for meshes without Sun mode (uploads, gyms), those shown with textures from only photos free to copy, nor
those with over 120 texture images or 12M faces. What a machine sends back is checked before it's put in place: its
files' names, that they're JPEGs, that they're of the textures asked for with each one's size, and that the mesh
hasn't changed meanwhile.

**When they can't be made.** A machine whose GPU isn't to be had, whose image hasn't the model's code, or whose GPU
runs out of memory part-way (others use hal's) hands the job back for another machine. With none to take it, whoever
asked is told to try again in a few minutes. Any other failure is counted as the mesh's own, though a passing one
(the model's download, a full disk) can't be told from that: it's tried again when asked for, after 10 minutes, then
an hour, then a day each time.

What costs less than the whole: cameras kept without their lens (the first meshes', before November 2026) aren't
looked from, and the rings round the mesh are. A tile's or a copy's texture that can't be read has no picture, nor
has an image none of whose shown faces is drawn with; those are drawn as Photo has them.

The server's thread that waits on the machine has a job control of its own (`use_control()`), as beta's threads
have. The one that threads share unless given their own is the first worker's, and a job stopped there by hand
raises `Cancelled` in any of them that's waiting on a machine, which no `except Exception` catches.

**In the viewer** (`frontend/sun.js`). Each material follows its texture as the page swaps it for sharper or smaller
ones, and draws with the delit picture nearest its size (`delitPlan()`). Relit about doubles what shown textures hold
of graphics memory, so its pictures may hold a quarter of the tab's room, tiles' textures 75% of theirs while it
does, and all of them go when the tab is hidden. Where they don't all fit at full size, only what's shown has one,
then all halve from 1024 down. A picture nothing has wanted for 5 s goes (a minute, with another look picked), counted
to the last frame drawn: counted by the clock, a hold's pop-up over the view cost every picture, fetched again as it
closed.

A texture shown past 2048 keeps its own detail over its picture at 2048, by the halving rule above. Of the site's 846
meshes in December 2026, 59% have no texture image over 2048 a side, 91% none over 2896 (half a halving), and none
over 5400, where the picture would be drawn alone. Pictures at 4096 would hold four times the graphics memory.

**What's left of the shadows.** Faint outlines along some old edges, and grainier rock where a shadow was raised a
lot: there's only noise to raise in a deep one. The inside of a deep shadow keeps some blue or green, as it's bluer
than near its edge, where the colour is read. Warm shade stays warm, by design. Dark pits stay dark. Poor textures'
dark recesses (Tour de France's alcove, from web video) are raised from mush and look it.

**Not tried.** For a capture, whose photos have times, the sun's bake says where their shadows fell, which could
check the model's edges or stand in for it; most meshes are from web photos and video, which have none. Other
models that could go in its place: RGB↔X, Hunyuan3D-2's delighting, Careaga and Aksoy's Intrinsic (an academic
licence), and Olbedo and DANTE-W, made for outdoor scenes, whose weights or licences weren't clear in December 2026.

## Which way is down (`backend/orientation.py`)

COLMAP's `IMAGE-ORIENTATION` assumes most photos were taken upright, and takes the typical direction of
their bottom edges as down. iPhones record the real direction of gravity in each photo's maker note
(AccelerationVector), so a mesh is levelled from those when any of its placed photos has one. Measured on
2026-11-01, on the real steps up to levelling, running each project's kept photos twice:

| Project | Photos placed | Readings kept / placed | Estimate off by |
|---|---|---|---|
| Fry Problem | 16, 16 | 1 / 1 | 7.7°, 7.6° |
| False Hueco Traverse | 97, 97 | 1 / 1 | 16.0°, 16.1° |
| Mystical Vibrations | 18, 25 | 2 / 0 | no reading placed |
| Hobbit Roof | 24, 26 | 1 / 0 | no reading placed |
| White Rastafarian | 33 (one run) | 1 / 0 | no reading placed |

JBMFP and The Inquisition, which also have a reading each, weren't run. So where a reading can be used the
estimate is well off, and consistently so between runs, but that's two photos on two boulders, each looking
up about 10°. Readings are also rare: 63 of 4,724 stored photos, 8 of them kept, on 7 of 29 meshes, and
three of the five tried didn't get placed. One reading can also be wrong in itself, and nothing checks that
unless there are several. A reading over 45° from the estimate is reported but not used.

The reading points up, in the phone's axes. Files nearly always have their pixels turned upright since, with
the EXIF flag gone, so a reading's quarter turn is worked out from the reading. Shape bears that out: of 63
files, all 25 landscape readings are landscape files, and 34 of 40 portrait readings are portrait files, the
rest likely crops. Across all 63, people look up and down about equally (median -0.6°, 10th to 90th
percentile -33° to +31°), so a lean isn't a given.

Meshes keep their cameras from now on (`cameras.json`), as without them a reading can't be related to a mesh.
The 27 made before this deleted theirs, so they can only say what their photos hold; rebuilding one makes a
new mesh, which can be worse: Mystical Vibrations went from 191k faces to 34k.

Since November 13 they also keep the reconstruction itself (`reconstruction.tar.gz`, reconstruction.py): the
sparse model as levelled and the photo pairs COLMAP verified, so that photos taken later (the phone apps'
captures) can be added to a mesh without placing its own again. COLMAP's features are left out: they're most of
its database (about 1.6 of its 2 MB a photo, barely compressible, against 0.3-0.6 MB for the photo itself), and
the same COLMAP extracts them again to the bit on the CPU, whatever its thread count (tested with 3.9.1 and
4.2.1; the two find different features, so a model is only re-linked to features by the COLMAP that made it,
which `build.json` names). What's kept comes to 0.1-0.25 MB a photo (Drifter: 31 MB for 234 photos).

## Depth maps on the GPU (not the default yet)

Depth maps (OpenMVS's DensifyPointCloud) are 7% of a mesh's time on the CPU. OpenMVS 2.4 built with CUDA made
Drifter's (234 photos) in 56 s against 276 s for the image's 2.3 on hal's 48 threads, and on a 6-core machine with an
RTX 3060 undistorting and depth maps together took 141 s against 726 s (experiments/mapper, Nov 13-14), using under
1 GB of the GPU. So the Dockerfile can build 2.4 (`--build-arg MVS=24`), twice: a CUDA build's tools load the NVIDIA
driver's own library and so don't even start in a container with no GPU, which would leave a machine without one
unable to mesh at all. `pipeline.py` uses the CUDA build for depth maps alone, when a GPU has 2 GB free, and the CPU
build for everything else and as the fallback. 2.4 needs OpenCV 4.11 and CGAL 6, newer than Ubuntu 24.04's, so both are
built into that image. It stays off (MVS=23) until an image built that way has made meshes and they've been compared:
2.4's depth maps on a GPU are another implementation, not the same arithmetic on another device. Texturing has no GPU
path in either version (its tools take `--cuda-device` in a CUDA build and use no GPU).

2.4 also changed defaults 2.3 had: depth maps fused another way (`--fusion-filter 2`, "dense-fuse"; 2.3 has no such
option), fewer views needed to agree (2 against 3), no filtering of depth maps (0 against 7), and mesh points 1.5 px
apart (against 2.5). As it comes it kept a fifth of 2.3's points and two thirds of its faces, and dense-fuse
segfaulted once in 15 runs. Given 2.3's values (`pipeline.MVS24_DENSIFY`, `MVS24_MESH`, passed only to 2.4), it made
2.3's cloud (Drifter: 4.73M points against 4.95M) and a mesh of 1.28M faces, and took 530 s after the mapper against
2.3's 1,131: the depth maps four times faster, the mesh and texture as before. The surface barely depends on it: the
thin and dense clouds of one model give meshes 0.13% of the scene's size apart (median).

## The global mapper (`backend/pipeline.py`, `MAPPER`)

The mapper was most of a mesh's time: 58-67% of the steps' time over the meshes made before Nov 13 (55 min at the
median of seven pooled boulders), and once depth maps moved to the GPU it was most of what was left. So COLMAP 4.2.1's
global mapper places the cameras now, in its own build in the image (`colmap4`, the Dockerfile's `colmap4` stage), and
3.9.1 does everything else as before.

The mapper benchmark (experiments/mapper, handoff of Nov 13-14) timed it on a 6-core machine with an RTX 3060, one run
at a time under the worker's own conditions, from the same features and matches:

| Boulder (photos) | 3.9.1's mapper, two runs | global mapper | placed after the rest step, 3.9.1 / global |
|---|---|---|---|
| 31de (82) | 584, 660 s | 93 s | 71 / 71 |
| 9f3b (150) | 1,608, 1,300 s | 118 s | 136 / 143 |
| Drifter (234) | 1,675, 1,647 s | 187 s | 142 / 150 |

- **It leaves wrong cameras in its models.** Some of its cameras see none of its points: every observation of theirs
  was filtered out, and they were its wrong ones, 12-20 degrees off the other models' (3 on 31de, 18 on 9f3b, 19 on
  Drifter). Counting only cameras that see 50 points or more, it placed 68 / 120 / 129 against 3.9.1's 71 / 136 / 141.
  So the pipeline takes out of its largest model every camera seeing fewer than 15 of its points (`UNTIED`, the rest
  step's own least), and the rest step tries those photos again like any the mapper left out. That is what was
  measured as `global_tied`.
- **Is it the same rock?** Laying each mesh over 3.9.1's, by the cameras and then by the surfaces:
  - On 31de, `global_tied`'s surface is 0.41-0.56% of the scene's size from 3.9.1's (median), against 0.36% between
    3.9.1's own two runs, and nearly all of it within 1%: the same rock.
  - On Drifter it is 0.38-0.41% against 3.9.1's own 0.13%, and 13-15% of its surface is more than 1% away, against
    1%. That is about 1.5 cm at the median and 5 cm at the 90th percentile, for cameras some 4 m from the rock,
    against 0.5 and 1 cm. Nearly all of it is within 2%.
- **9f3b is wrong for every method.** No two of them agree there, and 3.9.1's own second run is another model
  altogether (18-33 degrees from everything), with as many photos placed. So a photo count doesn't show a bad model;
  the model's own check (below) is what does, and it fails every 9f3b model.

**What changes in a mesh.** Which photos are placed, and where, changes, so meshes made this way differ from those made
before. MESH_RULES is not raised for it (Tom, Nov 14: "no point sticking to MESH_RULES where meshes are this slow to
compute"). Instead each mesh records how its cameras were placed, so that meshes can be found and made again by it
later: `mapper.json` beside it ({mapper: global or incremental, why, the COLMAP that ran, its arguments, the cameras
taken out, seconds}), and the same in its kept reconstruction's `build.json`.

**Why only the mapper is 4.2.1's.** Everything after it depends on 3.9.1: its option names, the log lines the progress
bars read, the seed retry's error text, `image_registrator` with REST_ARGS, `model_orientation_aligner`, and
vggt_place.py. 4.2.1 changes a 3.9.1 database into its own layout as it opens it, so the global mapper gets a copy
(`work/global.db`), and its models are written as text by 4.2.1 and read back by 3.9.1's `model_converter`, which is
how the benchmark's rest step used them. The features stay 3.9.1's too: the affine-shape SIFT for photos from the
internet, and every other method in the benchmark was compared on those.

**When it isn't used.** Today's incremental mapper, with its seeds and VGGT after it, places the cameras when
`MAPPER=incremental`, when the image has no `colmap4`, when the global mapper fails, when converting its models
fails, or when its largest model places fewer than 6 photos that see enough of its points. The job's log says which and
why ("placing the cameras with COLMAP 3.9.1's incremental mapper instead: ..."), and so does `mapper.json`.

**In the image.** The benchmark's global mapper solved on the GPU (Ceres with cuDSS), and so does the image's (the
Dockerfile's `colmap4-cuda` stage, built as the benchmark's was) where the GPU has 1 GB free
(`GLOBAL_GPU_MIN_FREE_MB`): it peaked at about 430 MiB on 31de and 580 MiB on Drifter. Its first version (5d242d3)
was built on Ubuntu's Ceres, without CUDA, to save building Ceres from source, which would have shipped something none
of the timings behind the switch measured; that build is now only the server's (`COLMAP4=cpu`), which never has a GPU.
The CUDA build adds 2.5 GB to the machines' image (11.4 GB against 8.86). In the app's own run on 31de (atlas, Nov 14)
its mapper took 94 s against the benchmark's 93-112, and the whole job 538 s against 1,114 s for the same image with
the incremental mapper, every other step the same to within a few seconds.

**Not known yet:**
- Its speed in this image on 9f3b and Drifter, and against the live image's whole job (runs queued). On the CPU, the
  benchmark's `global_tied_cpu` runs say what it costs.
- Drifter's surface at about three times 3.9.1's own spread: whether that is the global mapper's steady level or one
  seed's (its seeds 1 and 2 are queued), and which of the two is nearer the rock.
- 9f3b, which no method solves.

### What its errors are: a smooth bend, not lost detail

Measured on Drifter (atlas, Nov 15), the global mapper's surface against the incremental mapper's, both through the
same OpenMVS (`experiments/mapper/surface.py`):

- **The gap grows with distance from the rock's middle.** It is 0.23% of the scene's size near the middle and 0.51%
  at the edge. The incremental mapper against itself is 0.12-0.14% everywhere.
- **Fitted patch by patch, the gap mostly disappears.** Aligning small patches (5% of the scene's size) each on its
  own cuts the median gap from 0.38% to 0.16%, close to the measurement's floor of 0.10-0.14%. So each patch has the
  same local shape and just sits slightly elsewhere.
- **The cause is the trade of lens for distance** (`experiments/mapper/consensus.py trade`): with a lens solved per
  photo, a camera placed a bit further back with a slightly longer lens sees the same picture, and the global mapper
  settles those trades a little differently across the scene.
- **It is its own steady answer, not noise.** Its three seeds agree with each other at 0.13-0.26%, while each sits
  0.38-0.42% from the incremental mapper's surface. Which of the two is nearer the real rock isn't known.

### Small holds

The switch doesn't lose resolution on them. A mesh's resolution comes from the dense step, and the new image keeps
the old density. Median triangle edge near the rock, as a share of the scene's size:

| Boulder | Live image (incremental, OpenMVS 2.3) | New image (global, OpenMVS 2.4 with 2.3's values) |
|---|---|---|
| Drifter | 0.178% | 0.175% |
| 31de | 0.50% | 0.52% |

In absolute terms neither pipeline resolves small holds well from web photos. If the cameras stand about 4 m from
the middle (an assumption: there is no measured scale), those edges are about 7 mm on Drifter and 2 cm on 31de.

### Would close-up photos of holds fix that?

Yes in principle. This is reasoning from how the steps work, not a measurement.

- **Why it should work:** point spacing in the dense and mesh steps is set in pixels of the photos that see a
  region, so close-ups of a hold give a proportionally finer mesh there.
- **Placing the close-ups is the risk.** SIFT doesn't match well across large jumps in scale, so close-ups need a
  ladder of intermediate distances back to the wide shots.
- **The rest step is what would place them.** The global mapper tends to leave weakly connected photos out, and
  close-ups without a ladder would be exactly those. The rest step then registers them one by one against the model.
- **One limit to lift:** depth maps are computed below the photos' size everywhere (`--resolution-level 2`); for hold
  regions that could be raised. (It is a quarter only for photos 2,560 pixels or more on their longer side: OpenMVS
  won't shrink one under 640, so a 1080p frame is worked at half size. Checked Dec 1, `experiments/holddetail`.)
- **A test:** a simulated capture, below.

### The simulated close-up test (atlas, Nov 15)

`experiments/mapper/sim_closeups.py` picks one "hold" in a finished model (the point near the rock's middle that most
photos see; its region is 4% of the scene's size round it) and, from photos that see it from directions spread apart,
cuts the window round it and enlarges it 4 times, or 2 and 4 times as a ladder. Those go in with the boulder's own
photos through what the app now runs: its features, the global mapper, the rest step, OpenMVS 2.4 with 2.3's values.

What it can't show: an enlarged window is a longer lens from the same spot, not a phone held near. There is no new
parallax, and no fine texture that the wide photos never saw, which is what makes real close-ups hard to match. What
it does show is the mechanics: the dense step works at a quarter of each photo's size, so a window enlarged 4 times
reaches it at the photo's own pixels, 16 times as many over the hold.

| | 31de, x4 | 31de, x2 and x4 | Drifter, x4 | Drifter, x2 and x4 |
|---|---|---|---|---|
| close-ups, and how far apart they look | 12, 13 degrees | 24, 13 degrees | 24, 89 degrees | 48, 89 degrees |
| placed | 12 of 12 | 24 of 24 | 24 of 24 | 48 of 48 |
| of those, by the global mapper / by the rest step | 0 / 12 | 3 / 21 | 3 / 21 | 19 / 29 |
| the boulder's own photos placed (without close-ups) | 71 (71) | 71 (71) | 144 (142) | 142 (142) |
| a close-up's points seen, median | 547 | 2,751 | 671 | 2,573 |
| looking off where it should, median degrees | 1.2 | 4.6 | 2.0 | 1.5 |
| its focal length against what the zoom makes it | 0.90 | 1.53 | 1.11 | 1.07 |
| median triangle edge in the hold's region, before and after | 0.56% to 0.16% | 0.56% to 0.16% | 0.29% to 0.087% | 0.29% to 0.086% |
| finer by | 3.5x | 3.5x | 3.4x | 3.4x |
| old surface against new there, once fitted (old edge = 1) | 0.2 | 0.2 | 0.4 | 0.4 |
| mapper, rest, dense, texture seconds (without: 112, 20, 66, 150 and 186, 69, 161, 316) | 139, 48, 86, 253 | 132, 76, 110, 351 | 269, 149, 236, 849 | 377, 376, 299, 1,136 |

- **Every close-up was placed, and mostly by the rest step.** The global mapper left three quarters of them untied
  (all of the x4 ones on 31de), and the rest step registered each against the model. So the rest step, and the rule
  that takes untied cameras out for it, are what make close-ups work in this pipeline.
- **The mesh got 3.4-3.5 times finer over the hold, and it is the same surface**: fitted there, old and new are a
  fifth to two fifths of the old mesh's edge apart. Not 4 times, as the mesh step spaces its points 2.5 pixels apart.
- **The ladder wasn't needed to place them here, but it tied them four times better** (2,600-2,750 points seen
  against 550-670), and got six times as many through the global mapper itself on Drifter. Since the simulation is
  easier than a real step closer, this doesn't argue for dropping it.
- **A close-up's camera is right in where it looks and loose in where it stands.** They stand a third to half of the
  scene's size from the photo they were cut from, with the focal length off by 10% (50% on 31de's ladder run): the
  trade of lens for distance at its strongest, since a narrow view barely tells them apart. The simulation makes it
  worse than a real capture would (no parallax of its own).
- **The cost is large.** One hold's 48 close-ups took a Drifter job's mapper-to-texture time from 780 s to 2,250 s:
  texturing 316 to 1,136 s (the hold's region has eleven times the faces), the rest step 69 to 376 s.

### What that means for the app's close-ups of a set's holds

For `backend/captureplan.py`'s `need.detail` (as close as the lens focuses, 6 views 20 degrees apart, sides 40 degrees
round, a ladder of 2 with 3 steps needed) and whatever meshes a capture:

- **Keep the rest step in whatever places a capture's photos.** Close-ups are the photos the global mapper leaves out.
  A capture added to a finished model should be registered against it (as the rest step does, or the incremental
  pipeline's add), not hoped for from a fresh global solve.
- **Keep the ladder and its needed steps.** Here it wasn't needed for placing and still quadrupled the ties. Real
  close-ups have texture the wide photos lack, so the half-way photos are the only thing both sides can match.
- **Give the solver the phone's lens, and where tracking says it stood.** Every loose number above is a lens solved
  per photo trading against distance. An app photo carries its lens (`k`) and its tracked position: with the lens held
  (and not its principal point refined) a close-up can't slide along its line of sight. Worth checking what
  `pipeline.py` does with an app photo's lens today.
- **Views well apart matter more than their number.** 31de's hold was only seen within 13 degrees, and its ladder run
  came out worst (4.6 degrees off, focal length 1.5 times). `view_deg` and `sides_deg` are the right asks. From one
  side, how far a hold stands proud of the rock is the least certain thing about it.
- **Don't put every hold's close-ups through the whole rock's dense and texture steps.** One hold tripled the job.
  A set of ten would be hours. Mesh each hold's region by itself from its close-ups
  (`experiments/mapper/incr/details.py` does: the hold's photos alone, cut to its sphere), tied to the rock's mesh,
  and give the rock's own mesh only the photos it needs.
- **A hold meshed by the rock's own dense step is 10 photo-pixels a triangle edge** (a quarter size, then 2.5 pixels
  between points). At the 0.5 mm a pixel the plan asks of a close-up, that is 5 mm triangles: finer than now, not
  replica grade. Full size in the hold's region (`--resolution-level 0`, as `details.py` uses) gives about 1.3 mm.
  (Measured Dec 1 on web meshes, whose frames are worked at half size: 4.3 of the best photo's pixels, 9.2 mm, over
  507 hold regions.)
- **Not tested:** real phone close-ups, from really nearer, with their own fine texture, blur and shallow focus; a
  phone's known lens; holds near an edge of the rock.

### Holds from the web photos already in hand: tested, and no (Dec 1)

Whether the holds beta marks could be meshed finer from the photos their rock already has, in place of close-ups:
`experiments/holddetail` (its README has the numbers), on 48 hold regions of six web meshes. Each was meshed by itself
from windows of its photos, from all of them and from two halves with no source in common, and what the halves agree
on counted as real.

- **No.** At the app's size, at the photos' full size, enlarged twice, with a video's frames fused, or from VGGT's
  depth, the halves agree on no relief under about 5 cm (agreement 0.24 at 45 mm at best, 0.08 or less at 32 mm).
  Finer windows give smaller triangles filled with noise.
- **Close video does hold it.** A web mesh made of video filmed close (*Flower of Sulphur*, pixels of 0.2 to 0.7 mm on
  three holds) agrees with itself down to 3 to 9 mm, and there the full-size step matters. So the plan above stands,
  and how close a close-up is decides it.
- **VGGT's depth is smooth and a centimetre out** on windows of rock (11 mm from the mesh after a scale, shift and
  tilt a window). Its use stays placing photos.
- **The picture is what the meshes lose.** A texel at a hold is 2.9 mm where the best photo's pixel is 1.7 mm, and the
  texture shows its own source photo only down to 10 mm wavelengths, with stretching, speckle and seams. A patch of
  texture a hold from its finest photo clear of people would mend that without touching the rock's shape. Not built.


## Stray pieces and sheets

Each reconstruction hides its stray pieces (`backend/meshclean.py`), using the second rule below.
That's measured on 29 meshes on 2026-11-01, with candidate filters applied to copies and five of the
worst looked at by eye.

The piece with the most faces holds a median 98.6% of them, but only 92% of the surface, and as little
as 6%. The Chube's holds 95% of its faces and 6% of its surface, while a piece with 2.3% of the faces has
54%: giant sparse triangles, often distant scenery. So pieces should be judged by faces, not surface.
Keeping only the largest piece isn't safe either: Mystical Vibrations' second piece has 33% of its faces
at 2.5x the density, and looks like real rock.

| Keep | Faces kept, median [worst] | Surface kept | Box left | By eye |
|---|---|---|---|---|
| Pieces with at least 1% of the main piece's faces | 99.75% [96.7] | 97% [52] | 85% [9] | leaves the sparse scenery |
| ...that are also no more than 5x sparser than it | 99.52% [91.7] | 95% [6] | 76% [7] | clean on all five, real pieces kept |
| Triangles with edges under 20x the median, then pieces as in the first row | 99.38% [94.7] | 84% [5] | 81% [6] | tears holes in rock, and can keep far-off scenery |

"Main" is only the piece with the most faces, which nothing checks is the boulder in question. And the
rule can hide real rock: the piece beside White Rastafarian looks real, at 7x sparser than the main one.

**Pieces the mesh before showed (2026-12-09).** The rule is against the main piece, and more photos of the main piece
raise its faces and its density, so a mesh made again with more hid real surface its older version showed (Johnny
can't lead: two pieces, 5% of its old surface). Judging pieces instead by their triangles' size in the pixels of the
photo that sees them largest was measured and left: far scenery is as fine in its photos as the rock, and under 10 px
with 2,000 faces would show pieces in 71 of 140 meshes, a median 20% of the main piece's area and up to 6 times it.
So a new mesh shows the pieces its rule hid that the mesh before showed: half or more of a piece's area within 1% of
the mesh's size of the older shown surface, the two lined up by their cameras (`lostsurface.compare(show=True)`). Not
a piece hidden by hand. Meshes made before this have theirs shown once at a start, from a list made on hal from every
older version (`backend/shown_before.json`: 5 meshes).

So it's a step on top of the mesh rather than a change to it: which pieces are hidden is kept beside the
mesh's files, can be edited piece by piece, and can be deleted. It costs at most 3 MB and 2 s per mesh.
The list of faces is what the viewer needs to hide pieces without working them out itself. A cleaned
file is only made when someone downloads one.

**Big meshes on machines (2026-12-05).** Finding pieces reads the whole GLB and welds its corners: about 300 bytes a
face besides the file, so The Crack V4 (25.7M faces, 900 MB) needs ~9 GB, and the server has 4. Its startup cleanup
of that mesh restarted the server about once a minute on Dec 4. A mesh `meshclean.too_big()` for the server's memory
now has its first cleanup, and every cut or area drawn on it, worked out on a machine (`--task clean`, which asks
for that memory free). A hand edit is kept beside the cleanup (`cleanup.pending.*`, over a restart) with the
cleanup's stamp as it was drawn on; the viewer says a machine is on it and polls until it's in place. One waits at a
time, undo waits for it, and it's dropped (said in `cleanup.log`) if the cleanup changed meanwhile. Undo, choosing
pieces and deleting stay on the server: they never read the mesh.

**Edits by hand (2026-11-11).** The rule can't know which wall is in the way, so pieces can also be made by hand,
in the same step. Selecting is done in the viewer, which has the view the person sees: a cut is the faces a drawn
line crosses on the screen, at any depth; an area is the faces whose middles are inside a drawn loop, and when hiding,
only those within about 1.5% of the nearest surface there (a depth image drawn off the screen, each pixel's nearest of
the 3x3 around it), so a wall in front can go without the one it hides. It sends a bit per face of its copy, in that
copy's order; the server maps them to the GLB's own faces through the packed copy's face order. A preview's faces
aren't the mesh's, so cuts and areas wait for every face.

The server makes the pieces (`meshclean.edit`). A cut joins the faces of each piece it touches by the corners they
share, except the faces it crossed, with each piece's corners kept apart from other pieces', so an earlier cut stays
cut even where its faces still share corners with the other side. The faces sharing a corner with a crossed one are
cut too: the packed copy rounds each primitive's positions on its own (texture 0 of Spots of Time reaches 33 m out, so
to about 1 mm, against 0.1-0.2 mm for its others), so a corner on the border of two textures is in two places a hair
apart there, and a line passing between them left the faces either side of it uncut and joined through it. That
undid every cut tried across Spots of Time on 2026-11-27 (4 such corners within 0.05 px of the line), and replays of
the same line from 5 cameras near the person's all split with the ring. Cut faces go with the biggest part beside
them, so the cut follows the faces' edges, a few faces wide. A piece's biggest part keeps its id (and whether it's
hidden), and parts under 100 faces stay with it rather than litter the list. An area becomes a piece of its own for each
piece it takes part of. On Caveman (1.47M faces) a cut takes 2 s and an area 1 s on the server; the viewer's share is
under a second. Before each change, the cleanup is kept (its faces' pieces zlib'd, about 20 KB for Caveman), and the
last 20 can be undone.

**Walls in the way.** Reconstructions are mostly sheets with their fronts towards the photos, so their backs are
rock nobody photographed. Caveman is the case in point: its textured faces are the inside of an arch, so from outside,
the grey back of one wall hides the other. 0.15% of its faces are untextured; the grey walls are backs, not faces
without a texture, so "hide what's untextured" would have done nothing. The usual ways around such walls are a
clipping plane, see-through backs, and the dithered cut-out games use to keep a character visible behind walls.
The viewer does the last two. Fronts are drawn first, each marking the stencil buffer; backs are drawn after by
meshes of their own, at a quarter strength where the stencil says a front is behind them and solid elsewhere, so
a back only fades where there's rock behind it. Blending is order-independent there, as every back is the same grey.
And after a double-click on a spot, fragments nearer than 92% of its distance and within a circle around it on the
screen are dropped in a 4x4 ordered-dither pattern, down to 22% of them in the middle, which needs no sorting
(real transparency would, and costs more on phones); the circle fades out at its edge and in depth. It applies only to
a spot picked on the surface: the orbit point after framing is usually inside the rock, where it would hide the
near side of every boulder.

## Meshing a whole area (`backend/server.py`, "campaigns")

**Staying within Mountain Project's terms decides most of this.** They disallow automated or bulk
scraping, and robots.txt asks for 60 s between requests. So an area is listed with one request to
MP's own Route Finder CSV export, and a climb's page is only read when its turn comes.

**"Popular" means MP's ranking, not a tick count.** Ticks are only on each climb's stats page, so
ranking by them would take a request per climb before meshing anything: about 17 hours of crawling
for Joshua Tree's list. The export can sort by MP's `popularity` instead. What goes into that isn't
documented: its top Joshua Tree results are the area's classics, but it also tracks stars closely, so
it isn't purely ascents. The export has average stars but no vote counts, so *Highest rated* can put a
problem with one enthusiastic vote ahead of a real classic.

**"Most photos and videos" looks a few pages ahead.** Reading every page to rank them is the same
crawl, so this reads the next 8 popular climbs' pages and takes the richest, counting a video as 20
photos, about what one gives after filtering. Each later climb then reads one new page, which it
would have read anyway. It's a local ordering: the richest climb of the whole area may wait its turn.

**A boulder's climbs meshed together (since Nov 10, 2026).** By default (the admin page's `areas.meshes`), an area's
climbs that share a boulder are only harvested, and once they all are, the boulder is meshed from all their photos and
each climb placed on it (run_boulder(), viewpoints.py): coverage before polish, with more photos to each mesh, and the
cost of one reconstruction a boulder. Whether a boulder's mesh shows each climb as well as that climb's own mesh would
hasn't been measured yet: if some are much worse, `areas.meshes` "climbs" meshes every climb on its own, as from Nov 9.
A climb volunteers fetch more for later is harvested again, and its boulder meshed again as a new version.

**When a boulder's photos aren't enough together (Dec 2).** Pooling comes first, as one mesh of a rock is wanted
rather than one per climb. Until Dec 2, when a boulder's pool was judged too few viewpoints, or placed too few photos,
its climbs were left skipped with it, though 32 of the 312 such climbs then had their own harvests judged enough to
mesh. Now the climbs with no mesh are compared (`link_climbs()`, as an area's climbs on a lowest area of several rocks
are) and those whose photos match, short of all of them again, are pooled; a pool that falls short too, and each climb
matching none, falls back to the climb on its own where its own harvest's verdict is marginal or good
(`split_short_pool()`). Each is tried once since it was last harvested (`own_tried`). A failure that says nothing about
the photos (a machine's disk full, say) doesn't count: those are retried as they are. Boulders from before are a tier
of their own on the admin page, queued on one of their climbs as a "split" redo.

**What a boulder's mesh leaves out (Nov 11).** The Buttermilks' Drifter/Smoking Boulder showed what meshing each climb
its boulder's mesh hardly showed on its own from its whole harvest did:
- **What was made.** It placed 139 of the 234 photos pooled from 9 climbs. Smoking, East Face Sit and Les Trois
  Maunets were then each meshed on their own.
- **Two pure duplicates.** East Face Sit and Les Trois Maunets placed the same 15 web photos of Drifter, 13 of them
  already in the boulder's mesh.
- **A third duplicate.** Smoking's own mesh was of Drifter too: the same web photos and 7 frames of Drifter's face.
  "Drifter/Smoking Boulder" is probably one rock with two names: Smoking's page says to climb the patina on the face,
  mantle and finish up the crack, and frames 56–66 of its page video show that on Drifter's face, placed in the
  boulder's mesh. ("On the smoking boulder" was first taken for another rock, and the small separate piece in the
  boulder's mesh for it, until a review on Nov 11.)
- **Why they were made.** "Hardly shows" counted only a climb's own photos (its page's and its videos' frames), and
  those two had one each; Smoking's own were mostly its video's frames of other places.

So the photos left out are now handled in two steps:
1. **Against the finished model.** Every reconstruction tries again the photos the mapper left out, one at a time,
   against the model it finished (COLMAP's image_registrator, needing 15 inliers and 15% of matches rather than the
   mapper's 30 and 25%, then bundle adjustment with the rest). The mapper gives up on a photo that doesn't fit what it
   has grown so far; against the whole model, some do. The Drifter photos East Face Sit's and Les Trois Maunets' meshes
   placed and the boulder's didn't are the kind this catches.
2. **Scenes from the same run, tied to the boulder.** COLMAP's mapper already makes a model of each set of photos that
   fit together. Its smallest kept after the first is set to 6, what a mesh needs, rather than its own 10, and each
   reconstruction records every model, and for each photo the mesh left out, the placed photo it shares most verified
   matches with (`models.json`, from the database's two-view geometries, not counting watermarks). A model is a scene
   of the boulder to mesh apart if 6 or more of its photos were left out, and it holds a climb's Mountain Project page
   photo, or 2 of its photos share 16 or more verified matches with placed photos: the same-rock check's 16 inliers and
   linking climbs' 2 pairs, so no new threshold. Each is meshed once, from those photos (`rest_models()`, `run_rest()`),
   by default as soon as the boulder's mesh is made (`boulders.rest_auto`): a wrong one is a small mesh to look at,
   easier to judge than a log line. Its mesh deleted, it's meshed again from the same kept photos, as a scene tied to the
   boulder is still something its mesh doesn't show. The ties are from the reconstruction's own matching, so checking
   costs nothing more.

   **What came before.** The first version pooled what was left of each climb with 6 or more out, meshed it again from
   scratch (a second mapper run over all of it) and kept only the largest model. Tried on hal for Drifter, it pooled 92
   left-out photos (Smoking's 85, High Plains Drifter's 10, Les Trois Maunets' 6, many shared). The largest model was 7
   frames of a night-time scene in Smoking's page video, another boulder. Frames of one video can rebuild whatever the
   camera filmed, so a mesh from them alone isn't evidence of the climb's rock. A guard of "photos from two sources" was
   arbitrary; matching the leftover mesh against the boulder's photos afterwards was the same idea as the ties, done
   later and at more cost.

   **Drifter, again (Nov 11).** Replayed on its 92 left-out photos with the smallest model at 6, the mapper made 4
   models: the large pale boulder twice (10 and 8 photos), an overhang (9) and the night scene (7). Matched against the
   139 placed photos, none has a page photo or a single tied photo, so none counts. 11 left-out photos are tied: 5 web
   photos of Drifter (216 to 1,636 verified matches) that place-the-rest, which didn't exist then, would likely place,
   High Plains Drifter's video frames 1-3, and Smoking's frames 75, 89 and 90, tied to placed frames 74 and 88.

   **Its limits.** A photo is in one mesh or the other. A side seen only in one video, with nothing of the rest of the
   boulder in its frames, is tied to nothing, so it isn't meshed: a missing mesh, rather than a wrong one. Two
   consecutive frames of one shot tied to a placed frame count as 2 tied photos, as frames 89 and 90 do; they're of the
   placed frame's scene, which is the boulder's.

**A climb's own photos, by evidence.** A climb's own photos (its page's, and its videos' frames) say where it's seen from
on a boulder's mesh, and how well the mesh shows it. Every frame of a video counted as the climb's own, though Smoking's
page video is mostly a hike up Cloudripper, so the mesh looked to place 10 of Smoking's 91. Now, where the ties are
recorded, a frame counts only where it's placed or tied to a placed photo; page photos always count. By the ties above,
Smoking would be 10 of 13. Meshes from before keep the old count.

**One boulder or a group.** A mesh is called one boulder when Mountain Project says its area is one rock, it places more
than one climb, it places some of each climb's own photos (at least `boulders.placed_percent` of them, 0 by default, and
one), every climb on it was harvested and had its photos tried in the mesh, and no scene it left out that counts is
waiting to be meshed or made a mesh. A scene whose meshing was tried and made nothing, as its photos weren't enough,
doesn't count against it; one cut short (a restart, no machine, an error) does, until it's tried again. Before the ties
were recorded it was the climbs with 6 or more left out instead. Requiring every climb placed would make a boulder of none
with a climb that has no photos of its own, as 7 climbs on 5 of the 6 boulders' meshes on the server had on Nov 11; and
one placed photo of 38 (Slitherin) shows little of a climb, hence the % to choose from what meshes make. Otherwise each
mesh placing more than one climb is a group, the boulder's own included. Every problem on the boulder's page is made
known and harvested before its mesh is made. The page is read from the HTTP cache, as it was when its kind was read. So
a climb never harvested, or none of whose photos were pooled into the mesh, keeps it a group. Each climb counts toward
one mesh, the one placing most of its own photos, so groups don't share climbs. A mesh can still show part of another
rock, as Drifter's has a small separate piece about 14 m away.

**One mesh per boulder.** The 1000 most popular Joshua Tree problems are on 364 lowest-level areas,
nearly all single boulders, so linking problems to a mesh of their boulder saves about 60% of the work. Areas with
group names (`GROUP_AREA`, e.g. "Manx Boulders - Northwest Face") hold several rocks, so don't
share. If a boulder's first problem didn't get a mesh, the next one still tries, as its name finds
different photos.

**One rock meshed once (Nov 24, 2026, the user's choices).** Two ways an area meshed the same rock again:
- **Overlapping areas.** An area meshed a boulder whole only when its own list had 2 or more climbs on it. Joshua Tree's
  export stops at 1000, so it could mesh one climb alone, and a sub-area listing more then meshed the boulder. Now a
  climb is harvested for its boulder's mesh when the boulder's page lists 2 or more problems, or 2 are known on it
  (`pooled()`, `many_problems()`). That mesh harvests the page's other problems first, waiting for their videos.
- **Pools growing.** On a lowest area that isn't one boulder, every climb was meshed on its own, and its pool's mesh then
  hid that mesh. Each climb joining the pool later, as a limit rose, also meant a full remake. Now a climb whose photos
  match a harvested neighbour's isn't meshed on its own (`join_climb()`); it waits harvested for the pool. The first of
  each pool still is, as nothing matched it yet.
  - If the pool's mesh doesn't place a joining climb's own photos, or isn't made, that climb is meshed on its own
    (`cluster_meshed()`).
  - A pool gaining climbs has their photos added to its kept model (`cluster+add`, incremental.py). It's re-solved in full
    only where the add's gates say so, or it kept no features.

Meshes made before either change aren't old by `MESH_RULES`. Own meshes of pool members are already old by data. A
climb meshed alone on a boulder with more problems and no mesh of its own is in the admin page's "grouping" tier, whose
button meshes its boulder at low priority (`grouping_tier()`).

**A restart only pauses a run.** It carries on by itself, unless someone had stopped it, and its climb
in progress carries on from its last finished step: each step of a reconstruction records when it's
done, and a partial harvest starts again, which is quick, as its downloads are cached. Within a step,
matching keeps the pairs it's finished, and the mapper starts over. Densifying also keeps its depth maps: restarted at 28 of 31, it reached all 31 in 13 s. Tried for real on White
Rastafarian, restarting during matching, the mapper and densifying, which finished in the same project
with no errors. Six deployments had interrupted Joshua Tree before this, each early in a climb. Unattended
tools run under `nice`, as this machine is shared. Each climb's `work/` directory is deleted when it finishes: at about 800 MB, it's most
of what a job leaves on disk. A climb that fails keeps it, so that trying again carries on from its last finished step.

**Retrying** uses the same list rather than the job queue, so it survives a restart and *Stop* works on it.
A retried climb is flagged and goes first. An area that wasn't running runs only flagged climbs and then
stops, as pressing Retry on something you'd stopped shouldn't set off the rest of its list.

## Climbs from climbing-history.org, and its lists of the hardest (`backend/climbs/climbinghistory.py`)

**Why it's a source.** Mountain Project is thin outside the US, and the hardest boulder problems are spread over the
world. climbing-history.org keeps a page for each, with every ascent and the references for it, which is where the
footage is: of the 81 pages read from its list of problems 8C+ and harder (Nov 26, 2026), every one linked to YouTube or
Instagram.

**What its pages link to** (those 81):

| | count |
|---|---|
| YouTube videos | 212, a median of 2 a climb; 6 climbs have more than 6 |
| of them, links to a moment in a longer video (`?t=439`) | 31 |
| Instagram posts and reels | 315 |
| climbs with Instagram only | 13 |
| Vimeo | 4 links: 2 plain videos, 2 films to pay for |
| climbs with a position of their own | 8; the rest get their crag's |
| climbs in the US | 28 |

**Instagram isn't fetched.** It shows posts to nobody who isn't signed in, and its terms forbid collecting them. Each
post is kept as a link with whose ascent it was given for (`raw["instagram"]`), which is what asking the climber for
the footage would start from.

**Only facts are kept**: name, grade, crag, first ascent, position and links. Its contributors' accounts of climbs
stay on its pages, which a climb's card links to. Its terms (Sept 2025) allow browsing and ask that automated traffic
not load its servers unreasonably; robots.txt disallows neither climbs nor lists. A climb is one page, plus one
request for its position (the endpoint its own map asks), cached 30 days, seconds apart.

**A crag is a group, never a boulder.** Its lowest area is a crag (Lappnor, Chironico), which holds many boulders. So
it's recorded as a group when the climb is read (`crag_noted()`): its climbs are meshed on their own, or together where
their photos match, as a Mountain Project area of several rocks' are. That's what a stand start and its sit start need
(Sleepwalker and Return of the Sleepwalker), without pooling a whole crag.

**A list of the hardest is an area's job.** Everything asked of one already existed for areas: a limit of N meshes
that raising goes on from, counts of what's been tried, checking for climbs added, harvesting again for new videos.
So the Areas tab's box takes the list's link, and it runs as an area, with three differences:

* Its order is the list's (`LIST_ORDER`), hardest first, whatever order was chosen: a limit of N is its hardest N.
* Its rows only name each climb and its crag, so a climb's page is read as its turn comes (`listed_page()`), and what it
  says is given to the list's row: its crag as its lowest area, its videos.
* Checked again for climbs added, its climbs are put in the order the list has them now (`rank_as_listed()`). A problem
  added among its hardest N, or graded up into them, is then meshed; one that dropped out keeps its mesh.

**Looking for new videos reads the page again**, afresh: a hard problem's page gains an ascent, and its video, every
few months. What's new is added to what the climb had, rather than harvesting it from scratch, as a from-scratch
harvest frames only the first 6 videos (`video_frames()`), and the newest ascents come last.

**A title's Font grade counts, for these climbs.** A search result is of a climb when its title names it and its text
places it, or its title gives its grade and the name is unusual. The grade was only ever the V grade, so "Burden of
Dreams 9A" didn't count. For climbing-history.org climbs the Font grade counts too, their country places a video, and
outside the US the search itself names the Font grade. Mountain Project's climbs are matched as before, so none of
their searches change. The search still earns its request: 13 of the 81 pages link to no YouTube video at all, and a
page cites the ascents that made news, not every repeat filmed.

**The same climb on Mountain Project** (`same_climbs`, `twin_find()`). 28 of the 81 are in US areas Mountain Project
covers. One listed here from both is told by its name (a sit start said either way) within 10 km, or in an area named
as its crag: a crag's position can be a canyon's length from the boulder, and a name that close is the same climb.
They stay two climbs for now, but:

* the Mountain Project climb is given the videos the page links to, after its own (`climb_obj()`);
* its areas' climbs that have been through are queued, after everything else, to add them and mesh again, their
  boulder with them (`twin_videos_queued()`, as what a newer YouTube search finds is);
* when a list's job comes to the climb, its Mountain Project boulder is meshed the usual way too, from every problem
  on its page, where that page says it's one rock and no running area will (`twin_boulder()`).

It only works among what's here. Mountain Project has no search by name, so a climb in an area never listed here has
no twin until that area is listed, or its Mountain Project link is imported.

**Footage to ask for** (`asks_listed()`, the admin page). The pages link to more Instagram posts than YouTube videos.
The admin page lists the climbers who posted them, the climbs with no other video first, with a message drafted for
each. Nothing is sent from the server: the drafts are to be changed and sent by hand. One message a climber, covering
all their climbs, and where each ask got to is kept, with the climbs found since, so nobody is asked twice.

**Not done, and why:**

* *Vimeo.* Two usable links in 500. Volunteers take YouTube ids only, and the cache, beta, the backup and volunteers'
  checks all key videos by them. yt-dlp here (2026.03.17) couldn't read either video without its impersonation extra
  ("Failed to fetch macos OAuth token"), which volunteers' scripts would have to install too.
* *Finding a climb on Mountain Project when its area isn't listed here.* It needs a search by name there, or reading
  every boulder's page near a crag's position, at a minute a page.
* *One climb, not two.* Twins are kept apart, each with its meshes, until merging them is asked for.

## Frames from videos cut together, long, or linked at a moment (`harvest.extract_frames()`)

A video's share of frames (150 over up to 6 videos) went to the sharpest frame in each equal stretch of its whole
length. That suits a send filmed from a tripod, which most Mountain Project videos are. It fails three kinds that
climbing-history.org's links are full of:

| the video | what went wrong | now |
|---|---|---|
| an edit of several shots | ten seconds going round the rock got one frame beside three minutes from a tripod, whose frames were then dropped as repeats | its share goes to its distinct views |
| linked at a moment (`?t=2900`) | frames from the whole stream, nearly all off the rock; beta looked at its first 5 minutes | frames from 10 s before the moment to 300 s after; beta from where its placed frames are |
| over 15 minutes | a frame every second of it was written, then thinned | 900 candidate frames over it, then by its views |
| too big at 1080p (most over ~40 min) | not fetched at all: "larger than max-filesize" | fetched at the best size that fits in 500 MB |

**Shots** (`find_shots()`). Two candidate frames in a row are one shot if small copies of them (64 x 36) correlate at
0.85, or else if 15 of their features match with one geometry, which a camera moving fast within a shot still gives.
A frame that can't be judged (black) stays with the shot before, and the next is held against the last that could
be, so a fade through black is a cut. A shot that returns to a view an earlier one ended on (an edit going between
two tripods) carries that one on.

**Views** (`shot_views()`, `by_shots()`). Within a shot, a frame shows a view again if it's like the view's kept
frame, or the same shot by `diversity.pair()` (no parallax). Places go to shots in proportion to their distinct
views, every shot at least one, and each place takes the sharpest of an equal stretch of the shot's views. A video
with fewer views than places keeps them all, and the rest of its places stay empty, as repeats' did (Nov 15).

**One shot is framed exactly as before.** A video of one shot, no moment linked, 15 minutes or less, goes the old
way, frame for frame, so most meshes wouldn't change if remade. Which would is told without remaking (the admin
page's *frames* tier): a video over 15 minutes by its length, kept already; cuts by a look at small copies of a frame
a second (`frames_check()`, a few seconds a video, started from the admin page). Their climbs are then harvested
again and rebuilt at low priority (`queue_reframes()`). Uploaded videos are still taken the old way.

**Only the hardest climbs' videos** (Nov 26, 2026, after trying it on real ones). Shots are looked for, and frames
chosen by them, only for climbing-history.org climbs' videos. Of 131 ordinary cached videos, 35 had cuts, nearly all
title cards, close-up inserts or a second tripod, which give the same frames either way; choosing by shots added 2
frames or more to 8 to 22 of them, depending how many videos share a harvest. Of 20 videos linked for the hardest
climbs, 11 were over 15 minutes, against 4 of 1,653 ordinary ones.

**An edit's frames must match** (`relevance.filter_photos()`'s `unsure`). A 19-minute film linked for Return of the
Sleepwalker had 153 shots, about a third of the boulder. So frames of a video of several shots aren't anchors: each
must match a photo known to show the rock, or a frame of another shot of its own video. Such a video gets twice its
places to choose from. On that climb's six videos, 182 of 264 frames were kept, and the film's 31 kept were all
climbing on the boulder. It runs with the off-topic filter, on machines.

**Footage shown again, and channels left out** (`relevance.reused_footage()`, `channels_out`). News and commentary
show the original footage again, cropped and captioned: it matches the rock, takes a video's place, and adds no view.
For these climbs, a video half of whose sampled frames are the same shot as another video's (no parallax between
them), and that went up later, is left out, and its channel listed on the admin page as suspected, with a
notification. Blocked there, or added by hand, a channel's videos are left out of every search and harvest. Six
distinct real videos of one climb gave no false match; no real commentary video has been through it yet.

**What isn't tested.** The thresholds (0.85, 0.9, 15 matches, 10 s and 300 s round a moment) were set on made-up
videos in `tests/test_frames.py`: no real video could be had while this was built. The comparison planned on Nov 9
(frames by time against frames by the camera's movement, on 6 to 8 real climbs, three seeds each) is still the check
that matters, and can now run on the server's cached videos.

## When a job fails (`backend/diagnostics.py`)

Every tool's run logs its time, peak memory and CPU. A failure says how it ended: its exit code, a crash
(SIGSEGV, SIGABRT and so on), or a signal from elsewhere. The app only ever kills a tool with SIGKILL, when
someone stops a job, and that ends as a stop rather than a failure, so any other kill didn't come from it.

Its parent only learns which signal killed a tool. `signal_note.c`, preloaded into each tool, prints who
sent it: a pid and uid inside the container, or pid 0 and a uid from outside. On hal, uid 61876 is earlyoom,
and uid 0 is root. SIGKILL can't be caught, so for that the log has the kernel's out-of-memory kills during
the run. Memory has recovered by the time a tool is dead, so it's sampled every 2 s while the tool runs, and
the lowest it reached is logged, with the machine's load, memory pressure, disk and GPU memory.

**Leather and Lace** was the first to raise this: DensifyPointCloud got SIGTERM 51 s in, at 04:37 on 2026-11-02,
and the signal's sender wasn't recorded yet. What's known:

- The tools run as root, so only root or something with CAP_KILL could signal it.
- It wasn't the app, which has no SIGTERM anywhere, or a restart, or the kernel's OOM killer, which uses SIGKILL.
- No Claude session on the account was active from 3 am to noon. Only that account had logins open.
- earlyoom was armed: it needs memory at 8% and swap at 5%, and swap had been full for 30 hours, because of
  test data left in the RAM-backed `/tmp`. The only memory reclaim from 04:10 to 05:00 was in the 10 minutes
  it died in, though 12 such bursts happened in two days.
- But earlyoom picks the highest `oom_score`, and adds 300 to python's. The app's own server scores 974, and
  sits ignoring SIGTERM as its container's init. Densify would need about 118 GB to beat that. Rerun on the same
  photos, it peaked at 1.7 GB, for a score of about 670.

So earlyoom probably wasn't it, unless that run behaved very differently. The likeliest remaining cause is a
script or person using `kill`, whose default is SIGTERM, with root. Only the system logs can settle it, and
they aren't readable without `adm`.

## Where photos come from, and their licences (`backend/provenance.py`)

The harvest records each photo's source, URL, page, credit and licence in its project's `sources.json`,
and each mesh keeps a copy for its own photos in `photo_sources.json`, as projects change. Only Commons
(and Flickr, unused without a key) give a licence per photo. The rest are one licence per source in the
UI. Across the 56 meshes on Nov 2, their photos were 75% video frames (1,946), 16% DuckDuckGo (418) and
9% Mountain Project (224). Video frames hadn't recorded their video; the frame's name holds a hash of its
URL, which is matched against the climb's videos.

Could more be scraped per photo? Sampled Nov 2:

| Where | What it held |
|---|---|
| Embedded in the files (EXIF, IPTC, XMP) | Any rights metadata in 5% of 1,259 used DuckDuckGo images, a licence or rights URL in 1%; 3% of 769 Mountain Project photos |
| The pages DuckDuckGo images came from | Of 36: a site-wide "©" or "all rights reserved" on 32, a schema.org copyright field on 3, a licence field on 2, a Creative Commons link on none |
| yt-dlp's `license` for the videos | None for 12 of 174 in use, which means YouTube's standard licence: it reports "Creative Commons Attribution license (reuse allowed)" for a CC BY video |

So a video's licence is worth recording (yt-dlp has it at download time, and backfilling is one
metadata request per video), while a web image's is almost never stated anywhere.

## What each mesh was made from (`backend/meshinputs.py`)

`MESH_RULES` marks old every mesh made before a rules change, by date, whether or not the change touches it. So each
mesh also keeps `inputs.json`: its photos (names, sizes and SHA-1s, and one digest over them), and for a boulder's or a
pool's mesh what its lowest area was taken to be (`leaf_kind`), the climbs pooled and each one's harvests (from
`climbs.json`), and the photos those harvests gave before dedupe and the filter; the filter's `relevance.VERSION`,
`settings_key()` and methods, from the report of the run that judged the photos; the mapper's settings; `MESH_RULES`;
and a fingerprint over all of it. It's read before the mesh is made, as the photos may change while it's made.

Meshes from before have what their projects still tell (`backfill_inputs()`, at start and when asked for): each field
only where what holds it hasn't been written since the mesh was made (the photos and their folder, `relevance.json`,
`climbs.json`, `sources.json`, the area's row in `boulders`), and unknown otherwise, never guessed. The mapper's
settings were never kept, so they're always unknown there, and the filter's version too, which its reports didn't have
before; those meshes can be told changed, but never the same.

The dry run (`inputs_check()`, `cli.py inputs-check`, the admin action) works out each current mesh's fields as the
code now would have them and compares: the area's kind from `boulders`; a pool's climbs from `climb_links` as
`settle_clusters()` groups them (a climb with photos of its own never compared with the others can't be told without
matching); a boulder's climbs and their harvests from the database; what those harvests give, from their folders
(`harvest.pool_candidates()`, which `pool()` itself uses); and the photos. A climb's own mesh is made from its harvest's
photos as they are, so those are compared as they stand; unless the filter changed, when they're judged again with
what it rejected. A boulder's are what pooling gives, deduped and filtered with its last report's verdicts standing, as
`run_boulder()` would: when neither those photos nor the filter changed, that's what it had, and otherwise dedupe runs
(it reads the photos) and the filter runs with `cache_only`, which raises `Uncached` instead of running CLIP, reading
SIFT features or matching a pair the cache doesn't know: the mesh's photos are then reported as needing that. Nothing
is downloaded, and nothing goes to COLMAP. Files whose size and time haven't changed since they were recorded are taken
to hold what they did.

Raising `relevance.VERSION` marks the meshes judged under another version changed, by their filter, but doesn't make
the filter judge photos again (`reusable()` ignores it, as photos aren't to be filtered again for it): the photos those
meshes would be made from stay as they were, and the dry run says so.

Its limits: which machine filters (and so whether CLIP runs) isn't known, so the filter is taken to run every method; a
harvest's own filter isn't run again for a boulder, whose pooling takes its harvests as they are (as pooling does); a
pool's climbs come from all of its area's harvested climbs, not one area's list; and a mesh of what a boulder's mesh
left out (`rest`) can't be told without meshing that boulder again. On a fixture the size of the public server's
(300 meshes, 12,000 photos, on 2 of hal's cores while it was busy): 3 s with nothing changed; 17 s with a photo
more in 10 harvests (17 meshes changed, most of it dedupe reading the pooled photos of 7 boulders again); 8 s to
backfill every record from scratch, hashing 1.2 GB of photos. Real photos are bigger, so dedupe and hashing take longer
there, and INPUTS_BUDGET (120 s) bounds the first.

## Uploads and captures in areas' meshes (`run_feed()`, `contribution_projects()`)

Data people add and data areas gather meet both ways (the user, Dec 7), whichever came first. Only uploads and captures
visitors may see count (not `withheld_projects()`); one added to a climb's harvest (`projects.adding`) is that harvest's.
- **An area reaching a climb whose mesh is an upload's or capture's** (`contribution_mesh()`) harvests it as usual but
  doesn't mesh it alone: the harvest's photos are linked into that project and added to its mesh's model (`run_feed()`,
  a low-priority "feed" job), so the phone's cameras, down and scale stay as they were and its videos' frames give it
  beta. `FED_FILE` lists what was taken. A full re-solve (incremental.py's gates) still places by the phone
  (`pipeline._was_added()`).
- **A boulder's or pool's mesh** pools its climbs' uploads' and captures' own photos (`own_contributed()`: not what
  they took from the mesh they added to, `MERGED_FILE`, nor from harvests, `FED_FILE`) with their harvests. They skip
  dedupe and the off-topic filter (a capture's neighbours look alike) and are anchors for it; `POOL_MAX` doesn't count
  them; a name an earlier one took is pooled as `u<project>_<name>`. Each is recorded in climbs.json
  (`contributed_photos`), and counts toward placing its climb.
- **Made again only where it changes something.** `_new_photos()` (mesh_tiers()'s new data) counts an upload's or
  capture's mesh's climbs' harvested photos it lacks (`unfed()`), and a boulder's or pool's uploads' and captures' own
  photos it didn't pool (`contributions_unpooled()`), which `pooled_same()` checks too. No `MESH_RULES` raise: meshes
  pooled before Dec 7 with no contributions to take aren't touched.

## A mesh made again keeps what it had (Dec 9, 2026)

Meshes made again with more photos came out with less surface: Vanishing Point Boulder lost three quarters of it,
Johnny can't lead and TB1 patches. `experiments/lostsurface/` has the measurements; three causes, each with its fix.

| Cause | What was measured | What's done |
|---|---|---|
| Every remake placed all the photos again, and kept the largest model whatever was in it | 3 of 1,103 meshes were made by adding; 18 current meshes place under 75% of the photos an older version placed; Vanishing Point's kept 2 of 24 | New photos are added to the current mesh's model by default (`server.add_default()`); a pool keeps the photos its mesh placed (`hold_placed()`); a full solve a gate asks for stands only if it places 90% of them, else the add does (`pipeline._resolve_or_add()`) |
| OpenMVS's fusion drops points when photos are added: depth maps over 1% of depth apart knock each other out | Johnny, 207 frames added to 78 photos, same cameras: 2.5% of faces, 12.9% of surface gone | The mesh before's dense cloud is carried over (`backend/densecloud.py`): its points where the new cloud has none within 4 times its spacing, less those two or more new photos see past. 0.11% of faces gone |
| The cleanup rule is against the main piece, which more photos make denser | Johnny: over half of the old surface not shown is in the file, hidden | Pieces the mesh before showed are shown (above, *Stray pieces and sheets*) |

**Judging a remake.** `keep_better` went by faces (under half: kept aside), which a mesh with more photos passes while
lacking a tenth of the old one. Now: the photos the mesh before placed that this one places (90%, of those it was
given), then the surface (`backend/lostsurface.py`): 100,000 points of the older mesh's shown faces, taken to the newer
mesh's world by the cameras both placed (`camalign.py`: their rotations agree on one, their spacing gives the scale;
then a trimmed ICP that may change the scale by a tenth), counted lost with none of the newer shown surface within 3%
of the mesh's size. Over 5%, the newer one is kept aside. It can't be told with under 3 shared cameras that agree, or
cameras placed over 15% of their spread apart: then faces decide, as before. It reads the GLBs through a memory map,
some 15 to 35 s a pair.

**Kept clouds' cost.** About 12 bytes a point (points in order of place, bytes in planes, zlib), 139 MB for Johnny's
11 million. They're offloaded to the backup with the features, and asked
back with them. A mesh made before this has none: the photos it placed are densified again alone, with the new
cameras (2 min for Johnny's 78), which needs 90% of them placed. A machine on an older image neither keeps nor carries.

**The list to make again.** Ten current meshes place an older version's photos and lack 5 to 25% of its surface, by
the census; with Johnny can't lead and The Falcon, seen by eye, twelve (`backend/lost_before.json`, the tier *Restore lost surface*: from their cameras, the older version's points carried
over). Those that lost the older version's cameras aren't in it (nor TB1, whose cameras were placed again a little off): no
remake from the current mesh brings those back. For them the older version is made current from the mesh's Versions,
where it's the better of the two by eye, and its new photos then added to it, its cameras as they were.

## Old meshes, made again (`queue_old()`, `retire_covered()`)

The goal (Nov 12) is no old meshes and no "via" links: every climb they're of tried under the rules, and any that
attempt makes no mesh of listed prominently, rather than deleting anything.
- **Not done any more.** A climb whose only meshes are old, or that's linked only via another climb's mesh, doesn't count
  as done in `run_campaign_item()` (its "already had a mesh", and a boulder's mesh it's on), in `boulder_unchanged()` (an
  old boulder's mesh is made again from the same photos), or towards an area's first N (`limit_scope()`).
- **When.** As its area runs (`_claim()`), after anything already on the list, so that what an area was entered for
  comes first; areas stopped or done aren't started for it, as their owner stopped them. One running only what was
  queued again (`only_retries`, as Joshua Tree was on Nov 12) takes them as retries, after those: it's running. Once for each `MESH_RULES`
  (`campaign_items.rerun_rules`): a climb tried whose new attempt makes no mesh stays old and is listed in red on the
  admin page, rather than being queued round and round.
- **How.** One harvested before is queued as "new+rebuild", which looks in every source again, downloads only what it
  hasn't had, keeps earlier verdicts, and is meshed again whatever it finds (on a boulder meshed whole, harvested and its
  boulder meshed again, the existing path). One never harvested (via another's mesh) starts as if new. Interrupted by a
  restart, it goes next, as other interrupted climbs do. "Keep the mesh before when a rebuild places fewer" (or has under half its faces) never keeps
  an old mesh over a new one.
- **Replacing.** A new mesh takes over from each current old mesh (lower `MESH_RULES`) every one of whose climbs it's of
  too, those linked via it included: the old one becomes an older version, as a rebuild's mesh before does. One made
  under the same rules never does (see old by data); a rebuild in the same project replaces its mesh before as ever.
- **Old by data** (`old_by_data()`, `meshes.old_data`). A newer mesh under the same rules, made from more, is of the same
  climbs: as a climb's own mesh once its boulder's is made from every climb's photos, or one made again after volunteers
  fetched more. Lower priority than old by rules, so nothing is replaced or deleted: it's only left out of visitors'
  lists of a boulder's meshes and tagged for editors, worked out again whenever a mesh is made, replaced or deleted. Told
  by the photos' SHA-1s in `inputs.json`: the newer one has every photo this one had and more (one lacking some of its
  photos, as a harvest again can drop some, is to decide). Captures and uploads are no exception (the user, Dec 7): a
  pooled boulder mesh holding all a capture's photos makes it old too. Whoever made it still has it: it stays in the
  Meshes list and at its link (`/m/<id>`), so it can be shown and shared. Without SHA-1s, by name: its photos (from `inputs.json`, else `photo_sources.json`, which
  for meshes with cameras lists only those placed) are a strict subset of the newer one's. Anything else (the same photos
  with a different result, or the newer one from fewer) is listed to decide, as neither kind fits it, and the answer is
  kept in `old_decisions`.

## Knowing the backup still holds what was offloaded (`backend/offload.py`)

Offloading deleted what the backup had copied by time alone: a good copy that began after the mark. The user's
requirement (Nov 12) was to be able to tell, in time, when the backup has lost something, since hal's copy is then the
only one.
- **Confirmed, not assumed.** Each file of a path marked is recorded (size, time, SHA-1); it's deleted only once a
  manifest from the backup lists each file with the same size and time (to the second, as rsync keeps them), and only
  while the files here are still as recorded: one changed since is recorded again and waits for the next manifest.
- **Lost.** Each manifest is compared with every path offloaded: a file missing, or held with another size or time, is
  lost. Size and time cost the backup only a `find`; reading every file back each night would take hours for little, so
  the SHA-1s are checked on a rotating sample (512 MB a night, those checked longest ago first): silent corruption is
  found within days rather than at once. Paths offloaded before files were recorded take the first manifest's listing as
  their record (and their SHA-1s from the first sample to read them), so loss before then can't be told apart, only a path
  the backup holds nothing of.
- **Quiet.** No good manifest for 26 h (a night's copy plus slack) pauses offloading, and says so once. Before the first
  manifest, the clock starts when the server first runs this, so that deploying it doesn't alarm at once.
- **Blocking.** A job needing a lost path (`need_back()`) raises `LostData`, not `PhotosAway`: waiting would never end.
  An area's climb is held (`campaign_items.blocked`), not failed, so that its place, redo and mesh stand; nothing it would
  make or replace runs until the admin page approves going on without it (`offloads.approved`) or leaves it as it was.

## Videos found by searching, and climbers' sizes (`backend/climbs/youtube.py`)

Only 120 of 317 fetched climb pages linked any video, and Relic's linked none. One YouTube search
per climb, through yt-dlp, for its name, V grade and area ("Relic V9 Joshua Tree") returned 15
results, 6 of them Relic, from 5 uploaders. A result counts only if its title names the climb as a
whole word, and its title or description also gives its area, boulder or grade: that kept exactly
those 6, and none of the other Joshua Tree V9s. Videos over 15 minutes are left out, as they're
mostly compilations. Up to 4 found videos are used, and 6 in all with the page's own, which share 150
frames: a video that fails to download leaves its share to the rest.

Heights, wingspans and ape indexes are read from the title and description of each video, and from
its uploader's channel description, and kept with the text they came from. A number only counts as a
height with a word saying it's a person's (tall, height, I'm, climber), unless it's in feet and
inches, and not next to a word about the rock, as a "6 ft tall boulder" is common. Nothing says the
person in the video is the uploader: `first_person` records whether the text said "I'm". A channel's are left
out of a video that names a climber of its own who isn't the channel's (by its name, or as the admin page gave it):
on Dec 2, 2026, 9 videos took a channel's height for someone else (Ankur Singhal's for Sylvia Hartanto,
BetaDistribution's for two climbers). The size of a mesh uses them for its climbers, as below.

**When YouTube refuses.** From Nov 1 to 9, 2026, harvests on hal (one Caltech campus address) asked YouTube
for about 1,700 videos, and 640 of those were refused with its bot check ("Sign in to confirm you're not a
bot"). The refusals came in spells: about ten, of 1-11 hours each, mostly after a few hours of harvests
taking 20-30 videos an hour, well under the limit below. Each spell ended by itself, even with harvests still asking (and failing) throughout,
and searches never got the check. yt-dlp's wiki puts YouTube's limit for a session that isn't signed in at
about 300 videos an hour, and suggests 5-10 s between downloads. Nothing used to space them: several
workers each fetched up to 6 videos back to back, and kept asking for each through a refusal. So now
every yt-dlp run waits its turn (one at a time, 8-15 s apart, `--sleep-requests 0.75` within one), and a
refusal leaves YouTube alone for 1, 2, 4, then 8 hours, with the next video after that as the test.
Signing in with a throwaway account's cookies would raise the limit, at the risk of that account being
banned. A PO-token provider (bgutil) doesn't get past refusals based on the address, by its own account.
A cloud server's address is refused far more often than a home or campus one, so the public server never asks YouTube
for a video itself: volunteers fetch them (below).

People's masks used to be made in `work/` and deleted with it. They're now kept in the project's
`masks/`, which also makes a rebuild skip photos that already have one.

## Volunteers fetching videos (`backend/volunteers.py`)

Volunteers do only what needs a residential or campus address: asking YouTube for a video, or a video's details.
Searching stays with the server, as YouTube never refused searches, and so does everything after the download (the
frames, the filtering, finding beta), so the script needs nothing but yt-dlp and Deno, and the server decides which
frames to keep. A volunteer gets a video's id, never an address, so a compromised server can't point their computer at
anything else. It sends the video whole rather than frames: the harvest takes 1 frame a second and finding beta 2 a
second of the first 150 s at 720p, and frames chosen there couldn't be chosen again later without another download,
where a YouTube request is the scarce thing, not bandwidth. Kept in the cache, one download serves both, where before
finding beta downloaded every video a second time.

Searching could be refused too. From Nov 1 to 9, 2026, 1,474 harvests on hal searched YouTube, through every spell of
refused downloads, and one search failed, with an error fetching the results page rather than the bot check: a search is
one request for a page of results, and a download also asks YouTube's player for the video, which is where the bot check
is. A cloud server's address is another matter, so when the public server harvests, its searches go to volunteers too,
as a third kind of work, with channels' descriptions (for climbers' heights) as a fourth: the server sends a search's
words, or a channel's id, never an address; the script runs `yt-dlp --flat-playlist ytsearch15:<words>` within the
same limits, and sends back each result's id, title, description, length and channel, which the server keeps by the
words for 30 days, its own searches too. On hal, a refused search pauses searching the way a refused download pauses
downloads, 1, 2, 4 then 8 hours, apart from them, and asks volunteers meanwhile.

**A climb waits for volunteers, to be meshed once.** With only volunteers searching, an area's every climb would be
meshed first without any videos, and again once the results and then their videos came: twice the work for the machines
that mesh, for a first mesh that's often poor. So an area's climb whose harvest asked volunteers for anything waits; the
results coming have it harvested again, which may ask for the videos they found, and those coming have it harvested again
and meshed. It waits for as long as anything is still coming (since Nov 25, 2026: before, 24 hours, `VOLUNTEER_WAIT_HOURS`,
then 12 more with nothing moving on, after which it was meshed with what was there and remade when the rest came).
Waits were long only because volunteers' videos went in the wrong order and were fetched twice (below), and a mesh made
early is a mesh made twice. Only a video failing for good, or cancelled on the admin page, ends a wait without it; the
phone is told of long ones. Except its YouTube search: a climb isn't meshed before
YouTube has been searched for it at all (the harvest records `youtube_checked`), as most of a climb's best photos are
frames of its videos; with no volunteer, it's harvested again each day to try, unless its area is set to mesh without.

**Videos that come after a boulder's or pool's mesh (Nov 23, 2026).** A review found three ways they were missed or cost
more than one remake (`note_late()`, `settle_late()`):
- **Climbs a boulder's mesh harvests itself.** `run_boulder()` harvests the problems its page lists that no one has (those
  past a big area's 1000-climb export, say), and used to pool them at once, so their videos always came after. Now, for an
  area or a harvest followed by its boulder, it waits (`wait`) while volunteers' videos for any climb on it move on, or one
  is being harvested, the same as `settle_boulder()`. An area's climb carrying it waits harvested, with the rest.
- **Climbs an area hasn't reached.** What came for one harvested that way was dropped, and the area then marked it done
  with the boulder's mesh. It's now added to its harvest, as for a climb no area lists. Anything a harvest said "not now"
  to is given again every few minutes (`resettle_harvests()`), not only once its climb waits.
- **Pools.** Late videos for a pooled climb rebuilt only its own mesh. A harvest they're added to now records each boulder
  and pool pooled from it before (`late_photos`). Areas mesh their boulders again as before; otherwise a pool or boulder
  is queued again, on an area's climb that's through, or by a job outside areas.
- **Once, not once each.** A mesh to be made again waits for whatever else is still to come for its climbs, however
  long (since Nov 25; up to `videos.late_batch_hours`, 12 h from the first, before). A harvest being added to holds a boulder quietly: the phone isn't told.

This changes when photos reach a mesh, not which ones may. Meshes made before that lack late videos show in the
admin page's new-data counts, so `MESH_RULES` stays as it was.

**Room on the public server.** Its disk is 75 GB, with about 59 free. Of hal's 97 GB of projects on Nov 10, 2026, 92
were photos the filter rejected (kept only to put one back by hand), 9.4 the photos themselves (3 for the projects of
current meshes), 4.4 work folders kept by failed climbs (which a server meshing elsewhere never has) and 0.1 masks. So
the public setup caps its data, at 60 GB to start: the most, in steps of 2.5, that leaves 2.5 GB of the disk free. GB
here, as in the cap, the admin page and `df -h`, are 2^30 bytes. Measured on Nov 10, 2026: of the 74.8 GB disk, an
ordinary user may fill 71.7 (`df`'s used and available; ext4 keeps the rest for root), and the system took 1.3. Docker
counts a build of the server's image (torch's CPU build, since 6003868) as 3.8 GB, and each build adds about 0.9 GB of
its own over the one before. The server keeps the build it runs and the one before it (ship.sh deletes the rest): 4.7
GB if they share their base, or 7.6 if they share nothing, as after a change low in the Dockerfile. That leaves 65.7 GB
for data and headroom, or 62.8, and 60 is the most that leaves 2.5 either way. (Until 6003868 the server was to run the
10.4 GB GPU build, which Docker's containerd store keeps with its 4.4 GB of compressed layers: that left 49.9 GB, or 47.8
counted as the server counts its builds, for a cap of 45. 47.5 was chosen then, from sizes taken as 10^9 bytes, which
left too little in the second case.) Harvesting climbs is what fills it, so over the cap volunteers are given nothing
and areas take no new climb, paused rather than stopped, until room is made, which deleting the rejected photos mostly
does. hal's photos and masks go to it once (ship.sh's PHOTOS=1), as rebuilding, retexturing, sizes and boulders' own
meshes need them.

Checked on Nov 10, 2026, from the public server's address (Hetzner's): Mountain Project's pages, its area export and its
photos, OpenBeta, DuckDuckGo's image search and the photos it found, and Wikimedia Commons' search and photos all
answered the first requests. If any of them starts refusing a cloud address, as YouTube does, its requests could go to
volunteers the same way.

The limits are hal's, halved, and spread out: one video at a time, at most 15 an hour (hal's refusals came after hours
at 20-30, fetched in bursts), about 4 minutes apart with some randomness rather than in bursts, and 200 a day, shared by
everyone at one address so that two volunteers on one network don't double it. Videos' details count as videos, as
they go through YouTube's player too, where its bot check is. Searches and channels' pages have an allowance of their
own, 30 an hour and 200 a day, at least 8-15 s after any request: hal's searches went on through every spell of its
refusals (1,474 harvests; one failure, not the check), and on 2026-11-11 they took 53 of the one active volunteer's 96
tasks, which then hit the day's limit of 100 by early morning with videos still queued. A
refused volunteer rests as the server would, 1, 2, 4, then 8 hours, and the script enforces all of it itself as well,
so a misconfigured server can't make it go faster. A video is sent in parts of 64 MB, under Cloudflare's 100 MB a
request, resuming after a dropped connection. The server checks the file's length against the video's, which catches
a wrong or cut-short file but not a deliberate fake, so tokens go to people you know, and can be revoked. yt-dlp's
full details carry the volunteer's IP address in YouTube's signed download links, so only the fields the harvest keeps
are sent, and the server keeps a volunteer's last address only to share the limits.

**PO tokens, by default (Nov 15, 2026).** Volunteers' videos kept stopping with "unable to download video data:
HTTP Error 403", which yt-dlp's PO Token Guide gives as what YouTube's stream servers answer a request without a PO
("proof of origin") token: one YouTube's own player makes by running Google's BotGuard script in the browser, and
which YouTube now ties to each video. So volunteer script 13 installs bgutil-ytdlp-pot-provider, the provider yt-dlp's
guide recommends: its yt-dlp plugin asks its token script, run with the Deno the script already installs, for a token
whenever yt-dlp needs one, with no account. The script form rather than its HTTP server, so that there's nothing to
keep running; it's slower to make each token, which 15 videos an hour doesn't feel. Its own README is careful that a
token "does not guarantee bypassing 403 errors or bot checks", so the server's `youtube_log` keeps, for each task,
whether a token was used or failed to be made, and *How YouTube treated them* sets throttles and refusals with tokens
beside those before.

**Trials from the server (Nov 17, 2026).** Two days in, tokens were used on only 10 of ~630 videos: yt-dlp's default
clients mostly don't ask for one, and every 403 came without. Comparing one way of running yt-dlp with another needs
volunteers running both at once, as YouTube changes from day to day. Rather than separate scripts (one script updates
itself; two would need two update paths), the server names a trial per volunteer with its work, and the script takes
only the settings it knows (`TRIAL_KEYS`), each checked, so a server can't make it run anything else. Each task's
report names its trial, which `youtube_log` keeps.

**PO tokens and mweb didn't help (Nov 18, 2026), so both are gone.** ace-3 ran the `mweb` trial (YouTube's mobile web
client, which uses a PO token for every stream) for 22 hours from Nov 17 19:14 UTC, with taytay as the control on
yt-dlp's default clients, both on yt-dlp nightly 2026.11.16 and bgutil 2.0.2:

| | videos | tokens used | throttled (403) | refused | fetched in 24 h |
|---|---|---|---|---|---|
| ace-3, mweb | 64 | 63 | 20 (31%) | 0 | 49 |
| taytay, default | 81 | 2 | 7 (9%) | 1 | 73 |

Tokens were made every time (no failures), and yet with them the stream was refused three times as often. It ran a
few videos, a 403, an hour's rest, then often a 403 again at once. Without mweb, the default clients almost never ask
for a token (10 of ~630 videos Nov 15-17), and the 403s there all came without one: the 403s aren't about tokens.
So script 15 removes bgutil (it uninstalls the plugin, which yt-dlp would otherwise still load, and deletes its 250 MB
folder), and `TRIALS` is empty. `youtube_log` keeps the `pot` and `trial` of the rows from then, and the trials
mechanism stays for the next comparison. Earlier throttling (~4.5% Nov 15-17, ~9% on the control Nov 18) looks like
YouTube's own day-to-day strictness with these addresses, which only fewer requests from an address eases.

**Which yt-dlp, and how often the phone hears.** Volunteers run yt-dlp's nightly builds by default (since Nov 14,
2026): when YouTube changes something, a stable release lags the fix by days or weeks, and the nightlies carry it first.
A nightly that breaks is rolled back from the admin page (`volunteers.yt_dlp`), each script reinstalling stable at its
next ask for work. On Nov 13 the two volunteers rested 21 times between them, throttled or refused, and each rest was a
notification. Those are YouTube's limits doing what they do rather than something to act on, so a volunteer's first
throttle or refusal is told at once and the rest summed up a day later; a refusal resting 4 h (its third in a row) and
degraded fetches, which a newer yt-dlp may fix, still come at once.

Where volunteers connect follows where harvesting is. The public server is the only machine they can reach. At first
(Nov 9, 2026) hal harvested, and an SSH connection from hal forwarded the public server's `/volunteer/` to hal's
volunteer port, which answers nothing else; it ended in a Unix socket that Caddy's container reads through a mounted
folder, which needs neither sshd's GatewayPorts nor Caddy on the host's network. That kept a way into the lab's network
open from outside, though, an exception to the lab's gateway in all but name, for a machine whose own address YouTube
keeps refusing. So the public server harvests, Caddy passes `/volunteer/` to its
own app, and hal meshes for it as a machine that connects to it for work ("Running climbs side by side, and
elsewhere"). The tunnel still works, for a harvesting server that can be reached from outside. Each server keeps its
volunteers in a database of its own, as ship.sh replaced the public server's main one.

The costs fall on volunteers: YouTube's terms forbid downloading except through YouTube itself, spreading downloads over
other addresses is plainly a way around its per-address limit, and a refused address gets the bot check for everyone on
that network for hours. The script says so and asks them to agree before it starts.

### Checking what volunteers send (`backend/storyboards.py`)

A volunteer could send another video than the one asked for. The length check (`listed_duration()`) catches only a
video of another length, and only when someone else has seen that video. So videos are also checked against their
storyboards: the small frames YouTube's seek bar shows, grids of tiles every few seconds through the whole video.

- **Where they come from.** They're served from i.ytimg.com, YouTube's image servers. yt-dlp lists them among a
  video's formats, so the sending volunteer's script sends their addresses with the video at no extra cost. An
  address only counts if it's i.ytimg.com's and names that video, so the sender can't choose the images.
- **Who fetches them.** A trusted volunteer, never the server (whose one datacenter address fetching every storyboard
  would make a pattern), never the sender, nor anyone at the sender's address. The smallest useful storyboard is
  usually one image, so a check is one image request from a home address, as when someone scrubs a video's seek bar.
- **When the sender's addresses don't work from another IP**, the checker asks YouTube's player for them itself
  (`check_fresh`): one request, as for a video's details, taking a video's turn, but no download.
- **Comparing.** The server keeps small grey frames of the video, stretched and letterboxed to the tiles' shape, and
  matches each tile against the frames within its interval and a half of its time. It keeps two frames a tile and
  at least three a second: with one every 2.5 s, a right video of handheld close-ups was unclear (Nov 29). The share
  of tiles that match gives the verdict. A mismatch is told on the phone; nothing is held back or revoked on its own.
- **Over a restart.** A check whose frames were being made is prepared again at the next start, and the time it has to
  be done in counts from when it's asked of a volunteer.
- **How many.** All of untrusted volunteers' videos and a fifth of trusted ones' (admin page). Volunteers who had
  sent 100 videos when this came in (Nov 20, 2026) were trusted from the start.

Re-downloading a video from a trusted volunteer would check every frame, but costs a whole video's throttling and
refusal risk, and couldn't be compared byte for byte anyway. What a storyboard misses, tampering shorter than its
interval, has little to gain for meshing.

### Asks from the owner's tools (`backend/devasks.py`, `deploy/ask.py`)

An experiment run on another machine (the board pilot on hal, Dec 1, 2026) needs videos too, and can't fetch them: hal
is throttled, and the server never asks YouTube itself. Volunteers are the only way, and only the server can ask them.

- **An ask is a file sent over SSH**, as the Dev tab's pictures are: `deploy/ask.py new` writes
  `debug/asks/<id>/ask.json` (videos and details by YouTube id, searches by their words). The server looks every 20 s,
  asks volunteers under the purpose "dev", and writes `status.json` beside it: each thing queued, being fetched, here,
  or failed with why, and how many volunteers were heard from lately.
- **No token.** Whoever can sign in to the server may ask, and nothing new listens to the internet. A route with a
  token of its own was the other way: it would have made the server a way to have anyone's volunteers fetch any video
  for whoever held the token, to be guarded and expired, for the sake of tools that already have SSH.
- **What comes goes where a harvest's would**: videos into the video cache, searches among the saved ones, details
  into the videos table. So a video the site already has is here at once, and one fetched for an ask serves a climb
  later. `ask.py get` copies videos from the cache with rsync, and can be run again as more come.
- **Behind harvests, unless marked soon.** Asks rank with fresh beta, after every harvest's videos
  (`volunteer_rank()`), and are limited to 60 videos an ask and 20 open asks: a volunteer brings 15 videos an hour at
  most. On the first evening 150 harvest videos were queued ahead of the pilot's 22, about six hours of two volunteers'
  fetching. So an ask of 25 videos or fewer can say `--soon`, and goes before harvests' instead: an hour's delay to
  them at most, for something someone is waiting on. The admin page tags such an ask.
- **Kept while open.** A cached video of no climb may be moved to the backup after a while (`videos_done()`). One an
  open ask names isn't, until `ask.py close` or the ask is two weeks old.
- **At full size, a few at a time.** A video comes at 1080p and 500 MB at most, which is what meshing wants. The
  board pilot needed to know what 4K adds, so an ask can name up to 6 videos `--full`: up to 2160p (else 1440p) and
  4 GB. To a volunteer's script it's a video like any other: the script takes its format and size limit from the
  server, so none needed updating (`volunteers.FULL_FORMAT`, the broker's kind "full"). They're kept beside the cache
  (`cache/videos-full`), so that the cache's copy stays the one climbs' work uses, and nothing moves them to the
  backup or deletes them: that's by hand, once an experiment is done with them. No storyboard check is made of one.
- **Only where a bigger one exists.** The first full-size ask named two videos, and one came back the same 1080p
  as the cache's copy: nobody knew which sizes YouTube had it at before a volunteer had sent 330 MB again. From
  version 18 the script says them with every video and its details (each size's height and bytes, from yt-dlp's own
  list, with none of its addresses), and the broker keeps them with the task (`Broker.sizes()`). A full-size video
  whose sizes nobody has said is asked for those first (the kind "sizes": its details once more, given only to scripts
  that say them), and is fetched only if what would come (`volunteers.would_come()`, which reads the sizes as the
  format does) is taller than the cache's copy. One with nothing bigger is left as "no bigger". `ask.py new --sizes`
  asks for the sizes alone, to choose by before any gigabyte moves.
- **Part of a video, at full size** (Dec 4): looking at hands on holds needs full resolution, but only a few seconds
  around each moment. Kind "clips" (`backend/fullclips.py`) carries windows; scripts from 19 with ffmpeg run yt-dlp
  once with a `--download-sections` per window and send one zip. ffmpeg reads only the byte ranges it needs, plus
  what it reads ahead: locally (tests/test_fullclips.py), 2 s of a 2-minute 90 MB file took 5.6 MB, and 9.5 s in two
  windows 17 MB (19%), each window about 2-4 MB more than its clip. Older scripts would ignore the windows and
  fetch everything, so they're never given one (by the version in their client string, and by "clips" in their kinds).
  Clips are tidied after 30 days unused, unlike whole full-size videos, as later jobs ask for them automatically.
- **Not there:** a channel's or playlist's list of videos.

## Registering, and approving from a phone (`backend/registration.py`, `backend/notify.py`)

Handing out tokens by hand doesn't scale past a few people, so the volunteer and worker scripts make their own token,
ask for a name (optional) and register it. The server keeps only the token's hash, as for the admin page's. A new token
is provisional until approved, on the admin page or from the phone.

What a provisional client may do is the admin page's choice:
- **Volunteers:** fetching, at most 3 an hour and 10 a day, by default. The worst one can do is send the wrong video.
  The server never asks YouTube itself, so its length check has only what volunteers said. The sender's own word only
  catches a file gone wrong, so a video is also checked against its length in another volunteer's search results,
  where there's one.
- **Machines: nothing, by default.** A machine gets other people's photos, and what it sends back would be published
  under the site's name. Allowed, a provisional machine only meshes, and the mesh is held beside the machines'
  database. Its climb waits ("waiting for a machine", tried again every few minutes), and takes the held mesh once the
  machine is approved. If the machine is turned down, or the climb's photos have changed since, the climb is meshed
  again. Holding meshes there, rather than marking them hidden, keeps them out of the 30 or so places that list meshes.

Registering is open to anyone who can reach the site, so it's limited:
- 5 a day from one address, which leaves room for someone who lost a token to make another;
- 30 waiting at once, of each kind, past which the next is told to try later;
- unapproved ones dropped after 14 days unheard from;
- a Cloudflare rate-limiting rule in front, for floods (README).

Names are the given one, stripped, with whitespace inside it made single dashes, and numbered (-2, -3) only when taken.

**The phone: ntfy.** It's free and open source, with apps for Android and iOS, and takes a notification in one HTTP
request, with buttons that make the phone send an HTTP request of their own. The admin page is only reachable through
an SSH tunnel, so a button can't call it. Instead, a button posts to a second ntfy topic, which the server follows over
a connection it opens itself, so nothing new is exposed. Each reply is signed (HMAC-SHA256, with a key kept in
DATA_DIR/notify.key) over what it does and until when, a week. The server acts on each once, and does nothing that
would undo another choice: a Deny after an Approve is refused.

What that doesn't stop: on ntfy.sh, anyone who knows a topic's name can read it, and the notifications carry their
buttons' signed replies, so whoever reads them could approve themselves. The topic names are 32 random characters,
which can't be guessed. But they live in the ntfy app and on ntfy.sh, which also sees the notifications' text: names,
never addresses.

Running ntfy on the Hetzner box instead would fix that with accounts: only your phone could read the topic, and only the
server publish to it. The costs:
- one more public service on a 2-core, 4 GB box, to keep updated;
- iOS still needs ntfy.sh to wake the app (only message ids pass through it);
- if the box is down, nothing tells you.

ntfy.sh's free limits (a few hundred messages a day from one address) are far above what registrations need.

## Beta: which holds climbers use (`backend/beta.py`)

People's masks say where people are, not which of their parts are hands and which feet, so a pose
model finds those. On 12 of Relic's video frames, torchvision's Keypoint R-CNN (already in the image)
found the climber in 10, at 1.83 s a frame on 8 cores, and RTMPose's body-with-feet model (rtmlib) in
all 12, at 2.03 s, with toes as well as ankles, which is where feet stand on holds. RTMPose is used, with
people detected every 5th frame and tracked in between, on 2 frames a second of up to 30 minutes of each video
(how much of one is looked at is below, under the climbs' lines and under goes at a climb).

A hand's point is 35% of a forearm past the wrist, and a foot's its big toe, or ankle. Each frame is
matched (ORB features, ignoring the climber) to the frame of the same video placed in the mesh that it
shares most with, and the point mapped into that frame by a homography, which treats the rock as
locally flat. The point is cast onto the mesh from that frame's camera, using its lens as COLMAP fitted
it (`cameras.json` keeps it from Nov 3). A point that moves under 3% of the rock's size between frames
for a second is a contact, and contacts within 4% are one hold. Feet within 4% of the mesh's lowest
part are taken to be on the ground. Roles follow the Tension Board: each hand's first hold is a start
hold, each hand's last a finish hold, other hands' holds hand holds, and those only feet touched foot
holds. These are rough rules: a climber who chalks up at a hold, falls and starts again, or tops out
onto a slab will confuse them, which is why each video's holds are kept apart, and why they can be
marked by hand.

Finding beta in every mesh with videos (148 of them, 364 videos, in Nov 2026) takes about 10 hours on the
CPU: the three earlier runs took 0.55 s a frame, about 100 s a video, most of it the pose model. It runs
on a thread of its own rather than as a job, as jobs come before areas' climbs on the same workers, so a
queue of 148 would hold up meshing for those 10 hours. That thread runs at nice 19, which the pose
model's threads inherit, and the CPU limit is shared, so it gets what meshing leaves. It needs little
memory. On the GPU, RTMPose took 10 ms a person against 266 ms on the CPU (an experiment outside the
image, Nov 8), but the image's onnxruntime is the CPU build: the GPU build needs cuDNN and more of CUDA's
libraries than the image has for COLMAP.

Marking by hand cycles a hold start, hand, finish, foot, then off. That's the order the Aurora apps
(Tension, Kilter) list hold roles in, which I couldn't confirm is the order the Tension app cycles them.

## Climbs' lines (`backend/betalines.py`)

A mesh shows where each of its climbs goes: one line a climb, on the rock, with its name, as topos
have them. They replaced the lines the viewer drew for every video (each hand and foot, and the
climber's centre), which were many, unlabelled, and no better than the worst video.

**What a line is made from** (since Nov 29, 2026): where climbers' hands went on their goes at the climb
(`betagoes.py`, below), not where their middles were cast.

The climber's centre was the first choice, for being found in more frames than both wrists and for lying
along one path where hand holds joined in order zigzag. But it's cast onto whatever is behind the climber.
Under a roof that's the ground below: on Grand Illusion (https://boulderme.sh/m/14168594641e) the line
lay on the cave's floor, 44% of its points on ground facing up, while the hands' holds ran along the roof
above it. And between goes the centre goes wherever the climber walks. Hands are on the climb.

The zigzag is dealt with in two ways. The line follows the middle of the two holds the hands are on, which
moves half as far sideways as either hand. And it only goes where that middle got further along the climb
than it had been, so a hold felt, or gone back to, doesn't take it back.

How it's made (`make()`):

1. *A first line along hands, before goes can be told.* Each stretch someone at the rock was followed
   through gives a run of their hands' middle (`stretch_ways()`), further along being along the way the
   stretch's holds mostly lie, in the order held. `climb_line()` picks the run the climb's other videos
   keep near for longest, as it did of centre runs.
2. *Goes*, told along that line where the videos' holds bear it out and their hands go forward along it,
   else by how high holds are (`by_goes()`).
3. *The line along the goes* (`lines_of_goes()`). A send's way is the climb, start to finish: it's what
   the line starts as, and is kept whole. Without a send it's the go others keep near for longest, cut
   back towards where they agree. Each point then moves to the middle of the videos near it, as before.
4. *Kept to the rock* (`on_surface()`). A run is cut where it's over 0.4 of a reach from the mesh. A go
   carried on over a cut can have its hands next found on another rock, metres away, and the line between
   was in the air (Poison Dwarf Direct).
5. *Goes told again* by the line as it now is, which is what's kept.

A climb told by its goes with no go in any video has no line. One whose goes can't be told keeps the first
line. A hold only feet were on may be 1.3 reaches from the line and be the climb's (`reach_of()`): the line
is where hands were, and at a start reached up for the feet are a body below it.

**Measured** over the 414 current meshes with beta on Nov 28 (766 climbs), sizes from the kept lines'
spacing and nothing laid on a mesh:

| | lines as they were | along hands |
|---|---|---|
| climbs with a line | 535 | 499 (450 along goes, 49 first lines) |
| shown hand holds from their line, median | 0.44 m | 0.25 m |
| the same, the worst tenth of lines | 1.25 m | 0.44 m |
| lines over 1 m from their own hand holds | 60 | 3 |
| length over distance from end to end, median | 1.18 | 1.11 |
| that over 1.5 (winding lines) | 45 | 17 |
| climbs measured along their line, not by height | 345 | 409 |
| videos with a send / goes and no send / no go | 648 / 536 / 209 | 642 / 538 / 198 |
| holds shown: start / hand / finish / foot | 1,696 / 9,819 / 1,198 / 10,211 | 1,743 / 9,823 / 1,136 / 10,168 |

- 44 climbs lose their line: nobody had a go at them in any video. No two videos agreed on 42 of those lines.
- Lines get longer on highballs, where the centre was lost near the top: Footprints 4.4 to 14.3 m, The
  Process 6.4 to 15.8 m.
- On Grand Illusion the line went from 44% on ground facing up and 4% overhanging to 1% and 81%.
- Looked at by eye, laid on the mesh in slices along the line, on three meshes only (Grand Illusion's, Poison
  Dwarf Boulder, and a five-climb face where the old lines stopped halfway up and the new reach the top).

**What was left out of centre runs**, as lines were made until then (`lines()` and `runs()` still do this,
for what calls them with centre tracks):

1. Points on pieces of the mesh its cleanup hides. A ray past the rock's edge lands on scenery or a
   stray fragment, which is what the cleanup hides. Now a hold on such a piece is nobody's, and off.
2. Runs that end up within 12% of the rock's size of where they began: standing about, or a walk over
   and back.
3. Videos that don't agree with the others. The line starts as the run that other videos of the climb
   keep within 8% of for longest, so a video of another climb, or one matched to the wrong part of
   the rock, never starts a line and adds nothing to one.
4. That run's ends where no other video goes, unless they carry on within 60° of the way the line was
   going.

Then each point moves to the middle of the videos near it (each video counting once), twice, and the
line is smoothed over 4% of the rock's size along its length. Smoothing fits a straight line through
the points near each one rather than averaging them, as an average pulls a path's ends in: by 8% of
the rock's size, on a test track crossing an eighth of the rock a second.

Two masks of what's ground were tried on Nov 26, to keep centre lines off it, and did worse than leaving
it to the videos' holds: one by shape (surface facing up, in patches joined from the mesh's foot) marked
ledges, and cut or removed good lines; one by texture (SegFormer's ADE20K classes on the placed photos,
voted onto the faces) called gravel and slabs under a boulder rock. A video of two climbs on the mesh can
agree with a first line but not start one: a climb with only such videos has none.

**On the five boulders**, 38 climbs had videos and 34 got lines. 27 of those were agreed by two videos
or more, and 7 came from a climb's only video. The four without each had one video: three with next to
no track (0, 0 and 8 points), and one whose track lay on a piece its cleanup hides. The lines weren't
checked against the climbs' real ones, only by eye for whether each looks like a line up the rock.

**Laying a line on the mesh.** Each point goes to the plane fitted through the vertices within 2.5% of
the rock's size of the vertex nearest it, and takes that plane's normal. Vertices are filed in a grid
by cell, as going through all of them for each point took 19 s for one mesh's six lines (1.2 M
vertices); the whole job, reading the mesh included, now takes 1 to 3 s a mesh on hal. Lines are kept in `lines.json` with a key of what
they were made from (the tracks, which videos are of which climb, the cleanup, and `VERSION`), so the
server knows when to make them again, and raising `VERSION` remakes them all. They need no mesh made
again.

**Holds by the line.** Measured on the 20 current meshes of several climbs with the most videos (83
lines, 334 videos, 6,117 holds found), in metres by each mesh's size as found.

- Hands are a median 0.77 m from their climber's centre while held, and feet 1.06 m.
- Holds of the videos a line keeps near are a median 0.58 m from it, 75% within 0.98 m and 90% within
  1.69 m. Counted by 0.25 m, they fall away to a flat tail from about 1.75 m (112 between 1.5 and
  1.75 m, 79 in the next 0.25 m, then 38 to 50 in each out to 3 m). So a reach from the line is 1.75 m:
  an arm or a leg, and how far a climber strays from where the videos agree. Nearer than that a hold is
  more likely the climb's than not, and further, not.
- 775 holds (13%) are further. Of those, 22% were over 1.75 m from their own climber's centre when
  held (a ray past the rock), 48% were held by a climber who was off the line then (34% before or
  between stretches on it, 14% after the last), and for 31% the centre wasn't followed at the time.
- A line checks itself by its own videos' holds. For most lines few are beyond a reach (median 4%,
  three quarters of lines under 13%). For 11 of 83 a third or more are. Those are of three kinds, which
  can't be told apart from here: a line that stops short (Not So Thin Lizzy: 1.0 m of a climb whose
  holds go 3.5 m up), a line where the climb isn't, and a climb whose holds are mostly stray (Saigon,
  49%, where the line looks right). Such a line hides nothing. With that, 427 holds (7%) are hidden,
  and 8 of 331 videos are left with none.
- Roles are given again over the holds left, as otherwise a video whose start or finish hold is hidden
  has none. They're given by the line (below), which changes 299 of them.

The mesh's size as found is trusted for this where it makes the rock 1 to 300 m across. Hands' distances
from their climbers' centres, in metres by it, ran from 0.47 to 1.26 m across the 20 boulders, so it's
right to within about half as much again. It was once also kept to 8% to 50% of the rock's size, but a
mesh of a hillside is 50-180 m across, and its reach then 4-15 m (Dec 13, 2026).

Every other length lines are made by (how far apart videos may be and agree, how long a climb must
be) is a share of 5.5 m, about the median rock's size, where the mesh's size is known, and of the
rock's size only where it isn't. As shares of the rock's size, a hillside's climbs had to go 6 m or
more, and had no lines. The rock's size is that of the GLB's own vertices even where lines are made
from its copy for phones (as on the server, short of memory, for most meshes): the copy's vertices
spread differently, The Crack's making it 9.4 across, not 5.8, and its line too short to keep.

**Start and finish holds: what goes wrong, by the tracks.** Beta gives each hand's first hold as a
start hold and its last as a finish, over what it looks at of a video (its first 150 s, when this was
measured), whatever the climber is doing.
The videos weren't watched for this: causes are read from where each hold is by the line, and where
its climber's centre was then, before and after. Over 236 videos of one climb that their line keeps
near:

- *Finish holds* (411). 4% are lower than the video's start holds, and 22% lower than one of the three
  hand holds held before them. Of those 91: 38 were held after the climber was last on the line (off
  the top, or walking off), 21 are over 1.75 m off the line, 7 were held when the climber had been over
  1 m further up and was back down (after a fall, or on another go), and 16 are the last hold seen held
  with the climber no further up after (the lower hand at the top, or last moves too quick to count as
  held). In all, 45% of finish holds were held after the climber was last on the line. Some of those
  are right, which is why a low finish isn't always wrong: the top is where the centre's ray leaves the
  rock.
- *Start holds* (392). 73% are in the first third of the line. 9% are over 1.75 m off it. 5% are in
  videos that first show the climber over a third of the way up (a tenth of videos do). 2% are holds
  the same hand then went back down from (a touch, or a reach, before setting off). 10% are further up
  for no reason the tracks give. A video's two start holds are a median 0.23 m apart along the line,
  and over 1 m apart in 9%.
- *Between videos of a climb.* A video's start (the middle of its start holds) is a median 0.54 m from
  the middle of its climb's other videos' starts, over 1 m for 29% and over 2 m for 12%. Its finish:
  1.02 m, 50% and 21%.

**Roles by the line.** (Since Nov 28 only for a video of two climbs or more on a mesh: one climb's videos
are told by their goes, in the next section.) So where a line speaks for a video's holds, they get their
roles from it (`roles_by_line()`), not from when they were held alone:

- A hand's finish hold is its hold furthest along the line, whenever it was held; of holds as far
  along as each other (within 6% of a reach), the last held. A hand is held again lower after a fall,
  on another go, or walking off, and what it held last is then anything.
- A video that first shows its climber over a third of the way along the line has no start holds: it
  starts partway, and the climb's start isn't in it. Where the climber is first seen is taken from the
  first four points of their centre's track that are on the line.
- A video of two climbs that both have lines keeps roles by time, as it has two starts and two
  finishes and there's no telling whose a hold is.

On the same 236 videos, with holds off the line hidden as well:

| | as found | by the line |
|---|---|---|
| a video's start from the other videos': median | 0.54 m | 0.37 m |
| over 1 m, over 2 m | 29%, 12% | 17%, 5% |
| start holds in the first third of the line | 81% | 87% |
| a video's finish from the other videos': median | 1.02 m | 0.63 m |
| over 1 m, over 2 m | 50%, 21% | 32%, 5% |
| finish holds in the last third of the line | 81% | 86% |
| finish holds lower than the start holds | 4% | 1% |
| finish holds over 0.5 m below the video's highest hand hold | 28% | 17% |

24 of the 236 videos are left without a start hold. Over all 6,117 holds, 138 hand holds become
finish holds, 81 finish holds and 58 start holds become hand holds, 19 hand holds become start holds
and 3 start holds finish holds. Finishes still vary by a median 0.63 m between videos: the last moves
of a climb are often too quick to count as held (a second still), and the top is where a hand's ray
leaves the rock.

**How complete lines are, and what was tried.** A line is one run of one video, moved to the middle
of the others. Of the 83, 10 are under 1.5 m long, and 11 fail the check against their own videos'
holds. Hands (of two of a line's videos, or of its one) go over 0.5 m past the top of 21 lines, and
over 1 m past 7: a line is the climber's centre, so it ends an arm's length below the last holds at
best. Tried, on the same boulders, with nothing changed for it:

- *Joining a video's track over longer breaks* (10 s and 30% of the rock's size, for 4 s and 15%): 28
  lines come out over 0.5 m longer (their median 3.5 m to 4.1 m, and 5 under 1.5 m), but it joins
  falls and ways down too. Saigon's line rises 2.3 m in place of 6.4 m, Lechlinski Corner's falls
  0.3 m in place of rising 1.6 m, and Saigon Direct's is 22.5 m long. As many lines do worse by their
  own holds (8) as better (9). It would want joining only where the track carries on the way it was
  going, which is what's done now (below).
- *Videos agreeing within a distance in metres* (0.6 m, 0.9 m) and not a share of the rock's size (8%:
  0.3 m to 1.6 m on these): no gain. Nor from keeping a run's unshared ends within 75 degrees of the
  line's way, for 60.
- *Frames that match no placed frame* aren't it: in the median video every frame with the climber
  found gave a point on the rock, and under half did in 3% of videos.
- *The 150 s of each video that's looked at*: 29 of 343 videos (8%) run on past it.

**What was then done for it** (Nov 24), measured on the same 83 lines:

- *A video's track is joined over longer breaks where it carries on.* Pieces up to 10 s and 30% of
  the rock's size apart are one run if the next starts on the way the track was going over its last
  3 s (within 60 degrees) and itself goes on that way. A climber lost on the way up is found again
  further up; one who fell, or set off down, is found the other way. The lines' median length goes
  from 3.5 m to 3.7 m, and none of the lines above loses its height (one other does: Black Carpet's
  rises 1.4 m in place of 2.6 m).
- *A line is carried on to its videos' last holds.* To the middle of the hand holds that are past its
  end, ahead of it and within a reach, where two of its videos have some (or its only one does). Lines
  with hands over 0.5 m past their top go from 22 to 9, and over 1 m from 5 to 2.
- With both: median length 4.0 m, 6 lines under 1.5 m (from 10), 9 in doubt (from 11). A video's finish
  is a median 0.59 m from its climb's other videos' (over 1 m for 28%), and its start 0.37 m (15%).
- *More of each video is looked at*: up to 300 s, for 150 s. Past 150 s it stops once the climber
  hasn't been placed on the rock for 30 s, or never was (since Nov 29 it dozes there, and goes on: below): what follows is talk,
  other boulders, the walk down. The same stop inside the first 150 s would have saved 2% of the
  seconds looked at and lost holds held later in 1% of videos (4 of 343: a rest of over 30 s out of
  shot between goes), and at 15 s, 7% and 6%; so the first 150 s are always looked at. The
  videos already cut at 150 s (8% of those measured) are looked at again once, when the server starts
  (`requeue_cut_videos()`): those still in the cache, in current meshes, each with its beta as it was
  kept in `beta_cut.json`; the rest of their meshes' videos keep theirs.
- *A line can be drawn by hand* (`lines_drawn.json`, an editor's ✎ in the viewer): points clicked on
  the rock from the climb's start to its top, joined, and laid on the mesh like any line. It's then
  the climb's line whatever its videos say, and for a climb with none; it speaks for all its climb's
  videos' holds, and isn't checked against them. The tool starts from the line there is, with a point
  every fifth of its own, so a line that's nearly right is put right by undoing from its top and
  clicking on.

**Drawing them.** A line is a ribbon 1.6% of the rock's size across, flat against the rock by the
normals, so that it thins when seen edge on, as paint would. It's drawn 3% of the rock's size nearer
the camera than it is, along the line of sight, as holds' rings are: rock a little proud of a flat
ribbon doesn't cut through it, and a line round the back stays hidden. A name is drawn over
everything, as rock in front of half of one cut it off mid-word. So that names of lines round the
back don't show through the rock, a few pixels are drawn at each name's point and the graphics card
is asked whether any passed the rock already drawn (an occlusion query, WebGL 2); without it, a name
is hidden only where the rock at its point faces away.

## Goes at a climb, and its start and finish (`backend/betagoes.py`)

Roles by the line (above) still took each video on its own: a hand's first hold its start, its furthest its
finish, whoever was followed and whatever they were doing. Looking at frames of 17 cached videos beside what
was found for them (Nov 28) showed that's rarely one clean ascent by one person.

**What was seen going wrong.**

| what's in the video | what it did to the holds |
|---|---|
| a spotter or someone watching, in front of the rock (2 of Crouching Tiger's 6 videos) | followed in place of the climber, being bigger in the frame: their hands at their sides were start holds |
| a talking head with the boulder behind, close-ups of a hand on a hold | gestures and demonstrations counted as contacts |
| a wide shot with a tiny climber | the whole boulder taken for a person now and then, or people on the ground followed |
| the climber lost for half a minute partway up, or the camera cut to another angle | what's found again read as a new go that starts partway: mid-climb holds as start holds |
| tries before the send, tries from the middle, falls | their first and last holds beside the send's |
| a video that stops at the lip, or loses the climber there | its last holds as finish holds, a slab below where others top out |
| a line that's where no climb is, or the wrong way round | "furthest along the line" meant nothing |

**How it's told now**, from what `beta.py` already keeps (each frame's person in `beta_poses.json`, the tracks
and holds in `beta.json`), so no video is looked at again:

1. *Who could be a climber at the rock* (`followed()`, `at_rock()`). Not a close-up (taller than the frame by
   their limbs). Not someone nearer the camera: how tall they'd be at the depth where their hands and feet
   meet the mesh, against the climb's other people (the middle of each video's lower quartile, kept within 1.3
   to 2.1 m). A climber comes out 1.25 to 2.6 m in 90% of 1,501 videos; a talking head several times that.
2. *Stretches* (`stretches()`): frames run together while the same person is followed, compared point with
   point (centre, each hand and foot). One ends in a fall (down 1 m within 1.5 s, or next seen that far below
   within 4 s) or with them lost.
   A go that ends lost, with nothing carrying it on, ended in a fall too if they're seen 1 m lower within 4 s
   (`dropped()`), by their middle on the mesh or by where the camera sees them: along the ray, as far as someone
   1.7 m tall who looks that tall. Most falls go out of view in a blur or to a cut, and the fallen are often on a
   pad off the mesh. It doesn't count someone too near the camera, bigger in the frame by 1.3 times, lower than
   free fall allows in the time, or (one camera) seen back up there within 8 s: those are spotters standing below.
   By eye (Dec 7, 2026): falls were 4-6 of 20 such "lost" goes, of which this finds 3, with none wrongly; of 24 it
   newly called falls on other videos, 22 were. Of 258 meshes' goes, falls went from 45 to 86, and nothing else
   changed (which goes, their sends, holds). 13 of those 41 are "sends": 3 of 4 looked at were falls at the
   furthest any video got, which a send is measured to. Of 10 of those looked at, 6 had topped out or were still
   climbing, the follow gone to a spotter right below: in all 6 the climber's hips were last seen 0.00-0.10 of the
   way down the frame, gone out of its top, where 36 real falls' were 0.34 or more. So a person whose hips were
   last found (within 1 s) in the top quarter of the frame didn't fall, by either rule (`out_top()`), and a go that
   ends in a fall isn't a send, nor are its last holds finish holds (Dec 8). On 258 meshes that changed 13 goes'
   "fell" to lost or end, all 13 rightly by eye, and took the send from 7 videos: 3 fell from the last move, 3
   dropped or jumped off on purpose after topping out (one after downclimbing), 1 unclear. Those can't yet be
   told apart: where both hands were, how long they'd held, and whether it was the video's last go don't. Left for
   now (Dec 8). A lead to try: a climb's Mountain Project description (kept in its record's `description` and
   `location`, as `scale.py` reads them) often says how it ends: "drop off from the jug", "no topout", "top out
   and walk off". A climb that ends with a drop-off would have its finish falls be sends.
   A fall counts against a hold (`falls()`, kept as each climb's zone's `falls`): the hold the hands took last; a
   go went on from every other hold it held, and from its last if it got to the finish without falling. A go lost
   short of the finish says nothing of its last hold, as about half the falls end so. On 258 meshes (before
   `out_top()`): 66 falls from 57 of 3762 holds, the most 5 of 21 goes at one crux throw (all 7 there looked at
   were falls).
3. *Goes* (`goes()`). A stretch carries on the latest go that ended with the climber lost, if its hands start
   no more than 0.75 m back along the climb, and no further on than an arm and 0.5 m a second since. A go ends
   where the hands come back down by 0.75 m. A hand hold further than an arm's span (1.9 m) from those held
   just before and after it isn't one. A contact under 1.5 s that ends within 1.5 s of a fall wasn't held.
4. *Not a go*: under 0.5 m of progress or two hand holds; feet that are found in the frames and aren't on the
   mesh, or that move under 0.25 m along the climb (`feet_went()`): a spotter's hands going up after the
   climber, over feet on ground the mesh hasn't.
5. *The climb's start and finish* (`zones()`), from every video's goes. It starts where goes of the most videos
   begin (within 0.75 m; of equals, the lowest). It finishes at the furthest any go got.
6. *A video's holds* (`given()`). With a send (a go from the start to within 0.75 m of the finish), that go's
   alone. Else all its goes', with start holds only on a go that began at the climb's start, and finish holds
   only at its finish. Holds on no go shown are off.

**How far along a climb** is measured along its line, if its videos' hands go forward along it: of all a hand
moves along it from one hold to its next, 40% more on than back (`forward()`). Else by height, by the same
test. Else there's no telling (a traverse with no line): its videos keep their holds, none a start or finish.
Crouching Tiger's line passed its own check (2% of holds off it) and ran down and sideways from the start: its
videos' hands don't go forward along it, so it's told by height. Past a line's end, further along is further
from the end, whichever way, as lines stop short of tops (High Plains Drifter's by 5 m of slab).

**Measured** over the 1,621 videos of one climb on the 414 current meshes with beta, as the site showed them
and as told now. The harness used the lines as kept and each mesh's scale unbounded, so the site's own
numbers will differ a little.

| | as it was | by goes |
|---|---|---|
| videos with a start hold, a finish hold | 88%, 91% | 63%, 50% |
| a video's start from its climb's other videos': median, over 1 m | 0.74 m, 36% | 0.34 m, 9% |
| a video's finish from the others': median, over 1 m | 0.80 m, 40% | 0.35 m, 8% |
| finish holds below their video's start holds | 3.0% | 0.5% |
| finish holds over 0.5 m below their video's highest hand hold | 18.4% | 6.2% |
| holds shown | 30,148 | 25,846 |

The agreement between videos is partly by construction, a start and a finish now being what videos agree on;
the last two rows aren't. Of the 1,621: 651 have a send, 543 goes but no send, 224 nobody climbing (all their
holds off), and for 203 there's no telling. 217 videos have two goes or more, 79 of them a send among them.

**Checked by eye**, on those 17 videos, with the climber's skeleton, the holds and the goes drawn over frames
of them (not every video of every case: one to four of each):

- Right: a send cut together from eight shots (High Plains Drifter: start in a close shot, finish at the
  summit, where before it finished at the cut); a climber lost for 38 s on the way (Girl On Our Mind); spotter
  videos left with no holds; a film of tries and interviews left with no start or finish (The Dark Side).
- Wrong still: a spotter or people watching who stand close to the rock and move about pass as a go where
  there's no line to be near (The Process); a low traverse whose feet the mesh hasn't under them is left out.
- A rule that feet must rise 1 m off the ground was tried first and dropped: the ground comes out too high
  where nobody's feet are cast onto it (under a roof), and it threw out lowball sends (186 videos).

**What it can't do**, as one person a frame is all that was kept: tell a spotter from a climber except by their
feet and size. That person was the largest found in each frame, which a spotter in front of the rock is.

**Who is followed, from now on** (`beta.follow()`, `climbing()`, `chosen()`). The pose model already found
everyone in a frame; only the largest was kept. Now each is followed from frame to frame (by where and how big
they are in it), and each one's hands and feet are cast onto the mesh.

- A climber's hand holds are 8% of the rock's size apart or more, over feet on the mesh that move 4% of it.
- Someone followed for 5 s whose feet aren't on the mesh, or stay put, wasn't climbing. Where a video has a
  climber, they're never followed; frames with only them have nobody.
- Someone there's no telling of (followed for a moment) may be the climber lost and found, and is kept.
- A video with nobody climbing is as before: the largest, for the goes above to make what they can of.
- Someone lost and found again is one person (`rejoin()`, Dec 9, 2026): someone new within 1.5 of their size
  of where a person was lost, 6 s before at most, unless there's another it could as well be. A climber low at a
  start, small and half in the dark, was found a few frames at a time, each time as someone new of whom there's
  no telling, and the spotter followed throughout was taken for the climber. Where the climber is only missed for
  a frame, nobody is chosen, not the spotter. On the Vanishing Point mesh's six videos, three that began after the
  low start on the right (Chasen Sugimoto's 15 s in, its first 15 s the spotter's) now begin on it; one is unchanged.

Tried on three of Crouching Tiger's videos, in the app's image (1.0 to 1.7 s a frame at nice 10 on a busy hal,
as before: the pose model's time is the same). In the two where the spotter had been followed throughout, the
climber on the rock is followed instead, wherever the pose model finds them (all of one video's climb; three
stretches of the other's, where they're small and dark against the rock). Told again by their goes with the
mesh's other videos, all three have a send, with start and finish holds, where two had no holds at all; and the
climb's line, made again from their tracks, is one the hands go forward along.

Only beta found from now on is chosen this way (`who` in a video's entry). The videos found before need looking
at again. None of them is lost: of the 1,575 (1,651 counting one on two meshes twice), 157 were in the server's
cache on Nov 28 and the other 1,418 in the backup (1,226 offloaded there, 192 in its archive: 41 GB to bring
back). Looking at them all again is about 110 hours of one machine at 1.4 s a frame, 14 for those in the cache.

**Looking past 300 s** (`beta.analyse_video()`, `dozes()`, Nov 29). Beta looked at a video's first 150 s, and on
to 300 s while its climber was on the rock, stopping once they'd been off it for 30 s. A long video's send is
after its tries, and the talk between them is longer than 30 s. Now:

- Up to 30 minutes of each video are gone through, set on the admin page (*Minutes of each video beta looks
  through*, `beta.minutes`, 1 to 600), and sent to machines with the job.
- The first 150 s are looked at frame by frame, as ever, and the rest while someone is placed on the rock.
- Once nobody has been for 30 s it dozes instead of stopping: one frame every 2 s is looked at, first for whether
  it shows the rock at all (a match with a placed frame, which is quick), then for people.
- With someone on the rock again, the frames passed over since the last look are looked at too, so the hold a go
  began on isn't missed.
- Frames are cut from the video 300 s at a time as they're come to, not all before any is looked at.

Tried on Austin Hoyt's film of The Process (694 s), in the app's image at nice 10 on 8 of a busy hal's cores:

| | before | now |
|---|---|---|
| looked through | 62 to 212 s | all 694 s |
| frames the pose model looked at | 300 | 588 of 1,388 gone through |
| dozed through | (stopped) | 400 s, in four stretches |
| time | about 6 min at the same pace | 14 min |
| goes found | one, 96 to 180 s | that, and 290 to 313 s: the send's first half, never looked at before |

The send there runs from 284 s to the top at 410 s; the rest of it, on the upper face from other angles, matches
no placed frame, so nothing of it can be put on the mesh however long is looked at. Its last 280 s are
celebration, talk and the drive home: dozed through, at a frame every 2 s.

Videos found before aren't looked at further by themselves. Of the 1,651, 128 ran to the 300 s and 70 were left
early for nobody being on the rock.

**Looking again at videos found before** (`server.beta_again_step()`, `beta.find()`'s `again`). The climber
choice and the look past 300 s only change what a video gives when it's looked at, and on Nov 29 none on the
site had been: every one of 1,575 was found the old way. So they're looked at again, by themselves, unless the
admin page's *Look again* is off.

- *Which.* A video's entry in beta.json says how it was looked at (`who`); one without is old
  (`beta.old_look()`). A start lists every current mesh with any (`again_scan()`), most to gain first: a
  video nobody was found climbing in, or cut at 300 s, or left early; then goes and no send; then sends.
- *Nothing is lost meanwhile.* A mesh's record lists the videos to look at again (`again`) and keeps their
  entries. Each is replaced when what's found now comes, and stays for good if its video is neither here
  nor in the backup, or looking at it fails (`again_failed`). A job that fails as a whole leaves the mesh
  done, as it was, to be tried after the next start.
- *Behind new work.* Meshes only being looked at again come after every mesh that has no beta yet
  (`beta_queue()`).
- *Videos from the backup.* 157 were in the cache on Nov 28; the rest are offloaded or in the backup's
  archive (41 GB). They're asked back only while the disk the cache is on would keep its floor and 3 GB
  free, and the data stays under the share of its cap that starts offloading (`again_room()`), for at
  most twelve meshes waiting at once. Volunteers are never asked for one. A mesh whose videos are all here never
  waits behind those: every mesh still to queue is gone through each time, on a thread of its own, as the beta
  workers are in their jobs for minutes at a time.
- *Room made again.* Videos nothing needs were sent away only past `VIDEO_CACHE_GB` (10 on the public
  server) or the cap's %, whatever room their own disk had: on the public server that was the system disk,
  with 31 GB free and a 15 GB floor at which fetching stops. Now they also go while that disk has under
  twice its floor free (`cache_over()`), where it's another disk than the data's own. A video to be looked
  at again isn't one nothing needs until it has been.
- *How long.* Offloaded files are deleted after the backup's nightly copy confirms them, so room comes
  back once a night. With the cache on the system disk that was about 12 GB a night, so three or four
  nights for the 41 GB. `deploy/cache-to-volume.sh` moves the cache back onto the Volume (106 GB free on
  Nov 29): then it's what the data has under 70% of its cap, 24 GB that day, and all of it at once if
  *Room for data*'s % is raised to about 80. The machines aren't what limits it: Gerty did 360 frames a
  minute over Nov 19 to 29, disco 293 and atlas 222, which would be 7 to 17 hours for all of it.

**Where the send is in a long video** (looked at by eye, Nov 29: a frame every 3 to 12 s of ten videos of 300 s
or more from the cache, most of them films of hard climbs).

| video | length | the send | ends | before it | after it |
|---|---|---|---|---|---|
| Ondra, Soudain Seul | 1,119 s | 904 to 973 s | 87% in | tries, gym, interviews | interview, credits |
| Pelorson, Soudain Seul | 1,078 s | 892 to 960 s | 89% | tries, interviews | interview |
| Footprints | 700 s | 120 to 441 s | 63% | titles | the summit, scenery, the way down |
| Hoyt, The Process | 694 s | 284 to 410 s | 59% | tries | celebration, talk, the drive home |
| The Dark Side | 586 s | 387 to 448 s | 76% | tries over seasons | on top; credits with tries in them |
| Finger Fetish | 533 s | 214 to 275 s | 52% | talk | talk |
| Woods, The Process (uncut) | 370 s | 6 to 350 s | 95% | nothing | nothing |
| Story of Three Worlds | 337 s | 156 to 304 s | 90% | others on its parts | clips, credits |
| Galla, The Process | 311 s | 134 to 261 s | 84% | tries | titles |
| Coudert, Soudain Seul | 300 s | 192 to 258 s | 86% | tries (64% of it) | on top, packing up |

- The send is never in the first half, and ends a median 85% of the way through: in the last quarter for 7 of 10.
- It isn't at the very end (but in the uncut one): 5% to 48% of the video comes after it, with nobody climbing.
- It's the last go in the video in 9 of 10. The tenth runs tries under its credits.

What's done with that:

- *Of several sends in a video, the last is the one shown* (`betagoes.given()`): it was the one with most holds.
  11 of 1,418 videos have two or more, and for 7 the one shown changes.
- *A video too long to look through is looked through to its end* (`beta.begin_at()`): the last of where the rock
  shows in it, by its placed frames, or of the video with none to go by. It was its first 300 s.
- *A head talking in front of the boulder doesn't keep it awake* (`analyse_video()`): only someone all in view,
  placed on the rock, does. Talk before and after a send, with the rock behind, is minutes long (Finger Fetish:
  four of them), and a close-up's holds are nobody's anyway (`betagoes.CLOSE`).

Not done: looking from the end back and stopping at the send, which would spare the tries before it (most of what
the pose model looks at in these). A send can't be told while one video is looked at alone: it's by the climb's
start and finish, from all its videos.

**Finishes are missing rather than wrong.** The furthest any go got is the climb's only finish, so one video
followed further up a slab leaves the rest without (High Plains Drifter: 4 videos top out, within 1.8 m of
each other, and the one followed furthest has the finish holds). The middle of those near the top was tried,
and called a go that stopped a metre short a send where two videos were all there were.

**"No send", or not followed to the top** (Dec 2). On Dec 2, 720 videos on the server had goes but no send. In 569
of them the furthest go ended with the climber lost, not in a fall or coming back down: whether it reached the
top can't be told. Every Alphane video was one of these. Its finish (9.8 m along) is from the one go that tops
out; the other five videos lose the climber 1.5 to 2.2 m short, at the lip. The beta list now says "not followed
to the top" for these and keeps "no send" for videos whose furthest go fell or came down.

**What isn't climbing** (`betagoes.screened()`, `agreed()`, `carried()`; `betalines.Ground`; Dec 2). The Big
Slamm's one video is followed in only 18 short stretches. That's too few to tell its goes, and before this
change a video with no goes showed every hold anything paused on. Its holds included hands on the snowy ground
and brushes. Now:

- *Ground* (`Ground`): a plane is fitted to each 0.5 m square's low points (each square's 20% quantile), and
  squares above it are refitted out. A hold within 0.3 m of the ground, where the mesh faces up, is on it.
  Where under half the squares fitted face up, the mesh has no ground. 24 of the 56 test meshes have none:
  under a roof the lowest part is the roof's underside. That case first took a whole roof for ground.
  Nor has one where over half the holds found are on its ground: that's the face climbed. Of 106 meshes with
  holds (Dec 13), all others had 5% or fewer on it. [Boulder of the Gods](https://boulderme.sh/m/08a364e046d3)
  had 100%. Placed from 8 photos, it was made as a sheet tilted 24° back, with its face's foot as its lowest
  part. Those photos' lens centres were refined far from the middle, and half their pairs were planar.
- *Standing* (`standing()`): a hand on a hold, where the feet are found in half the frames within 4 s of it
  and on the rock in none, is someone standing on the ground or a pad. Feet on the ground don't count as on
  the rock.
- *Lone shots* (`lone()`): a stretch with no foot on the rock, more than 5 s from one that has one, in a
  video that shows feet on the rock somewhere. Its hands count only where they join up the climbing's holds,
  within an arm of them both below and above (`stitches()`).
- *Brief touches* (`agreed()`): a hand still for under 1 s (two frames) on a hold no hand held longer. It
  counts only if another video of the climb held a hold within 0.25 m. If the others held fewer than 5 holds
  between them, there's no telling, and it counts.
- *Out of view* (`carried()`): a hand or foot on a hold for 1 s or more, then not surely in view (keypoints
  under 0.5 sure: the pose model guesses a hidden wrist), stays on that hold for up to 10 s. That holds while
  the climber is at the rock within an arm of it and the limb isn't in view, including across a cut (the next
  stretch starting within 2 s). Its feet count as on the rock for the rules above.

A video whose goes can't be told now shows only the holds it held climbing.

**Measured** on 56 single-climb meshes (40 with the most videos, 15 with one, and The Big Slamm and Alphane;
231 videos). A hand hold counts as borne out if another video's hand held a hold within 0.25 m for 1 s or more.
By chance that's about 10%: the same holds moved 0.6 m in any direction.

| | hand holds shown | borne out |
|---|---|---|
| before | 2,687 | 56% |
| after | 2,379 | 62% |
| taken away | 423 | 25% |
| added (goes told differently) | 115 | 59% |

So roughly a quarter of what's taken away was a real hold, about 110 against 310 that weren't. Videos with a
send went from 87 to 93. Each rule alone took away holds this often borne out:

| rule | holds taken away | borne out |
|---|---|---|
| ground | 77 | 14% |
| standing | 134 | 25% |
| lone shots | 82 | 31% |
| brief touches | 350 | 22% |
| out of view | 35 | 40% |

Brief touches can't simply all go: one-off touches of 0.5 s are borne out 41% of the time, against 75% for
holds gripped over 2 s. Standing first used 2 s either side, and took 38 start holds, mostly sit starts with
the feet on the pad. At 4 s that's 27. The Big Slamm's video now shows 16 of its 38 holds, with no hands on
the ground. Alphane still has no send: every video loses the climber before the top.

### Checked by eye against four videos (Dec 6, 2026)

Kyle Murphy on The Falcon, George and Taylor on Johnny can't lead (both leads, hang-dogged, in 11 clips), and Elias
on Big Slamm were compared with what the site showed. Feet were about 90% right; hands 50-85%. Most of what was
wrong was something other than climbing taken for it: hanging on the rope, chalking, clipping, and hands hidden
in front of the body whose guessed place was cast through it onto the rock. What changed, measured on those
videos' kept beta (frames of hand contacts judged by eye):

| change | where | effect |
|---|---|---|
| a hand on its own trunk or hip, or with its wrist or elbow under 0.4 sure, makes no contact | `beta.on_body()` | wrong frames 345 → 102; right ones 379 → 359 |
| stillness at most 15 cm (3% of the rock was 38 cm on Johnny) | `beta.STILL_M` | part of the above |
| a go ends once neither hand has held a hold for 5 s while one is on the climber's body | `betagoes.HANDS_OFF` | Johnny's goes no longer run 2-28 s into hanging |
| one climber's merged clips count once, by their lowest go, for the climb's start | `betagoes.zones()` | Johnny's start 4.4 m up → the ground; George's first holds are start holds again |
| a finish hold within a quarter of a short climb's length of its finish | `betagoes.FINISH_SHARE` | The Falcon's half-way lip hold is no longer a finish |
| a close-up by the frame's longer side | `betagoes.CLOSE` | Big Slamm's climber, stretched across a wide frame, has a go again |
| a hold with every limb on it at once is no one's | `beta.all_at_once()` | Big Slamm's close-ups of a hand |
| two or fewer hand holds 3.8 m from all the rest count for nothing | `betagoes.apart()` | Big Slamm's misplaced night clip no longer starts its go |

Bodies (made with these from the next time each go's body is made, VERSION not raised): a video's own scale over 1.4 times off the mesh's is no longer the climber's size
(one of Taylor's clips was 1.5 times too big); a toe hook needs the top of the foot facing the rock at -0.7 (17%
of Johnny's foot-frames were toe hooks, on a face with none) and 60% of a hold's frames; a frame whose shoulders
collapse or whose hips jump away and back is made from its neighbours (`steadied()`).

Not done, being guesses on these videos: following a pan onto the belayer (Taylor's first clip still has its go
begin on the ground there), rays that just miss the mesh (hands on an arête, a top-out), and splitting a long
contact where a limb visibly moves. To check a change to beta against these videos, run `experiments/betaeval/` (its README).

### What older code made (`backend/codestamp.py`)

Each step of beta keeps a fingerprint of the code that made it: beta found in a video (`analyse_video()`), its holds
grouped (`regroup()`), a mesh's lines (`betalines.make()`), a go's body (`body.make()`); and what a body's frames
showed keeps one of the looking alone (`ALSO`, not a step: every step's fingerprint takes in `STEPS`). The fingerprint hashes the
step's function and all it reaches by name in `backend/`, without comments or docstrings, so it changes with any
change that could change what's made, VERSION raised or not. Grouping and lines are made again on their own once
theirs changes (it's in their keys); beta found and bodies aren't, being costly, but the owner sees an "old" tag on
each video in the beta list whose beta or body older code made (`beta_old()`), its tooltip saying which. It can't see
what isn't reached by name: a model's weights, a program run, a method of an object made elsewhere. It errs the other
way for a change that can't change what's made (a refactor, a log line): then the fingerprint from before it goes in
`codestamp.SAME`, in the same commit, so nothing is made again for it. Left out, it costs days of the machines: on
Dec 8, 2026 an argument added to `meshclean._read_glb()`, which every step reaches, set all 2,384 videos' beta to be
found again at the next deploy. Once the fingerprint is in `SAME`, a mesh already queued for videos that no longer
want it is let go of at the next start (`again_let_go()`), done as it was, so its bodies wait for nothing. Against
its happening again, `tests/test_codestamp.py` holds the fingerprints of beta found, bodies and the looking as they
stand (`PINNED`) and fails when one has moved, until whoever moved it says there whether that was meant.


## How big a boulder is (`backend/scale.py`)

COLMAP's meshes have no scale of their own. On Nov 8 every placed photo of the 187 meshes with kept
cameras was searched for things of known size: 5,442 photos, 4,493 of them with people in their masks.

**People** are in nearly every photo. RTMPose (beta's model) finds each person's keypoints. The rays
through their hands and feet meet the mesh where those touch rock or ground, which gives how far away
they are. One alone is often a ray past the rock's edge, meeting rock far behind: Flake's hands met the
mesh at 60-68 units while its climber's feet were at 35, with the climber about 5 units tall. So a
person's depth is the nearest of their hands and feet that another is within 15% of. Each limb's
length then follows in mesh units. Limbs pointing toward the camera look shorter, so across a video's
frames, of one climber, each segment's 75th percentile is taken as its length, after leaving out
frames whose own estimate is more than 1.5 times off the video's median. Against Winter's proportions of
height (wingspan, for arms), using the climber's stated height where their video or channel gives one (40
of 177 videos), and 174 ± 9 cm otherwise, each segment gives metres per unit, and their median is the video's.

| Check, over the 137 meshes measured (107 with a video's climber) | Result |
|---|---|
| Two videos of one rock | median 10% apart; 61% within 15%, 76% within 25%; worst tenth over 55% |
| Segments of one video's climber | each within 4% of their median, after the two below |
| Standing people (head to heels, on the vertical plane through where their feet meet level ground) | 53 people in 24 meshes, 3.5% from the limbs' |
| Bottles standing on level ground in the mesh | 13 in 8 meshes, a median of 26 cm tall by people's scale |
| Rock heights near where the photos look | median 4.3 m; 96% between 1.5 and 10 m |

The quantile, the depth rule and the trimming were chosen by how well videos of one rock agree (most other
choices gave a median between 9% and 17% apart), and the absolute level is checked by standing people and
Mountain Project, which agree with it on average. The model's shoulder, neck and mid-hip points aren't the joints Winter measured, so the upper
arm read 10% long and the torso (neck to mid-hip) 21% short against the forearms and legs. Their shares
are calibrated to 0.169 and 0.354, from 0.186 and 0.288. Single photos, of a different person in each,
are pooled, and count for less. Standing people are rare, as their feet have to meet level ground in the
mesh, and the ground mostly isn't reconstructed.

**Each climber's factor** (`climberscale.py`). On Dec 2, 2026, 24% of the 1,645 videos sizing current meshes had a
stated height and 9% a wingspan or ape index. A stated height helped less than expected: a video's estimate was a
median 6.3% from the rest of its mesh's with one, 7.9% without, and climbers in 8 or more meshes were each off by an
amount of their own, a robust sd of 7.4% between climbers without a stated height and 5.9% with. So what's
learned is a factor per climber, not a height: proportions, filming and the pose model as much as stature.

- *Who.* The climber the video or the admin page names, else its channel, as most channels are one climber's.
- *How.* For each mesh, each climber's estimate against the median of the rest of that mesh's (other climbers',
  standing people's, Mountain Project's...), the rest first corrected by their own climbers' factors, three
  passes. A climber's factor is the median of those over their other meshes, shrunk by n / (n + 4), only with 5
  or more, and only if those agree (an interquartile sd of 0.15 or less: one climber came out at 0.55-0.7 in seven
  meshes and 1.0 in four, which is the method failing, or two people, not a factor). At most 28% either way.
- *Never its own.* A mesh's videos never count toward the factor used on it, so a size isn't pulled toward itself.
- *When.* After every size found, and as the server starts, from the estimates kept in each `scale.json` (each
  video's value before kept as `raw_metres_per_unit`): no pose model or machine. Meshes with photos the apps took
  are left, as their phone's motion sizes them. `data/climber_factors.json` has each climber's.

| On Dec 2's 432 sized meshes (factors learned without the mesh they're used on) | Before | After |
|---|---|---|
| Videos of one rock by different climbers, median apart (279 meshes) | 13.0% | 12.1% |
| ... more than 25% apart | 23.3% | 21.9% |
| Pairs with a corrected climber (3,931), median apart; pairs closer after | 10.1% | 8.9%; 56% |
| Climbers with a factor; meshes whose size changed (median, worst) | | 42; 175 (2.1%, 11%) |

The gain is small because one video's own scatter (6-8%) is larger than any climber's offset. These are all
relative: nothing yet sizes rocks with videos independently (the 13 meshes sized by the apps' motion have none),
so a bias common to every climber isn't corrected.

**Wingspan.** With both hands on holds, both are points on the mesh, with no depth to guess. The way from
one hand through the shoulders to the other, with the shoulders 25 cm in front of the rock behind them, is
at most the climber's reach from palm to palm, 0.89 of their wingspan, and equals it with straight arms,
in any direction and around the rock, not through it. In single placed photos it came out 21% below
limbs, scattered by 30%: a hand that only looks to be on a hold casts its ray past it. The beta search's
contacts (a hand still for a second) say which are on holds, so it now keeps each frame's climber
(`beta_poses.json`), and the size job records this from them as a check, not yet used. Running beta again
to test it was blocked: YouTube refused hal's downloads that evening ("confirm you're not a bot").

The one video whose skeletons were kept before then (JBMFP's, 9 frames with both hands on holds and
both arms straight) put the rock at 0.59 of the size from limbs, where that mesh's three videos' limbs
agree within 7%. One video can't say whether that's the method or that climber, so it stays a check. A
mesh is now sized again whenever its beta finishes with skeletons, and `python3 cli.py span-check`
compares every video's span with the limbs, so *Find beta in all* will test it once YouTube allows.

By Dec 2, 2026, 873 videos had a span check, and they put rocks at a median 0.63 of their size, scattered by
about 33%. Frame by frame (5 meshes, 2,269 frames with both hands on holds and elbows straight), the typical
span was right: 1.66 m, against 1.50 for a 176 cm wingspan. The tail was not: a tenth were over 5 m, with
hand-to-shoulder lengths up to 2 m or more. Those were shoulders whose ray went past the rock's edge, or
through a gap, to rock or ground metres behind, and the 0.9 quantile, meant to find the arms' full reach, took
them. So now:

- A shoulder's ray has to meet rock within 15% of its hand's hold's distance (`SPAN_AGREE`), or the frame is
  left out. That drops about a quarter of the frames.
- A video's span is its median (`SPAN_Q` 0.5).
- The shoulders between the arms are the pose model's, so they're 0.154 of the wingspan (what's left after
  both arms), not 0.12. That made spans 4% long.
- Both shoulders are put where the frame shows them, at one depth: the hands' less 25 cm. Each put where its own
  ray met the rock, they came out 0.32 m apart against 0.27 expected (19% long), as two points' errors add to the
  short way between them; at one depth, 0.266. That was most of what was left (fingers curled on holds can't
  be: the span is from palm points, not fingertips, and curling would shorten it).

| Span against the mesh's size (videos with 5 or more frames) | Before | After |
|---|---|---|
| The 5 meshes looked into (104 and 85 videos) | median 0.75, sd 0.39, 37% within 25% | 1.02, 0.12, 86% |
| 8 other meshes, held out (24 and 17 videos) | 0.62, 0.57, 25% | 0.96, 0.09, 100% |
| Against the same video's limbs: looked into, held out | 0.69, 0.58 | 0.95 (sd 0.09), 0.98 (0.15) |

Where the rock bulges, or the climber hangs, a straight-armed reach still goes hand, shoulder, shoulder,
hand, around the rock and not through it, so the rock's shape doesn't shorten it. Arms bent toward the camera,
which look straight, would: the arms come out 6% short of their share (0.61 m against 0.64), while the span
as a whole is within 2-5% of the limbs'. It stays a check for now, though its sd per video (0.09-0.15) is near
the limbs', and its errors are its own: no depth to guess, and arms and hands rather than every limb. The checks in `scale.json` are from before until a mesh
is sized again.

**Mountain Project's height.** 1,379 of 1,808 boulder pages give one ("Boulder, 15 ft (5 m)"), mostly
round numbers: 10, 12, 15 and 20 ft account for 63%. Text gave it for only 16 more. Against the rock's
height within one and a half times the spread of where the placed photos' centres land, MP's scale is 4%
from people's on the median mesh, within 25% for 48% of them and 50% for 70%. Against the whole mesh,
often taking in a hillside, 34% and 62%. Some of that is the mesh: the rock near the photos is often
taller than the problem. So it's a fallback, weighted as a log sd of 0.33 against a video's 0.12.

**Objects of known size.** torchvision's COCO Faster R-CNN, without training, found 153 bottles in 52
meshes. Crash pads came out as suitcases and books, and climbing shoes as skateboards. CLIP (ViT-B/32) labelled 16 as Nalgenes,
mostly shoes, cans and other bottles, as most were 12-30 pixels wide in video frames. The likeliest
Nalgene, a narrow-mouth one in two frames of Fishbait, stands on ground that isn't in the mesh, and the
camera barely moved (0.1 degrees between the two frames' rays), so it can't be triangulated either. On
a level plane at the ground's height, bottles came out 33-134 cm tall. Crash pads vary too much (91 by
122 cm to 153 by 121 cm) to help unless their model is known, though many show their maker in large
letters (Mad Rock, Evolv, Organic in a sample of 10), which reading text could narrow down. Reverse image search would need a paid API
(Google Cloud Vision's web detection); a table of known sizes with CLIP picking among them is the offline
equivalent. `scale.KNOWN` and `measure_upright()` are there for one: a 32 oz Nalgene put at the foot of the
rock in your own photos, on ground that gets reconstructed, would be measured to about the box's pixel.

So a project of your own can say what its photos show (`known_object.json`: a Nalgene from `scale.KNOWN`, or a
bottle's height). Sizing then runs the detector on its placed photos at 1600-2400 px rather than its default
800-1333, as a bottle is a small part of a photo of a boulder, keeps the bottles whose base lands on ground
in the mesh and whose width for their height is within 1.6 times the real one's, and drops measurements 1.5
times off their median (another bottle). What's left is one estimate, at a log sd of 0.1: tighter than a
video's climber, as nothing about the object is guessed, but not as tight as the pixel, as the base point
and the vertical plane through it come from the mesh. It hasn't been tried on a real Nalgene photo set yet.

Reading crash pads' makers was tried on the 486 boxes at least 120 px wide that the detector called
suitcases or books (RapidOCR, on the GPU, 3.5 minutes): 130 had any text, but only 17 (in 10 meshes)
named a maker even loosely ("ROCK" for Mad Rock, "Black Diamono"), and a maker's pads still range from
about 100 to 160 cm long. So it isn't used.

Casting a ray at a million triangles took 120-190 ms. Each placed photo's camera now projects every
triangle's bounding sphere once (0.1-0.5 s) and files it by where it lands, so a ray takes 10-15 ms; the
beta search uses the same.

## Running climbs side by side, and elsewhere (`backend/compute.py`)

Until Nov 3 one worker thread did everything, one climb at a time, so a second area waited for the
first. Workers are now threads with their own job control, each claiming an area's next climb under a
lock: from the area fewest other workers are on. Until Nov 24 that was never a climb on a boulder another worker was
on, so four workers harvested four boulders at once and each boulder's mesh waited for the slowest of them.

**Funnelled since Nov 24 (the user's ask):** a worker takes first a climb on a boulder (meshed whole) another worker
is on, so a boulder's climbs are harvested side by side and its mesh starts sooner, and only then begins the next.
Each climb's off-topic filter matches its web photos against the page photos and video frames its boulder-mates'
finished harvests took (`boulder_projects()`, `anchors_of()`). One at a time, each was judged against those ahead of
it in the area's order; side by side, that's kept by `FilterTurns`: a harvest's filter waits until every harvest
of its boulder ahead of it has been recorded, and its anchors are read only then (`anchors_from` given as a callable),
so the filter's verdicts, and which photos a mesh is made from, are as before. A filter waits at most an hour
(`TURN_WAIT`), then goes on with what's finished, saying so. Groups and unknown lowest areas aren't funnelled: their
climbs are meshed each on its own, and pooled by their photos. Of the 2,159 harvests areas had made by Nov 24, 80%
were of boulders meshed whole with 2 or more climbs harvested, 11% of such boulders with one, 8% of groups or unknown
areas; by the harvest time recorded (969 of them), 72%, 3% and 25%. Running two locally isn't measured. The heavy steps
(matching, bundle adjustment, densifying, texturing) already use every core, so it mostly helps by
overlapping one climb's downloads and Mountain Project's 60 s crawl delay with another's reconstruction.
That might be 1.2-1.6x, at the cost of memory (CPU matching of 30 photos peaked at 22 GB) and being a
heavier neighbour on a shared machine.

A remote worker sends only the reconstruction: a climb's photos and masks, typically 50-300 MB, out over
SSH, and the mesh, its cameras and new masks, 20-60 MB, back. The rest stays here. A new EC2 instance
takes a minute or two to boot, and another minute or so to pull the 2 GB image, so machines are kept
while there's work and ended when idle. A GPU only speeds up matching: with the internet-photo
settings, feature extraction has no GPU version in COLMAP, and the mapper, OpenMVS's densifying (built
without CUDA here) and texturing all run on the CPU. So a node with few cores is slower per climb than
this 48-core machine, and the gain is in doing several at once. Hence `g4dn.2xlarge` (8 cores) rather
than the 4-core `g4dn.xlarge`. Building OpenMVS with CUDA for nodes would speed densifying up.

**Machines that connect here for work** (`backend/pullwork.py`). SSH needs the server to reach the machine, and the
machine that meshes best, hal, is behind a lab's firewall, with the public server outside it. So such a machine runs a
script that asks the server for work instead, over HTTPS, through Cloudflare and Caddy like any visitor: nothing is
opened into its network. It sends the same things SSH does, in the same image: a climb's photos and masks (a tar,
fetched in parts) and the mesh, cameras and masks back (sent in parts, under Cloudflare's 100 MB a request), with the
job's log every 5 s, which is also how the server knows it's still there. A machine quiet for 15 minutes is taken as
lost and the climb waits, as for a lost SSH machine; a climb stopped on the server is gone the next time the machine
reports, and its container is ended. Meshing jobs outlast a restart of the server: each is kept in the machines'
database with the `MESH_RULES` and inputs fingerprint (meshinputs.py) it was handed out under, and reloaded unclaimed.
The machine on it carries on, keeping its log while the server is away (script 15 on; older ones retry for about 11
minutes) and sending it and the mesh once it's back, and what comes while nothing waits is kept. The climb carries on
after the restart as before, and when it comes to meshing, it takes up the kept job if the rules and the fingerprint
it would be meshed under now are the same; otherwise the job is dropped (its machine hears it's gone) and a new one made.
"The same pipeline" is only those two: a new build in another image, with the same rules and inputs, still takes up a
job running in the old one. A kept job waiting for a machine isn't given out until its climb takes it up, and one no
climb takes up in 24 hours goes. Filtering, beta and size jobs are kept only in memory, as before: a restart ends them,
and they run again as their callers ask again (a harvest's filtering, beta's and size's queues). The script runs jobs as its own user, so their files are its to delete, with no
capabilities, and only the server's image (`--image-prefix` makes sure of that); the server only ever names an image,
never a command. For the same reason, when the admin page asks a machine for diagnostics (script 20 on: Nov 15, after
a new machine, blackbox, was given a job too big for its GPU, and nothing showed how far its first image pull had got), the
machine sends a fixed set its script decides: what it's doing and for how long, nvidia-smi's view, Docker's containers
and images, room, memory, its own last lines of log and its service's journal. A request names nothing to run, so a
taken-over server learns no more than that, and `--no-diagnostics` refuses even that. What nvidia-smi says of a GPU
goes with every ask from the start, so a card it reads wrongly shows on the admin page before any job is given out. Machines' tokens are kept as they are, not only hashed as volunteers' are, so that the admin page can
show a machine's command again: they're few, and the database is readable only by the server's user, though its
nightly backup holds them too. With *Reconstructions at once on this server* at 0, a server that's too small to mesh (the public one:
2 cores, 4 GB) harvests and keeps everything, and every mesh is made elsewhere. So is what's heavy after meshing: finding
beta (a pose model on 300 frames a video) and a mesh's size (the same model on its photos, and a detector for bottles),
which the same machines run as remote_job.py's other jobs, from the mesh's own files (not its textures), the photos
placed in it and their masks, and for beta the mesh's videos from the cache, cut to the first 300 s, the most it
looks at, without re-encoding: the job's YouTube is set to never ask YouTube, so a video that isn't there fails it
rather than having hal ask for it. What they make comes back by name (beta.json, beta_poses.json, beta_<tag>.jpg;
scale.json, poses.json, scale_people.json, objects.json), and nothing else.

What's specific to a provider is only starting and ending machines, so the rest works with any machine
with Docker that SSH reaches. Adding GCP would be another class like `AWSProvider`.

**EC2 machines that connect here** (`backend/ec2fleet.py`). The server takes machines from one provider at a time, and
the machines that connect here (atlas, hal) are the main ones, so EC2 joins them as more of the same, not as a
provider: an instance runs the worker script with a token of its own, made approved, and asks for work like the rest.
They're started and ended by hand on the admin page (the user's choice, Nov 18), not on a backlog. Ending one once its
climb is done gives it no new climb meanwhile (the board's `parked`, kept over a restart), and the server ends it
within a minute of its climb ending. Their tag isn't the "aws" provider's, which ends its own instances left from
before a restart. Nothing reaches into them, so they need no security group of their own; the metadata service is
closed to their jobs' containers (one hop), as the user data holds the token. Each start downloads the 18 GB image.
Their spending comes out of a balance the user tops up (Nov 18), kept here rather than by AWS: AWS's billing runs hours
behind, so a limit there overshoots. Each minute each running instance is charged its rate since the last charge (its
price, plus its disk and public IPv4 address at us-east-1's prices), so a change of spot price applies from when it was
seen. At none, machines finish their climbs (an hour of a climb is cheaper than meshing it again) up to $2 over.

**vast.ai machines that connect here** (`backend/vastfleet.py`) are EC2's (`ec2fleet.Fleet`: balance, ending, parking)
with vast.ai's renting, with a balance of their own (the user, Dec 1). A vast.ai instance is a Docker container with no
Docker inside (only its beta VMs have that: consumer GPUs only, slow to start, more failed launches), so the instance
runs the GPU image itself and the worker script runs jobs as processes in it (`--in-image`). An instance's image is
fixed when it's rented, so the board gives such a machine only jobs made for its image, and a deploy of a new image
ends them once their climb is done. Community hosts take everything, private uploads included (the user, Dec 1),
though their owners can read what jobs send. Offers taken meanwhile are common, so the next few are tried.

## Jobs on a Mac, without Docker (`backend/native.py`, the worker script's `--native`; Dec 9, 2026)

Docker on a Mac runs Linux in a virtual machine that no Metal reaches, so a Mac lent through Docker works as a CPU-only
ARM machine. Run as plain processes, jobs get the Mac's GPU where the tools can use one, which today is OpenMVS's depth
maps: the develop branch we build (8dad1e7) carries a Metal PatchMatch beside its CUDA one, picked with
`--gpu-device` (`pipeline.mvs_metal()`, and `MVS_METAL=0` for the CPU). COLMAP's features and matching have no Metal
path and run on the CPU; the mapper, meshing and texturing are CPU code everywhere.

What a job needs splits in two, by how often it changes:

- **The tools** (COLMAP, pycolmap, OpenMVS, Python and its packages, node, Chromium, ffmpeg) change rarely and take
  an hour or two to build. `deploy/macos/build-tools.sh` builds them into one folder that works wherever it's put
  (libraries gathered beside the binaries, signed ad hoc), with a `tools.json` saying its version and where each tool
  is. `verify_tools.py` checks the folder from what was built (each tool starts, is the patched one, has OpenMP,
  Metal, a sparse solver; nothing loads from outside), and the workflow checks the packed copy again elsewhere and
  makes a real mesh with it. `MAC_TOOLS` names the version; a Mac fetches the one the server's build needs before it's
  given a job.
- **The jobs' code** (`backend/`) changes with every deploy. The server packs its own (`pullwork.pack_code()`, the
  same bytes for the same code, named by their SHA-256) and a Mac fetches that with a job whose code it hasn't, so a
  Mac's code is always the server's, with no image to pull. It's given only jobs made under the server's current
  build.

Trust is as for the script itself, which already replaces itself with the server's newer one: the server's owner
decides what runs. What's lost is the container between a job and the account's files. In its place each job runs
under a Seatbelt profile (`sandbox-exec`, the script's `fence_profile()`): everything allowed, then writes denied
but under the job's folder, the models' cache and macOS's per-user temporary folders, reads denied under `/Users` and
`/Volumes` but of those and the tools and code, signals to other programs and Apple events denied. The job gets a
home and temporary folder of its own (as a container's `HOME=/tmp`), so the script's token isn't readable either.
Starting from "allow" keeps Metal, Chromium and OpenMP's shared memory working without a Mac to find each service
they need, at the price of not being a boundary against code that sets out to cross it (it can still ask other
services of the account's to act); a profile that starts from "deny" is the stronger form, to write with a Mac in
hand. The workflow checks that the fence keeps a file of the account's from being read, listed or written, and runs
the tools' checks and a mesh inside it.

Not on a Mac: splats (gsplat is CUDA's), bodies (SAM 3D Body refuses without CUDA: its code names CUDA outright, and
on a CPU a frame took 82 s against a GPU's 0.8 s, `experiments/samspeed`), VGGT's rescue of photos COLMAP can't place
(it refuses too), and a board's holds in full detail.

## Scenes around meshes (`backend/splat.py`)

The viewer's *Scene* background is a sky over ground the colour of the rock's foot (the mean colour of its lowest 6% by
height, from its vertex colours or texture), with a soft shadow under it and a little fog, all drawn in the browser. A
Gaussian splat of what the photos saw around the rock can go in front of that sky and ground.

**Behind the mesh, and merged with the backdrop.** Blobs outside the rock's box still came between the view and the
mesh, and from further off a splat is shards. So the viewer (`splatBehind()`) draws it after the bowl and panorama and
before the mesh, without depth: the mesh is painted over it, and no blob is ever in front of the rock. Its shader is
changed so that blobs fade out from 0.45 of the way to the bowl's wall (most of Triceratops's are beyond it, on the
shell they started on, and hid the sharper panorama), in front of the rock's middle, and all of them as the view goes 3 to
6 rock radii off. Round the rock a clear space is kept (`viewer.splat_clear_ground`, 0.6 of its radius on the ground as
its fit had it, soft-edged), where the bowl's ground shows. Until Dec 6 it was 1.2 of the mesh's half-diagonal and the
wall's fade began at 0.45: the two overlapped and hid ~95% of the Crack's splat, the 3-12 m out its walk saw best. The
wall's fade now starts at 0.8 and never inside the clear space. A browser that can't have its shader changed shows no splat. Tried on one capture only.

The sharp panorama's lower edge, cut at 8 degrees below level, fades in from there up to 6 above, into the bowl's ground.

**Hidden on one mesh** (`scene_hidden.json`, `may_scene()`): the splat, or the panorama and bowl, aren't listed and their
files are refused. Who may: an editor; an account, where the mesh's project is its own, adds to no mesh, has joined no
other's photos and isn't a boulder's or a pool's. A later version of the mesh keeps it.

The splat is fitted with gsplat to the photos a reconstruction placed, from `cameras.json`, as COLMAP's own points
aren't kept: it starts from the mesh's vertices and a shell of points around the scene. People masks keep passers-by out,
and each photo gets a colour correction of its own while fitting, for the light it was taken in. A random background
each step keeps blobs only where photos show something. Afterwards it drops blobs fewer than 3 photos saw, blobs inside
the rock's box (the mesh shows the rock, and blobs over it would hide it), blobs by the cameras, and big blobs near the
scene. Where those were, the plain sky and ground show.

**Smeared frames.** A walk's frame says how much the phone's turning smeared it (blur_px), and one over 8 px is never
held back to score the fit by. Behind a mesh it counts in the fit as much as a sharp one: counting it less, or leaving
it out, drew the frames held back worse on a sparse walk and no better on a dense one, as a blur of what nothing else
looked at is better than a hole (`experiments/scenery/README.md`; the smears were made ones, on frames left where the
phone's tracking had them). `splat.BLUR` has the settings, of which a job's task may change any (only those it names:
the rest stay as the fit has them); the admin page's *Splat fits* fits one capture again with others, and lists each
fit's score. The scenery alone has its own (`WALK_BLUR`, below), where real smears told otherwise.

**After a start, fits wait a minute for a machine, not half an hour** (`scenery_again_in()`). A machine with nothing
to do asks for work every few minutes at most, so none had asked 45 s after a start, when the fits it put back in the
queue were tried: each deploy left a Splat only waiting 30 minutes to be fitted again (Dec 23, 2026).

**The scenery alone** (the apps' owner-only *Splat only*: `splat.fit_walk()`, `backend/walksfm.py`). A walk with no rock
has nothing to place its frames but the phone's tracking, which has them centimetres and a degree or two off and knows
nothing of the lens's bend (15 px at a Pixel 6's edges). That's near enough for scenery far behind a rock, but a room's
walk fitted so was a smear (18 dB on its held-back frames, Dec 22, 2026). So its frames are first placed by their own
features, starting from the tracking: each is matched with those the tracking has near it, matched features are joined
into tracks, each track's point is triangulated from the places as they stand, and the places, the lens and the points
are adjusted together (COLMAP's bundle adjustment through pycolmap), over three rounds from loose to tight.
- **Why not COLMAP's own mappers:** they find the places from scratch. Its global mapper took 21 minutes for 1,000
  frames and put a seventh of them in the wrong place (a bare corridor, and two alike corners of the room); starting from
  the tracking takes about five, and a frame can't end up across the room from where the phone was.
- **Frames the tracking had elsewhere** (after it blinked, or drifted) agree with their neighbours, so nothing moves
  them: after the first round each frame is placed again from points that frames taken well before or after it see
  (PnP), and put there if that's elsewhere.
- **After the tracking blinks** its world may have jumped, so the frames from there on (a stretch) are tied to the rest
  by what they see, or left out. A stretch's frames are placed from the points of frames already tied; where they agree
  on one turn and shift the stretch is moved by it, counts as tied for the stretches after it, and a loose round more is
  run. A stretch sharing too little with the rest for that is left out, but for the frames that can be placed one by
  one. (The room below: its last 99 frames, after three blinks that moved the tracking 0.2 to 0.9 m, were close-ups in
  the next room sharing no point with the other 890. Left where the tracking had them, they drew a second copy of
  that room's end, offset, over the first.)
- **Still in the tracking's world:** after each round the places are moved as one back onto the tracked ones, so its
  scale, level and middle stay. COLMAP fixes its own scale by its first two frames, which a walk takes 3 cm apart.

It's then fitted as 3D Gaussian splatting usually is, which the fit behind a mesh isn't: at 1,600 px, from the points
the frames share, by colour and structure (SSIM), with gsplat's MCMC strategy up to a million blobs, and needles (blobs
over 6 times longer than wide) held back, as they fit one frame's edge and streak from anywhere else.

**The last three tenths of it are of what's kept alone** (`SETTLE`). That fit leans on a haze of faint blobs (seven in
ten of the room's were under 0.15 opaque), which it keeps moving about, and what's dropped from the file afterwards
(blobs under 3 frames saw, the faintest, specks alone in the air) was holding up what's left. So at seven tenths of the
steps those are dropped (`walk_keep()`), and the rest are fitted on with nothing moved about and nothing pressing their
opacity down: the file is what was fitted.

**What the haze had of the budget goes to where detail is missing** (`REFILL`). The settle keeps under half of the
million blobs, spread as a fit full of haze left them, and close up a tree's needles were soft. So over the next half
of the steps left, in four rounds, the blobs whose places on the frames the fit pulls at hardest (the summed size of
each pixel's pull, as AbsGS counts it) are split in two, at most four in ten of them a round, up to the million again:
3D Gaussian splatting's own densification, after MCMC's. The room's 69 held-back frames were drawn 0.5 dB better on
average with it than without (24.53 dB for 24.01, 52 of the 69 better, from the same placing: Dec 23, 2026), needles
and ornaments sharper close up, and the file kept 825,000 blobs for 396,000 (26 MB for 13). Settling at seven tenths,
for four fifths, gave the split blobs longer to be fitted (0.3 dB on average: 24.56 for 24.28); at six tenths, no
better (24.46). (The gain was first given here as 24.6 dB for 23.7, which were two fits' medians: see below for why
those aren't what to compare by.)
A phone's copy is the 600,000 most visible of them, for 400,000: what's split leaves holes where the rest were, and
400,000 of these drew the held-back frames at 22.4 dB, 600,000 at 24.0, as a phone's copy did before. (A copy fitted
on its own at that size would do better than a cut: not built.)
- **Tried and dropped:** a budget of two million (the fit became all haze, and 3 blobs were left at the settle;
  whatever the budget, 450,000 to 500,000 of the room's blobs are solid), and telling gsplat's MCMC to count blobs
  under 0.02 opaque as dead (it moved four in ten of them every hundred steps, and the fit's loss doubled).
- **Two million again, as it's fitted now** (the settle's cap, the splitting up to the budget: Dec 23, 2026). From one
  placing, scored by the same 69 held-back frames: 0.78 dB worse on average than a million's (se 0.13; worse on 52 of
  the 69), keeping 1.54 million blobs for 842,000 (49 MB for 27) and taking 33 minutes to fit for 23. The million is a
  budget of ours (`WALK_SPLATS`), not gsplat's, and it isn't what holds this room's splat back: more blobs than its
  frames pin down fit those frames and draw the ones held back worse. A walk of several rooms may want more; none
  that long has been captured.
- **If a fit does become all haze,** the settle drops at most three in four of its blobs as faint: the faintest.

**Its smeared frames count less** (`WALK_BLUR`): one smeared over 3 px is compared with what's drawn only as finely as
it shows, and is drawn less often, by the square of how smeared it is, down to a tenth as often as a sharp one. A third
of the room's frames were smeared, to 46 px (night-time shutter speeds, on the move). Its 69 held-back frames were drawn
0.22 dB better so on average (24.75 dB for 24.53), in each of two fits from the same placing, 40 and 44 of the 69
better; close-ups came a little crisper, with no more holes (blobs under 0.9 opaque: 13.6% for 14.2%). One capture
(Dec 23, 2026). Behind a mesh, above, counting them less drew it worse: those were made smears, on frames left where the
tracking had them.

Its quality is of the file's blobs as the viewer draws them from where each held-back frame was taken: 24 to 25 dB for
the room, whose first fit drew them at 18. The record has each frame's score, their median and their average
(`held_quality()`). The median says whether a splat is fit to show. Two fits are compared by the average over the
frames both were scored by: a frame's score moves 0.6 dB between two fits alike in everything, so that two such fits'
medians were 0.35 dB apart where their averages were the same to 0.01 (another pair: 0.04 and 0.04). The admin page's
*Splat fits* lists each fit so against the fit before it (`fits_apart()`).

**Seen from outside.** A room's splat is hidden by its own walls from anywhere the walk didn't go. So after the fit
each blob is checked against every frame for whether it was really seen (drawn, and not behind what the frame sees
there) and from where. A blob only ever seen from one side says so in the file (the lowest bits of its colour:
`splat.write()`), and the viewer's shader doesn't draw it from behind (`splatFacing()`): from outside, the near walls
and the ceiling are gone and the room is seen, as a doll's house. A flat blob faces along its own thin axis; another,
where it was seen from. The same pass drops blobs under 3 frames saw, and small ones alone in the air.

**And from outside the walk** there's more to leave out: what it glimpsed beyond the room (through a door or a window,
or in a mirror, as a lit room's windows are at night) and what only a few frames caught is a litter of dark smears
round the room. Those blobs (over 1.2 m, on the plan, from where any frame was taken, or seen by under a quarter of the
frames the median blob was) are marked in the file too (the next bit of opacity), and the viewer fades them out as the
view leaves the walk: by how far it is from the nearest frame's place, over 1.2 to 2.2 m (`OUTSIDE_M`). From within
the walk they're all drawn. Only where nine in ten of the blobs are within that 1.2 m, as a room's are: a walk outdoors
has no outskirts, and is drawn whole from anywhere.

**Loosely held blobs** are of the outskirts too (`splat.LOOSE`, `loosely_held()`). A blob the frames saw from a narrow
spread of places could be anywhere along those lines, and the fit makes such blobs big: from within the walk they fill
in a plain wall or a floor, and from outside they're the tan smears round the room and through it. How loosely a blob
is held is how much it would move for a pixel's error in a frame (`coverage()`: what a pixel spans at the nearest frame
that saw it, over the spread of the directions it was seen from): the room's blobs a median 0.12 cm, and those over 0.3
(and over 2.5 times the median, so that a walk of few frames keeps most of its blobs) are left out from outside. In the
room that's 9% of its blobs, seen from over a median 17 degrees for the rest's 42, and 48% of what's drawn: from above,
its furniture, rug and tree are left, with gaps where plain floor and wall were (Dec 23, 2026).
- **Tried and dropped:** leaving out blobs by their shape instead (needles 4 times as long as wide, anything over 15
  cm). From outside it changed little, and the needles that aren't loosely held are table edges and picture frames.
  And leaving the outskirts out from within the walk as well, now that there's a backdrop behind them: the wall
  behind the sofa went, with its picture, the curtain and half the sofa. From within, they are the room.

**Beyond the room, piece by piece.** What a walk glimpsed through a doorway is a room seen from one side, and what it
saw in a mirror is the room behind the wall: worth looking at from within the walk or a mess, and nothing measured
says which. Coverage doesn't: the room next door was seen by 22 frames over 7 degrees, the mirror's reflection by 14
over 6, the walk's own room by 57 over 39 (Dec 23, 2026), and a rule that hid the first hid the second. So the fit only
tells them apart, and the owner says:
- **The room** (`splat.room()`) is where blobs are well covered on the plan (their depth held to under half a
  centimetre a pixel: `coverage()`) and where frames were taken, with gaps of up to 1.2 m closed (doorways), what that
  encloses filled in, and the piece the walk is in kept. A blob's own coverage is no rule to hide it by from within the
  walk: that leaves ragged holes in plain walls, which few frames looked at.
- **The pieces** (`glimpsed()`) are what's beyond it, joined where blobs are within 0.25 m of each other. One whose
  blobs are mostly within 0.4 m of the room's edge is the room's own wall, where the edge fell short. All of them are
  outskirts (not drawn from outside the walk); those of 50 blobs and of 500 or 0.05% of what's drawn are numbered in
  the file, where a blob with no side would say its side (`write()`'s `piece`). The christmas room has two: the dining
  room through the doorway (34,000 blobs, 3.6% of what's drawn) and the hall mirror's reflection (900).
- **The owner's list** (*Beyond the room*, in the viewer, theirs alone) has each with *Look* (the view goes to the
  frame that saw the most of it, as they've no names) and *Hide*. Hidden is for everyone shown the splat, those given
  its link too, and kept by where the piece is (`scene_pieces_hidden.json`: the nearest piece within 1.5 m), as a fit
  made again numbers them afresh. The viewer leaves a hidden piece's blobs out; they stay in the file.
- **Tried and dropped:** showing what's beyond the room only from near where it was seen (within 14 to 24 degrees of
  the mean direction). It put grey holes in the room next door from 30 degrees off the doorway, where it read fine
  before, and changed the mirror little, which only reads right from in front either way.

**Within the room, by hand.** A smear across the ceiling, something hanging in the air, a wall nobody looked at: no
piece the fit can tell apart. So the owner rubs those out (*Erase*, beside the pieces, in the viewer's *Hide parts*).
- **A click** rubs out what's drawn within a ball round what's under the pointer: 3 cm to 2 m in radius by a slider,
  15 cm to start, up to 200 spots a splat. *Undo* shows the last again, *Restore all* everything. A spot is a place
  and a radius in the splat's own metres (`scene_erased.json`, `POST /api/meshes/<id>/erased` with the whole list), so
  it holds through fits made again, and it's for everyone shown the splat, those given its link too.
- **Where a click stops:** at the surface seen, as a double click finds it, or sooner at a blob that hides a fifth of
  what's behind by itself: what hangs in front of a wall is what's clicked at. The next click goes through what's gone.
- **Which blobs go:** every blob the ball comes within two of the blob's own widths of. By middles alone, as first
  built, a click on a cushion rubbed out 1 blob and nothing was seen to change: a plain surface is a dozen big flat
  blobs, middled anywhere. A blob goes whole or not at all, so where blobs are big the hole is ragged and a little
  wider than the ball (on the sofa, the middles of those taken were 7 cm outside a 10 cm ball at most).
- **How much a click changes.** A fitted surface is no shell but a stack of blobs of its colour, a cushion's 30 cm
  deep. A click takes a bite as deep as its ball, and what's behind may look the same, or be the blur drawn behind the
  blobs. Over 238 rays of the christmas room's views a 20 cm ball took 89% of what was drawn at the pixel clicked (the
  median; under a quarter of it on 2%), a 60 cm one all but 0.2%. Where the click stops changed that little.
- **In the viewer only.** Which blobs are rubbed out is reckoned in the page, once a change, from the library's own
  copy of the blobs, and given to the shader as a texture with a byte a blob (`erasedTex`): 200 spots cost a frame
  what one does. The blobs stay in the file, and anyone given the file has them.

**Flat blobs under the pointer.** One in nine of the christmas room's blobs is flat to a hundred millionth of a metre,
and they're the big ones its walls and cushions are made of. The page finds what's under the pointer by how near a ray
passes each blob's middle, in the blob's own widths (`splatUnder()`), and in a width that small that's the difference
of two numbers of seventeen figures: such a blob counted in full wherever the ray crossed its plane, or not at all.
- **What it cost:** double clicks and zooms to the pointer had landed on those since b34c4a9. Of 154 rays across eight
  views that land either way, 55 landed over 5 cm from where they do now, 54 of them in front of it (8 of the doorway
  view's 25 by over 30 cm).
- **Now** no width counts as under a tenth of a millimetre. Along a ray through the sofa the 15 blobs it counts are
  97% of what the renderer's own reckoning puts in that pixel (each blob flattened onto the screen), their weights
  within 0.04 of its.
- **Pale patches:** a ray also lands where it has passed half of what its blobs hide between them, down to a tenth
  hidden in all, not only where half is hidden outright. A floor seen from outside the walk, most of its blobs left
  out, is turned about and rubbed out like the rest: 176 of 200 rays land, 154 without that.

**Behind the blobs.** Where no frame looked there are no blobs: most of a room's ceiling (its 2.6 to 2.8 m held 4% of
what's drawn, in small well covered blobs: holes, not a layer of junk to cut off), patches of its walls. The page's
background showed through, white or dark. So a fit also draws all it has from a dozen of its frames' places spread
through the walk, every way at once, averages them and blurs that by 9 degrees (`backdrop()`, `scene-back.webp`, 12
KB), and the viewer draws it round the camera behind the blobs (`roomSky`), fading it out as the view leaves the walk,
where a room is looked at as a doll's house against the sky. From one place alone what stood by it (the tree) was a
dark shape that way from everywhere. With Background set to Solid it isn't drawn.

**Right by the view.** What's next to the view is a smear across it: a curtain it has backed into, a lampshade, a wall
it's turning through. So blobs fade out within a bubble round the view: from 35 cm to 15 where it's on the walk, whose
frames saw what was near them, widening to 80 cm to 30 as it leaves the walk (0.4 to 0.9 m from the nearest frame's
place), from where nobody saw what's near (`splat.NEAR`, `OFF_WALK`; the page's `NEAR_M`, `OFF_WALK_M`). The fit's
quality counts the bubble as the page draws it on the walk.
- **Tried and dropped (Dec 23, 2026):** leaving a one-sided blob out from further round (from over 90 or 60 degrees off
  where it was seen from, for 117), and a needle lying along where it was seen from, from anywhere else. Neither
  changed the streaks there are from where nobody stood (behind the room's tree), which are of blobs seen from all
  round and of floor nobody saw, and the tighter of them cost 0.2 dB on the held-back frames.

**Moving round it.** With no mesh to find a spot on, a double-click (and a scroll's zoom to the pointer) finds it among
the blobs themselves: the page fetches the file itself, once, hands it to the library that draws it and keeps it for
where the blobs are, and follows the pointer's ray through them, front to back, to where what's behind is half hidden
(`splatUnder()`), skipping those seen from behind and those of hidden pieces. Each blob is measured along its own
three axes: by one width for all three, most rays through a wall of flat blobs passed them all by, and of 45 double
clicks across the room 17 found a spot (all 45 since). A
double-click turns the view to the spot from where it is, to be turned about it from there: a mesh's view moves over
instead, by as far as the spot is from where it looked, which in a room put it in a wall or a curtain. The view
opens where the sharp frame that saw the most was, looking where it looked (the record's `view`), and *Walk through*
takes it along the whole walk, smoothed, at a walk's pace (`scene-cameras.json`: where each frame was): the splat is
sharpest from where it was seen, and whoever walked it could walk there.

**Fitted again,** a splat alone starts from where its fit before had its frames. The placing (the frames' places, the
lens and the points they share: `walksfm.save()`, 4 MB for the room's) comes back with the fit that made it, is kept in
the mesh's folder (`scene-placing.npz`, served to nobody) and goes with the next fit's job, which uses it where it's of
the very frames it's given, as they'd be placed now (`walksfm.load()`, `walksfm.VERSION`), and places them itself
where it isn't.
- **It goes under the job's `kept/`** (`splat.PLACING_SENT`). Sent by its name alone, the first fit given one died at
  once on every machine: their script lets a job's folder hold only what it lists (its `INPUTS`), and the tests' stand-in
  for a machine didn't ask. The board now refuses a job any file the script wouldn't take (`pullwork.JOB_HOLDS`, held to
  the script's list by a test), so the next one fails here, in a test, and not on the machines (Dec 23, 2026).
- **Why:** two placings of the room's walk had its frames a median 0.9 mm apart, one in twenty over a centimetre and
  one 41 cm, and each placed one frame the other didn't. Which frames are held back is counted through those placed
  (every 8th sharp one), so that one frame changed 26 of the 69, and the two fits, alike in everything else, drew the
  43 they shared 0.18 dB apart on average. A third placing against the first, both fitted without the blob splitting
  and scored by the same 69: 0.25 dB apart. From one placing, every frame held back is the same and so is where it was:
  two fits alike drew them the same to 0.04 dB on average, which is what lets a setting worth 0.2 show. Placing was
  also 23 of a fit's 57 minutes.
- **A placing is a matter of luck worth a quarter of a dB either way,** then, and the first one a capture gets is the
  one its fits keep. Not built: placing it more than once and keeping the best, or telling a good placing from a
  poorer one without fitting from both.
- **Which frames are held back** doesn't follow what a fit is asked about smeared frames either: only frames sharp as
  `WALK_BLUR` has it are, whatever the task says.
- **Placed again** when the admin page's *Splat fits* is asked to, once `walksfm.VERSION` is raised, or when the frames
  to fit aren't the same (a rule for leaving frames out changed).
- **Earlier, a figure of 0.9 dB** for what placing again did to the score was given here and to the user. It was the
  difference of two fits' medians (23.72 and 24.58 dB); over the same 69 frames their averages were 0.25 dB apart.

**Its steps, on its project's card.** A fit is half an hour to an hour with nothing to show for it till it's done, and
its card said "meshed; fitting the scenery", as a mesh's does of its backdrop. A splat alone's fit now has three steps
(`splat.walk_parts()`): its frames placed, read (the people in them found), and fitted. The machine says how far each
has got (`remote_job.py`'s `@@progress`: COLMAP's own counts of frames and pairs, the rounds of adjusting, then the
fit's steps), and the server keeps them with the project as a mesh's are (`tracker_for()`), so its card draws the same
bars and time left.
- **How long each takes** is told from earlier fits of about as many frames on that machine (`step_runs`, by the
  walk's frames: `steptimes.estimate()`), and until there are three of those from a guess by its frames
  (`splat.walk_guess()`: a second a frame to place, 0.12 to read, 0.06 a step to fit, as hal's shared GPU took).
- **A fit whose frames stay where the one before had them** doesn't run the first step: it's shown as not needed and
  left out of the count (`Tracker.skip()`).
- **Nothing on the page starts it** (its frames have all come from the phone, or the admin page asked), so a page left
  open wouldn't see it begin: while its projects show with nothing going, it asks how its splats alone stand every 10 s
  (the apps' `/api/capture/status`, a few bytes) and follows one once its fit has begun (`watchSplats()`).
- **The apps are told too** (`fit` in that status: percent, seconds left, the step), for "Its splat is being fitted
  now (43%, about 12 min left)".
- **A machine on an older image** prints one step, as before: the first two are then shown done at once.

**A long walk.** The apps took 1,000 frames at most by themselves (`SceneryWalk.MOST`), which a slow walk through two
rooms reached in twenty minutes; they now take 10,000, which is to say as many as are walked (over three hours'), the
number being there for a phone left taking them by mistake. What the server does with more:
- **Fitted for as long:** 30 steps a frame fitted, as before, now up to 90,000 (`WALK_STEPS`; 30,000 was all a
  1,000-frame walk could want). Placing and fitting should both grow about in step with the frames: 3,000 of them
  would be about 50 minutes to place and 80 to fit on hal's shared GPU, reckoned from the 1,000-frame walk's times
  (none longer has been fitted yet).
- **Its frames from a file:** as the fit reads them a frame is 5.8 MB, and 1,000 were held in memory, a third of a
  machine's 12 to 16 GB. Over 6,000 MB of them (`FRAMES_IN_MEMORY_MB`) are kept in a file in the job's folder and read
  from there as the fit asks (`np.memmap`; unlinked as soon as it's open, so it's gone with the process however that
  ends): 17 GB for 3,000 frames, and the fit fails saying so where the machine's disk hasn't that.
- **Behind a mesh** (and a splat alone whose frames can't be placed by their features) every frame is held in memory,
  2 MB each at that fit's size: of a walk's own frames 1,500 at most are read, spread evenly through it
  (`VIEWS_MOST`), which is more than any capture had.
- **Not changed:** the million blobs (above), and the size frames are fitted at (1,600 px of the phone's 1,920: at full
  size the room came out no better).

It also keeps the fit before (`splat_set_aside()`): its files, the placing among them, in the mesh's folder's
`splats-replaced/<when it was fitted>` for 30 days, served to nobody. A fit is most of an hour of a GPU, and one made
again may come out worse. Putting one back is by hand, its files moved over the mesh's own.

**Shared by its link,** if the site's owner says so (its card's *Share by link*, `set_by_link()`, `projects.by_link`):
a splat alone is otherwise the owner's alone, and a demo of one needs showing to people with no account.
- **What anyone given the link gets:** its row from the link's lookup (`by_link_row()`, in no list), so `/m/<id>`
  opens it and `/embed/m/<id>` shows it in another site's page, with *Walk through* in both; its splat, a phone's
  copy, its panorama and where its frames were (`SPLAT_ALONE_FILES`); its name in the page's title, which asks not to
  be indexed.
- **What they don't:** where it was captured (the row's lat and lng are blanked), its project, frames, record, placing
  and the fits set aside. It's in nobody's list, search, map or sitemap but the owner's: `withheld_projects()` has it
  as before, and only the lookup, those files and its files' tokens look at `by_link_meshes()`.
- **Its files go by a key, not by its id** (`splat_key()`, `?k=`, from the row): the viewer's loader can't say who
  asks, and a mesh's own files go to anyone with its id for that reason, which would leave a link once given out
  working for ever. The key is signed for the mesh and the mark of its sharing, which is new each time it's shared: so
  *Stop sharing by link* ends the addresses given out with it, and sharing again doesn't bring them back. They're
  kept by the browser that asked alone (`private`), not Cloudflare. What someone already fetched they have.
- **No picture** for the link's preview or the embed before it's pressed: a splat alone has none drawn, and a frame
  would be a photo of the place.

Tried on hal's 3090 with gsplat 1.5.3 (torch 2.4.1 with CUDA 12.4, Python 3.10, in a scratch environment) on Monkey Gone
to Heaven, whose 115 placed photos are the most of any mesh: 7,000 steps took 62 s, and kept 88,600 of 278,000 blobs
(2.8 MB). From the framing it shows trees and nearby rock in place, with smears where only a photo or two looked.

Most meshes are placed from far fewer photos: a median of 24, mostly frames of one or two videos. That's too few for
much of a splat, and the frames kept for the mesh are the sharpest, not the ones that best cover the surroundings. So
fitting is off until videos are kept again (the cache), when frames taken more densely for the splat could be placed
against the mesh's model. The image's torch is the CPU build, so fitting would also need a CUDA build of torch and
gsplat, or an image of its own. The viewer draws a splat with GaussianSplats3D, which sorts its blobs in a worker made
from a blob: URL, using WebAssembly; the page's policy allows both (`worker-src blob:`, `'wasm-unsafe-eval'`).

### A backdrop from the placed photos (`backend/bowl.py`)

Every mesh made from photos gets a backdrop from those photos alone, with no new placing or fitting: the ground it
stands on and what's round it, blurred. It's what the *Scene* background shows where there's no splat, and behind one
where there is.

**Why blurred.** Web photos look at the rock. What they show of its surroundings is slivers round each frame's edges,
in whatever light and season each was taken, with pads and people on the ground. A census of 47 videos found for the
hardest boulders (8.3 hours, Nov 28, 2026) found no shot made for scenery: none goes round a boulder, and the 1% that
is scenery alone is cutaways with no rock in view, which nothing ties to a mesh. Stitched sharp, the placed photos give
recognisable patches with seams between them and ghosts where they disagree; blurred by a few degrees, they give the
colours of the place, where they are.

**The bowl.** The picture is painted on a bowl in the mesh's frame: a flat ground at the rock's foot out to a wall
2.5 scene radii off, closed over above. Each point of it takes its colour from the photos that saw it, by where it
lands in each. Left out of a photo: what the mesh hides from it (its vertices, less the pieces cleanup hides), people
(the project's masks), its edges, and ground seen at under 10 degrees, where whatever stands on it would smear.
- A photo lit unlike the rest (by more than 0.6 to 1.7 times), or unlike the rest where they overlap (a title card,
  a shot at night), is left out, and the record says which and why.
- Where photos overlap, those near the median there are mixed by their weights: most from a photo's middle, and from
  photos that saw the spot from the side the bowl's middle does.
- Patches of ground far more colourful, lighter or darker than the ground mostly is are taken out: pads, mostly.
- What no photo saw is filled from what's round it near by, and further off from the average of what was seen on
  its side of the horizon.
- The ground is blurred over the ground itself (4% of the bowl's radius), and the whole by 2.5 degrees.

A lens's radial terms are only fitted over its photo. Far outside it they can bend a point back into the photo, which
painted each photo's outline across the bowl until `pixels()` refused points beyond the photo's corners.

**What's kept.** `scene-bowl.webp`, 768 by 384 (a few kilobytes): the bowl as seen from its middle, at the height the
photos were taken from, laid out as the panorama is. `bowl.json` says where the bowl is (centre, ground, radius, eye),
which photos were used and why the rest weren't, and how much of what's round the rock was seen. A mesh whose photos
show too little (fewer than 5 usable, or under 6% seen) gets `bowl.json` alone, saying so, and the plain ground and
sky; it isn't tried again until `bowl.VERSION` is raised.

**In the viewer.** The picture is drawn on the bowl's own shape, in the mesh's frame, so the ground stays under the
rock as the view moves, which a picture at infinity wouldn't. Each fragment takes the colour of the way it lies from
the bowl's eye. It's drawn over the plain sky and ground, before the panorama and the splat, without depth. A view
that would leave the bowl (zoomed far out) is kept inside: the bowl is drawn wider about the middle of its ground,
each fragment coloured as where it was. Photos seldom show what's overhead, and what the picture has there is often the
rock's colours, so it fades into the plain sky's from 15 to 40 degrees up (real treetops and overcast above that too).

**Black round the photos.** Some videos have bars above and below or either side, or a fisheye's black corners. Version
1 painted those as if they were there: Epitaph's ground, of which nothing straight down was seen, came out black
throughout, from its film's bars. `framed()` finds them in each photo.

**Where no photo looked.** Each latitude's average colour, as version 1 had it, was of a few scraps drawn all the way
round: stripes, with a scrap of shadow for all the ground. It's now one colour above the horizon and one below, the
average of all that was seen on each side, turning from one to the other about the horizon (`_rings()`). Every version
1 picture is made again for that; notes that a mesh can't have one are kept (`outdated()`).

**Where it's made.** About half a minute of one core and 700 MB, so not on a small server: when the server meshes
nothing itself it's a job for the machines that connect here (`remote_job.py --task bowl`, worker script 36, CPU only),
given the mesh's GLB, cameras and cleanup and the photos it placed with their masks. Each new mesh has one queued;
as the server starts, so does each current mesh without one whose photos are still here. Photos in the backup aren't
asked back for it. What a machine sends back is checked to be a WebP of the right shape and a record of this version
before it's kept. A mesh made again from another's cameras takes its backdrop over.

**Whose photos.** It's made from all of a mesh's photos, so it's shown only where the site shows all its textures.

Tried on five of the hardest boulders' meshes (Soudain Seul, The Process, Tsunami, The Dark Side, Muerte por Asfixia):
32% to 66% of what's round the rock was seen, 16 to 29 of 68 to 154 photos were left out, 10 to 44 s each.

### Splats of web photos, measured (Nov 29, 2026)

With the hardest boulders' meshes placing a hundred photos or more, splats of web photos were tried again, against the
backdrop above, on photos neither was made from ([experiments/scenery](experiments/scenery/README.md)):
- Beside the photos it was fitted to (every 8th held out), the splat is clearly better: a mean difference from the
  photo of 25 against the backdrop's 32, better in 76% of 33 photos.
- 20 to 45 degrees round the rock from the nearest photo used, it's no better: 48 against 46, better in 50% of 202.
- In the viewer, from the view a mesh opens in, it's shards and smears over the backdrop, crash pads among them.
- Frames taken more densely from the shots the placed frames are in can be placed (153 of 160 on Tsunami, in 5
  minutes, with `incremental.add()` and each matched only near it in time), and change nothing: they're from where the
  placed frames already were.

So fitting stays off for web photos. What would change it is views from other sides, or shape from elsewhere (the depth
guide below), not more frames from the same places.

### From the apps' own frames

Web photos look at the rock, so a capture can bring frames of what's around it, which needn't be exact but has to sit
where the rock does:
- **A walk round.** An optional step after the rock's photos: two laps two to three rock-widths out (4 to 25 m), the
  first facing away from the rock and the second facing it, frames taken by themselves every 30 cm or 8 degrees (or
  0.6 s while moving) (SceneryWalk in app/shared). A rock with no mesh is sized from its photos' depths (Orbit.rockM()),
  not taken as 2 m. A frame due waits for the phone's smear to drop under a bar that rises from the steadiness
  setting's to 8 px over a second, and the hint says when it's holding one back: a bar fixed at 1.5 px let 4 of 90
  walking moments through on the Crack (Dec 6), which got 131 frames over 115 m. They're the tracking camera's own frames (1920 by 1080 or 1440), as the splat is fitted at
  1000 pixels anyway, at JPEG quality 85: 200-600 of them, 50-100 MB, sent last.
- **The turn on the spot.** The capture's first step already turns the phone all the way round; a frame for each 15
  degrees of it (PanoTurn) makes a panorama of what's too far off for a splat to place (a walk of a few metres gives no
  parallax for mountains), at no cost in time.

**Where they go.** The frames are in the same tracking as the capture's own photos, so each spell of tracking is tied
to the mesh by those of its photos the mesh placed (frames.tie(): the turn from their rotations, scale and shift from
their positions), and its frames follow (splat.capture_task()). That's good to a few centimetres near where the photos
were and drifts by about 1% of the distance walked. Fitting then refines each frame's pose a little (a small turn and
shift of its own, learnt with the splat once it has some shape, kept small by a penalty), while the capture's own rock
photos stay as the mesh placed them, which holds the splat to the photogrammetry. The fit says how far frames had to
move (scene.json `refined`) and how well each kind of view is fitted (`residual`): a frame moved far, or fitted much
worse than the photos, didn't line up. Blobs start on the mesh and on the points the tracking found (also tied), so
they start on the ground and the trees rather than on a shell.

**What the fit spends itself on, and its score** (`FIT_VERSION` 2, Dec 6). The capture's frames get 70% of the steps
(drawn evenly, the Crack's 173 frames among 907 rock photos had 16%, and the rock's part of the splat is dropped
anyway). Every 8th walk frame is held back and scored once the splat's fitted (lined up on it first, as fitted frames
are): scene.json `quality.psnr`, in dB. A splat under the admin page's `viewer.splat_min_psnr` (20) isn't listed for
visitors; the owner's viewer can ask for it. A spell tied over 3% of the rock box's size off (rms) is left out, frames
and panorama both, unless every spell is: the Crack's first, drifted and jumped, put a ghost of the rock in its
panorama. The fit also records the rock's place on the ground (`rock`), which the viewer's clear space goes by.

**Only the capture's own.** The splat is fitted to the capture's frames and photos alone, all CC BY, so it's shown
whatever the site's texture setting (scene.json `sources: capture`); a splat fitted from web photos is still shown only
where all textures are.

**Where it runs.** On a machine with a GPU that connects to the server (remote_job.py --task splat, worker script 17),
after meshing (its job is after the backfill's), never on the server; gsplat is built into the machines' image against
its torch, in a stage with CUDA's compiler. A phone gets `scene-small.splat`, the 150,000 most visible blobs; the
panorama (`scene-pano.webp`, equirectangular in the mesh's frame, transparent where nothing was seen) is drawn behind
the splat, over the drawn sky and ground.

**Seams in the panorama.** A capture may turn on two spots metres apart (The Crack's, either side of the rock), each
leaving out the rock as it saw it, so one turn hands over to the other at the rock's outline: things near by don't
line up there, and frames a minute apart differ in light. Stitched by weights alone that was hard vertical lines. Since
Dec 5 (`PANO_VERSION` 2) each frame counts less over 6 degrees towards the rock's outline, frames' brightness is evened
out where they overlap (gain compensation), and they're blended by levels of detail (multiband): colour changes slowly
across a seam, fine detail comes from one frame, so nothing ghosts. Captures with older panoramas are fitted again at
the server's start (`pano_outdated()`). What it can't fix is the parallax itself: a boulder 5 m off sits in different
directions from the two spots, so detail may still not continue across the seam.

Since Dec 6 (`PANO_VERSION` 3) the rock a frame leaves out is its mesh's own outline from where the frame was taken (the
mesh's points in the rock's box, by direction), not rays through the box: both of the Crack's turns stood inside the
box's corners, so every frame of them was left out but those of a badly tied spell, whose ghost of the rock that was.

### The ground by a capture's mesh (`backend/ground.py`)

A capture's photos often show only part of a rock, so its mesh ends above the ground, and the person for scale, stood at
the mesh's foot, floated (0.7 m up on Triceratops, whose mesh is 0.9 m of a bigger rock). The phone's tracking found the
ground as it went, in metres. Of its points within 1 m of the mesh, `ground.py` takes the broadest low plane at most 10
degrees from level, where it has 1.5 times the cells of the levels just above, hardly anything below it, the phone
mostly 0.5 to 2.3 m over it, and the same height from each half of the points and from a wider ring.

Tried on the 12 captures with a mesh to read (Dec 1, 2026). On the six whose mesh reaches the floor it's within 4 cm of
the mesh's own foot, which it doesn't use. Four whose mesh ends above it have the gap: 0.71 m (Triceratops) and 0.93 to
1.43 m (three close-ups of holds). Two (Desk, Laundry Basket) have no plane that stands out (ratios 1.05 and 0.26), and
keep the mesh's foot. Triceratops is the weakest found, at 1.78, so the least ratio, 1.5, is a guess between these.

The viewer stands the person on it (on the mesh's own ground where that agrees), and puts its plain ground and grid
there. The notes say "what's meshed" of a size where the mesh ends 0.3 m or more above it.

### Depth as a guide where few photos look (not built)

With few photos, a splat puts each blob at whatever depth reproduces the photos it was fitted to. Seen from anywhere
else, those blobs are the smears. Depth estimated from each photo could give those parts a shape to settle on. The
measurements behind this are in [experiments/depth](experiments/depth/README.md):
- MoGe-2's depth for a single photo is about 9% off the mesh's (AbsRel), and Depth Anything V2 Large's about 10%.
- VGGT's points, from all the photos together, are 0.4-1% of the rock's size off, and agree between photos.

None of them comes in the mesh's units. Each photo's depth would be fitted to the mesh where the mesh covers it (a
scale for MoGe-2; a scale and offset in inverse depth for Depth Anything), as those tests did. That fit can only be
trusted so far past the rock, which is one thing to measure. Ways it could help, cheapest first:

- **Starting points.** Points from each photo's fitted depth, outside what the mesh covers, would replace the shell. Each
  would be a pixel's worth, thinned, coloured from its pixel. Blobs would then start on the ground, trees and nearby
  rocks rather than on a sphere.
- **A depth loss.** gsplat renders each blob's expected depth along with its colour (`render_mode="RGB+ED"`). That depth
  would be compared with the photo's fitted depth where the mesh doesn't cover. The comparison would ignore any scale
  and offset left over per photo, using a correlation such as Pearson's (as FSGS, SparseGS and DNGaussian do). It would
  count less as the steps go on. Where the mesh covers, the mesh is better truth, and the rock's box is pruned anyway.
- **Sky.** MoGe-2's mask marks sky. No blobs would go there, and the dome would show through.
- **Floaters.** Blobs well in front of the fitted depth, in the photos that see them, would be dropped.
- **More frames.** VGGT can place frames the mesh's model never had, such as video frames taken densely for the splat
  (see above). Its weights are licensed for non-commercial use only.

**How to test it.** On the four climbs of `experiments/depth`, and on a few with typical coverage (20-30 placed
photos, from one or two videos):
- **Held-out photos.** Leave out every 8th placed photo. Also fit on test 2's poor subsets, scoring them on photos near
  them (within 30°) and beyond.
- **Variants.** As now (the mesh and a shell); with depth starting points; with the depth loss too; with floaters
  dropped; VGGT's points in place of MoGe-2's; sky masked or not. Each with 3 seeds, since densifying is random.
- **Scores on the held-out photos.** Compare the viewer's own picture (mesh, splat and sky together) with each photo,
  outside the rock (the mesh draws that) and away from people and sky, by PSNR, SSIM and LPIPS. Also compare the
  splat's rendered depth from those cameras with the full mesh's, where the mesh covers (AbsRel, as test 1). That
  catches blobs at the wrong depth that still colour the training views right.
- **Costs.** Blob count and file size, as phones download it, and fitting time.
- **By eye.** The viewer orbiting away from every photo, at a few angles per variant. The aim is a plausible backdrop,
  and no score tells a smear from something plausible.

A variant would become the default if it improves the held-out scores outside the rock on the typical climbs, without
making the well-covered ones worse, and looks better. All of this can run on frames already harvested, except the dense
frames, which need the video cache. It needs hal's GPU and two environments: gsplat's (torch 2.4.1, CUDA 12.4) and the
depth models' (`experiments/depth`, a newer torch). The depth maps would be written to files in one environment, then
fitted from in the other.

## Textures from only photos free to copy (`backend/retexture.py`)

Re-texturing with OpenMVS's TextureMesh from only the permitted photos, using the cameras kept in
`cameras.json`, failed on White Rastafarian with its 20 video frames standing in for permitted photos.
With seam levelling it crashed straight after assigning views. Without it, it ran for 15 minutes on 11
cores without finishing, probably packing the many small patches of a mesh mostly not seen. Importing a
camera-only model into OpenMVS also ran out of memory until it was given points, taken from the mesh.

So each vertex is coloured instead. It takes the median of its three best views (most squarely and
nearest, not blocked per a coarse depth buffer of the mesh's vertices, and not where a mask has a
person). That took 3 s for 457k vertices and keeps every face in order, so the mesh's cleanup still fits.
It's less sharp than a texture, and something in front of the rock in several frames of one video still
shows (a dark stripe on White Rastafarian's face), which a single best view showed much more strongly.

## A model's check of itself (`backend/modelcheck.py`)

A reconstruction can place every photo, with points a pixel off, and be wrong: the mapper benchmark
(`experiments/mapper`) met models 12 and 27 degrees from every other method's whose counts were like any right
model's. So each mesh's model is checked against its own photos before the mesh is made, and the result kept beside
the mesh as `check.json` and said in the job's log. It decides nothing yet: the mesh is made either way, and a check
that can't be made costs nothing but its line in the log.

What it measures, from the levelled model and COLMAP's database:

- **The points' reprojection errors**, mean and 90th percentile, as COLMAP has them. Over 2 px in the mean, or 3 at
  the 90th percentile, fails.
- **The cameras against their photos' pairwise geometry.** Before any model exists COLMAP verifies pairs of photos,
  and each pair's fundamental matrix says how one camera is turned from the other. For every such pair of placed
  photos (20 inliers or more, not one COLMAP called planar or panoramic, where that matrix means little), the angle
  between that turn, read through the model's lenses, and the turn the model has between the two. A median over 5
  degrees fails. This is the part that sees a wrong model, as it doesn't come from the model's own points.
- **Lenses that can't be real** (a focal length outside 0.3-6 of the picture's longer side, or a principal point over
  a quarter of it from the middle): over a fifth of them fails, where 10 or more photos are placed.
- Recorded only: how many pairs, their 90th percentile, cameras seeing under 15 of the model's points, photos
  placed, points and track length.

The thresholds are first guesses **from four boulders** (the benchmark's, 33 to 234 photos, each solved by the 3.9.1
baseline and up to seven other methods; 29 models on hal and atlas's own):

| | Points off, mean (90th), px | Cameras from their pairs, median |
|---|---|---|
| Models that methods agree on (31de, Drifter) | 0.66-1.08 (1.6-2.0) | 1.8-3.0 degrees |
| Every method's model of 9f3b, which no two methods agree on | 1.1-1.7 | 11-16 |
| Both baseline runs of 38f3 (which placed 111 and 181 photos) | 1.1 | 10-12 |
| Caspar's model of 31de, found wrong by its viewing rays | about 1 | 26.9 (the eight right ones: 2.0-2.9) |
| Models whose tracks had been merged at loose tolerances | 2.5-5.7 (3.1-15) | as their cameras were |

So on those it fails where runs don't repeat or a model was shown wrong, and passes the rest; lenses that can't be
real were 0-6% of a sound model's and up to 21% of the others'.

Its limits: it holds a model against its own photos, not against the truth. A model can pass and be wrong (a
mirrored or repeated structure the pairs themselves were fooled by), and one can fail where the pairs are the weak
part (few of them, or photos from one spot, whose fundamental matrices are poorly fixed). It leaves lens distortion
out. And four boulders is few: the thresholds should be looked at again once `check.json` exists for many meshes.

`of_mesh()` makes the same check later for any mesh that kept its reconstruction (`reconstruction.tar.gz` has the
model and the verified pairs). The incremental pipeline (`experiments/mapper/incr`) uses the same module, and there
it does decide: a model that fails is solved again from another start.

**Collapsed placings** (Nov 24, 2026). Swing Dance Boulder's Nov 23 model placed its two longest videos (72
cameras) shrunk to a speck with their points: each camera's points at under 1% of the model's usual depth, against
0.36 or more on Nov 20. Their links to the rest were a few hundred points through two Mountain Project photos, and
scaling a block's cameras and points together changes no turn and no reprojection, so the check passed it (98.7% of
its cameras agreeing). `collapsed()` finds such cameras: their points' median depth under 2% of the usual, the median
over the cameras, or where depths fall apart by over 50 times with a fifth of the cameras or more above the gap, the
median of those (a block may hold half the cameras; one photo from far off mustn't set the usual). Of 280 current
meshes on Nov 24, 9 had any, 4 had 10% or more.

What's done with them (the user's yes, Nov 24): the check fails a model with 3 or more ("collapsed"; fewer are said),
and the consistent-cameras step, after any mapper, drops them (`image_deleter`) and tries their photos again against
the rest of the model (`_place_rest()`), whose points are at their true depth. Only those it places whose turns agree
with the cameras kept stay (3 or more verified pairs with them, at a median within the check's 5 degrees); any
collapsing again are left out too (`mapper.json`'s `consistent.collapsed`, `placed_again`, `collapsed_again`). On
Swing Dance's Nov 23 model, run for real on hal: 32 of the 72 were placed again, 31 of those 14-130 degrees off
their pairs, so 80 cameras were kept, at 3.1 degrees and passing (47 s); placing the 32 back unjudged had failed the
check at 6.3. Judging GPU SIFT's placing against the CPU's leaves the
failure out, as either placing has them placed again, for far less than placing every photo again. Current meshes are
looked in once (`collapsed_existing_meshes()`, kept in `inputs.json`), and the admin page's *Place again the
collapsed* remakes those with any from scratch, with old meshes; a mesh made again from its cameras refuses them.

**Against the phone's tracking** (Nov 30, 2026). Photos the apps took also say where the phone's own tracking had it and
how it was turned, which owes nothing to their matches. `phonedata.tracked()` finds the most placed photos that agree
with it on one similarity, and says which others are over 0.15 m (or 5% of the others' spread) or 10 degrees off:
check.json's `phone`, in the log and in orange on the mesh's card. Over the twelve captures there
were, eight had none off. A gym hold's capture that failed as split had 5 of 13 off by 0.28-0.39 m and 30-41 degrees;
and three that passed had 1 to 3 (14-56 degrees): with few verified pairs, the check above has little to go by.

It decides three things (Dec 1). A gym's library and walls take nothing from a mesh with over a tenth of its photos off
(`gyms.untracked()`; not any, as tracking can jump: 3 of 65 in one capture). A model that fails only as split passes
where every photo is where it was tracked, no pair between its groups disagrees, and the groups share points
(`modelcheck.linked()`): tracking alone isn't enough, as a placing that started from it agrees with it anyway. And:

**Placing from the phone's positions** (`phoneplace.py`). Where the mapper left photos of a capture out, or placed some
where the tracking doesn't have them, the largest session's photos are placed where they were tracked, the verified
matches triangulated from there and everything refined, over VGGT's three rounds. Photos that end up off, see few points,
or share too few with the largest part are dropped. It's kept only where more photos agree with the tracking than the
mapper's, no fewer are placed (unless the mapper's has some off), and its cameras are no further from their pairs.

On hal, with and without it: the red hold went from 10 photos to 14, with its underside and the wall there, which a photo
from below shows and the mesh without it lacks; a small indoor capture from 8 to 11 (a box's side was the mesher's fill
before); two boulders from 21 to 26 and 51 to 55. Two green holds' stayed as they were: one's three other photos share no
point with the rest. Lined up by the cameras both place, the surfaces are 3 to 5 mm apart (median; 1 between two runs of the
red hold's photos); which is nearer the truth isn't known. The second boulder's mesh is no bigger for its four photos. Ten of
the red hold's were placed only once its photos weren't masked as people; a filter dropped for a whole capture wasn't needed.

**Lenses' middles held** (`pipeline._hold_lenses()`, Dec 14). Photos from the internet have each lens's principal point
refined, as a cropped photo's middle isn't its picture's. Where few photos are placed, or most pairs see only a flat face,
that's ill-posed: the middles wander and the whole model bends to match. [Boulder of the
Gods](https://boulderme.sh/m/08a364e046d3) was placed from 8 photos, half their pairs planar, with middles up to 280 px
off in a 960 px picture. Its near-vertical face came out a sheet tilted 24 degrees back, and its climbs got no lines.

So where over a fifth of a placing's lenses can't be real, however few photos it places (the check above judges lenses
only from 10), the photos are placed again from the same features and matches with every middle held. That's kept where
fewer of its lenses can't be real, it places 90% of the photos the other did or more, its check fails on nothing the
other's didn't (lenses aside), and, where both have 20 pairs or more, its cameras are within a degree of the other's
distance from their pairs (median). Said in mapper.json and pipeline.json (`lenses`). On Dec 13, 70 of 829 meshes had over a fifth such lenses:
28 of them with under 10 photos placed, which passed. Those made before this are the admin page's "lenses" tier.

Boulder of the Gods' photos placed again on hal: refined, 9 placed, 4 of them lenses that can't be real; held, 10 placed
and none. Its face, against the cameras' mean up, went from 28 degrees off vertical to 18 (59 in the live mesh's placing:
the mapper doesn't place the same twice).

Five more meshes' photos, Dec 14 (each from the photos it was made from, on hal, to levelling):

| Mesh | Live: placed, odd lenses | Refined again | Held | Kept |
|---|---|---|---|---|
| [bdfb68380e51](https://boulderme.sh/m/bdfb68380e51) | 8, 8 | 8, 4 odd; 37% agree as one group | 8, 0 odd; 88% agree | held |
| [cafcddb58b5c](https://boulderme.sh/m/cafcddb58b5c) | 19, 17 | 20, 17 odd; 1.6 degrees from pairs, 85% agree | 20, 0 odd; 1.5 degrees, 100% agree | held |
| [dcf082e5fb17](https://boulderme.sh/m/dcf082e5fb17) | 12, 8 | 13 of 56, 7 odd; 2 pairs, too few to judge | 19, 0 odd; 6.9 degrees, fails | refined |
| [f2953ac5ee23](https://boulderme.sh/m/f2953ac5ee23) | 33, 18 | 35, 21 odd; 1.8 degrees | 35, 2 odd; 33.6 degrees, fails | refined |
| [303446d186d1](https://boulderme.sh/m/303446d186d1) | 9, 9 | 10, none odd: not placed again | | refined |

The first rule (a check that passed, or failed for the other too) kept f2953ac5ee23's held placing, 33.6 degrees from
its pairs, as the refined one failed for its lenses alone: hence the pairs' comparison.

The tier's first run (Dec 14) queued 46 remakes: 29 meshes were replaced (10 by a held placing, 19 refined; a pool
replaces several), and 20 kept the mesh before over their remake (it placed fewer photos, or failed, or was hidden as
flat). Those would be queued again the same each time, so a mesh the tier has queued isn't offered again
(`lenses-tried.json`; Dec 14's in `backend/lenses_tried_before.json`). The survey's ~70 counted older versions (18)
and rests (6) too.

## Climbers' bodies (`backend/body.py`)

A see-through mannequin acting out a go on the rock, from beta's own 2D keypoints (RTMPose, two frames a second) with
SAM 3D Body (Meta, SAM License) on the same frames as a guide to what one camera can't say. Worked out in the mannequin
experiment (Dec 2-3, 2026, ten tries on the Dev tab, on Swing Dance's Sierra Blair and roof videos).

- **Each frame's own camera.** Rock pixels of the frame, not the climber's, through its homography into the placed photo
  it matched, cast onto the mesh; PnP from those, with the focal length that reprojects best (within 1-2 px). Rays cast
  from it, rather than through the homography, keep what's off the rock's plane (a heel hook round an arete) right.
- **The solve.** Each keypoint's depth along its ray, by least squares: bones at the lengths of a climber of the video's
  stature (scale.SEGMENTS's shares), scaled to the climber's size measured in the video (bones whose ends are on the rock
  while on holds); hands and feet beta has on holds on the rock; nothing inside it (points along every limb, the shoes,
  torso and head); hips and neck within 45 cm of it (1.1 m over a top); a body's joint limits (spine twist, hips, knees,
  feet, shoulders, head); limbs not through each other (60% of their radii may squash); a hidden keypoint behind what
  hides it; and little movement from the frame before. Past a limit, it's solved again from other starts (flat, the upper
  body further off, SAM's body, and a forearm bent backwards mirrored about its elbow) and the best kept.
- **SAM 3D Body**, given the box round the climber and the frame's focal length, only where its keypoints agree with
  RTMPose's (8% of the climber's size, at the median): its depths of each joint from the hips, its toes against its heel
  (which way a foot points), and which way each elbow bends (its olecranon and cubital fossa). Elbows bent backwards went
  from 34 of 155 to 16 of 136 (roof) and 23 of 140 to 12 of 134 (Sierra Blair).
- **Toes in the air.** A foot on a hold whose toe or heel point scores under 0.5 and whose ray passes more than 6 cm from
  the rock within 40 cm of the foot's other points is left free: tracker errors (toes on the calf) and points past a lip.
- **Hands.** SAM's hand on the solved wrist, turned as the camera saw it. A hand on a hold is then turned about the
  wrist and its fingers curled so the four fingertips touch the rock, within a wrist's limits and at a cost for moving
  its points across the picture (`HAND_SEEN_W`). Of 57 hands RTMPose's hand model was sure of (80 px or more, 10 goes,
  Dec 7), the hand shown agrees with it in 63%, its fingertips a median 1.1 cm off the rock; SAM's own hand agrees in
  88%. Until then the hand was carried by the turn taking SAM's forearm and elbow's inside onto the solved ones, which
  kept SAM's wrist angles but agreed with the hand model in 16%.
- **Feet.** Toe, heel (down), heel hook (heel on, ankle above the knee), toe hook (toes on, the top of the foot to the
  rock), flat; both toe hooks are a double toe hook, or a bat hang with no hand on.
- **Contacts beta missed.** Beta has a hand or foot on only where it found a hold, so bodies were solved with limbs
  off that were on. Two steps add them, to the solve only (beta's holds and the body's grips are as they were):
  `kept()` keeps a hand on its last hold while beta has no hand on any and the video shows it staying there; and
  `found()`, after the solve, asks the balance check (below) which frames can't stay on the holds they have, and puts
  on the limb that's seen staying where it is by the rock and brings the body into balance, and then the other hand
  beside any hand that's on, seen the same way. Those frames are then solved again (the others kept), and a body's
  frame lists what was `found`.

Tried and dropped: MediaPipe's 3D pose (it found the upside-down climber in 36 of 96 frames); SAM's 2D keypoints in
place of RTMPose's where they differ (each right about half the time); RTMPose-x (384x288) in place of beta's RTMPose-m,
alone or picked per limb by agreement with SAM (no clear gain: it fixed a wrist and some upside-down legs and broke a
hidden leg; Dec 3). What's still wrong is mostly limbs no 2D tracker sees.

**Which goes.** A climb's one go (a send, else the one that got furthest), made by itself at backfill priority after
its lines; every shown go only when asked (the admin page), after everything else. A go is keyed by its video, times,
the mesh's metres a unit and VERSION, so beta found again (its goes' times moving) or a new size makes it again, and
lines that stop showing a go let its body go. The GPU part (frames, cameras, SAM) runs for all of a job's goes in one
turn of the GPU, then the solves (about 8 CPU-seconds a frame) four at a time on the CPU.

**Made again without the GPU.** Beside each go's body is what its frames showed (`sam-<key>.json.gz`, about 300 KB):
each frame's SAM body and own camera, the costly part. A body made again for a change to what comes after them (the
solve, hands, feet, contacts, the climber's size) is made from that, on a machine but with no video sent and SAM not
loaded (`body.rebuild()`, a `seen` go of `make()`). The server asks for it so (`bodies_seen()`) where:

- beta's poses of the video are the ones the body was made from (`poses_hash()`), and
- the code that looked is as now's: a fingerprint of `observe()` and `Sam` (`codestamp.ALSO`'s "seen"), kept in the
  record and in the mesh's `body.json`.

Otherwise it's made with its video and SAM as before, as is one a machine couldn't make so (its `no_seen`): that isn't
a failure of the go. Run by the code that made them (95d65ea), it gave 4 of the server's bodies back to within 3 mm.

Every body was made again from Dec 8, 2026, at the owner's word (`codestamp.SAME`'s bodies emptied), for the hands as
the camera saw them, `kept()` and `found()`: 717 goes then, 106 of them with what their frames showed.

**SAM 3D Body's weights** are gated by Meta on Hugging Face (they screen who gets them, for trade controls), and the
licence allows passing them on with a copy of it. So they aren't in the public image: the server hands them, with the
licence, to approved machines only (pullwork.JOB_MODELS, the worker script's fetch_models()). Its code is in the image
at the commit the experiment used. It's CUDA-only (it calls .cuda() itself), so bodies are made only on machines with a
GPU.

### Contacts found by balance (`body.found()`)

Between a go's first and last contacts, a frame whose body can't stay on what it has on (over a quarter of its weight
unheld, `effort.forces()`) is holding something beta didn't find, or is moving. A limb is put on where all of these
hold:

- **Seen.** Its point in the frame (beta's: past the wrist along the forearm; the big toe, else the ankle) scores 0.3
  or more, and a hand isn't on its own body (`beta.on_body()`: hidden hands are drawn there).
- **By the rock.** Its ray passes within 10 cm of the mesh somewhere the limb can reach from the shoulder or hip as
  solved (1.1 of its length). The point of a ray's first hit is no use here: past a lip it's metres behind.
- **Still.** That place is within 10 cm of the limb's ray in the frame before or after, and the same back.
- **Needed.** With it on, the unheld weight falls by a tenth of the body's or more. Of several, one that leaves the
  body in balance, then one that's on at that place in a frame next to it.

A limb found either side of a frame or two in balance without it is on in those too. It isn't spread to every frame
it's seen still in: a foot hanging still in front of the rock passes the tests above, and only the body's need of it
says otherwise.

**The other hand** is on without being needed. One hand holds a hanging body, so the balance never asks for the
second hand of a hang on two (the owner, Dec 8, 2026: both should be on). Where a hand is on (beta's, kept, or found
as above), the other is on too if it's seen, by the rock and still, by the same three tests. An arm at rest isn't
taken for one: it hangs by the hip or is shaken, which `on_body()` and the stillness test leave out. Feet get nothing
like it (the foot hanging in front of the rock).

On 48 goes (5,619 frames between their contacts; bodies as the server has them, not solved again; Dec 7-8, 2026):

| | Before | With what's found |
|---|---|---|
| Frames out of balance | 1,328 (24%) | 1,015 (18%) |
| Frames with no hand on | 844 | 732 |
| Frames with both hands on | 1,943 | 2,138 |
| Frames with no foot on | 1,043 | 873 |

507 frames got a limb (239 a foot; 307 a hand, 147 of them as the other hand) in 247 stretches, in 44 of the goes. By
eye, on three frames each:

- **Needed limbs:** of 16 picked at random, 15 on the rock, 1 unclear. With the earlier way that spread a found limb
  to every frame it was seen still in, 1 of 24 was a foot hanging in front of the rock.
- **Other hands:** of 28 stretches, 21 on the rock, 7 unclear, none seen off it. The 10 with the wrist below its
  shoulder (mantles, low starts) were as good as the 18 above, so the hand's height isn't asked.

Of the 2,896 frames with one hand off while the other's on, the other hand is:

| | Frames |
|---|---|
| On its own body, or its wrist or elbow unsure (`on_body()`) | 1,459 |
| Not seen | 544 |
| Seen moving | 410 |
| Seen still, its ray not by the mesh | 336 |
| Seen still by the rock: put on | 147 |

What stays out of balance, by eye on some 70 limbs that would have put a frame in balance:

- **Moving** (jumps, falls, feet changing): rightly left. Of 8 seen moving, 2 or 3 were on.
- **On rock the mesh hasn't got**: the ground or a pad at a sit start, a top the photos didn't reach. 7 of 8 still limbs
  whose ray was over 20 cm from the mesh were on something. Nothing to pull them onto, so they're left.
- **Not seen**: behind the body or out of the frame. Left: where they are is a guess.

Bodies made again with what's found (13 goes, 1,255 frames between their contacts, 140 of them given a limb; Dec 7,
2026):

- **Balance:** frames out of balance 448 (36%) → 343 (27%). Of the 134 frames that needed their limb, 105 are in
  balance once solved again, and 24 of the other 29 are nearer it. One frame of the 140 is further from it.
- **On the rock:** a found limb's end (the wrist, the big toe) is a median 3.6 cm from the rock where it was 8.3 cm,
  and 10 cm where it was 30 cm at the 90th percentile; the nearest of a found foot's toes and heel, 1.6 cm (3 cm).
- **The body:** the hips moved a median 5 cm in those frames, over 20 cm in 15 of them and 51 cm at most. The frame
  that moved most (a joint by 1.5 m) had an arm metres off before, and hasn't after. Frames with nothing found aren't
  solved again, and are exactly as they were.
- **Time:** solving again and `found()` add 8% to the solve's.
- **The other hand** (the same goes, against bodies made with the needed limbs only): 50 hand frames more, in 7 of
  the goes. Their wrists are a median 4.4 cm from the rock where they were 9.8 cm (over 10 cm: 7, from 23), their hips
  moved a median 3 cm and 22 cm at most, and one frame is further from balance where 19 are nearer. The time's the
  same to within what the machine's other work changes it by (176 frames solved again, from 140).

A frame solved again starts from the frame before, as any does. From its own first fit came out no better (78 frames:
as many in balance, found feet further from the rock, a few not moved at all).

A frame solved again changes the start of the next one that's solved again, so a few frames whose contacts are the
same either way differ too (14 of 1,205 with the other hand; 11 by over 5 cm, none of those further from balance, and
2 by over 20 cm).

## Effort: balance, forces and muscles (`backend/effort.py`)

A check after the body's solve: whether each frame's pose can stay on the holds it
has, the rock's force at each, and how hard each group of muscles works to hold it. The viewer's *Muscles* draws it.

- **Still frames.** A go's frames are two a second, too few to tell how anything speeds up, so each is taken as
  standing still: fifteen stiff parts of usual weights (de Leva's shares), held only at the hands and feet on holds.
- **Contacts.** A hand may be pulled any way (a hold's shape isn't in the mesh: any may be a jug). A foot is pushed off
  the rock's face with friction, or held up by a foothold's top, and only a hooking foot is pulled. Nothing can be
  stood on under a roof.
- **The split.** With three or four contacts many splits of the forces balance the body. The one kept does the least
  work at the joints: each joint's torque against how strong it is, squared and added up, by bounded least squares.
- **Balance.** What no such forces hold up, in body weights, is the check. Over a quarter of the body's weight the
  frame can't stay on as it is: a contact is missing (a hand beta didn't find, a knee, the ground), or it's moving.
  Its muscles aren't told then.
- **Muscles.** Each joint's torque is shared among the muscles that turn it that way, as a share of what a trained
  adult's can do (rough middles of measured peaks, scaled by height; weight cancels).

On 4,006 frames of 45 goes (Dec 7, 2026), frames in balance by what beta has on holds (159 more had nothing on):

| Hands, feet on | Frames | In balance |
|---|---|---|
| 2, 2 | 855 | 98% |
| 2, 1 | 530 | 97% |
| 1, 2 | 667 | 92% |
| 1, 1 | 540 | 77% |
| 2, 0 | 417 | 77% |
| 0, 2 | 308 | 38% |
| 1, 0 | 295 | 31% |
| 0, 1 | 235 | 11% |

So the check agrees that most frames with no hand on can't be: a hand's missing there (see `body.kept()`, and
`body.found()` above, which uses this check to put some back).

**What to trust.** Which muscles work and which side, and one move against another. Not how near anyone is to their
limit: finger strength is most of climbing and depends on the hold's shape, which nothing here sees; muscles tensed
against each other don't show in a torque; and the joints are good to several centimetres. A body a few centimetres
from where it's solved could need forces of several body weights to balance exactly, so the split is allowed to leave
a little out of balance (`BAL_W`), while the check itself is strict (`BAL_SURE`).

**Where it's made.** On the server, a second or so a go on one core, when a viewer first asks for a go's (then the
rest of that mesh's goes), kept in the mesh's `effort/` folder and made again when the body is. Nothing of it goes to
the machines. The viewer's numbers aren't part of the body's fingerprint, but the balance check now is
(`points()`, `contacts()`, `forces()` and what they use, through `body.found()`): changing those remakes bodies.

**Not done.** Effort as a term in the
solve itself (only once the check has proved itself: it would pull poses toward easy ones wherever a contact's wrong).
Individual muscles (MyoFullBody) and learned contact forces (PACT, once its code is out) would replace the groups here.

## Threads and memory (`cores.cpu_budget()`, `extract_threads()`)

COLMAP and OpenMVS start a thread for each core they see, and in a container that's every core of the machine, even
where Docker gives it fewer (`--cpus` is a CPU quota). On hal-2 and hal-3 (6 of 48 cores) CPU SIFT ran 48 threads of
about 0.5 GB each and peaked at 24.5 GB, which set the machines' script's need for 24 GB free before a climb. Each
step now gets a thread a core it's given (`cpu_budget()`: its affinity, or the cgroup quota rounded up), and feature
extraction no more than the memory free can take at 0.6 GB each (`extract_threads()`). Tried on hal on 48 of Swing
Dance's photos under a 6-core quota (CPU SIFT, 2400 px, affine shapes, Nov 24): 48 threads took 96 s at 14.5 GB, 6
took 76 s at 3.3 GB, with the same 480,184 features. A photo's SIFT and an OpenMVS depth map are each one photo's,
so the threads change nothing of what's made. The script's need fell to 12 GB (the rest of a climb stayed under it in
all but 3 of 489), and a machine short of that for a climb takes filtering, beta and size jobs meanwhile.

Until Dec 3 that held only for feature extraction and OpenMVS: matching, the mappers, the rest step, the undistorter
and adding photos to a kept model still started a thread a core of the machine. In the two weeks to Dec 3, the
mapper took 5.5 s a photo on hal-2 and 8.1 on hal-3 (48 threads under a 6-core quota) against 3.2 on atlas and 1.6
on disco. Now `pipeline._run()` gives each COLMAP step that has a thread option `cpu_budget()` (`COLMAP_THREADS`), and
pycolmap's adding gets the same.

The steps that work through photos in Python did one photo at a time: finding people, moving their masks to the
undistorted photos, the sharper undistorted photos, and the text masks. Most of their time is reading and writing
images, which OpenCV and PIL do without holding Python's lock, so they now do several photos side by side
(`cores.each()`), on as many threads as the cores given, at most 8, and no more than the memory free can take.
Finding people also hands the GPU 8 photos of one size at a time, and holds torch's own threads on the CPU to the
cores given (it started one a core of the machine). What is made is the same, file for file. On 40 of a capture's
12 MP photos, on 8 of hal's cores while it was busy (Dec 3): finding people 87 s to 33 on the CPU and 84 to 28 on the
shared GPU, moving masks 8.9 to 4.1, text masks 15.8 to 10.7, and the sharper photos' check 14.0 to 2.7.

## Mesh files cut short (`pipeline.glb_problem()`)

The Chube's Nov 19 mesh (https://boulderme.sh/m/b8180e7d273e) was the first 10 MiB of its GLB, then the GLB's first 20
bytes again: 10,485,780 bytes where its header said 30,160,288. hal's /data filled while hal-2 meshed it (the worker
found 0.8 GB free 23 minutes later). TextureMesh writes through tinygltf's `std::ofstream`, whose errors OpenMVS
doesn't look at: the large write came back short at 10 MiB, and libstdc++, not counting its 20 buffered header bytes as
written, wrote them again as it closed. TextureMesh said it was saved, the machine sent it, and the server kept it as
current over the mesh before. Now the pipeline checks the GLB's layout after TextureMesh (`glb_problem()`: header
length against the file, the JSON chunk's bounds and closing brace, the BIN chunk's end) and fails the job
(`IncompleteOutput`, not taken as untextured), and the server checks again what any machine sends, keeping a cut-short
one in the project's `incomplete-mesh/` rather than as a mesh. Of 710 mesh files on Nov 24, it was the only one.

## Downloading ahead (`server.download_ahead()`)

Mountain Project asks crawlers for 60 s between requests, photos included (robots.txt `Crawl-delay`), and climbs
mesh at about 5 an hour, each needing 1.5 of its photos on average (Nov 24, over 2,011 areas' climbs): most of those
turns go unused while a harvest waits for its own, more so with a boulder's climbs harvested side by side. A thread
takes the turns nothing is waiting for (`_Http.slot_free()`: no request has reserved the host's next one): of each
running area's next `AHEAD_CLIMBS` climbs in its order, the page of one known only from the area's list (read and kept
as a harvest would, `read_ahead()`'s way), the photo pages its page doesn't link directly, and its photos, kept for good
in the HTTP cache as `download_all()` keeps them (`fetch_photo()`, shared with it). A photo's `_large_` size that isn't
there is asked for once and remembered (`_missing_mark()`), so neither the harvest nor this asks again. Nothing is
fetched that the climb's harvest wouldn't fetch, a request that fails isn't asked again ahead for a day (left to the
harvest), and nothing goes while the server is stopping, draining for a deploy, or out of room. A harvest that comes
just after a turn taken ahead waits for that one turn at most. Not asked of volunteers: spreading the requests over
their addresses would get round the site's limit rather than keep to it.

## Made again from its cameras (`server.run_kept()`, `pipeline._use_kept()`)

The user's rule (Nov 24, 2026): remake only the meshes a change would actually change, and only what it changes. A
change to the dense steps alone (OpenMVS's cropping) leaves the cameras as they were, and with them everything made
from them, so a mesh is made again from its kept reconstruction: the model goes into `work/sparse/0` with every step
up to levelling marked done, and the pipeline goes on from undistorting. Of the 236 meshes OpenMVS cropped, placing
was 49 of 66 tool-hours.

The new mesh is a new version (the one before stays an older one, and the guard on fewer faces applies), so that what
names faces by index (its cleanup, hidden pieces) starts afresh. What names only cameras and photos is carried over
(`carry_kept()`, `KEPT_CARRIED`): where its photos were placed, its down, check, models, what it left out and those
scenes' attempts (so nothing is queued to be meshed apart again), which way it faces with any edit by hand, its size
and its beta, its lining-up pack. Its reconstruction and features are hard links, as they're large and the same. Its
`inputs.json` is the one before's (the photos its cameras are of, not any its project gained since, which still count
as new photos), and its pipeline record keeps the one before's placing (version, COLMAP, features, mapper) with
`cameras_from`. Size and beta aren't found again. Where a machine on an older image placed the photos anyway, nothing
is carried.

The jobs are the projects' own (`type: from-cameras`, `low`), kept over a restart as any job is. `take_job()` takes
them only once no regular job and no area's climb is waiting, before low-priority areas' climbs and old meshes'
remakes. Without a machine, or with the reconstruction in the backup, a job waits in the queue.

## Why job logs aren't in the database

COLMAP prints tens of thousands of lines. `UPDATE projects SET log = log || ?` rewrites the whole
log for each one: on ZFS that managed 8,700 of a real job's 46,700 lines in 150 s and kept slowing
down, while appending to a file does all of them in about a second. This is the likely reason a
reconstruction once took 54 minutes through the app and 26 outside it (not re-measured).

## Exposure: one token, not accounts (`backend/server.py`)

For a public copy of the site, the question was what to put between visitors and the write endpoints: harvests and
areas make this server fetch from Mountain Project, YouTube and DuckDuckGo for hours under its own address and user
agent, start cloud machines that cost money, and delete work; and an uploaded mesh folder served from the site's own
origin could carry a page. The data itself is disposable, the domain's and address's standing aren't.

Viewers get no token: a view-only site's risks are bandwidth and the copyright of what it shows, which tokens don't
touch and the licence settings and a cache in front do. There's one editing token, for the owner, sent as a bearer
header, which a page on another site can't make a browser send, so it also ends cross-site request forgery; an open
(LAN) site gets an Origin check for that instead. Accounts would add who-did-what and per-person limits, which a demo
with one editor doesn't need, and would fix now what the site's users should be allowed to change, which isn't known.

The rest is the usual: the standard library's server has no limits, so a reverse proxy takes TLS, slow clients and
request sizes, and an edge cache takes rate limiting; files from `data/` are typed from a short list or sent as
downloads, and uploads keep only mesh files, so nothing stored can run on the site's origin; the page's inline scripts
are allowed by hash, computed from the file when it changes, so the policy needs no maintenance until a new CDN or
inline handler appears; and the fetcher refuses private addresses because its URLs come from search results, which
anyone can seed, and a cloud machine's metadata service hands out credentials to whoever asks from inside.

## Links to climbs, boulders and meshes (`backend/links.py`)

Planned and built on 2026-11-12. Before, a mesh's link was `/#mesh=<id>` (with `&climb=<id>` for a boulder's mesh seen
from one of its climbs): a fragment, which the browser never sends, so the server and Cloudflare saw only `/`, and the
page opened the mesh itself. Those links still open, and the address then changes to the new kind.

**Two kinds of link.** `/m/<mesh id>` is one exact mesh, for as long as it's stored: a rebuild keeps the old mesh,
marked `replaced_by`, and only deleting one by hand removes it. Opening a replaced one shows *Newest* over *Rate*, as
does an old one of either kind with a newer mesh to go to (`newerOf()`): for `old_data`, the newer mesh covering its
climbs; for one made under older rules, the mesh its first climb opens now, if that isn't old too. A
deleted mesh is kept in `meshes_gone`, with what replaced it, its climbs and its boulder, so its link opens what
replaced it, else its climb's newest mesh, else its boulder's meshes, with a note saying so. `/c/<climb>` and
`/b/<boulder>` follow what's newest: a climb's link opens what its *View* button does (its own mesh, else the boulder's
placing most of its photos, seen from it, else one an area linked it to); a boulder's opens its mesh.

**A boulder's meshes.** One Mountain Project boulder can have several current meshes: its own, from every climb's
photos; meshes of scenes that one left out (a side no photo joins, another rock under the same page, a video's walk-in),
made apart; and its climbs' own. With any made apart, the boulder's own counts as a group, not "the boulder". So a
boulder's link with more than one lists them to pick from, most of its climbs first: each with the climbs it's the home
of (the one placing most of their own photos, `boulder_homes()`) in bold, others it shows in grey, photos placed and
faces, and below, its climbs no mesh places, with "N photos of its own tried, none placed" where that's known. Lining
them up instead, as Nearby does, would often be 5-20 m off, as they share no coordinates. *Meshes (n)* over *Rate*
opens the same list from the view. Only lowest areas meshed as one boulder have such a link (`pools_whole()`); an area
of several rocks, whose climbs are pooled by their photos, has none, as its pools merge and split as photos match and
no name of Mountain Project's is theirs: a climb's link finds whichever pool it's in.

**Share** offers the climb's link (the climb it's shown for, else its only one), the boulder's, and the exact one; the
climb's is greyed, with why, when the mesh isn't shown for one. The cost of a link that follows is that whoever opens
it later may see another mesh than the one shared, even a worse one or one of part of a boulder; the exact link is
beside it for that. A phone gives the link to its share sheet, to pick the app (the Web Share API, which any site on
HTTPS has); a computer copies it, as people there expect, even where the browser has a share sheet. The address bar
shows the link that opens what's in view: the boulder's it came from, else its climb's if that opens this mesh now,
else the exact one.

**Names, not ids.** `/c/the-mandala`, not `/c/<id>/the-mandala`. A name looked up by searching would break when a
second climb took the same name; so each name is chosen once, when the climb or boulder is added, stored, and looked
up as it was stored, which makes it an id that reads well. The rules that keep it one:
- A name is never reused or given to anything else. A rename (Mountain Project's) gets a new name, and the old one
  stays as an alias that redirects (a 301 not kept by browsers, as a climb renamed back gets its old name again); a
  deleted climb's link says it's gone. A boulder is known by its Mountain Project area's number where its page is
  known, so a renamed area keeps its boulder's links.
- Names are given when the mesh list is asked for (at most every 30 s, or at once for a climb or boulder on a mesh
  without one), as the server starts, and when a link names no one yet, in the order climbs were added.
- The first climb with a name gets it plain; a later one gets its boulder's name added (`/c/the-mandala-<boulder>`),
  then its grade, then a number. A boulder whose name is taken gets its area's added.
- Who gets the plain name isn't swapped later, as that would move links already shared; the page for a name says when
  other climbs have the same one, and links to them.
- Accents are dropped ("é" to "e"); a name that leaves nothing, as one in Japanese, gets its boulder's name or a
  number.
- Names live in the database, so they go wherever it goes. boulderme.sh harvests by itself, so `deploy/ship.sh` sends
  it only the image; a machine whose database `ship.sh` replaces gets its names from the sender's.

How often names clash, in hal's copy of Nov 10: 156 of 1,808 climbs share a name with another; with the boulder's name
added, 22 still do, all several "Unnamed" climbs on one boulder (The Pig Sty, Iceberg 2, Tomb of Dracula), which the
grade or a number separates. 36 of 631 boulder names clash across areas (Dike Boulder, Warm-Up Boulder).

**Previews.** Apps that show a link's preview (WhatsApp, iMessage, Slack, Discord) never saw a fragment, so every
mesh's link previewed as the site. A path reaches the server, which puts the climb's or boulder's name, and where it
is, in the page's title and preview tags (`page_head()`), with the canonical address from `SITE_URL`; a link that
names no one is a 404, kept from search engines. A picture needs a thumbnail of each mesh, which nothing makes yet.

**Caching and speed.** On Nov 12 the page itself wasn't cached by Cloudflare (`cf-cache-status: DYNAMIC`, as it
doesn't keep HTML unless told) and went out uncompressed: 306 KB, 96 KB gzipped. Its `Cache-Control: no-transform`,
there so that Cloudflare doesn't add its analytics script, stops Caddy's compression too. Browsers revalidate it on
each visit, so a returning visitor gets a "not modified"; with a path per climb, each new link is a page the browser
hasn't got, and the whole of it comes again. So, with the links:
- The server splits `index.html` as it serves it (`page_parts()`), so that it stays one file to edit: its styles and
  module script go to `/static/app.<hash of each>.css` and `.js`, kept a year (`immutable`) by browsers and by
  Cloudflare, which keeps `.js` and `.css` by default; the page itself is what's left, 25 KB, 8 KB gzipped, against 306
  KB before. A link then costs a few KB from the server, and the rest comes once from Cloudflare's nearest copy, then
  the browser's own. An older page's file after a restart is a 404 that no one keeps; loading the page again fixes it.
- The page is gzipped by the app, as `no-transform` stops Caddy from doing it, and still keeps Cloudflare from changing
  it; its files are gzipped once, when they're made. Each page has an ETag, so a returning visitor's browser gets a "not
  modified" for one it has.
- `/api/` and `/meshes/`, and their caching, don't change.

**Embeds.** Built on 2026-11-27. `/embed/c/<climb>`, `/embed/b/<boulder>` and `/embed/m/<id>` are a link's view alone,
for another site's page to show in an `<iframe>`, as YouTube's embeds are; the cards' embed buttons copy the code. Only
those pages may be framed, by any site: they send `frame-ancestors *` and no `X-Frame-Options`, while every other page
keeps refusing it (against clickjacking). Framing them is safe as nothing there changes anything: the page acts as a
visitor's (no editing token sent, never an editor even where editing is open to all), and browsers keep a framed
page's storage apart for each site framing it anyway.

**Loaded when pressed.** An embed is first the mesh's picture with *View in 3D*, which the server puts in the page
(`embed_overlay()`), with the page's module script only named (`<meta name="bm-app">`); a small inline loader adds it
once the button is pressed. Until then nothing more loads: no three.js, no lists, no WebGL context. So a page with many
embeds stays light (browsers allow about 16 live WebGL contexts a page, dropping the oldest past that), and a mesh's
megabytes go only to those who look.

**Back to the site.** The title (top left) and a button with the site's icon and name (bottom right) open the link
here in a new tab, where its climbs, photos and sources are. *Full screen* shows where the frame allows it
(`allowfullscreen`). The address stays the embed's (`setLink()` leaves it), and a boulder's with several meshes opens
the first, as there's no list to pick from.

**Counted apart.** The loader reports the embed's opening as the page reports its own, with the framing site's host
(browsers send its origin as the referrer by default). Site health and the admin page count embeds apart from the
site's own opening, with the sites showing them.

**Not done: oEmbed.** With an oEmbed endpoint, sites would turn a pasted link into the view themselves. But WordPress,
the likeliest, puts embeds it finds that way in `sandbox="allow-scripts"`, which gives the page an opaque origin: its
module script and API calls would need CORS, and its links couldn't open a tab. So the code is pasted as HTML for now.

## Back and the browser's history (`navWrite()` in `frontend/index.html`)

Built 2026-12-02 at the user's ask. Before, every change of view replaced the history's entry, so Back left the site
from anywhere, except in the gym side, whose frame made entries of its own that Back stepped through behind whatever
was in view. The page's title never changed after it loaded.

**What's an entry.** Opening something is: a mesh (`/m`, `/c`, `/b`), a climb's card, a gym, or a page in the gym
side (its climbs set, a plan). Anything else changes the entry in view: a tab (on a computer), the search, the camera,
another version of the same mesh, which climb it's seen from, closing a card. What a link opens as the page starts
takes the first entry, not one of its own. An entry's state says what's open (`key`: mesh, card, gym page, and the
tab in the trial below), the tab, the right side, and on a phone whether the view fills the screen; Back puts those
back (`navRestore()`). A mesh hidden behind the areas or a gym isn't loaded again until the view is asked for.

**Titles.** Each entry is titled by what was opened last of what's still open (`navTitle()`), as `<name> ·
boulderme.sh`, which is what the history's list and the tab show. The gym side's pages tell the page their titles
in their `at` message.

**The gym side.** Its frame never adds entries: its pages follow their own links with `location.replace()`, and the
page moves the frame the same way (`gymFrameTo()`). The page makes the entries from the frame's `at` messages, and
ignores a late one from the page the frame is leaving. The view's *← Back* to a gym's page is Back itself, where the
mesh was opened from that page.

**Not lost by Back.** Back to another mesh asks first while a line is being drawn or a dropped mesh file isn't
uploaded; declining goes forward again. Leaving the page asks (`beforeunload`) for those, files still uploading, holds
still saving and a comment typed but not sent; the describe page asks while its form has changes not saved.

**Not in the apps' viewer.** It makes no entries, as the app's own back button closes the viewer.

**Tab trial.** Whether tabs should be entries on phones is being tried: `?trytabs=all` (every tab an entry) or
`?trytabs=first` (Android's way: Back from any other tab to Meshes once, then off the site; tapping Meshes is Back),
kept in that browser until `?trytabs=off`, and only at a phone's width. Once decided, the trial goes: what's chosen
stays for phones, and computers keep tabs as changes of the entry.

## Pictures of meshes (`backend/thumbs.py`)

Built on 2026-11-12, for link previews (WhatsApp, iMessage, Slack want 1200 x 630) and the Meshes tab's cards. A
picture is drawn by the site's own viewer, opened at `/m/<id>?thumb=...` in headless Chromium (playwright-core, run by
node: `thumbs.mjs`, kept open between pictures, closed after 5 idle minutes), with no controls, notes or view reports,
from the mesh's preview copy and without its splat. So it looks as the site does, and follows its texture setting: a
picture is served only if it was drawn as the mesh's texture is shown now, as one drawn from a texture the site no
longer shows would still show it. A lighter renderer (pyrender, software OpenGL) would have meant drawing meshes a
second way, with its framing and levelling done again in Python.

**From where.** A boulder's mesh: from its climb's view (where that climb's own photos were taken, viewpoints.py), or
on one of several climbs, the one with most photos placed; else from all the photos it placed (`photos_view()`). That
puts the camera where climbers stand, often right at the rock, so a camera chosen this way is moved back until the
whole of the rock fits (`fit`). Without photos (an upload), as the viewer opens it. An editor's *Use this view* sends
where the camera is and what it looks at, in the mesh's own coordinates as a climb's view is, and the picture is drawn
from that exactly, so it follows later cleanups and texture changes as an automatic one does. *Use this view* is in
the mesh's edit box (its pencil), not Share's menu, as it also sets where the mesh opens: the list gives that camera as
the mesh's `view`, which the viewer opens at unless a link names one of its climbs (further back on a screen taller than
it's wide, as the viewer's own framing is). It's kept where no picture can be drawn, or visitors can't see the mesh.

**When.** The mesh list queues a mesh whose picture is missing or was drawn from something that has changed since:
what the viewer is sent (`mesh_version()`), its levelling, its climbs' views, its cameras, or the camera chosen. It
waits for the mesh to be packed, as it's drawn from the preview. One drawn picture takes 5-8 s on hal (1M faces, from
its 150k-face preview, with SwiftShader), the view from all its photos 5 s more; the server, with 2 cores, at the lowest
priority, takes longer. A failure is kept with what it was drawn from, and not tried again until that changes.

**Which.** Only meshes visitors can see: the browser opens the page as a visitor, who isn't shown those hidden or awaiting
approval, so theirs failed whenever tried. They're queued once unhidden or approved.

**Where.** Beside the mesh, `thumb/large.jpg` and `thumb/small.jpg` (480 x 252, for cards), served at
`/meshes/<id>/thumb.jpg` and `thumb.small.jpg` with the picture's version, kept a day as textures are. In Docker,
Chromium and its libraries take about 0.6 GB of the server's image (`THUMBS=1`, the default); the machines'
have them too, to draw pictures for it.

**The site's own.** A link to the home page had a title and a line about it but no picture: its icon was only an SVG,
which previews don't generally take. On Dec 23, 2026 LinkedIn's *Add media* said "We couldn't load a preview for this
link" of it. So `app/make_icons.py` draws the icon on the apps' dark background at a mesh's picture's size
(`frontend/preview.png`, kept in git, 38 KB), and `page_head()` names it for the site's own address
(`site_picture()`, with a few figures of its hash, so that one drawn again is fetched again). A climb's or boulder's
page with no picture drawn yet still has none.

LinkedIn's fetcher hadn't been turned away: Caddy's log has LinkedInBot's two reads of `/` and of `robots.txt` in that
minute, all answered 200 through Cloudflare, whose rules in `robots.txt` name only training crawlers. Its help asks for
a picture of at least 1200 x 627, under 5 MB. Whether the picture was all it lacked isn't confirmed: it keeps what it
read of a link for days, and its Post Inspector (linkedin.com/post-inspector) reads one again.


## The page's tabs (`frontend/index.html`)

Reorganised on 2026-12-01, to make the page simpler for someone who only looks. Until then it had Climbs, Meshes, Areas
and Projects, the last hidden from visitors.

- **Meshes is the one list.** Climbs and Meshes showed much the same things twice, and a visitor had to learn which to
  use. Meshes now has the search (a mesh's own name, its climbs' names and grades, its areas, where they are: all in the
  list the page already holds, so it's instant), a Grade order (a mesh's hardest climb), and its climbs' details under
  its card. Climbs with no mesh are fetched only for a search (`/api/climbs?unmeshed=1`) and listed under the meshes.
- **The filter shows over the list**, as chips with a cross each, so that an area picked elsewhere (Outdoor, the map)
  doesn't leave a list that's silently short.
- **Outdoor and Indoor are ways in**, not lists of their own: an area or a list sets the Meshes filter. Areas are
  grouped by the part of the world they're in, from their meshes' climbs' Mountain Project paths (`areaRegion()`): no
  per-area setting. Lists are the areas whose climbs are all over (`off_map`).
- **A gym's page is inside the page** (2026-12-01; until then `/gyms` and `/gym/<id>` were pages of their own, and
  coming back from one lost the tab and the mesh in view). Indoor's Gyms has the gyms' list, searched by the names
  given by hand (one nobody named is "Gym <its id>", which no search finds), and beside it their map: a point for each
  gym whose place the visitor is told, labelled if it has a name. A gym picked in either shows in the right side, in
  place of the map. It's `gym.html` (and `replica.html` for the climbs set there) in a frame at `/in/gym/<id>…`, which
  only this site may frame, rather than rewritten into `index.html`: they keep their own 3D drawing of holds, and say
  what they show by messages (`gymSaid()`), so the address is `/gyms`, `/gym/<id>`, `/gym/<id>/replicas…` and each opens
  the page with that shown. A mesh's link in a gym's page opens it in the 3D view, with the gym still picked in the list.
- **Where a gym is, is told to everyone only once its owner says it's everyone's** (*Seen by: everyone*, which says
  it puts it on the map), as a wall at someone's home is a gym too; editors see every gym they may, those not
  everyone's grey on the map and tagged in the list (*editors only*, *owner only*).
- **Upload is for anyone signed in**: one form (a climb found by searching, or a name; then the files), a finished mesh
  folded away for editors, and the account's own projects with their progress. An account's token may also send a
  large file in parts (`/api/uploads`, in `USER_MAY`), as a video needs.
- **Indoor's Boards lists the training boards** as their makers have them (`backend/boards.py`): each board, its
  layouts or setups, sizes, hold sets and angles. None has hold models yet. What's kept of a board's layout is the
  maker's own, and only the owner is told of it ("Boards", below).
- **Jobs is the owner's**: the climbs' list with Import, the areas' jobs, boards' jobs, and every project. The owner's own uploads
  have a second card there (`projectTwins`), filled in only while that pane shows; anyone else's page asks only for
  its own (`/api/projects?mine=1`). A climb's details open there when the owner is in Jobs, else in Meshes.

### Photos added to a climb (`add_to_climb()` in server.py)

Photos uploaded for a climb were a project of their own, meshed alone: a second, worse mesh of a rock that had one. Now
(2026-12-01) they're a project only to hold the files and say whose they are (`projects.adding`), and are never meshed
by themselves:

- **They join the climb's own harvest**, as links, named `up<project>_<name>` (not a search's prefix, so the filter
  trusts them as it does the climb's page photos), with a `sources.json` entry crediting the account under the terms'
  licence. Every way the climb is meshed (its own mesh, its boulder's, an area's group) reads that harvest, so no path
  needed changing, and later rebuilds keep them.
- **Approval comes first** for an ordinary account (held, with the notification's Approve and Decline, or the admin
  page's People); the owner, editors and uploaders skip it. The idle pump that meshes other held uploads leaves these.
- **Then the climb is meshed again**, by `reprocess_whole()` where it has a boulder or an area, else from its own
  harvest. A climb never harvested is harvested first. All of it is steps of one function the pump calls each minute,
  each step waiting (in words, on the card) while the climb is busy, its photos are in the backup, or a video is
  still becoming frames; nothing sits in the job queue meanwhile.
- **The owner is told twice**: when the photos join, and when a mesh given them exists (found by its `inputs.json`),
  with how many it placed. After a week with none, once more, and it's no longer watched.
- `MESH_RULES` isn't raised: only a climb that gets photos changes, and it's remade then.
- **Taking them out again is one action** (`take_out()`, *Take out of its climb* on the upload's card, the owner's):
  the photos are unlinked from the climb's harvest and from the project of any mesh given them, so nothing made later
  has them; and each current mesh given them gives way to the version before (`make_current()`). A version's beta,
  size, splat and scenery are kept in its own folder, so they come back with it, and nothing is computed. Only where
  there's no one version to go back to (the climb was meshed again since, for other reasons too) is it meshed again
  without them instead.
- **Beta goes both ways, and nothing is taken off.** The version with the photos is kept as an older one, with all
  that was marked on it; whoever added them can open it (*View it with these*) beside the one current again. What was
  marked on it comes to the restored version too, where the two line up by the cameras they share (`frames.tie()`):
  by `supersede()` where that had no beta of its own, else `bring_beta_back()`, which adds the sets it lacks and the
  lines drawn by hand. A set keeps its owner and whether it's shared, so one kept private shows only to them. Beta
  the uploader added isn't undone: only the mesh everyone sees is.
- A tab with tabs of its own shows a `.subtabs` row; each pane is still `pane-<name>`, and `goTab()` takes either name.

## Accounts (`backend/accounts.py`)

**What they're for.** Friends adding to the site: photos and videos for climbs, captures from the apps, their own beta.
The owner approves what's added, and later an area's moderators can. A handful of people at first, built in the shape
it would have with many.

**Signing in.** An account comes from an invite: a link from the admin page, good once, for two weeks. Whoever opens it
picks a name (what their photos are credited to) and the browser is given a token, kept there and sent as the site's
own editing token is. No passwords and no email: the domain sends no mail. Another device signs in with a ten-minute
code a signed-in one asks for. Only hashes are kept. Google or Apple sign-in would be one more way to reach the same
account: neither needs email, Apple's needs the paid developer membership, and an iPhone app that offers Google's has
to offer Apple's too.

**What a token may do.** The owner is whoever holds EDIT_TOKEN. An account's token may change only what's on a short
list (`USER_MAY` in server.py), and only once it has accepted the terms: everything else stays the owner's, so a route
added later is closed to accounts until it's put on the list. Roles are owner, moderator (with the areas they're given),
user, and uploader (a user whose uploads are approved as they come: `PRE_APPROVED`); `RANK` is whose work goes first.
An account's `mesh_next` (any role) has what it adds meshed as the owner's *Mesh next* would, once it's approved: a
way to put one person's work first without a role of its own. An account given the owner's role (an editor, chosen on the admin page's
People or in its invite) may change what EDIT_TOKEN may, from its own token, with no quota and what it adds approved
as it comes (`limited()` in server.py): so a device signed in to an account needs no second token to edit, as a
browser keeps only one.

**The terms.** Accepted once, before anything is sent (`TERMS`, versioned): everything captured or uploaded, and what
is made from it alone, is CC BY 4.0 credited to the account's name. A mesh that also draws on web photos stays under
those photos' terms, which is why the wording says "from it alone". The apps are to refuse to go on without it.

**Beta.** A set made with an account's token is its own (`owner`), under its name; ten sets a mesh for each account
and a hundred holds a set (which also keeps anyone from writing with them). A set is shared unless its owner says
not; one not shared is seen by its owner, those it shares everything with, and the site's owner only, but its holds still go into the capture plan as
spots with no name, role or set (`anon`), so that whoever adds to a mesh photographs every hold that may matter.

**To come back to.**
- A hundred holds a set is thought very high (the owner, 2026-11-13). If sets ever come near it, look again: at the
  limit, and at what those sets are.
- The order work is taken in: the owner's, moderators', users' approved, the backfill, then what isn't approved yet
  (meshed last, so its contributor can see it; approval moves it up).
- What an account deletes isn't destroyed at once: marked, kept while there's room or until it's backed up, and where a
  mesh was already made from it the owner is told first, to judge whether it's worth keeping.
- Not built yet: the apps signing in by scanning a code rather than pasting one; uploads in parts from the apps (a
  video); Google or Apple sign-in; limits on how fast an account may upload.
- Not run anywhere real: all of this has been tried only against test servers and in a headless browser.

**What's added.** A project made with an account's token is that account's, and waits to be approved by the owner or
a moderator of its climb's area. Until then it counts against the account's quota (`users.quota_mb`, or the account's
own), its mesh is made only when nothing else wants one, is linked to no climb, and is listed only for its account
and the owner. Approved, it stops counting, is linked and shown, and a mesh still to make moves ahead of the backfill:
machines take jobs by whose they are (`pullwork.PRIO_*`). An account can download any of its projects whole as a zip.
Deleting one only marks it: its room is the account's again at once, but the files stay until room is short, and where
a mesh was already made the owner's phone is told and nothing goes without the owner (the admin page's People: keep
for the site, or remove for good).

**Profiles and sharing (Dec 2026).** There is no separate username: the account's name is unique (case aside) and is
what others search by (`/api/users?q=`, accounts only, two characters at least, ten found). A profile is that name, a
height and wingspan (anyone's to see, the user's choice) and an icon, cut square to 256 px with nothing of the file
kept. Two ways to let others in, both view only:
- Sharing everything (`shares`): the other account sees all the sharer's uploads kept from visitors, their photos and
  videos, their beta, and beta sets marked "Only me and people I share with".
- Showing one upload (`grants`): its mesh, photos and videos, and their beta, but not hand-made private sets.

Both widen `may_see()`, through `sees_project()`: kept-back values carry their project for that (`(account, who else,
project)`). An uploaded video can name the account that climbs in it (`clips.json`'s `climber`), with a choice to show
it the upload. Its name labels the video's beta (anonymous where its own beta is), and its height and wingspan size the
mesh (`mesh_videos()`), which is sized again when the climber or their height changes. The climber sees it at once and
can take their name off it. An uploaded video's frames are one climber's for sizing, as a YouTube video's are.

**In the apps.** The terms are shown first and nothing works until they're accepted (kept on the phone, so it works
with no signal, and sent with the next upload). A phone signs in by pasting an invite link, a code from "Sign in
another device", or the admin page's pairing link. Holds of sets kept private are left until everything else is done,
then asked about once; a setting asks for them from the start.

## The phone apps (`app/`)

Many meshes lack what only someone at the rock can give: which way is down and north, how big it is, where exactly it
is, the sides and holds no photo online shows. The apps collect all of that in one visit, by guiding a capture.

**What a website can't do.** A page can read GPS, the compass and tilt, and take photos, but it can't track the phone's
own movement to the centimetre (ARKit, ARCore), which is what gives a mesh its size without anything of known size in
the picture, shows where the gaps are over the live camera, and knows each photo's position before the server has seen
it. Nor can it hold the camera's shutter time down, or work with no signal, which is most boulders.

**One logic, two phones.** Everything that decides anything is Kotlin Multiplatform in `app/shared`, tested on the JVM
(`./gradlew :shared:jvmTest`): lining the mesh up (Registration.kt), what's been photographed well enough and what to
do next (Coverage.kt, Orbit.kt), judging a photo and the sensors (Quality.kt), calibration (Calibration.kt), one
capture's bookkeeping (Session.kt) and its screen's steps (Flow.kt). The Android app (`app/android`: Compose, ARCore,
OpenGL) and the iPhone app (`app/ios`: UIKit, ARKit, SceneKit) feed it frames and taps and draw what it answers. The
iPhone app is Kotlin too, calling Apple's frameworks through Kotlin/Native, with a dozen lines of Swift to start it:
that way all of it but the linking compiles on Linux (`:ios:compileKotlinIosArm64`), where Swift couldn't be checked
at all. A Kotlin subclass of an Objective-C class can't itself be subclassed, hence a `Form` beside each
`FormController`.

**Readings travel in the photo.** Each photo's EXIF UserComment holds `BMSH1:` and JSON (app/FORMAT.md): gravity in the
stored pixels' axes, the phone's tracked position and turn, its GPS fix, lens and exposure, and how it was judged. So a
photo keeps them wherever it goes (a project, a machine's job, a pool), and the server's existing steps pick them up
with no new plumbing: `orientation.reading()` takes its gravity as it takes an iPhone's own, heading.py its
GPSImgDirection, and scale.py compares the tracked positions of a mesh's app photos with where COLMAP placed them
(`phonedata.scale_estimates()`: a similarity fit for each tracking session, outliers trimmed, 2% as its floor, since
tracking drifts however well it fits) and averages their GPS fixes after taking out each photo's own offset from the
rock (`phonedata.position()`).

**Stored upright.** A phone's sensor reads its picture out on its side, and a camera app normally stores it so, with an
EXIF tag saying how to show it. COLMAP, OpenMVS and PIL ignore the tag; OpenCV's `imread` obeys it; so the same file is
two different pictures depending on who opens it (bm2 found splat.py and scale.py's people step reading through OpenCV,
2026-11-13), and the networks trained on upright pictures (VGGT, the people masks) would get every app photo sideways.
The apps therefore turn each photo upright on the phone and write Orientation 1, with its camera, lens and `down` given
for the picture as stored (`CameraPose.turned()`): cheap there, and nothing downstream has to know.

**What to photograph: the plan.** For a mesh, `captureplan.py` makes a copy of at most 60,000 faces to draw (`guide.bin`) and
targets, all in the mesh's own coordinates: the holds its beta found or an editor marked (0.5 mm of rock a pixel from 4
directions), patches of rock (1.5 mm from 3; those by a hold or in a climb's view matter more than the rest, the ground
not at all), and edges where the mesh stops (photos past them are what extend it). Each comes with what the mesh's own
photos already gave it, from the cameras COLMAP placed: on real meshes that's about 9 mm a pixel on rock and 2 mm on
holds, so nearly every hold starts undone. The numbers are judgement, not measurement: 0.5 mm is where a crimp's edge
and texture show.

**The same, on the site: Coverage.** The viewer's *Coverage* setting colours a mesh by what `guide.bin` has for each
face, from red to green: by *Directions* (none, 1, 2, 3 or more) or by *Detail* (16 mm a pixel or unseen, down to 2).
Directions rather than photos placed: most meshes are of video frames, and a hundred from one tripod fix a surface no
better than one does, while three 15° apart do. Detail is apart from that, since a part seen from all round at 9 mm a
pixel is well placed and still blurred.

The page puts the guide's faces into a grid of cells over the mesh (96 along its longest side, grown three cells
outwards) that the mesh's own surface looks itself up in, as a 3D texture. So it colours whichever copy or tiles of the
mesh are drawn, at full detail, with no second geometry; the guide's 60,000 faces set how fine it is, about 5 cm on a
boulder. It isn't kept between visits, as a mesh's plan costs the server some work the first time it's asked for.

**Measured.** Directions and Detail go by where the cameras looked at the finished mesh, not by what they matched.
Smooth or dark rock that photos looked at and agreed nothing on is joined up by ReconstructMesh from what's round it,
and reads as well seen. The dense cloud tells the two apart, so Coverage's third choice colours by it: red where the
cloud has no points (the surface is a guess), orange where its points were fused from 3 photos (the fewest that make
one), yellow for 4, green for 5 or more.

The cloud itself is offloaded a day after its mesh is made, so where it has points is kept beside the mesh for good
(`densecloud.support()`, `dense-support.bin`, made in the pipeline's carry step): the cells of a grid that hold points,
each with how many and the photos they were fused from. A cell is two thirds of the cloud's reach across, and its reach
four times its spacing, as for carrying. `captureplan.measured()` looks four spots of each of the guide's faces up in it,
counting points within the cloud's reach or a face's width of the spot, whichever is more, since the guide's surface is
off the mesh's by up to that.

| On a boulder's kept run (46 photos, 538,000 points) | |
|---|---|
| Spacing from points sharing a grid's cells, against a tree's | 0.0092 against 0.0093 |
| The support | 235,000 cells, 0.4 MB (the cloud: 6.7 MB) |
| Surface with no points by it | 11% (1.8% of the guide's faces: joined-up faces are the big ones) |
| The rest | mostly 3 or 4 photos; 57% of the cloud's points are from 3 |

The spacing is told without a tree of the points because the server, at 4 GB, has no room for one. Only a mesh made
since its support is kept has one; for a mesh whose cloud is still on the server, the support is made there when
Coverage first asks, and the choice is greyed out for the rest.

**Lining the mesh up.** The phone's tracking and a levelled mesh both have up as +Y, so a turn about Y, a size and a
shift are all that's unknown: two spots tapped on both give them (`Registration.fromTaps()`), and need not be
accurate, because the fit is then tightened against the points the phone tracks on the rock (point-to-plane, the
furthest quarter left out each round, the size free to change a tenth a round, and tilt allowed up to 20° for a mesh
that wasn't quite level). A fit from placed frames isn't tightened where the mesh's size is known, and no fit is taken that
leaves fewer points on the mesh than the one before. In a gym most of the points are on what the mesh lacks (22% of one
room's were within 40 cm of it), and pull the fit off it: replayed on two captures' own points from fits 5 cm off,
tightening left one at 11 cm in the median (some runs over 50, the mesh up to 1.4 times its size) and the other at 23.
Holding the size and tilt helped the first and made the second worse.
Tapping the mesh happens on a small model of it put a metre in front of the phone, turned as
its photos saw it, since a mesh drawn at full size somewhere unknown can't be tapped. Recognising the rock from the
camera's picture instead (matching against the mesh's photos) would save the taps, but needs the server or a much
heavier app, and fails in just the cases where the mesh is poor.

**Tying new photos to old.** A hold at half a millimetre a pixel and a web photo of the whole rock at nine have nothing
for feature matching to find in common, and they were taken in other light. Three things bridge them. The plan names a
few places its own photos were taken (`viewpoints()`: those that between them show the most of what any photo saw,
from where a person could stand), and the capture starts by walking to each and taking one the same way. On the way in
to a hold the app asks for a photo at each halving of distance (the hold's ladder, from how its photos see it now down
to what it needs): wanted and asked for, not required, since someone who can only get at it from close shouldn't be
stuck. And every photo carries where the phone's tracking had it, so those that match nothing can still be placed
from their neighbours. Tracking can lose its place and come back with its world elsewhere, so a photo's `ar.s` names
its spell of tracking, a new one after any loss of over a second, and places are only compared within a spell.

**Good enough, not all round.** A target is done when its finest view and its count of distinct directions meet its
kind's need. Anything can be skipped, and *its climbs* (the default) leaves out rock no climb is on. A hold higher
than a phone can be held near is asked for at what can be had from below. A rock with no mesh is twelve sectors round
a tapped middle, two photos each, any of which can be marked out of reach.

**Sets of beta, and holds in detail.** A mesh's hand-marked holds are sets (`betasets.json`: named, made blank or as a
copy of another set or of what a video's climber used), and a hold has an id that outlasts copies, ties and plans, and
a size (`r_m`: one hand's width round it by default, two at most). A capture can be for one set: every hold known still counts as a hold (so that whoever adds to a mesh
photographs all that may matter, unless they ask for the set's alone), and each of that set's is wanted as a replica of it would need (the plan's `detail` need). The phone goes as
near as it takes for the hold's region to fill the picture, not nearer: at a phone's closest focus the depth of field
is millimetres and a hold has centimetres of relief, so tiles from closer wouldn't be sharp across it. From there:
straight on, then from its left, right, above and below (where a phone can get to: not in the ground, not past reach,
not with rock in the way), six angles in all, then three photos from two, four and eight times as far, which tie the
close ones to the rest. One more, by hand and optional, with a bank card flat beside the hold: tracking's size is good
to a couple of percent, a card's to a fraction of a millimetre. What each hold got goes in the record (`detail`), keyed
by the holds' ids, which is what the per-hold meshes made on the server are keyed by. A close photo that comes out soft
with the phone still moves every close view a fifth further off: that phone doesn't focus as near as asked.

**A texture of its own.** The site's textures come from whatever photos the web had. So a capture, by default, is of
the whole rock: every patch wants one photo taken now, within 35 degrees of square at 2 mm a pixel (as square as can
be had, for rock above reach), whatever its earlier photos saw. White balance is held once photos start, where the
phone allows; exposure is left to follow the light, since a sunlit and a shaded side can't share one, and is recorded
for evening out later. Photos go up as CC BY 4.0 credited to the name in the app's settings, said there and at upload,
and kept in the mesh's record of its photos.

**Judging a photo.** Before: the blur its own motion would cause, from the gyroscope, the tracked speed and the shutter
time, in pixels; a photo takes itself only under 1. After: sharpness as fine detail over detail at a quarter of the
size, the lesser of across and down so that blur in one direction shows; compared with this capture's own usual once
there are five, since phones sharpen differently. Clipping from every 8th pixel: of the picture's middle for too bright
(the sky and sunlit ground round a rock are at its edges: in the first captures out of doors they had 43 of one
boulder's 102 photos turned away), of all of it for too dark. A photo that fails is not kept and the screen says why.

The motion is the phone's as the picture was taken: the gyroscope's reading at the picture's own time (the apps keep
a short history, lined up with the camera's clock) and the tracked speed as of that frame. Until Nov 29, 2026 it was
the latest reading (a frame is 0.18 s old by the time a Pixel 6 handles it, so a tap on Take jolted the phone into a
photo already taken) and the speed as the photo was judged, half a second on: of 573 photos in the first nine captures
108 weren't kept for moving, and by the measure above they were as sharp as the rest. How still is still enough is the
capture screen's *Steady*: strict (the above), relaxed (under 2 pixels, no wait, kept by its pixels alone) or off;
experiments/steady has what smear costs a mesh, and what the bend of a picture read out a line at a time costs it,
which is more. That bend is the turning's over the read-out's time, not the shutter's, so a short shutter is no help:
strict and relaxed both take no photo while the phone turns faster than 0.09 rad/s, and strict keeps none it turned
faster than 0.135 for (since Nov 30; its pixel of smear had held turning to that only indoors, and in sunlight let
through two to four times it). The read-out's 25 ms is a guess for both phones.

**Which way is down.** It sets the steepness of every wall in the mesh, where a climb at 45° is far harder than one
at 40°, so the aim is well under a degree. Meshes from the web don't come near: of 245 in the site's data on
2026-11-13, 222 were levelled only by COLMAP's guess that photos are taken upright, and where one iPhone photo's own
reading existed (23 of them), that guess was a median of 10° from it. A phone at the rock can do far better, but not by
reading its accelerometer once: its zero is typically off by 0.5-2° worth, and it doesn't sit square to the camera.
ARKit and ARCore estimate gravity themselves, and well, but nothing says how well on a given day. So each capture
starts with a turn on the spot (`LevelTurn`): the phone's errors are fixed to the phone and gravity to the world, so
with the tracking saying how the phone was turned at each reading, a fit over the whole circle separates the two
(reversal, as a spirit level is checked by turning it end for end; it also cancels the inward pull of going round at
arm's length). It needs no level ground and no plumb line, and it reports its own quality: how far the twelve
directions disagree once fitted. In simulation, with a 1.8° accelerometer offset, half a degree of skew, the
tracking's world 0.8° off and noise, it finds down within 0.1°. Each photo's down is then the tracking's pose with
that correction, with the tracking's own and the photo's accelerometer reading kept beside it, so that a tracking
world that shifts mid-capture shows as the two drifting apart. The mesh's report says which it got
(`keep_capture_level()`). What the turn can't fix is the reconstruction bending a wall, which is a separate error.

- **What the fit can't tell.** Turned about one axis, the part of the phone's offset along that axis looks exactly
  like gravity. It's pinned at zero (`LevelTurn.PIN`). It was left to a tiny ridge at first, so the hand's wobble set
  it, which threw gravity's strength off by over 0.6 m/s². Every turn on a Pixel 6 (3 captures, Nov 2026) was then
  rejected as "not gravity". In simulation of steady, upright turns with half a degree of wobble per direction, the
  ridge rejected 1 in 5 and the pin none, at the same accuracy.
- **Upright doesn't matter; a leaning axis does.** Any constant angle, or wobble, costs a few hundredths of a degree.
  Turning about an axis that leans (the phone kept square to a slope) leaves the pinned part in down. The turn
  measures the lean from its own poses and adds it to the error it expects.
- **Expected error.** 0.4 times the directions' spread (9 times in 10, from simulated turns with 0.1-1.5° of wobble
  per direction), combined with the lean's part. The spread asked for can be loosened on the phone, which says what
  each choice comes to against the phone's own down.
- **One world each.** A turn's down holds only in the spell of tracking it was read in. Photos of other spells get
  the tracking's own, and the record keeps every turn with its spell (`levels`, record v 6). The server levels a mesh
  by the photos a turn set right when there are 3 placed: each spell's by its median, the spells weighed by photos
  over expected error squared. So a later visit's turn (a capture carried on) outweighs a worse earlier one.

**Calibration.** The compass is checked rather than corrected: readings while the phone is turned every which way
should lie on a sphere whose radius is the Earth's field, and the phone's own rating has to be at least medium; each
photo's heading is then dropped if the field's strength is off this capture's usual by 15% (a bolt, a car). The lens
needs nothing: both systems give each frame's own, and COLMAP refines it. An accelerometer calibration by three rests
on a table was built first and taken out: nothing levelled a mesh by it.

**The cameras.** ARCore gives only the frames it tracks with to an app that wants both tracking and pictures (1920 x
1080 on most phones), and no control of the shutter. So Android photos are small and holds need to be shot from
nearer. Its shared-camera mode, where the app opens the camera and lends it to ARCore, is behind Settings' full-size
photos (StillCamera, Nov 30, 2026; off as it comes, never yet run on a phone). ARCore asks for its own frames there
as ever, and an app may not replace that asking, so the frames' exposure stays ARCore's; but a single picture may be
asked for between them, and that is the still: to its own full-size surface alone, so that ARCore misses a frame
for it and is never handed a picture it didn't ask for, and where the phone was for it is between where the frames
either side have it. Being one picture, its exposure is the app's to ask whole: the frames' own, with the shutter cut to 1/120 s
and the gain raised to match, and the white balance of the capture's first photo. Its surface is not one of those
ARCore is told of, which it would fill with every frame. Google's guide lists "an occasional high-res still" among
what a high-end phone's camera gives beside ARCore's streams, and shows no way of asking for one; nothing found says
anyone has. What it may cost is the frames the camera stalls for while it makes the still, which the tracking has to
bridge. Every way it can fail to start falls back to ARCore's own camera. The still's lens is ARCore's for its
frames, cut to the still's shape (Lens.recut(): both read across the sensor's width), which is near enough for the
guidance and a start for meshing, which finds its own. ARKit hands over full 12-megapixel frames while tracking (iOS 16), and the camera under it can be told to
keep its shutter to 1/120 s. On the iPhone, frames are read by a timer 12 times a second and Kotlin's memory swept
after each: ARKit starts dropping the camera's pictures once about a dozen frames are held, and Kotlin holds anything
it has seen until its next sweep. And a button holds what it does, which holds its screen, which holds the button: a
ring partly in Objective-C's memory, which Kotlin's sweep can't see round, so a screen's buttons are taken off it when
it goes for good, or every capture would keep its camera and mesh.

**On the server.** A project with a capture's record naming a mesh has that mesh's project's photos linked into it
before it's meshed (`merge_capture()`), people masks and sources too. The mesh made sits beside the one it adds to,
never in its place: both stay linked to the climbs, and an editor chooses which the climbs open (the newer until
then). They're integrated by a tie rather than by rewriting either (`tie_capture()`, frames.py): both placed the
former's photos, so the turn between the two frames comes from how each has those cameras looking, and the scale and
shift from where each has them standing, with cameras that disagree left out. That one small record carries the
former's marked holds and climbs' views across, lets the two be laid over each other, and says how far apart their
ups are: for a web mesh levelled by guess against a capture levelled by a turn on the spot, that's the former's
levelling error, measured. Today a capture is fitted with all the former photos into a new reconstruction, which is
the "fit everything into a new mesh" a person may want anyway; adding to the former mesh's own reconstruction, in its
frame, is the incremental pipeline's job (experiments/mapper/incr), which writes the same record, so the server needn't
know which made a mesh. Once sized, a mesh whose app photos' fixes agree to 5 m (6 or more of them) is moved there
(`place_from_phone()`), with where it was kept. What took each upload is kept with its project, for whatever a phone
model's lens or sensors turn out to need.

**Gym climbs, by their holds' colour (`Gym.kt`).** (What the server makes of a gym's captures, its walls and its
library of holds, is [below](#gyms-walls-and-hold-libraries-backendgymspy-gymwallpy-holdlibpy).) A gym climb's holds are usually all one colour, unlike those of
the other climbs on its stretch of wall, so one tapped hold names the rest. *Gym capture…* is a capture with no
mesh whose first tap is on a hold: its colour (CIELAB, the mean of the patch tapped) is the climb's, the sides behind
the wall are marked out of reach, and every hold of that colour found in the photos becomes a spot to photograph close
up, as a marked hold is. Taps can add another hold of it (widening what counts), leave one out ("not part of it": another
climb's of the same colour, kept out by place), or take the colour wider or narrower.

- *Finding patches (A, the colour finder).* Each kept photo is made small (640 pixels on its longer side: at 320, half the holds of marked photos were found, at 640 two thirds), its colours
  shifted so that its near-greys average to grey (a phone's white balance tints them, by a different amount each photo
  on Android), and split into patches of one colour: neighbouring pixels join if their hue is within 10° (colourful
  ones) or their brightness within 7 (grey ones). Patches smaller than 5 pixels or bigger than 12% of the picture (a
  wall, a painted panel, a volume) are left out, and a grey one counts only if 12 darker or lighter than round it. Every
  photo's patches of every colour are kept, so the colour can be changed or widened at any time.
- *Placing them.* A patch's ray (through its middle) is good to a centimetre or two; how far along it it is, from the
  phone's tracked points inside it, is far rougher. So that gives only a guess, which the rays of every photo that
  passes near it (one each) then place, by least squares, four times over, closing in from 12 cm to 3 cm. A hold needs
  three photos' rays, or two agreeing with the tracked points; and it must be found in 40% of the photos it's in view
  of, as rays of different holds of one colour meet by chance. On the two Pixel 6 captures at a gym in hal's copy of
  the server's data (GymCheck, a check by hand), real holds were found in 50-100% of the photos they were in view of and
  chance meetings in 5-30%; green holds on a white wall were found and ringed on the holds, with a few rings left on no hold (likely holds hidden behind others from that photo).
- *Out of reach.* A hold higher than a phone held up (2.1 m above the floor, taken as 1.45 m below where photos are
  taken from) asks for the finest view a phone can get from below it, 35 cm out, rather than half a millimetre a pixel.
- *Not handled.* Climbs that share a hold (most often a start, the climb splitting two ways from it, the split usually
  obvious to a climber); climbs marked with tape rather than colour, and board walls lit by LEDs; holds the colour of the
  wall behind them (blue on blue panels; on painted stripes, a patch of stripe can pass for a hold); two shades one
  climber would call different but a camera barely does (amber against yellow is 19° of hue: in at the widest setting);
  heavily chalked holds, washed towards white; holds of two colours. The hold-finding model (B, below) is the way past
  the wall's colours: it says what's a hold, and colour then only has to say whose.
- *Finding holds (B, the model; `HoldModel.kt`, experiments/holds).* LR-ASPP on MobileNetV3-Large (torchvision, BSD),
  trained on hal's GPU on three Roboflow Universe datasets (about 4,500 photos: two CC BY 4.0, credited at the bottom of
  Settings, one public domain) to call each pixel background, hold or volume, at a phone photo's scale. Within the
  pixels it calls a hold, patches of one colour are found as A finds them. Both run on every gym photo, and *Found by:*
  switches which the capture uses; each photo's log has what both found. Android runs it with ONNX Runtime (64-bit ARM
  only: the library and the 12.9 MB model add about 19 MB to the APK), the iPhone with Core ML (6.4 MB, padded to 640 x
  640; not yet run on a phone). Scored on 6 photos with holds marked by colour that it wasn't trained on (FinderCheck):

  | | Holds found | Patches right |
  |---|---|---|
  | A, colour | 63% | 52% |
  | B, the model shipped | 61% | 56% |

  It scored a hold IoU of 0.651 on held-out photos, against 0.525 for the same model trained at the datasets' own scale
  and 0.594 for MobileNetV3-Small. Its gain on real gym photos is mostly what it leaves out: people, shelves, painted
  walls. Weights cut to 8 bits (3.5 MB) labelled about 3% of pixels differently, and ran slower, not faster, on hal's
  CPU (ONNX Runtime's dynamic quantization: 200-280 ms against 115-165 ms at 640 x 360); a calibrated static
  quantization might run faster on a phone, untried. To be timed on a phone from its capture log.

**Holds for a gym's library (`Flow`'s `holds`, `HoldLibrary.kt`).** *Add gym holds…* is a gym capture with everything
taken out that a hold's model doesn't need. What the server makes of it is under
[Gyms](#gyms-walls-and-hold-libraries-backendgymspy-gymwallpy-holdlibpy).

- *No turn on the spot.* The turn finds which way is down to a fraction of a degree, for how steep a mesh's walls
  are. A hold is bolted on at any turn, and its model is measured from the wall it's on, so down says nothing of it.
  No compass, panorama or scenery either. The photos' fixes are still kept: they say which gym.
- *Only the holds tapped.* As first built, every patch the hold-finding model (B) found in the photos was a hold. On
  the first real capture that made 142 "holds" from 10 photos of one: from 40 cm, a chalked hold's lit and shaded
  parts are each a patch. So only tapped holds count, and *Find others* turns the finding on (`Gym.others`); with it
  off, no photo's patches are even made guesses of (`refresh()`'s `finding`).
- *Where a tapped hold is.* A tap meets the world where the phone guesses, which from 4.3 m was half a metre behind
  the hold. The tap is kept as a ray, and the hold is put where the ray first meets the points the phone tracks (four
  within 12 cm of each other along it: `alongRay()`), at each photo and each second between (`Gym.seen()`). On that
  capture's points this is 5 cm from the hold's middle in its mesh. The patches of the photos don't move it, as a
  climb's hold is moved by them.
- *No rock to walk round.* The orbit has no rings or sectors (`Orbit.spotsOnly`): progress is the holds' sides, and
  with no hold in the picture the hint points at the nearest one left. A hold is looked at while any of it is in the
  picture, not only its middle, which close to a big hold is often outside it.
- *Each side, with no mesh.* A spot of a capture with no mesh used to want any four directions 15° apart. A hold for
  the library wants what a set's hold wants with a mesh (`Coverage`'s sides): straight on within 20°, and its left,
  right, above and below 40° round, each close enough (within one and a half times half a millimetre a pixel; nearer
  isn't asked for once a photo from here would count). The side asked for is the one still wanted that's nearest
  where the phone is, and *Can't get it from…* leaves it out (`Spot.dropped`). A side a phone can't get to (under the
  floor, above reach) isn't asked for, and a hold out of reach is asked for from below, as any gym hold is.
- *Which way a hold faces* is the wall's normal there, from the points the phone tracks within 45 cm
  (`wallNormal()`). Those are kept as first seen, some from across the room: on the real capture they were spread
  10 cm either side of the wall, half of them on holds. So the plane through them all is closed in on those within
  6 cm and then 3 cm of it, which gave the wall to 8 or 9°. At a corner that settles on neither wall, so the plane
  through three points with most points near it is taken instead where it has clearly more, and where the points off
  it make another such plane at an angle, there's no wall to speak of. Failing a wall, the way the hold's first close
  photo saw it, which on that capture was 43° out.
- *Photos on the way.* A photo is also taken wherever a hold is seen from somewhere new (12° round, or half as far
  again nearer, out to four times as far as counts as close: `PASS_*`). The first real capture had 10 photos, all
  close and none between, and 7 were placed. And Steady starts at relaxed: under strict, 5 of 9 presses of Take gave
  up, the phone at arm's length turning too fast.
- *What it kept of itself.* Each hold's place, facing and what said so, sides wanted and had, and which side each
  photo counted for go in the log (`hold`) and the record (v 10), and the server holds them against the mesh
  (`gyms.told()`): how far the phone had the hold from its bump, and how far off its wall it took it to face.
- *The library on the phone.* The capture asks the server which gym the phone is in and gets its library: each
  hold's size, colours and whether it's known all round. A found hold counts as known if the library has one of its
  colour (hue within 18°) within 1.7 times its size, known all round. That's all a phone can say from a patch of
  colour a few metres off, and it's wrong often: many holds share a colour and a size. So it only decides what's asked
  for (*New holds only*), it leans towards new, and the server's verdict, by shape, is the one that counts: a hold the
  server didn't know goes into the mesh's *New to the gym's library* set for a capture of closeups.

The first real capture (a Pixel 6, Nov 30, 2026) is what the list above answers. It's kept as a replay: `HoldsCheck`
(jvmTest, run with `BM_HOLDS_CHECK`) puts a capture's own photos, poses and tracked points through the flow again and
says, photo by photo, where the hold was taken to be against where its mesh has it. With the code as it was, it gives
the capture's own log back; with it as it is, the hold 5 cm off, facing 9° off its wall, and the sides its photos were
really of (right, above, left). What it can't say is when the phone first had points on the hold, as they're kept
without their times. None of the changes has run on a phone; the rest is tested on the JVM against a made-up wall
(`GymTest`, `HoldLibraryTest`), and both apps compile.

**Not yet.** Neither app has run on a phone. Sharpness thresholds are guesses. There's no choosing which climbs to
capture for (the core has it: `Scope.climbs`), no QR scan for pairing, and uploads are over the site's ordinary
routes, so a capture of a few hundred photos wants Wi-Fi.

## Uploads' areas from GPS (`backend/areamatch.py`)

**Why an index here.** Mountain Project has no API and no search by position, and asks for a minute between pages.
OpenBeta's API has `cragsNear`, but it failed or answered with errors when tried (Nov 18), and its whole tree comes in
`bulkAreas` pages instead (53k areas in ~40 min, Nov 19, one 502 retried). So both go into a local index, looked up with no request.

**OpenBeta's copy is the US, and partial.** It was seeded from Mountain Project years ago: its lowest areas mostly
carry their MP id, areas above them often don't (Joshua Tree National Park has none), and outside the US it has almost
nothing. Above a lowest area, the MP id comes from that area's own MP breadcrumb (one page, cached 30 days). Mountain
Project's own pages, read region by region, fill the rest and are the check on OpenBeta's copy (`compare()`).

**Which level.** The user chose the parent of the area holding the boulders: two levels above the nearest lowest area
with climbs. An area listed here that holds it wins, the lowest if several, so uploads join the areas the site has.

**Several close by.** Lowest areas within 200 m of the nearest (or twice as far) are candidates. Ranking by the most
boulder problems picked a neighbouring circuit 300 m off over the boulder 25 m away in Hidden Valley, so problems vs.
routes only decides between a place's route and bouldering areas, and distance decides among the rest.

**Trust.** Automatic, as the user wanted, but marked: an area's moderators may approve an upload by its GPS only after
a person chose or looked over its area; moderators exist only for areas listed here. It's a label, and changes nothing
meshed, so `MESH_RULES` stays.

## Gyms: walls and hold libraries (`backend/gyms.py`, `gymwall.py`, `holdlib.py`)

**What it's for.** A gym's holds come off the wall every few weeks and go back on somewhere else, turned some other
way; the wall stays. So a hold photographed all round once is known for good, and a later capture that only sees it
from the ground (a hold four metres up shows its underside and front, never its top) can be given the rest. That needs
three things kept per gym: which captures are of it, its walls, and its holds as shapes.

**Which gym.** A gym has no page to be found by, only a place. A gym capture (a gym climb's, or one taken to add
holds) within a quarter of a mile of a known gym is of it; further from them all, it starts a new one there, named
after its id until an editor renames it (the admin page's *gyms.radius_m*, 402 m at first). Not after where it is,
and only editors are told that: a wall at someone's home is a gym too. The gym is where the middle one of its captures
was taken, so one poor fix indoors doesn't move it. A gym capture isn't put in an outdoor area by its GPS, as other
uploads are. A capture adding to a gym
capture's mesh is of its gym whatever its own fix says.

*Where a capture was taken* is the middle one of its photos' own fixes (`gyms.fix_of()`), not its record's `place`.
The apps average their fixes into `place` for as long as they're open, and didn't notice the phone moving on: the
first three real captures, taken 1.5 km from where the app had been opened, gave places 0.9 to 1.2 km out, each "good
to a metre", while their photos' fixes (good to 12 to 15 m indoors) agreed to 20 m. So the first joined a wall at a
home on the way, and the other two made a gym between the two.

The apps now average only the fixes from where the phone is (`GpsAverager.here()`). A capture put in a gym by a
place over 100 m from its photos' fixes is put again when the server starts (`gym_refix()`, `gyms.refix()`): its
sightings leave the one library, and its mesh is looked over again for the other. On a copy of the live list that
puts those three in one gym, 1.48 km from the home wall's.

Two walls within the radius of each other are still one gym, as nothing here can tell them apart: an editor moves a
capture to another gym or to one of its own (`gyms.move()`, the gym page's *Wrong gym?*).

**Walls first, then holds.** A mesh of a stretch of wall is split into flat panels (`gymwall.panels()`), and whatever
stands out from a panel is a hold or a volume (`holdlib.cut()`).

- *Panels.* One face's normal says little: a mesh is as rough as its faces are small. So the mesh is cut into 8 cm
  patches, each with the plane nearest its faces; the way most flat patches face, and how far along that way most of
  them are, gives a plane, which is then fitted to the faces within 2 cm of it. Faces within 1.2 cm are that panel's
  bare wall; pieces of them that don't touch are panels of their own. Then the next plane, until under 0.25 m² is left.
- *A close-up's wall.* A capture of one hold is a third of a square metre at most, its wall a rim round the hold: the
  first real one was 0.15 m² in all, 0.09 of it wall, so it had no panel and no hold. A mesh of less than a square
  metre asks for a quarter of what it has instead (`least_area()`), never under 0.02 m². And a flat piece smaller
  than 0.25 m² that lies over a bigger panel and stands out from it is something on that panel, not wall: that
  hold's own flat face was 0.03 m², 17° from the wall.
- *A panel* has which way is out and up, how far it overhangs, where bare wall was seen (5 cm cells), and how rough
  the mesh is on it (its vertices against the wall just round each, so a panel that bows doesn't count as rough).
- *Holds.* What's 6 mm or more out from a panel, in pieces of 3 cm² to 0.6 m² that reach 1 cm out somewhere, each
  measured from a plane fitted to the bare wall within 8 cm of it rather than from the panel's own. Floors are left out
  unless the capture was taken to add holds (they may be lying on one).
- *Not every bump is a hold* (Dec 7). Of the first 44 entries of a real gym's library (The Post: six close-ups of a
  hold or two each, and a capture of a board with the floor under it), its editor deleted 36. 20 of those were no
  hold at all, and three rules now leave such bumps out; none of them touches the eight that were kept.

  | A bump that | is | so | of the 36 |
  |---|---|---|---|
  | stands out over 4 times its footprint's radius (`holdlib.TALL`) | something else seen edge on: the next wall where two meet, a kickboard from the floor's side, a hold on another panel | `cut()` leaves it out | 10 (4.5 to 26 radii; the eight kept: 1.4 at most) |
  | has under a tenth of its surface leaning 30° from the wall (`Hold.flat`) | a swell of the wall itself: a seam between two sheets, a fold in a mat | `gyms.run()` leaves it out, unless the phone marked it or it's on a board | 2 on walls, and 6 of those on floors (0 to 5% of their surface; the eight kept: 39% at least) |
  | is on a floor, and the phone didn't mark it | a fold in a mat, or what's lying on one | `gyms.run()` leaves it out | 8 |

  A board is spared the second rule because from across a room its low wooden holds are meshed as smooth as a seam:
  52 of the TB1's 395 bumps in The Post's two captures of it would have gone, 15 of them well seen. The same holds
  on a wall that's no board, seen from as far, would go: nothing in their shape tells them from a seam.
- *A kickboard's bumps* (Dec 8). The capture taken to add to the TB1 (bbd6f454b6e3) gave the board's library 34 new
  entries from its kickboard, each 5.5 to 6.2 cm out, where its screw-on feet stand out 1.5 to 2. By their photos 17
  were feet, 11 the board's own bottom row seen from the kickboard's side, and 6 nothing (a seam between sheets, an
  LED's glare, a string). Five things went wrong, each put right where it arises:

  | What | so | now |
  |---|---|---|
  | The tie to an earlier capture put that one's kickboard 3.8 cm behind this capture's own (0.35° apart): past `gymwall.SAME_M` (3 cm), so it was lent as another wall | everything on the kickboard was cut a second time, 3.8 cm too tall: the 34, none of which fitted a foot the library had | a lent panel within `gymwall.LENT_M` (8 cm) of one of the capture's own is that one (`with_prior()`) |
  | A hold by the fold between the board and its kickboard (38° apart) stands out from both | the board's bottom row was cut as kickboard holds too, and the kickboard's top row as the board's | `holdlib.once()`: of two bumps cut from panels at an angle, where half the mesh's faces of the taller are the lower's too (`SHARED`), the lower stays |
  | The kickboard was told by the board's lowest point anywhere against the panel's top anywhere, and this capture's kicker runs 8.8 m, under the walls beside the board too | it wasn't the board's: its feet went to the gym's library (29 new entries) | `gyms.board_panels()` compares the two every 25 cm along the board (`KICK_STEP`), and a kickboard hold beyond the board's columns is never new to the board's library (`board_sites()`) |
  | What stands out further than `REACH_MOST` (0.45 m) is cut off there | two pieces of floor mat were holds 43 and 45 cm "tall" | `cut()` leaves out a bump that stands out as far as is looked (`REACH_EDGE`) |
  | The kickboard isn't a plane: it lies 7 mm behind the one fitted to it at one end and 7 mm in front at the other, more than `H_MIN` (6 mm) | about 8 feet at one end weren't found at all, but for the lent panel behind | a bump stands out from the wall where it is (`holdlib.Level`: the middle of the bare wall's heights over 15 cm squares and those round them) |

  The TB1's three captures looked over again, from the libraries as they were before the third:

  | | before | now |
  |---|---|---|
  | New entries the third gave the TB1's library | 57 (34 the kickboard's) | 34 (7 the kickboard's: 3 feet, a board hold from the side, an LED's glare, 2 nothing) |
  | Its kickboard's holds | 34, none the library knew | 54, 29 the library knew: its feet, as the entries the earlier captures made |
  | Its holds on the board's face the library knew | 144 of 429 | 212 of 550 |
  | The TB1's library | 192 entries | 154 |
  | The Post's own library | 113 | 76 |

  The level is most of the third row: without it (all else the same) 142 on the face were known and 17 on the
  kickboard, and with squares of 60 cm, 165 and 27. It moves the wall a little under a capture's hundreds of bumps
  near `H_MIN`, so about 120 more low fragments of holds are cut on the face too; off the grid's sites, none can be
  an entry. With the lent panel gone the grid's rows stopped being named from the kickboard (every site "?",
  78 new entries on the face): `boardholds._kickboard()` reads a kicker's cells under the board's holds only, as
  `board_panels()` does.

  Of the 7 the kickboard still gave, 4 weren't feet, and the walls beside the board (two other boards) gave The
  Post's own library 45 entries (the user, Dec 8: "we should not be adding non-board holds on board captures"). Four
  more rules, and the three captures looked over again:

  | What | now |
  |---|---|
  | A board hold by the fold was cut whole from the kickboard's plane only (from the board's, in two pieces), so `once()` had no double to tell it by | a bump with under half its footprint over its own panel's wall (`OWN`), and half over the wall of a panel at an angle that it stands out less from, goes: 12 of that capture's 693 bumps, none a foot |
  | A capture of a board is for its board | what's on the walls beside it may be a sighting of an entry of the gym's, never a new one (`gyms.run()`'s `aside`): 0 new of 72, and the gym's library is 31 entries, not 76. It holds for a capture found to be a board's by its holds too, so a whole room found to be one adds nothing for its other walls until an editor says it's no board's |
  | A swell 1 cm high, an LED's glare and a smear stand out as far as feet do, with sides as steep: no measure of shape tells them from feet. A kickboard has no grid to say where its holds are | a shape on a kickboard is an entry once it's seen `KICK_SEEN` (2) times, on it, on the face or in another capture, or its phone marked it; the rest are holds of the capture's with no entry (`once`). A foot that's the only one of its shape isn't an entry until marked (the user chose this) |
  | The swell was 10.2 cm "tall" for one spike of the mesh's | how far a hold stands out is what a hundredth of its footprint reaches, two cells at least (`holdlib.height()`): 2.0 cm. A hold is 4% lower by it in the middle; entries' models are made again under a new `VERSION`, so that what's kept of them is by it too |

  The third capture gives the TB1's library 30 new entries (28 on the face, 2 on the kickboard: feet seen 3 and 4
  times), and the library is 141 entries. Of the 7: the board hold is known from the face, the swell and the smear
  aren't kept, 2 of the 3 feet aren't either (cut with more wall round them than their likes, they match none), and
  the glare is one more sighting of a foot's entry: what happens to fit an entry is still taken as it.
- *Flat tops aren't wall, and a wall that bows is one wall* (Dec 9). The user deleted 94 of the TB1 library's 158
  entries and kept 64: the deleted ones were 200 faces and 2.0 cm in radius in the middle (the kept: 2,600 and 5.5 cm),
  88 of them under 1,200 faces. Slivers, crescents and rings: the sides of holds whose tops had been taken as bare
  wall, two ways.

  | What | so | now |
  |---|---|---|
  | The TB1's wooden holds are all as thick, with flat tops: together the tops are a plane (1.4 m² in bbd6f454b6e3), its pieces near enough each other to be one at `gymwall.CELL` | a panel 2 cm in front of the board, whose "bare wall" was the tops | `gymwall._on_others()`: a panel's bare wall is told into pieces on cells of 2 cm (`PIECE`) that are level with each other (`PIECE_STEP`); a piece under `MIN_AREA` that stands out from the bare wall of a panel at its own angle, or from the panel's own big pieces, isn't wall. A panel left with too little isn't one |
  | The board bows 4.4 cm in the mesh, so it's found as planes about 2 cm apart, each with a band of it (`TOL` is 12 mm either way) | the tops of the holds on one band lie in the next band's plane: bare wall of that one | the same pass, measured from that panel's wall where the piece is (`_wall_round()`), not from its plane |
  | Between two bands is a strip of wall further than `TOL` from both planes | no panel's, so a low bump to both, joining the holds on it into one, and nothing to read the wall's level from there | `gymwall._carried_on()`: a panel takes the wall that carries its own on, cell after cell level with the last (`CARRY_STEP`, 1 in 10), to 1.5 `TOL` from its plane. At 2 `TOL` and 1 in 5 it took the tops of holds too where the mesh is smooth |
  | `holdlib.Level` read a panel's wall from its own bare wall only, which ends where the next band begins | by a band's edge the level was that of its last squares, a centimetre off where the wall falls away at 5 in 100: holds cut short, or with a skirt of wall | the bare wall of other panels at its angle counts, to 5 cm from its plane (`MOST`, was 3) |
  | Of a hold cut from two parallel panels `once()` kept the taller | by a band's edge that's the one cut from the wrong band: with the strip between, or without its foot (the other band's bare wall) | the one whose panel's plane the wall round it is nearer, where they differ by `H_MIN` (`Hold.lift`); else the taller as before (a plane of tops in front of a wall) |

  bbd6f454b6e3, looked over on a copy: 681 bumps, 2.1 cm in radius in the middle, became 436 of 4.7 cm. The Post's own
  walls (no board) give the same 10 entries from nothing as before.

  *Deleted entries.* An entry keeps its id at a board's site, and one whose sightings all fit badly takes the newest
  as its model: with whole holds cut where slivers were, 50 of the 94 deleted entries stayed, many now the whole hold
  under a deleted id, where no one would see it. `holdlib.Library` reads the deleted (`holdtypes.gone()`): such an
  entry's model is never made again, and at its site it's matched by shape as anywhere (`SCORE_MOST`), not taken
  for whatever is cut there. So a deletion says "this shape is no hold", and the hold cut whole at that site later
  is a new entry.

  *The version.* 6e6b188's rules (the kickboard's seen-twice and the rest) changed what a look-over makes without
  raising `holdlib.VERSION`, which caffa64 had raised to 6 and its deploy had already used: the live records were
  never made again with them. 7 is all of it. Any change to what `cut()`, `once()` or `take()` give raises it.

  The three captures looked over again on a copy of the live libraries, against what the user deleted and kept:

  | | live (caffa64) | now |
  |---|---|---|
  | Bumps on the board under 2.5 cm in radius, the three captures | 524 of 1,024 | 122 of 716 |
  | The TB1's library | 158 entries | 106 |
  | Of the 94 deleted | | 69 are no entry; 25 are the same shape found again, deleted still |
  | Of the 64 kept | | 51 are entries; 13 aren't: 6 are now another entry's shape, 7 were cut with a neighbour or not at all |
  | New entries | | 30: 9 fragments (under 400 faces), 4 of two holds or more (over 10 cm in radius) |

  *Not handled.* Holds joined into one bump: 49 bumps on the board over 10 cm in radius, where 16 were. With their
  tops cut too, neighbours join where the mesh between them never comes down to the wall (bbd6f454b6e3's lower right,
  a few faces a hold): parted at the board's grid since (below). And nothing stops a fragment at a site of the
  grid from being an entry.
- *A board's joined holds are parted at its grid* (Dec 9, the user: "use the grid to split them"). A board's holds
  are a pitch apart, so a bump with two of its grid's places on it is two holds. `gyms.run()` cuts once, fits the
  grid to what it cut (`board_seeds()`: every site as the fit has it, on each panel of the board's face), and where a
  bump has two cuts again with those as `holdlib.cut()`'s seeds:
  - A seed is on a bump that stands `PEAK_MIN` out within `SEED_M` (3 cm) of it: a hold covers its own bolt, a
    neighbour's skirt over an empty site doesn't count, and the fit is 2 to 4 cm off at the edges of a mesh that bows.
  - The bump's cells are shared out from the seeds downhill, the highest first (`_part()`, heights told to 2 mm): the
    parts meet in the dip between two holds where there is one, else half way between their seeds. What joined them
    with no seed of its own (a coarse mesh's bridge) goes to whichever it's joined to higher.
  - A part's own middle can be centimetres off its site for what it has of the join, so it keeps its seed
    (`Hold.spot`) and the grid's sites are told from that; its height map stays centred on itself, as an entry's is
    (`align()` slides a model by 15% of its radius, not by centimetres).
  - The TB1 has a second set of holds in the middle of each four sites (`boards.grid_between()`), 14 cm from each:
    the nearest neighbours, so those are seeds too.
  - A capture found to be a board's by its holds isn't parted until it's looked over again (it's said to be one from
    then on): the grid is fitted before the libraries are read.

- *The TB1's places between its grid's sites are sites too* (Dec 9, the user: "make the in-between places sites
  too"). The grid kept here had the board's 11 by 18 named places only, and by the rule above a hold at none of them
  was never a new entry: about a quarter of the board's real holds, by The Post's (`bbd6f454b6e3`: wooden holds
  bolted at about 60 of the 102 in-between places its photos see squarely, bare T-nuts at the rest; shown to the user
  on the Dev tab from the photos alone, who had doubted any were real).
  - They're named by halves, as the board's side is printed (10, 9.5, 9 ...): "A.5 1.5" is between A1, B1, A2 and
    B2. The columns' halves aren't read off the board: they follow the rows', and the narrow board's "B.5" columns.
    The fitted grid's rows were checked against the printed numbers in one photo (K10, K6 and K5 at the bolts beside
    "10", "6" and "5").
  - `boardholds.identify_grid()` takes them as `between`: a hold at none of the grid's own sites is the nearest of
    these within the same 60 mm, one hold a site. So a capture's record, the board's shapes by site and the per-hold
    detail meshes all have them (the last is 2 to 4 minutes a hold more, as backfill).
  - The grid's place is told from both sets together: along the diagonals they're one lattice a pitch apart, so
    every hold says where it is, and the grid's own is then the set more holds are at. Held against the grid alone,
    a capture with nearly as many holds between (the close-ups' had 48% at no site) says its place only by the
    difference. With more holds at the in-between places than the grid's own it would be put a half pitch off both
    ways, every name wrong: not seen, and only the kickboard's or the board's edges could tell (not built).
  - A bump half way along a row or column is still at no site, and no entry.
- *A board's grid is bent to a mesh that bows* (Dec 9, the user: "build the grid fix"). The grid is fitted rigidly,
  and `bbd6f454b6e3`'s board bows in the mesh: in its lower right, holds were cut 5 cm and more from where the fit had
  their sites (I4, C2, I2), past the 60 mm a hold may be off one, and the seeds for parting sat beside the holds.
  After the rigid fit each hold is moved by what the holds round it are off their sites (`boardholds.local()`: a mean
  weighted by nearness, a pitch and a half or so wide, less where few are near), and sites are told again from
  there, up to four times as holds further out come within reach. `gyms.board_seeds()` puts the seeds where the
  bent fit has the sites. The replay's three captures: 657 holds at a site (649), 16 bumps over 10 cm in radius
  (17), the kept and deleted entries as before; the gain is small because few holds were out of reach. A made-up
  board drifting 11 cm off an even grid at one corner is named whole; at 13 cm its corner hold was missed.
- *Holds the mesh has no surface for can't be cut* (looked into Dec 9). `bbd6f454b6e3` has about 11 real holds in its
  top rows (A16 to B18, E16 to F17, D.5 15.5, E.5 16.5) with no vertex of the full 8M-face mesh within 5 cm: 2 to 6
  photos see each, 2 to 4 of them within 2 m, against 22 to 45 for holds mid-board, and the dense step keeps a point
  three depth maps agree on. Cleanup (0.02% of faces hidden) and the simplified look-over copy aren't the cause. It
  wants a pass of close photos along the top rows.

  The Post's three TB1 captures looked over again on a copy of the live libraries (Dec 9), against the 94 entries
  the user had deleted and the 64 kept:

  | | Live | f7588b8 | Parted | And between sites |
  |---|---|---|---|---|
  | Bumps on the board | 1,024 | 716 | 857 | 856 |
  | Over 10 cm in radius | 16 | 49 | 18 | 17 |
  | Under 2.5 cm in radius | 524 | 122 | 132 | 131 |
  | At a site | 379 | 355 | 448 | 649 (202 between) |
  | Kept entries still entries | 64 | 51 | 56 | 56 |
  | Deleted entries with no sighting | 0 | 69 | 68 | 68 |
  | New entries | | 30 | 28 | 37 (9 first seen between) |
  | New entries under 400 faces | | 9 | 8 | 12 (4 between) |

  Of the 8 kept entries lost, 5 were two holds or more joined (8 to 14 cm in radius), each part now another entry's;
  one is a 90-face fragment; two were cut larger (4.3 to 6.7 cm, 6.2 to 7.2) and matched other entries. Not handled:
  a fragment at a site is still a new entry (12 of the 37); what joins a hold to mesh with no site on it stays the
  hold's (the bumps still over 10 cm, where the mesh is coarse); and a few holds the photos show aren't cut at all.

- *Big meshes are looked over as a simplified copy* (Dec 7). A capture added to another can be millions of faces (the
  TB1's "capture more" was 8.0M), and reading it whole for its holds ran the server (4 GB) out of memory. Over
  `gyms.LOOK_FACES` (1.5M), panels and holds are found on a copy simplified to that many (`glbpack.mjs --simplify`),
  and then each hold's own piece is cut again from every face of the full mesh, read lean (`holdlib.refine()`, by
  where `cut()` found it), so a hold's model in the library has all the detail the capture has. The 8M-face mesh:
  at most 1.2 GB at once (the simplifying), not 3.5.
- *On the server, a machine does that part* (Dec 10). Even so, the read before simplifying was over the 1 GB any one
  read may take there, so the TB1's 8M-face captures were never looked over. The server sends a mesh over
  `gyms.LOOK_FACES` to a machine (`remote_job.py --task gymlook`: `gyms.look()`, its panels and holds, kept beside the
  mesh as `gymlook/`), keyed by the mesh, its cleanup and look()'s arguments (`gyms.look_key()`); the rest of the
  look-over (colours, T-nuts, the libraries) is done here once it's come, from what came back as from a look of its
  own. What comes back is arrays and JSON only, never a pickle: machines are other people's.
- *Not handled.* Holds that touch (one bump: one hold); a hold on a volume too small to be a panel; curved walls
  (they come out as many small panels, or none); holds thinner than 6 mm; a facet of the next wall too small to be a
  panel, at the edge of a close-up (it's a bump with sides, as a volume's face is: one of the 36).

**A hold is a picture of how far it stands out.** Seen square on, a bump on a flat wall is a height map (4 mm cells),
and two sightings of one hold are the same map turned about the wall's normal and slid along it. `holdlib.align()`
tries every turn 7.5° apart on a coarse copy, then closes in on the best three to half a degree and a millimetre.

- *Only what was seen counts.* A mesher fills what no photo saw with a guess. A face counts as seen if two cameras
  look at it from within 72° of square on (what's in the way isn't checked); a cell whose top wasn't seen is left out
  of the comparison. So a hold seen from below is matched on its underside and front alone.
- *The fill itself isn't seen.* The first real holds were each photographed from one side, and the mesher bridged
  from each one's crest down to the wall behind with a fan of 10 to 20 cm triangles, where the rest of the mesh is
  a millimetre fine. Cameras face a bridge as they face anything, so those holds counted as 84 and 89% seen, "known
  all round" (bm1 found it, drawing the models: 26 to 56% of their area was such faces). A face with a side over
  2 cm and four times the middle one of its panel's bumps', and 25 times the middle one's area, now isn't seen
  (`FILL_*`): those holds are 38 and 12% seen. Big both ways, as a long sliver up a steep side is what a coarse
  mesh makes of something it did see.
- *How alike.* The maps' mean difference where both were seen, against 1.6 times what one hold's own two sightings
  differ by: half a millimetre, a fiftieth of how far it stands out, and two thirds of how rough the two meshes are.
  Scoring against the meshes' own roughness is what lets one limit serve a fine mesh and a coarse one. Their footprints
  must also share 70% of what either covers, and 45% of them must have been seen in both.
- *Left and right.* A mirrored hold is another hold, as no turn makes one the other. One shape in two colours is one
  entry with two colours.

**The library** (`holdlib.Library`, `data/gyms/<gym>/`) keeps each shape once: its map, its piece of the mesh as a
GLB in its own frame (the wall at z = 0, +Z out, +Y up as first captured, metres, vertex colours from the photos that
saw it best), its colours, and every sighting with its turn. A hold seen under 35% is looked for but never added. A
mesh looked over again gives the same entries: its sightings are taken out first, and entries nothing has seen any
more go.

*Beside a tapped hold* (Dec 7). A capture taken to add holds frames the holds that were tapped, and what else is in
it is mostly cut off by its edge: 13 more of The Post's 36 deleted entries were such pieces (36 to 69% seen; the
facet above is one). So there, a bump the phone didn't mark is looked for but becomes an entry of its own only if it's known
all round (80% seen); it's still among the holds the apps ask for close-ups of. That would also have left out one of
the eight kept (half a hold, 55% seen). What's left of the 36 is two whole small holds meshed too coarsely to be worth
having (800 and 1,100 faces): nothing here judges a model's detail yet.

**Sightings merged into one model** (`holdlib.merge()`, Dec 2). Each sighting's own piece is kept, turned and slid
into its entry's frame (`holds/<entry>/<mesh>_<hold>.npz`), and the entry's model is made again from them whenever
they change:

- *The base* is the sighting that saw most of the hold. What its cameras saw is kept. Each other sighting adds the
  faces it saw that aren't within 3 mm of what's already there (or twice the meshes' roughness): alignment is good to
  a millimetre or two along the wall, and nothing is stitched, so pieces meet with seams of a few millimetres.
- *Guesses give way.* The base's unseen faces (the mesher's fill) are dropped where another sighting saw anything
  within half their longest side; elsewhere they stay, as the only shape there is.
- *How much is seen* is the base's, with what the others add counted first against the guesses they replaced, then
  against the base's holes. Its height map is the base's where it was seen, else another's, seen where any was.
- *Which sightings.* As uploads to outdoor meshes: those of accounts approved as they come (owner, editors,
  moderators, uploaders; the site's own) at once, others' once an editor says so in the hold's dialog on the gym's
  page (marks.json's `merge`, by capture). No notification either way, nor when the model is made again. A model none
  of whose sightings may be taken is the one that saw most, so every entry has one.
- *Before pieces were kept* (holdlib VERSION 3 and older), an entry kept only its best sighting. VERSION 4 has every
  gym capture's mesh looked over again at startup, which keeps each piece; until all of an entry's are, it's made the
  old way.
- *Only on made-up holds so far*: two captures each missing a different third of one hold merge to all of it seen
  (`tests/test_gyms.py`).

**Drawn upright.** The gym's page draws each hold square on, as on a vertical wall seen from in front of it, with no
wall drawn in the cards' pictures. A hold with one edge, or one face a hand grabs (`holdtypes.UPRIGHT`: jugs, crimps,
edges, slopers, pockets), is turned about the wall's normal to put that at the top (`grip.upright()`: its best pull
along the wall made straight down, unless another pull more than 60° round holds 80% as much, as a pinch's or a
pocket's do). Its words and type are then of it turned so, but never which way it's pulled (`grip.summary()`'s
`pull_words`): a library hold goes on the wall at any turn, so that's the setter's to choose. Only the drawing is turned: the model and its sightings'
turns stay in its own frame.

**What a capture gets back.** Each of its holds says which library hold it is and how that lies on it, as a matrix
from the model's coordinates to the mesh's (`gymholds.json`). Where the library knows more of a hold than the capture
saw, the site's viewer draws the library's model there (*Gym holds: From the library*). The holds the library doesn't
know all round (80% seen) are kept as a set of beta on the mesh, *New to the gym's library*, which the apps' *Capture
hold closeups…* then photographs from every side: the round trip that fills the library in. Last, each library hold
is measured for the hand (`replica.library()`, a second or two a hold, once a model), on the same thread: the gym's
page says it in words under each hold, and a replica asked for later needn't wait for it.

**Walls across sets.** Captures each have a frame of their own. Two are tied where they share photos (a capture
adding to a mesh: `frame.json`), or where one's photos can be placed against the other's locate pack, as the apps line
a mesh up: the wall is the same whatever is bolted to it. Tied captures' panels go into one section
(`gymwall.merge()`), a panel joining the one it lies on (within 4° and 3 cm), its plane found again from both and the
bare wall either saw: a patch under a hold in one set is bare in the next. Untied captures are sections of their own.
A gym's walls are made afresh from its captures each time one changes, so nothing is merged twice.

A capture's holds are cut with what the others of its section know of the wall (`gymwall.with_prior()`). Bare wall
they saw counts as wall here too, so a hold isn't missed because the wall round it is, in this set, under other holds
or out of the photos. A panel only they saw is lent to it whole. Where a capture has a panel of its own, the plane
stays its own: the one its own mesh lies on, where a tie between captures is a centimetre off. Earlier captures aren't
cut again when a later one fills their wall in.

**Measured, on made-up walls only** (`tests/test_gyms.py`: procedural holds 7 to 20 cm across on a flat wall, the mesh
5 mm triangles roughened by 1.5 mm, photographed all round, then set again elsewhere at other turns on a wall of
another angle and photographed only from below):

| | |
|---|---|
| holds found, and where | 12 of 12, within 1.5 cm |
| seen from below | 60 to 85% of each |
| the same hold, from below against all round | scores 0.33 to 0.76 (the limit is 1) |
| another hold of like size | 1.73 at least |
| the library's model laid on the hold seen from below | within 6 mm, 9 in 10 of its points |
| a hold with no bare wall of its own capture's round it | missed alone; found, its height within 6 mm, with an earlier capture's wall |
| with the mesh 0.5 to 3 mm rough (16 holds) | same hold 0.60 to 0.77 at most; another 1.11 to 1.53 at least |

**On real data**, before any capture of a gym wall existed, two things could be tried: tying by photos, where a
capture's own 10 photos placed against the mesh it added to gave the tie their joint reconstruction did to 0.4° and
5 mm (11 mm at worst, across 1.2 m); and that a real mesh (461,000 faces) is looked over in 2 s.

The first three real captures (Nov 30, 2026, one hold each, close up) gave one mesh with no panel (above), one whose
model failed its check (nothing is taken from such a mesh: `run()`'s `untrusted`), and one with a wall and six bumps
on it, three of them seen enough to join the library (35 to 40%, the mesher's fill not counted). On the first, with
the smaller least area, the hold is cut whole: 8.3 cm proud, 61% of it seen. Nothing has been matched against a
library yet, so every threshold of the matching is still a guess: holds from one maker's set differ less than these
made-up ones, and real meshes are rough in patches rather than evenly.

**Holes.** The next capture (a big hold, 11 photos) had no underside in its mesh, and was "85% seen", all round: that
share was only of the surface there was. Now a hold's `open` is about how much of it isn't there (`holdlib.gaps()`): for
each loop of the mesh's edges that rises from the wall on the hold, the lesser of the loop's area filled across and a
curtain from it back to the wall. It counts as not seen (that hold: 65%), the map's cells over it as not known, and in
the setter as guessed. Like a hold's `seen`, it's an estimate: that one's hole was about a quarter of it. A mesh looked
over again now also makes its own entries' models again: before, one found again kept the share seen it had first.

**Why its underside was missing.** Three photos looked up at it, 29 to 83° from the others, and OpenMVS paired none of
them with another: they got no depth map. One photo had been enough for the app to tick *from below*. In a capture of
holds alone a side now takes three close photos, 8° or more apart, no more than 25° from the next all the way back to
straight on, with most of the hold in each (`Orbit.SIDE_PHOTOS`…). Played back through that, only *straight on* of the
real capture's five sides is had. The angles are picked by that one capture, and no capture has been made by them yet.

**Holds taken for people.** The people masks had part of a hold in all 11 photos, and half of one beside it went
missing. For a capture to add holds, the server says where in each photo the tapped holds are, by the phone's own
tracking, with 60 cm of wall round each (`phonedata.hold_discs()`, `masks/holds.json`), and no mask covers that. Anyone
in front of it there is meshed too. Photos from other captures it's meshed with keep their masks.

**Photos paired with none** (Nov 30, 2026, tried on the four hold captures that made a mesh, their cameras kept). In a
capture of holds (it has a `masks/holds.json`), photos OpenMVS pairs with no other are given neighbours
(`neighbours.py`, `--view-neighbors-file`): up to five sharing 10 or more of the model's points, seen 3 to 65° apart.
OpenMVS says what it paired only in its own log, after the fact, so the dense step is run again, from no depth maps: 2
to 6 s more on a GPU, only where a photo has no pair. If that fails, or the cloud has fewer points, the first is kept: of the four, one gained
51% of its points, one 16%, one 0.5%, and one lost 6%. `pipeline.json` says how
many were given any. Taking points two photos agree on rather than three was tried and isn't used. The tapped hold as
`holdlib.cut()` finds it, its people masks as above:

| | the big hold, seen / open | another, seen / open | mesh area of the two that failed or barely passed, m² |
|---|---|---|---|
| as now | 64% / 22% | 52% / 22% | 0.5, 1.5 |
| unpaired photos given neighbours | 69% / 14% | 66% / 0% | 0.5, 1.5 |
| two photos enough | 69% / 0% | 67% / 0% | 1.7, 2.7 |
| both | 77% / 9% | 72% / 0% | 1.9, 2.7 |

Neighbours alone add some real surface and don't roughen the wall (1.7 against 1.9 mm, 1.4 against 1.3). Two photos
enough mostly adds guesses and flaps. Neither closes the big hold's underside with surface seen: that takes the photos.
Nothing here measured whether what was added is right, as there's nothing to hold it against.

**Not built.** Finer models: a hold's model has the capture mesh's own triangles (about a centimetre on a web-sized
mesh), where `experiments/mapper/incr/details.py` could mesh each hold from its close-ups at full resolution. Bolt
holes and T-nuts. Telling touching holds apart by colour. Cutting earlier captures again once later ones know more of
their wall. Finding the same shape across gyms.

### Who sees a new gym, what it's called, and its holds sorted (2026-12-01)

**The first uploader is asked whether a new gym is public**, by the server, on the upload's page in the apps
(`gym_ask()` in the upload's status, `answer_gym()`), not as the capture is taken: there's signal by then, and the
server knows whether the capture started a gym or joined one. It asks only while every capture of the gym is that
uploader's and nobody has said who sees it; a later capture taken within the radius joins the same gym, so nobody is
asked twice for one place. Unanswered, or answered no, the gym is its uploaders' and editors'. Yes makes it
everyone's, which also puts its place on the map; its captures still wait for approval as any upload does.

**Names from OpenStreetMap** (`gymnames.py`). The right question is "the named places of climbing near here", which
is Overpass's. Its public servers are often full (on the day this was built none of three answered most tries, from
hal or the site's server), so a lookup is a background job, retried hourly, never something a page waits on. When
no Overpass server answers, Nominatim's search is asked for places named for climbing in the same box: it only finds
gyms whose names say so, so its finding none settles nothing. Nominatim's reverse lookup was tried and is no use: it
gives the nearest place of any kind. Both are asked about a box of about 10 km, never the gym's own place, and a gym
kept to the owner isn't looked up at all. `MATCH_M` (150 m) is a guess: no real gym has been named this way yet.

**Hold types** (`holdtypes.py`) are read off what `grip.py` already measures of each library hold's model: no new
measuring, no photos, no trained model. The hold datasets the hold finder was trained on (experiments/holds) mark
where holds are, not what sort, so they're no help here. Every threshold is a guess, checked only against made-up
holds: the page says the sorting is rough, and an editor's choice replaces it. A pocket and a small edge both take
two fingers; what tells them apart here is only that a pocket is a hole in something wider. A chip is a small hold
whose best surface slopes. Volumes are by size (`holdlib.VOLUME_R`), and whether one is part of the wall for setting
is an editor's to say (`fixed`): the setter doesn't place volumes yet, so nothing reads it.

**Hidden and deleted holds** are marks beside the library (`marks.json`), not changes to it: the library has one
writer (the gyms' thread), and a deleted bump has to stay in it, or the next capture of that wall would add it again
as a new hold. Deleted means left out of everything that reads the library (the page, the apps' pack, the viewer's
models, the setter); hidden means only editors see it, and the setter leaves it out too.

**The photos a hold is seen in** (`hold_photos()`) are worked out when a hold is opened: its place in each capture's
mesh projected into that capture's cameras, the nearest and most square on first. Nothing checks what's in the way.

### Whose hold it is: shapes across gyms, and a makers' catalogue (2026-12-03)

**Shapes across gyms** (`holdshapes.py`). Gyms buy the same holds from the same makers, so the same shape is in many
libraries. Each library hold is laid on the other gyms' holds about its size with `holdlib.align()`, the same test a
library finds a hold again by, and holds that agree are one shape (joined transitively). Pairs tried are kept with
both models' versions, so only holds whose models were made again are tried again. A name an editor gives is kept on
that hold and read by every hold of its shape: regrouping never loses it. Only holds with `holdshapes.SEEN_LEAST`
(60%, a guess) of their model seen are matched across gyms: a half-seen model agrees with too much. It runs on the
gyms' thread at its low priority, after whatever else is waiting, and stops (keeping what it tried) as soon as more
work arrives, to carry on behind it.

**No maker publishes 3D models**, so the catalogue (`holdmakers.py`) is their shops' pictures, names, hold counts and
weights. It reads Shopify's public `products.json` (So iLL, Kilter Grips, Tension, e-Grips, Decoy, Expression, Escape
for Power Company and Working Class, Candy Shop for Rock Candy and Entre-Prises), Holdsmarket's product pages (a
Czech shop that sells some 30 European makers' holds one by one), and Flathold's, Rockcity's and Nicros's own pages.
Metolius's and Element's shops show scripts a browser check, and Atomik's lists its holds only by script: they're
left out. Requests to a shop's own server are 2 s apart and named as this site's; a shop is fetched again a month on.

**Its pictures are embedded on the machines** (`server.embed_makers()`, remote_job.py `--task makers`): a job of 1,000
pictures at a time, after every other kind of job (`pullwork.PRIO_LAST`), on a GPU where there is one. Embedding them
on the server (4 GB, beside the site) ran it out of memory on Dec 4; it's done there only when the server meshes too.

**A shop that refuses us is noticed** (`holdmakers.health()`, `health.json`): a 401, 403, 429 (waited out once, a
minute), 451 or 503, or a page that's a browser check (its title, or Cloudflare's challenge script), counts as a
refusal. Five in a row end that shop's fetch, and it's asked again in a week rather than a month. A refusal, a stop,
or a shop listing under half its products of last time sends the owner a notification, and another once it answers
again; the admin page lists every shop's last fetch under the catalogue's box, what's wrong in orange.

**Matching is by pictures**: each product photo is cut into its holds (blobs on the studio's white), each hold's
photos are cut round its ring, outside the ring made white, and both are compared in grey (a shape comes in many
colours) by DINOv2's small model (timm's, 88 MB, 518 px). On a product's other photo, studio to studio, it put the
right product first 33% of the time among 383 products of Kilter, So iLL and Tension, and in its top six 58%; 60% and
81% among 200 of Holdsmarket's. CLIP ViT-B-32 (already in the image) managed 27/48% and 40/54%. Weight rules out the
impossible: a product lighter than the hold's model would weigh in polyurethane, or a single hold three times
heavier. Gym photos are nothing like studio shots, so the guesses are for an editor to confirm, never taken as a
name. How often the right product is among them for a real gym hold is untested: none has a known maker yet.

**Gym holds are matched off the server too** (`server.match_gym_holds()`, Dec 5). Loading the model on the server to
guess holds' makers ran it out of memory at each start (Dec 4), so the server only cuts each hold's crops (PIL), and a
makers job with `whole` embeds them on a machine; the embeddings are kept in `gyms/maker_pieces.npz` by hold and
model version, so a hold is embedded again only when its model is made again. Ranking is numpy on the server, and
waits for the whole catalogue to be embedded: Dec 4's 37 guesses were made from Holdsmarket's part alone.

**What made every hold "match" the same few products** (Dec 5, looking at the 44 library holds then): crops off a
picture's edge filled black (PIL's crop), blank pieces of grey studio backdrops, and gym crops of bare wall (a
misplaced or blurred ring). Off-picture parts are now white, pieces with under 3% of them darker than 200 are dropped
(pieces version 2: the catalogue is embedded again), and gym crops whose greys vary less than 18 are left out. A
product that scores well with every hold is then put back by CSLS (2 x its score with this hold, less its mean with
the 10 holds it scores best with). On those holds the most common first guess went from 7 holds to 3, but whether
any guess is right is still unknown: the two real-looking gyms' holds have no known maker.

## Replicas of outdoor climbs on a gym's walls (`backend/replica.py`, `grip.py`)

**What it's for.** Given a climb on a boulder's mesh (the holds of a set of beta, or those a video's climber used) and
a gym (its walls' panels and its library of holds, above), say which of the gym's holds to put where, turned how, to
climb like the rock. What counts was given, most first: the holds (how they're grabbed: how much of the fingers fits
where, and the angle of their surfaces), the spacing between them, and only then the wall's shape and angle.

### What a hand gets from a hold (`grip.py`)

Two holds are alike when a hand gets the same from both, whatever they look like. So a hold's record is not its shape
but what its surface offers each way of pulling, and it's made the same way from a patch of a boulder's mesh and from
a library hold's model on a wall.

- **Samples.** The surface within 12 cm of the hold (a rock hold's place from a video is only good to several
  centimetres, so the patch is where a hand may be) becomes samples 2.5 mm apart, each with its area and the way it
  faces. Every triangle's area is counted exactly once. A sample faces the mean way of the surface within 6 mm of it
  that faces within 60° of it: a fingertip's pad takes a mesh's roughness as one surface.
- **Where a finger gets to.** A sample counts if a 9 mm ball resting on it is clear of the rest of the surface (by
  9 mm less the samples' own roughness), or it's within 8 mm of one where that's so. So an edge 4 mm deep under a wall
  counts whole, a pocket 20 mm across counts to its back, and a slot 12 mm across only at its rim.
- **What holds a pull.** A sample holds a pull (the way the hand pulls the hold) if its surface faces against it to
  within 40° (a chalked hand's friction), fully when square on and less towards 40°.
- **How much of a finger, a hand.** For each of 162 directions of pull and each of four sizes of disc (7, 14, 28 and
  50 mm radius: a fingertip's pad, a finger's two joints, four fingers' pads, a palm), the record keeps the most of a
  disc that size that holds the pull, anywhere in the patch. An edge 8 mm deep is 0.7 of a fingertip's disc and 0.1 of
  a palm's; a pocket and an edge of one depth differ at the sizes wider than the pocket. That is "how much of your
  fingers fits where", without naming what kind of hold it is.
- **Pinches.** Pulls two opposite ways held by faces 1 to 9.5 cm apart, on something that stands out (the two sides
  of a hole face each other, and aren't one), best between 2 and 7 cm.
- **Turned.** Directions are in a frame of gravity's: up, and the level way the wall faces. A library hold's record
  is made once, in its own frame, and read at any turn on any wall by reading its directions turned (within the
  triangle of directions each falls in). The wall's angle then needs nothing of its own: a flat edge on rock leaning
  20° over slopes 20°, and is matched by a hold whose top slopes 20° once it's on the gym's wall, whatever that wall's
  angle.
- **Comparing.** How unlike two records are is the root mean square of their differences over directions and sizes,
  0 to 1. Every direction counts alike except pressing into the wall, which the wall holds whatever is on it; a foot's
  hold counts by pushes down and a little in. A hold as good in a way nobody is seen to pull is still a different hold.
- **In words.** For people, a record is also put as a climber would (`summary()`): *edge, 20 mm deep, 95 mm wide (5
  fingers), 10° incut, pulled down*, from the pull it's best in beyond what its bare wall would hold. The words are
  for reading; nothing is matched by them.

Measured on holds of known shape (`tests/test_grip.py`, `gripshapes.py`):

| | |
|---|---|
| An edge 4 to 45 mm deep: its depth as read | within 1.5 mm, or 8% |
| Its fit under each size of disc, against what a strip that deep covers of one | within 0.07 |
| An edge leaning 25° either way: its lean as read | within 4° |
| Pockets 20, 40 and 60 mm across | 1, 2 and 3 fingers |
| The same hold made again turned, against its record turned | 0.02 to 0.04 unlike |
| A hold turned 10° against itself | 0.07 to 0.12 |
| Neighbours: a 6 against a 10 mm edge, a 15 against a 20, a 20 against a 30 | 0.05, 0.035, 0.05 |
| A 20 mm edge against a two-finger pocket, a jug, a pinch, a sloper | 0.16, 0.17, 0.19, 0.25 |
| 17 holds each in a mesh as a boulder's (3 mm triangles), turned, on walls from 10° slab to 30° over: nearest its own model | 17 of 17 |
| The same with 0.5 mm of noise on 5 mm triangles | its own or a neighbour in size, every time; its own 10 or more of 17 |

So the same hold measured twice is about 0.03 apart and holds a size apart about 0.05: a size is as fine as it
tells, and only on a mesh fine enough to show it.

### Coarse meshes

A mesh from web photos has triangles of 7 to 20 mm, and what it shows of a hold is a bulge or a dish. Zarzamora's
(Albarracín, [boulderme.sh/m/0e2544472d37](https://boulderme.sh/m/0e2544472d37)) has 2.5 to 23 mm at the 19 of one
video's 21 holds that it shows, and nearly all of them read as *sloper, 30 to 85 mm deep*, facing some way: true of
the mesh, and nothing a hand would say of the rock. Made-up holds meshed as coarsely (a grid of 15 mm squares) were
mostly nearest the smallest edge or dome in the library when compared with its fine models: a replica set from that
would be harder than the climb.

So a library hold's record is also made as a mesh with triangles of 5, 10 and 20 mm would have it (`blurred()`: each
sample moved to the middle of the surface within that far of it, facing the mean way it faces), and a rock hold is
compared with the one as coarse as its own mesh. Sizes of disc under about one and a half triangles count for less.
Each plan says how coarse the rock's mesh is at each hold.

This is a guess at what a coarse mesh does to a hold, not a measurement. On a made-up coarse mesh (a grid of 10 mm
squares, as photos from in front would give) the library's records made that coarse were nearer it than its fine ones
for all six holds tried (0.02 to 0.21 unlike against 0.04 to 0.25); least so for a jug, whose incut that grid loses
and the blur keeps. What a real mesh does (rounds edges by a triangle or two, fills in what no photo saw into, makes
up the tops of holds above the cameras) wants a hold captured both ways: close up, and in a web mesh.

The way round it today: a hold someone knows can be described instead (`"given": {"shape": "ledge", "depth": 10,
"width": 70, "lean_deg": 0}`: `gripshapes.py`'s shapes), and is matched as described. Editors do that at
`/describe/<mesh>?set=<id>` or `?video=<tag>`, which reads a description back as a hand would have it on the rock's face
there. `backend/describe.py` keeps them in the mesh's `described.json`, each by where it is (a climb's hold within 6 cm
of it), not by a hold's id: so it is every set's and video's that uses the hold, outlasts finding beta again, and goes
to a rebuilt mesh with editors' other changes. It isn't taken to a capture tied to the mesh, which may show the hold
better than it was described.

### Holds a gym's photos only partly showed

The first holds from a real gym (one capture, Nov 30, four holds in its library) were each seen from one side. A
mesher bridges what no photo saw with a few long triangles, from the hold's crest down to the wall, and a record
made of those reads as a hold: *edge, 27 mm deep, 16° incut* for what is a rounded lobe with a flat fill beside it.
`holdlib.py`'s own `seen` doesn't catch it (0.84 for that hold): it counts a face as seen when two cameras face
it, and they face a fill too.

So a model from photos says how much of it is such bridging (`grip.patch(guess=True)`, a record's `guessed`): the
share of its surface on triangles longer than a finger's width (20 mm) and than four times the model's median. A
model whose median triangle is longer than half the hold's radius has no shape at all and counts as all guess (an
11-triangle hold 14 mm in radius, among those four). Made shapes aren't asked: their big flat faces are what they
are.

| Model | Share guessed |
|---|---|
| Three objects photographed all round at home (62,000 to 6,700 triangles) | 0.03 to 0.04 |
| The real gym's three holds with a shape (65,000, 1,100 and 570 triangles) | 0.56, 0.30, 0.26 |
| Its 11-triangle hold | all |

A hold with a quarter or more guessed says so after its words (*…; about 30% of it not seen*), on the gym's page
and in a plan; with half or more it says only *too little of it seen to say*. The setter counts a hold as more
unlike any of the rock's by 0.15 times its share (`GUESS_UNLIKE`: about what holds of different kinds are apart),
so one seen whole is preferred where it comes close, and a plan counts the part-guessed holds it used. The rock's
side has no such share yet: a rock hold counts as unseen only where the median triangle round it is over 40 mm.

### Setting (`replica.py`)

- **Whole, then unrolled.** The climb is put on the walls whole (turned about the vertical to face each wall, and
  15° either side; moved over each wall 10 cm at a time, then settled to a few millimetres), each hold going to the
  nearest place on a wall. Where the walls aren't the rock's shape that squashes it: a climb over a lip, put whole on
  one flat wall, has its top holds well in front of it. So the holds are then moved along their walls until each
  pair is as far apart as on the rock (nearer pairs counting more), and as nearly as far above one another as that
  allows. Spacing is scored by those distances.
- **Holds.** With any hold anywhere, each of the climb's holds is compared with every library hold at every 10° of
  turn on the wall it landed on, and they're given out so the total is least with none used more often than the gym
  has it (and none so big it would overlap its neighbour). With only the holds on the wall, the climb (as it is, and
  unrolled onto each way the walls face) is laid over the wall starting from each likely pairing of one of its holds
  with one set there, each hold taking the best of those within 30 cm of where it's wanted, the whole then moved to
  fit them and tried again; a hold with nothing near is said to be missing.
- **What costs what.** Holds 0.06 unlike cost as much as a hold 5 cm out against its neighbours, or (a quarter of) a
  wall 15° off the rock's angle; a foot's hold half a hand's. These are the setter's `GRIP_SD`, `SPACE_SD_M`,
  `WALL_SD_DEG` and `WEIGHTS`: chosen, not measured.
- **The plan** has, for each hold: the library hold, its place and turn, how unlike it is, how far its spacing is out,
  the wall's angle against the rock's, both holds in words (in the same frame, so they can be read against each
  other), the next best three, and how coarse the rock's mesh is there.

Measured on made-up climbs (`tests/test_replica.py`, `tests/test_replica_server.py`):

| | |
|---|---|
| Nine holds of known shape on rock leaning 20° over, set from a library of 15 on walls upright, 20° over and a 10° slab | each its own shape, within 10° of its turn, on the 20° wall, spacing under 1 cm |
| The same on a gym with only the upright wall | set there, and said to be 20° less steep |
| The same over a lip (the rock leans back 40° above 1.6 m), on one flat wall | put whole, holds over 15 cm off the wall; unrolled, spacing under 4 cm, the same way up |
| With only the holds on a wall: the nine among 60 others, 1.5 cm out of place | the nine |
| A library made from a fixture capture by `holdlib.py` (eight smooth holds), five of them on a made-up rock | on the wall: each found where it's set; anywhere: spacing under 2 cm, 3 or more of 5 their own shape |
| Zarzamora's 21 holds (one video's) on made-up flat walls, from 18 made-up holds | 14 s to measure the climb, 16 s the library (once), 7 s to set; spacing out by 10 cm (46 cm before unrolling: it goes from under a roof over a lip) |

**Not handled.**

- *No climb set in a real gym yet.* The one real gym so far (Nov 30) is close-ups: four holds, part seen, on under
  a square metre of wall, which no climb fits on. Every plan so far is on made-up holds and walls.
- *A rock hold beside a filled hole* is measured with the fill as if it were rock (see above).
- *T-nuts* are found only where a capture's photos saw them well (see below); a wall photographed from far off has
  none known, and a plan on T-nuts can't be had there.
- *Where the hand is on a big hold.* A hold's middle goes where the rock's hold is, though a jug's lip may be 5 cm
  from its middle. The record keeps where each pull is held best (`at`), unused so far.
- *Volumes*, and big holds as several holds (a rail matched with both hands).
- *The holds already on a wall* when setting anywhere: nothing keeps a new hold off them.
- *Which way a climber pulls.* A video's beta knows where the climber's body was at each hold; pulls that way could
  count for more (`grip.pulls(towards=)`), and aren't given yet.
- *A wall less steep than the rock* isn't made up for with worse holds: the plan says how far off it is.
- *The rock's level.* A web mesh's down is good to about 10°, and so then is every hold's lean.
- *Climbs that share nothing with a flat wall* (through a cave, round an arete) are unrolled like any other, and say
  how far out they are.

### Only some holds, and who sees a plan (2026-12-02)

- **A crux, not the whole climb.** The setter offers all of a set's or video's holds, or *Choose only some…*: the
  site's 3D view opens the mesh with that one set's holds drawn (the apps' hold-closeup choosing, `b.choose`, with
  `replica`), each tapped to leave it out or put it back, and *Set N of M* sends the ids back to the setter's frame
  (`chooseHolds` / `holdsChosen` messages). The plan keeps them (`holds_chosen`) and is named "… : N of its holds".
- **Private until shared.** A plan is its asker's account's (`owner`) and editors' to see until shared from its
  page (`/share`): before, every plan was anyone's who could see the gym. Plans from before this have no owner, so
  are editors' alone until an editor shares them.

### On T-nuts (`tnuts.py`, 2026-12-02)

- **Found in a capture's photos.** A T-nut is a dark round hole about 10 mm across on a light wall, and a hold's
  bolt and set-screw holes are dark round spots on it. Each photo's dark round spots (a difference of Gaussians,
  edges and seams left out by the Hessian's test, as SIFT's) are followed from the camera to what they meet first:
  a hold's piece of the mesh, or bare wall (the wall round a hold's footprint, seen past its edge, is left out). A
  spot's size in pixels and its distance give its size in mm: 7.5 to 22 on the wall is a T-nut. Spots within 7 mm
  of one another from several photos are one, kept if two or more found it and at least 30% of those that could
  have. A hole in a hold is its bolt's if it's dark and 9 mm or wider (an empty bolt hole), or if enough of the
  photos that found it saw a bolt head round it (`ringed()`): going out from the dark hex socket, the head's light
  metal rim, then the dark recess it sits in, then the hold, the rim lighter than socket and recess most of the way
  round (chalk's speckle is light and dark at only some angles). `gyms.run()` keeps them with the capture (`tnuts`, and each hold's `holes` in its library model's own
  coordinates); `VERSION` 3 looks every gym capture over again for them.
- **Setting on them** (the setter's *Holds on T-nuts*, on when 20 or more are known): after each candidate place
  and its holds are chosen, each hold is moved so that a bolt hole of its (turned as it's to be put) is over a
  T-nut of its wall, the nearest it can be to where it was wanted, no T-nut taking two (the same assignment as the
  holds'), and its spacing is scored as that leaves it. A hold with no T-nut within 25 cm is said to have none.
  A hold whose bolt hole wasn't found goes by its middle, and the plan says so.

Measured:

| | |
|---|---|
| A made-up wall photographed from five sides (T-nuts every 20 cm, a seam, 3 mm dirt, a hold over one T-nut) | every T-nut photos saw well found within 3 mm, 10-12 mm across; nothing else; the hold's bolt hole found in its middle |
| The first real close-up capture (960fc1494b69, one green hold, 0.09 m² of wall, 10 photos at 1080p) | the 4 T-nuts beside the hold, each within a few mm of where the photos show one; 7 small holes on the hold, of which the bolt's alone is called a bolt's (its ring seen in 2 of the 4 photos that found it). Without the ring's going all round, a patch of chalk was a bolt's too |
| The made-up hold with a bolt head in a recess (6 mm socket) and a set screw's hole (4.5 mm) beside it | the bolt's, by its ring in every photo; the screw's not |
| Nine holds on a wall with T-nuts every 20 cm | each bolt hole on its own T-nut to 2 mm, moved 15 cm at most, spacing out by under 12 cm; every 5 cm: moved under 4 cm |

- *Not handled.* The ring's contrasts (`RING_*`) are set on one real hold and made-up ones: a head painted the
  hold's colour, or in a recess too shallow to shadow, isn't seen as one, and that hold goes by its middle. The
  sizes are from common hardware, not measured on many real captures. T-nuts under holds aren't seen, so a wall's T-nuts are known only where it's bare.

### Asked for from a mesh's card

A mesh's card has a button for it (two overlapped holds, under the embed button), as that's where someone looking at
a climb is, not on a gym's page. The owner's climb cards (Jobs > Climbs) have none: every climb with a mesh is found
on a mesh's card.

- **Who.** Editors, and any account that has accepted the terms (`USER_MAY`): before, editors alone. A plan takes a
  minute of one thread, so an account that isn't an editor may have three waiting at once (`REPLICAS_WAITING`), and
  only of a mesh and in a gym it may see. Visitors get no button: they could ask for nothing.
- **Which meshes.** Those with beta (holds found in a video, or marked), as there's nothing to set otherwise.
- **Which gym.** An account lists the gyms it climbs at in its panel (`gyms` in accounts.sqlite, twelve at most,
  only gyms it may see), and the button's menu offers those, with any other behind *Another gym…*. With none listed
  (and for the owner's token, which is no account) the menu is a search of every gym by name.
- **Which climb**, on a mesh of several: the menu asks first, from the mesh's beta as the 3D view lists it by climb
  (a set's climb; a video's climbs, of those on the mesh). A climb with no beta is listed greyed, saying it has none
  annotated and so can't be replicated, rather than left out, so nobody wonders where it went. Beta tied to no one
  climb is offered last. The setter lists "Whose holds" under the same headings and starts on the climb picked. A
  video of two of the mesh's climbs is under both.
- **Found from the setter too.** Its box searches as the Meshes tab does (the site's page answers the frame, from
  the same words-in-a-mesh's-names test and its own list, so the two can't drift apart), or takes a mesh's link.
  Meshes with no beta are listed greyed, for the same reason.
- **Then** the gym's setter opens in the gyms' side of the page with the mesh looked up
  (`/gym/<id>/replicas?mesh=<id>`), the list of meshes left as it was, to set another from.
- **Boards.** The menu lists the boards whose hold shapes have models (`models` in `/api/boards`). None has, so it's
  shown empty and says so. Nothing sets a climb on a board yet: that needs hold models, and a setter that picks from
  a board's fixed holes in place of putting holds anywhere.

## Holds to print or machine (`backend/holdsolid.py`, `holdkit.py`)

A climb's holds, cut from its rock's mesh as solids to make: 3D printed as the rock is, or machined in wood, smoother.
Asked for from a mesh's list of beta (*Make holds…*), for one set's or one video's holds, any of them left out. The
other use of a climb's holds, setting it from a gym's own holds, is
[replicas](#replicas-of-outdoor-climbs-on-a-gyms-walls-backendreplicapy-grippy).

Before this there was only `holddetail.solid()`, which closes a board hold's close-up scan for a board's maker to
print. It cuts on the board's own plane and makes no bolt hole, so nothing of it could be offered for the rock.

### How a solid is made (`holdsolid.solid()`)

- **Cut.** The rock within the hold's radius (as marked; 75 mm where it isn't; or one width for all, `across_mm`) of
  its middle, in the hold's frame: x right, y up the wall, z out, millimetres.
- **Columns.** The cut is crossed by a line down each cell of a 1 mm grid (`columns()`), every crossing kept with
  which way its face looks. From those: the top surface, and the hollows under lips (`surfaces()`).
- **Field.** A grid of how far inside the solid each point is. A print keeps lips and the hollows under them. Wood is
  the top surface alone (nothing a cutter coming straight down can't reach), smoothed, then a ball rolled under it
  (no edge sharper than `edge_mm`) and over it (no hollow tighter than the cutter, `tool_mm`).
- **Back.** Flat, on the wall's plane, at least `FLOOR_MM` (6 mm) under everything. Rock that falls more than 80 mm
  below the hold's top (a lip's far side, a corner) is left flat there and said, rather than made a 150 mm wedge.
- **Holes.** Taken out of the field: the bolt's, with its head's seat; the screws'; a small arrow in the back, up the
  wall.
- **Surface.** Marching tetrahedra over the field, so it's closed whatever the mesh was (holes, flipped faces, stray
  sheets). Then made of fewer triangles within 0.04 mm (`glbpack.mjs --simplify`), tried three times at tighter
  errors until it's still closed (`closed()`), as a simplifier can leave two sheets on one edge.

A hold takes 2-5 s of one core (22 real holds: 95 s, on a busy machine). A kit is made on the server's own thread (`kit_worker()`, nice 19), one at a time.

### The plane a hold's back is cut on (`walls()`)

The first idea was one plane fitted to the whole climb, so the holds are to each other as on the rock. On the one real
climb to hand (Zarzamora, Albarracín: a roof to a lip to a slab) the rock was 494 mm RMS off that plane, and the holds
63° to 108° off it: each came out an 80-150 mm wedge, mostly not hold.

So a climb gets *walls*: as few flat ones as it takes for every hold to be within `tilt_max_deg` (20°) of its wall.

- **A hold's own rock** is the rock within 0.35 m of it, nearer counting more (`local_wall()`): the face it's on, not
  the hold's own shape, which would tilt a jug's back to its lip.
- **Walls** are groups of holds whose rock faces alike (spherical k-means, the fewest groups that do). Each wall's
  plane is fitted to the rock round its holds. A flat climb gets one wall: the plane fitted to the climb, as first
  meant. Zarzamora's videos get six or seven, from 63° overhanging to 81° of slab.
- **Kept**: each hold's lean to gravity (it's cut for a wall leaning as its rock does), and the holds' places on each
  wall (`at_mm`, in `layout.svg`). **Lost**, between walls: how the holds are turned to each other, which only a
  wall with the rock's own corners would keep.
- **`wall_deg`**: the wall the holds are for, where it isn't as the rock leans (a home wall at 40°). Each hold is
  then cut so that on such a wall it's to gravity as on the rock, up to `tilt_max_deg` off its own rock: past that
  its back would be a wedge. A hold limited so says what wall it wants.
- **`plane: "own"`**: each hold square to its own rock, as thin as can be, for a wall leaning as it says.

Not done: a plane turned by hand in the viewer. The options above cover what it would be used for; a hand-turned
plane per hold is the next step if they turn out not to.

### Fixing (`fixings()`)

| | |
|---|---|
| Bolt | 3/8"-16 (hole 10.5 mm) or M10 (11 mm), into the wall's T-nut |
| Head | Cap head on a washer, in a flat recess 22 mm across (default); or countersunk (82° / 90°), as Moon's wooden holds are |
| Under the head | 13 mm or more (`SEAT_MM`); Atomik asks for 1/2" behind the washer |
| Where | Within half the hold's radius of its middle (EN 12572-3's 3:1 lever), where the head sits under the surface and the surface is level |
| Screw | A 5 mm hole with a countersink for a #8-#10 wood screw, to stop the hold turning: every bolted hold |
| Second screw | On the bolt's other side, where a climber can pull more than 65 mm from the bolt (a hold 130 mm across or more, or a bolt off the middle), or the first had to go nearer the bolt than half that reach |
| Too thin for a bolt | Screws alone, two or three, and said |
| Torque | About 20 Nm (Rock City 20-25, Atomik 25-30 for polyurethane); over-tightening is how holds crack |

The second screw's rule is a rough sum, not a test. A hard pull (1.8 kN) along the wall at 75 mm from the bolt turns the
hold with about 135 N m. The bolt's clamp resists perhaps 100 N m by friction, and a screw 45 mm out perhaps 45 N m
more. Past about 65 mm of reach one screw leaves little to spare; two, on opposite sides, also stop it rocking.

### Printing and wood: what the kit says, and from what

- **Print**: PETG (ASA outdoors), flat back on the bed, 100% rectilinear infill, 4 perimeters, 0.3 mm layers, fuzzy
  skin outside. The settings are the kit's `print-settings.ini`, checked to load and slice in PrusaSlicer 2.7.4.
- **The one break test** of printed holds (Mountain Project forum, thread 200377427): PETG crimps at 100% infill
  broke at 11.6 kN on average, polyurethane ones of the same shape at 9.6 kN, and those printed the weak way at
  about half.
- **The load**: a 250 lb climber is 1.1 kN; a dynamic move peaks at 1.1-1.63 times body weight (1.8 kN);
  EN 12572-3 tests a hold at 2.4 kN for a minute (2017; 1.5 kN in 2008), from -30 to +70 °C.
- **Wood**: birch plywood, plies parallel to the wall (Moon's 2019 holds: 23, 35 and 50 mm, countersunk M10, a 5 mm
  pinning screw), or poplar, cherry, maple; not oak. Defaults: smoothed over 6 mm, edges 4 mm, a 6.35 mm ball-nose
  cutter (Tension rounds hangboard edges to 1/8"; board holds' edges are 3-10 mm).
- **Not tested**: no hold from here has been made or loaded. The kit says so, and how to hang-test one near the
  ground first.

### Where the mesh is too coarse (`look()`)

Each hold is graded by the rock's triangles round it: *fine* (edges 3 mm or less), *soft* (to 8 mm: no small edges),
*coarse* (a bulge or a hollow, not the hold), or nothing there. Sizes with no measured scale are guessed and said.

Coarse holds are made all the same: a bulge the right size in the right place is still something to set. They're
ringed in orange while choosing (the page asks for a `check` kit first, which looks without making solids), listed
with why in the dialog, and marked in the README. Most meshes from web video are soft or coarse; captures are finer.

A kit's sizes are as good as the mesh's (`scale.json`'s low and high, said as a per cent).

### Getting them made

| Service | Link that brings the file | State |
|---|---|---|
| Craftcloud (printing marketplace) | `POST customer-api.craftcloud3d.com/configuration` with the files' URLs returns a basket's page | **Built**; the call was tried by hand (201, model fetched, in mm). Not yet from the live site |
| OrcaSlicer, Cura | `orcaslicer://open?file=<url>`, `cura://open?file=<url>`, any host | Built; untried from the live site |
| Bambu Studio | `bambustudio://open?file=<url>`, asks before an unknown host | Built; an STL by URL is untried |
| PrusaSlicer | Opens links to Printables and Thingiverse only | Not offered |
| Treatstock, i.materialise, Sculpteo | Upload APIs that need a key or a partner account | Not built |
| Shapeways, Slant3D, JLC3DP, PCBWay, Xometry, Protolabs | No link that brings a file | Not built |
| Wood (CNC) | None found: quotes are by hand. Craftcloud lists CNC in solid oak, the wrong wood, untried | Download only |

The links need the site's public address (`SITE_URL`): a service fetches the file itself. A kit's files are at
`/holdkits/<key>/<file>.stl`, the key a 24-digit HMAC of what was asked, so a link is its own permission and ends
in `.stl` as slicers want. Kits nobody has read for 30 days are deleted (`prune_kits()`); asking again makes one again.

### Who, and what isn't handled

- **Who**: the site's owner alone for now (`OWNER_ONLY`, and the page's `mayMakeHolds()`): the owner's choice, Dec 13,
  2026. Once opened to accounts, one that isn't an editor may have three kits waiting at once (`KITS_WAITING`). Not in
  the phone apps. The mesh's size must be known.
- STL only: no 3MF (a 3MF could carry the print settings; slicers' formats differ).
- A hold's footprint is a disc. A long rail is cut off at the disc's edge, or made as two.
- Walls are flat pieces with no plan of how they join; a gym's walls aren't matched to them (that's a replica's job).
- A print's hollows under lips need supports from the bed; a hollow closed off inside isn't looked for.

## Boards (`backend/boards.py`)

**What a board is here.** A maker's board with its variants: a layout or setup, a size, sometimes an angle. It has no
place, unlike a gym: the same board is in hundreds of them. Its hold shapes belong to the board, not the variant, as
every variant uses the same holds at other places and turns, so footage of any variant adds to the same shapes.

- **The list** (`FAMILIES`) is what anyone can read off the makers' pages: the Tension Board 2 (Mirror and Spray, five
  sizes), the Tension Board 1, the MoonBoard's six setups, and the Kilter Board's Original and Homewall layouts. It's
  in the repository, and listed under Indoor > Boards for editors alone, greyed and not to be opened, until a board
  has hold models to show (the user, Dec 2): everyone else sees those that have, or "coming soon" while none has.
- **A layout** (where each hold is, which shape, turned how) is the maker's own work. It's kept in the server's data
  (`boards/layouts/`), never in the repository, and only the owner is told what's kept. The Tension Board 2's ten come
  from Tension's two public hold tables, fetched the first time one of its jobs runs. No other board has one yet.
- **A job** (Jobs > Boards) is for a board, one variant of it, or a board typed in by name. So far it finds footage:
  YouTube searches made by volunteers (the board by name with each kind of video that shows holds close up, and the
  series known to film it), and a web photo search. What's found is ranked by what its title says (`rank()`): naming
  the board counts most, then the kinds that show holds close, with shorts and other boards marked down.
- **Gym captures of a board** (the user, Dec 2: anyone's, once confirmed). A board in a gym is captured with the
  apps as any wall is: no option for it, as it's needed a handful of times until the shapes are known, and one easily
  forgotten before capturing. Once meshed, a gym capture is looked at on the gyms' thread (`look()`): six of its
  photos, spread through it, lined up with each kept layout (`backend/boardlineup.py`, the pilot's line-up, a few
  seconds a photo); two of them, and a third of those tried, fitting one layout says it looks like that board, at the
  biggest size any of them saw. That only lists it, for editors (Indoor > Boards, its gym's page): it's a board's
  once an editor confirms it, or says which board it is where none was found (a Kilter or a MoonBoard, whose
  layouts aren't kept). On 19 photos of the gyms' 7 captures when
  built, none lined up with either layout.
- **A board's holds have libraries of their own** (the user, Dec 2: "keep board holds in board libraries, not gym
  hold libraries"; board holds aren't set elsewhere in a gym). Once a capture is confirmed, it's looked over again and
  its holds on the board go in that board's library (`boards/libraries/<family>/`, shared by every gym, the user,
  Dec 3: the same board's holds are the same everywhere), not the gym's; unsaid, they go back. A gym's board's sightings
  are shown only where its gym may be. The board is the wall panel most holds are on, panels in its plane (within 5° and
  6 cm: a board is often found as two) and a kickboard (a wall panel whose top is within 35 cm of its bottom, below
  its width, compared every 25 cm along it: a kicker that runs on under other walls is still its); the walls round it
  and the floor stay the gym's. On the TB1 capture at The Post (b228fae0a4a0) that's
  its 40° panel, the coplanar one above it and the vertical kickboard strip, not the floor.
- **A board's library has a page of its own** (the user, Dec 8: looked through, sorted and said of as a gym's
  library is). `/board/<family>` opens the page with Indoor > Boards and the board's page in the gyms' frame: it's
  `gym.html` again, at `/in/board/<family>`, so the cards, types, hide/show/delete and picking several at once are the
  gym page's own. Each hold says where on the board it was found set (its grid's site or its layout's name) and the
  gyms it was seen in. Editors' alone, as the boards' hold counts are. What's said is kept in the board library's
  `marks.json`, as a gym's: the setter sets neither a hidden nor a deleted hold on the board, and a deleted one isn't
  drawn in the 3D view or counted on Indoor > Boards. Merging sightings into a model and naming a hold's maker stay
  gyms' (they go by the gyms' thread and holdshapes' gym members).
- **Holds needn't be named** (the user, Dec 3: the lettering is easy to find; the library's own pooling of a shape
  seen many times into one model is enough). A board's models are its library's, named by place only where a layout
  or grid is kept.
- **A board is found by its holds** (the user, Dec 3: no marking by hand once a board has a library). A capture not
  said to be a board or not is that board if, of 40 of its best-seen holds on what would be the board, 12 and 30%
  are in the board's library (the TB1 wall capture: 16 of 40 against the library its other capture made; another
  gym's wall 1 of 10); it's then confirmed as the variant
  its gym's (else any gym's) captures of it were, and an editor can still change that.
- **Only a hold at a site of its grid is new to a board's library** (`gyms.board_sites()`, the user, Dec 7). The
  shared library has no room for what isn't one of the board's holds: a capture of close-ups taken to add to the TB1
  (bbd6f454b6e3) had 552 bumps on it, and would have taken the library from 196 entries to over 600, where the board
  has about 200 holds. So before matching, the grid is fitted to where its holds were cut (`identify_grid()`, half of
  them allowed off its sites: `gyms.BOARD_STRAY`), and a hold on the board's face at no site, or one where no grid
  fits, may still be a sighting of an entry but never a new one. The kickboard has no grid: a hold on it under the
  board's columns may be new, and one beyond them (a kicker runs on under the walls beside a board) may not.
  A board's hold stays where it's set, so a hold at a site is a sighting of the entry seen at that site before, and
  the site is kept with it. Matching shapes alone found the same entry at only 31 of the 61 sites both earlier TB1
  captures had. Its pose is fitted to that entry; where the fit is worse than `holdlib.SITE_SCORE` it's a "loose"
  sighting, kept out of the entry's model so that a bad pose can't spoil it. Sites named from the top row rather
  than the kickboard can be a row off another capture's, so those say only which holds are at a site. The two
  earlier TB1 captures: 82 of 138 and 126 of 243 holds on its face are at sites.
- **A gym's captures of a board are meshed all together** (`server.want_board_joint()`, the user, Dec 8). Fitting each
  capture's piece of a hold onto the others' never quite lines up, and a bad fit spoils the model; one mesh of every
  photo needs no fitting. Once a gym has two or more confirmed captures of one board that no other was meshed with,
  and the newest was meshed `BOARD_JOINT_WAIT` (3 h) ago with none being meshed, a project of the board's own takes
  all their photos, as a capture adding to the newest (`merge_capture()`'s "mesh", the rest its "also"). It's
  confirmed as the board at once. A new capture of the board has the same project meshed again. On The Post's TB1
  that's 12 + 34 + 177 photos: about what bbd6f454b6e3 took (1.5 h on a machine, 10 GB).
- **A mesh made with all of another's photos speaks for its holds** (`server.gym_spoken_for()`, Dec 8). A capture
  added to another, or a board's joint mesh, has every photo the earlier captures had, so their holds in the
  libraries would be the same holds counted twice. Once the newer mesh is looked over and believed, the earlier
  ones' sightings go, and looked over again they give none (`gyms.run()`'s `spoken_for`); if the newer one is
  deleted, they give theirs again.
- **A board's holds are meshed again at their photos' full size** (`server.board_detail()`, `holddetail.run()`, the
  user, Dec 8). The main mesh's dense step works on photos at half their size or less. For each hold at a site of
  its grid, on the mesh that speaks for the board's holds, a machine meshes the hold's region from the 40 photos
  that see it nearest, at their full size (`remote_job.py --task detail`, script 51). The hold's library piece is
  then cut from that (`gyms.run()`'s `details`), where it has more faces than the mesh's own piece.
  - On 10 TB1 holds of bbd6f454b6e3 (1080x1920 app photos): 7 tied to the mesh within 3 mm, 3 not (left as the mesh
    has them). The detail meshes had 1.1 to 1.4 times the faces where the main mesh saw the hold from a distance,
    with crisper edges and bolt holes. On a hold with many close-ups the main mesh was already as fine (E11: 0.5 mm
    edges, against 1.5). Two halves of the photos agreed to 0.3 to 1.6 mm.
  - 2 to 4 minutes a hold on hal's busy GPU, so 4 to 8 hours of a machine for a board's 120, as backfill (after
    everyone's own work).
- **A confirmed capture's holds are the board's** (`backend/boardholds.py`, the user, Dec 2: editors only for now).
  Its holds are modelled in its gym's library of the board's holds; which of the board's each is comes from the
  layout. Up to eight of its photos are lined up with it; each hold the mesh's cameras put in one of them is then
  somewhere on the board, and those near a hold of the layout fit the similarity from the mesh to the board (its
  scale checked against the mesh's own size). Every hold is then the layout's nearest to where that puts it, within
  50 mm (the lattice's sites are 141 mm apart). Its library model is said in its shape's frame: the hold's turn
  undone, and an R flipped to its L (as the pilot's reliefs are). A shape's model is the one best known of all its
  holds on all confirmed captures (all round, else most seen), shown to editors on the board's card with how many
  holds of it were seen; visitors still see no board as having models. This runs on the gyms' thread when a capture
  is confirmed and whenever its mesh is looked over again, and is dropped when it's unsaid. Not done yet: drawing a
  shape's model there, and fusing several holds' models of a shape into one.
- **A MoonBoard's holds are named by its grid** (`identify_grid()`, the user, Dec 2), as Moon's app names them: a
  column A to K from the left and a row 1 to 18 from the bottom (12 on a Mini), "F7". No layout is needed: the grid
  (200 mm, but 220 across the plywood joints after rows 6 and 12, as builders report; Moon's template wasn't to be
  had) is fitted to the holds on the panel most of them are on, turned up to 4 degrees from the mesh's up; its rows
  are fixed by the top row (every problem finishes on it) and its columns by holds in both outer ones, else by the
  panel's middle being column F. A site is the same hold on every board of that setup, so captures pool by setup and
  site. A hold set twice is one library model at two sites, as the gym library already makes two holds of one shape
  in any capture (two sightings of one entry, `holdlib.Library.take()`), and the list shows the sites one model is at.
- **A Kilter Board Original's are named the same way** (the user, Dec 2), though Kilter's app names holds by its own
  ids, not by place: the names are ours. Its bolt-on holds sit on a 20 cm square grid (Kilter's specification, 2018),
  a hold in every hole, so the grid is that board's layout as far as which hold is where: 18 columns by 18 rows on a
  12x12 (323 bolt-ons: all but one), 12 by 18 on an 8x12, 24 by 18 on a 16x12, 11 by 15 on a 7x10 and 18 by 21 on a
  12x14, each counted from Kilter's own numbers of bolt-ons. Columns are lettered from the left (A to R on a 12x12)
  and rows numbered from the bottom. The screw-on feet between them aren't named. The sizes nest in Kilter's app, but
  which of a bigger board's columns a smaller one's are isn't known here, so names are per size. The Homewall
  layouts aren't named: nothing found says their grid.
- **Not built:** fetching the likeliest videos, lining them up, and making hold models from them. The pilot below does the first two by hand, and is the evidence for how to build them. A board's
  hold models, once there are any, are shown and not offered as files (the user, Dec 1, 2026).

## Boards: the pilot (`experiments/boards`)

**What it's for.** A training board is the same in every gym: one flat surface, the same holds at the same places,
turned the same way. So a hold's shape needn't be captured by anyone at their own board if enough photos and videos
of other people's show it. The pilot asks whether they do, on the Tension Board 2: how much web footage can be lined
up with the board's layout, how well, and from which directions and how closely each hold shape ends up seen.

**The layout is the maker's own, and public.** Tension's installation pages carry a table of every hold: its ID,
column and row, direction on a 16-point compass, material, and the smallest board it's on. That's all a layout is.

- A 12 x 12 has 498 holds (242 wooden) of 145 IDs. Left and right versions of a hold are mirror images, so there are
  106 shapes. A shape is on the board a median of 4 times, and only 2 shapes once.
- Mirror and Spray are the same holds at other places and turns, and the five sizes are crops of one layout. So
  every picture of any of the ten boards adds to the same 106 shapes (161 with the widest board's).
- The tables stay out of the repository: `layout.py` reads them from a path. The app's database, which also has the
  positions, isn't needed for this board, and its pictures aren't used.

**Lining a picture up** (`lineup.py`, now `backend/boardlineup.py`) uses the wooden holds, and nothing learned:

1. *Spots.* The panel is black and the wooden holds pale, so they're found as spots paler and yellower than what's
   round them, at the size of a hold. Brightness alone finds each plastic hold's light cap instead, and in one gym's
   photo the panel is black, in the next grey.
2. *A lattice.* Every hold sits on one lattice. It's grown from four spots that make a cell, a neighbour at a time,
   the fit made again as spots join.
3. *Which cell.* The grown pattern is slid over the layout's pattern of wooden holds, each way round a camera could
   see it, until the most spots land on wooden holds and the fewest on plastic ones or bare panel. The pattern isn't
   periodic, so the right place scores far above the next (198 against -16 on a whole board).
4. *The fit.* A homography from the matched holds, then every wooden hold whose spot is where that puts it.

A picture is refused unless half the wooden holds the fit puts in it have a spot, the place beats every other by a
margin (12 at least: with few holds matched a wrong place scores nearly as well as the next), and the spots sit within
30 mm of their holds at the median. Which size of board it is comes from which parts of the biggest have spots
(`photos.size_of()`), since a small board's layout fits a big board's picture too. Mirror is told from Spray by whose
place stands out more: 128 against 12 on one frame.

- **On bare plywood it's done the other way round.** Many boards, most home ones, are built on unpainted plywood:
  there the wooden holds hardly show and the black plastic ones do. So dark spots are tried too, against the layout's
  pattern of plastic holds, and whichever way places the board more clearly is the picture's. Four of the pilot's
  videos lined up nothing before this, and 39, 47, 157 and 168 frames after.
- **The app's picture of the board isn't a board.** Videos show the makers' app beside the climbing, and its picture
  of the layout lines up perfectly. It's flat on the screen, where a real board is always seen with its far side
  smaller than its near one (0.26 to 1.1 across it, against 0.003 at most), so `lineup.flat()` leaves it out: 1,225
  frames of the pilot's, 897 of them one video's.

**On web photos** (46 from four DuckDuckGo searches, Dec 1, 2026):

| | |
|---|---|
| photos of a real Tension Board 2 lined up | 16: plain and coloured light, square on and from the side, climbers in front |
| photos of one not lined up | about 4: a crop from the side behind a climber, and close-ups of a few holds |
| other pictures, all refused | a MoonBoard, a Tension Board 1, gym rooms, hangboards |
| wooden holds with a spot, of those in the picture | 93% at the median |
| a spot's distance from where the layout has its hold | 10 mm at the median photo (7 to 12) |
| Mirror told from Spray, and the size | right on Tension's own drawings of each, which line up as photos do |

The 10 mm is mostly not the fit's error: a spot's middle is a hold's middle, which isn't its bolt, and a hold stands
out from the panel, so it shifts with the view.

**What a lined-up picture gives** (`coverage.py`). The camera's place comes from the homography (its focal length too,
unless the board is seen square on), so each hold is seen from a known direction, in its shape's own frame once the
hold's turn is undone. Directions are counted in 25 bins: square on, and three rings of eight further round.

Sixteen photos already look at the median shape from 10 of the 25 directions, and from 6 at 2 mm a pixel or closer.
None comes closer than 1 mm a pixel. Directions come cheaply, because a shape is on the board several times at several
turns; closeness doesn't.

**On web video** (22 videos, 7.5 hours, fetched by volunteers on Dec 1, 2026; a frame every couple of seconds):

| | |
|---|---|
| frames lined up with a real board | 1,912 of 12,581 (15%), in 21 of the 22 videos |
| places a camera stood, to 30 cm | 1,016 |
| a spot's distance from where the layout has its hold | 12 mm at the median video (9 to 15) |
| frames at 2 mm a pixel or closer, at the middle hold in view | 325 |
| frames at 1 mm a pixel or closer | none; the closest is 1.0, and the closest single hold 0.85 |

- **How much lines up goes by how it was filmed.** A session filmed from the mat, the board dark: 58 and 92% of
  frames. Reviews and garage boards: 12 to 45%. Board Lords, shot handheld from under a steep board with climbers on
  it: 3 to 10%, most of its frames showing the board at a grazing angle with the far holds run together.
- **What that footage has instead is views**: 83 places a camera stood in one episode's 92 frames, where a tripod's
  video has a handful.
- **Each video's boards are told apart.** Board Lords films on a Mirror and a Spray board, and its frames split
  between the two by scores like the one above.

**What all of it saw of each shape** (the videos and the 16 photos; of 25 directions, at a closeness or closer):

| Closeness | Median shape | Worst shape | Shapes with 9 or more directions |
|---|---|---|---|
| 4 mm a pixel | 20 | 9 | 106 of 106 |
| 2 mm a pixel | 17 | 6 | 104 |
| 1 mm a pixel | 2 | 0 | 4 |
| 0.5 mm a pixel | 0 | 0 | 0 |

**What that says of capturing no hold by hand.** Directions are there: a shape is on a board several times at several
turns, and hundreds of gyms film theirs. Closeness isn't: 1080p video of a board from where people stand is 1 to 4 mm
a pixel, and nothing in 7.5 hours came closer. The same day's test on outdoor holds (`experiments/holddetail`) found
that photos at about 2 mm a pixel hold no relief finer than about 5 cm that two halves of them agree on, and that close
video at 0.2 to 0.7 mm a pixel does. So this footage is enough for each shape's outline, size and rough relief, and
for knowing every hold's place and turn on every board, but not for the surfaces a hand reads. Closer looks would
have to come from somewhere: the same videos at their full size (volunteers bring 1080p at most, and these are often
filmed in 4K), close-ups followed in from a wider frame of the same shot, one capture of each shape by anyone with a
board (106 shapes, once, for every gym), or the maker's own models.

**Following frames in** (`chains.py`, tried the same evening). A frame with a few dozen holds in view can't be placed
from nothing, but it can from the frame before it. Every lined-up frame beside one that wasn't starts a chain: the
video's own frames from there, six a second, each lined up from the last. How the picture moved between two frames
(corners tracked across, and the homography most agree on) carries the board's place over, and the holds' spots, at the
size the holds now are, put it right (`lineup.close()`: five will do). A frame the spots can't put right is carried
for four frames, uncounted, before the chain ends.

| | Looked at every 2 s | With frames followed in |
|---|---|---|
| frames lined up | 1,912 | 10,724 |
| places a camera stood | 1,016 | 2,366 |
| frames at 2 mm a pixel or closer | 325 | 3,098 |
| frames at 1 mm a pixel or closer | 0 | 14 |
| closest frame | 1.0 mm a pixel | 0.76 |
| directions the median shape was seen from, at 1 mm a pixel or closer | 2 | 8 |
| shapes never seen at 1 mm a pixel | 17 | 6 |

- **It needed frames' true times.** A frame ffmpeg's fps filter gives isn't from the start of its stretch but from
  just before its middle (`video.sampled_at()`), a second later than was assumed at one frame every two. Chains
  started from the wrong moment still mostly held; started from the right one, the one video run both ways gave 28%
  more frames (1,626 against 1,268).
- **What it doesn't reach.** The camera in these videos rarely comes nearer than a metre, so following in finds the
  footage's closest looks rather than close-ups: five shapes were seen at 0.5 mm a pixel, each from one direction.

**The same videos at full size** (`fullsize.py`; an ask's `--full`). Volunteers bring 1080p at most, so the two
closest videos were asked for at up to 2160p.

- **One had nothing bigger.** The Wheel Rock session's best is 1080p: the file that came was the one already here.
  Which videos have a bigger version wasn't known before fetching then: the volunteer script kept ten fields of a
  video's details, not its sizes (it says them since version 18, and such a video is no longer fetched).
- **The other came at 3840 x 2160** (Tension's own, 1.8 GB for 18 minutes, against 200 MB). The same 24 moments lined
  up at both sizes: a pixel is 0.69 mm where it was 1.38, and a wooden hold's edge against the panel is 2.8 mm wide
  on the board where it was 3.9 (`fullsize.edge_mm()`: the step in lightness over its steepest slope). So 4K is
  1.4 times sharper there, not twice: the rest is the camera's own blur and the encoding.
- **Together** with following in, that video's closest looks would be about 0.4 mm a pixel in pixels and under 3 mm
  in what's resolved. Whether relief holds at that isn't tested: the other test's halves agreed at 0.2 to 0.7 mm a
  pixel of video filmed close and sharp.

**Not handled.** A lens's distortion (a wide lens bends the far side of the board away from the fit); a cut to a
close-up, which no chain crosses; what stands in front of a hold; a board seen at a grazing angle, its far holds run
together; a board whose holds aren't pale or dark against their panel (the MoonBoard's colours, the Kilter Board's),
which needs another way to find spots. (A video's sizes are known before fetching it since volunteers' scripts say
them: "Asks from the owner's tools".)

## Boards: test models from the pilot's footage (`experiments/boards`)

Asked the same evening (Dec 1, 2026): can a model of the test board be built from the data in hand? Two things can,
and they are different kinds of thing.

**The board square on** (`ortho.py`) needs only the line-ups. A frame laid flat on the board by its homography is a
picture of the board with whatever stood in front of it; the median of a video's frames, cell by cell, is the board
without the climber.

- **A camera on a tripod gives the picture.** 26 pictures came of the pilot's videos (one of both layouts gives
  two), from 3 to 40 frames each at pixels of 1.3 to 3.2 mm. The sharpest are tripod sessions: a two-minute video
  gave 95% of a Mirror 12x12 from 8 frames, every hold where the layout says and nobody in front of it.
- **Joined by sharpness, not closeness.** The first try took each video in the order of how small its pixels were,
  and chose the two videos whose cameras moved: a median of views from many sides smears every hold. Each video's
  picture is now scored by how sharp it came out (`sharpness()`), for how much of the board it saw; the sharpest gives
  all it saw and the rest fill what's left.
- **It's flat, and from below.** Holds are drawn as the camera saw them, their undersides showing: a picture to know
  the board by, not its shape.

**Relief needs a camera that moves** (`mvs.py`). The line-up gives a frame the board's plane and nothing off it. A
stretch of video where the camera travels past the board is what the site meshes rock from, so it goes through the
same tools (COLMAP, then OpenMVS's dense cloud, in the app's image), with these differences:

- **Which stretches** is read from the line-ups: runs of lined-up frames of one layout, four seconds or more, in
  which the camera's place (from the homographies) changes by 250 mm or more (`stretches()`).
- **At the frames' own size.** The site's dense step works at a quarter of a photo's size; a hold is a few
  centimetres of relief, so the cloud is made at full size (or half: `--level`).
- **Every frame matched with every other**, and the mapper let start from 4 degrees: a board is nearly all one
  plane, the widest angles are between a stretch's ends, and with each frame matched only to its neighbours in time
  the mapper found no pair to start from.
- **Masked**: people (the site's finder), text laid over the video (its text finder), and what doesn't move with
  the camera (`still()`: a pixel that hardly changes through the stretch while sitting on an edge is a logo or a
  title, as nothing in a scene the camera moves past is).
- **Laid on the board by the line-ups.** COLMAP's model has no scale and no board. Each of its points seen in
  lined-up frames is, by each frame's homography, somewhere on the board (exactly so only for points in the plane),
  and the similarity taking the model's points there is fitted (`board_frame()`): the plane most points lie in, then
  scale, turn and shift within it. Then the panel between holds, which the layout says where to find, is made flat
  and zero (`heights()`), and what's left is each hold's height in mm, a cell a millimetre.

**A shape's relief is every cut of it** (`relief.py`). A board has each shape a median of four times, turned
different ways, and the same shapes are on both layouts and every copy. Each hold a stretch saw is cut out of its
heights and turned to its shape's own way up, a mirror image flipped back (`to_cells()`: a hold's `turn` is clockwise
as you face the board, and an R is its L flipped left to right before turning; checked on a real board's picture,
where holds of one shape match better this way round than the other three). A shape's relief is the median of its
cuts, each slid up to 8 mm onto the first.

**A board is its layout with the shapes put back** (`board.py`): each hold's shape's relief turned into its place,
over the panel, with the board's picture for colour (the shapes' own colours on the holds that have a relief, brought
to the picture's light, since they lie on the relief as a camera's view from below doesn't). So a board is whole
wherever its shapes are known, whichever of its own holds a camera passed, and the Spray layout's stretches fill the
Mirror's holds. It's written as heights, a picture, a GLB (panel and holds as one surface) and a clip of it turning.

**What it found.**

| | |
|---|---|
| stretches tried | 44: all 14 of the one video here at 4K (Tension's own, a presenter walking along the board), and the two longest of each of 15 others at 1080p |
| made a cloud | 39 |
| lay on the board well enough to use | 8: 6 of the 4K video's, 2 of the others' |
| holds cut out of them | 1,072 cuts of 764 holds, on 4 boards |
| shapes with a relief | 103 of 106; 90 from two holds or more, 70 from four or more |
| a Mirror (or Spray) 12x12 put together | 476 of its 498 holds, from 102 shapes (460 from the 4K video's 89 alone) |

- **A moving camera is rare, and a steady one rarer.** Sessions are filmed from a tripod, or by hand following the
  climber: of the 30 stretches of 1080p video, 26 made a cloud and 2 lay on the board to within 15 mm with a panel
  flat to 2 mm. The video that works is the maker's own promotion, where someone walks past the board with a gimbal.
- **The same hold from two passes agrees**: heights correlate 0.89 and are 2.7 mm apart at the median, outlines
  share 0.79 (345 pairs). So a pass reconstructs what's there, repeatably.
- **Another hold of the same shape agrees less**: 0.72 and 4.7 mm on the same board, 0.70 and 5.3 mm on another
  board (4,085 pairs). One pass sees each hold from one side, and what it gets of the far side depends on where the
  hold was in the frame.
- **Fused, a shape holds up.** Each shape's holds split in two with no hold in common, each half fused: the two
  reliefs correlate 0.93 and are 2.4 mm apart, outlines sharing 0.75 (70 shapes with four holds or more). That's the
  check that the relief is the shape's and not one pass's.
- **Only in bulk.** What's finer than about 6 mm (each relief less itself smoothed) correlates 0.31 between the
  halves, and 0.08 between single cuts: outline, height and the lie of the main faces are real; an edge's radius, a
  dish or a texture isn't there.
- **Full size adds little here.** One stretch made at the frames' full size and at half: 0.9 mm apart, correlation
  0.97. The video's own blur decides, as the edge measure above said (1.4 times sharper at 4K, not twice).
- **Ten more videos at 4K (or 1440p) added one pass** (Dec 2). Their three longest stretches each, 24 in all, made 23
  clouds and 19 were laid on the board; 3 well enough to use, and 2 of those were passes already used at 1080p. With
  the 4K copies in their place: 9 passes, 1,230 cuts, 75 shapes from four holds or more (was 70), a 12x12 with 491 of
  498 holds (was 476). The checks didn't move (halves 0.93 and 2.4 mm). A camera that travels past the board is what's
  scarce, not pixels.
- **Each hold's zero is the panel round it.** A painted panel is dark and plain, and a stretch's panel is only flat
  to 1 to 3 mm; taking each cut's height from the low quarter of what's round it brought two passes of one hold from
  4.1 mm apart to 2.0.
- **Where a hold is, is looser than what it is.** A stretch lies on the board to about 10 mm (the line-ups' own
  error), so cuts are slid up to 24 mm onto each other before comparing or fusing, all slides tried at once; turning
  is held to 3 degrees, as a rounded hold says little of its turn and a wider search fitted noise.

**Not there.** Undercuts and incuts: a height over the board can't have a lip, and the lip is what a hold is for.
The sides of a hold a camera never saw (a pass from the right leaves each hold's left a hole, filled from the cuts
of the same shape turned other ways, if any). The kicker and its footholds as a second plane. A model in the site:
nothing reads these files yet, and they're of the maker's layout and others' videos, so they stay on hal.


## Matching a phone capture's photos near each other (`backend/nearpairs.py`)

Matching every pair of a capture's photos grows with the square of their number. For The Crack V4's 907 photos (Dec 3,
2026) it was 410,871 pairs and 70 minutes on hal's 3090, and only 9% of the pairs had any matches that held up. The
phone's tracking already says where each photo was taken and which way it looked, so a capture is matched only in the
pairs that tracking says can share anything, plus enough to tie together what it can't vouch for.

**Tested by placing The Crack from each choice's matches** (taken out of the every-pair database, so matching itself
was the same), with the pipeline's mapper (experiments: `/data/tom/bm-nearmatch-1203`):

| Pairs matched | Share | Placed | Mean error | Cameras vs every pair (median / p90 of spread) |
|---|---|---|---|---|
| Every pair (stopped at 2 h, still placing) | 100% | 876 | 0.78 px | n/a |
| 40 nearest by place and direction | 8% | 907 | 0.74 px | 0.16% / 0.26% |
| By stop, 2 photos a stop with every stop's | 17% | 906 | 0.77 px | 0.13% / 0.22% |
| By stop, 3 a stop | 24% | 907 | 0.78 px | 0.15% / 0.24% |

**What's matched** is the union of the cheap kinds, so no one of them has to be right alone:
- each photo's 40 nearest in its spell of tracking (a metre apart as much as 30° turned), and the next 5 it took;
- the stops (photos taken one after another within 0.6 m), 2 of each looking as differently as can be, with every
  other stop's 2, across spells too: places aren't comparable across a loss of tracking, and before the Dec 3 apps a
  blink could move them 47 cm within one;
- a photo the phone didn't place (web photos, another camera's, those taken with tracking limited) with every photo.

That was 35,548 pairs (8.7%) for The Crack, matched in 5.7 minutes on a shared 3090 instead of 70. Photos ending up with
fewer than 5 pairs of 50 inliers are counted; where over 5% of them are, those are matched with every photo again. Some
are weak whatever is matched (17 of The Crack's with every pair; 26 with these). Captures with fewer than 60 placed
photos, and internet collections, match every pair as before. The choice and its counts are in the mesh's
`mapper.json`, under `pairs`.

MESH_RULES wasn't raised (the user, Dec 4): meshes made before matched every pair, which finds at least as much, so
there's nothing to remake.

## Drone flights (`backend/flightplan.py`)

Asked for by the user (Dec 27, 2026): cover all of a rock face shown in one photo, to its top and bottom or to a height
or place; more densely from more angles along a climb's line; what's around it, for a splat; and particular holds
closely, for models to print. **Nothing has been flown.** What follows was tested by geometry and on photos alone.

**The wall is a plane** in front of the photo's camera (`flightgeom.Wall`), turned and leaning as the user says or as a
mesh shows. One photo gives no more than that. Distances from the rock count from `relief_m` (1 m) in front of it, for what
stands out. Everywhere in front of a plane can be reached from anywhere else there in a straight line, so keeping each
photo's place far enough off keeps every leg so. plan() checks each place against the limits again at the end, and
fails rather than give a plan that breaks one.

**Passes**, the wide ones first, so that a flight cut short has something of everything:

- *Face*: columns, 80% overlap up them and 70% between, square on (or from 25° each side too).
- *Lines*: from 5 m, up it and down it, from directions up to 30, 35 or 50° to each side, 25° above and 15° below. The
  Mini 2's gimbal looks up 20° at most.
- *Holds* and *scenery*: below.

**Rock that goes on above the photo** is followed to `high_m`, each photo past the photo's top marked `only_while_rock` in
the file: how high it is can't be told from the photo, only while flying. The flying app has to do that.

**Coordinates are from the wall's foot**, not latitudes: a phone's GPS is metres out, as far as the drone is from the
rock. The file says to fly by hand to a start square on to the wall and zero there. Latitudes are given only to find it.

**Approval is of a key**, a hash of the document, the photo and the planner's `VERSION`: so an edit undone is approved
again, and a planner that changes asks again. Raise `VERSION` when the same document gives another plan.

### Finding the wall and drawn lines (`backend/topoline.py`)

The outline is skyline.py's segmenter's rock, mountain, earth, wall and sand classes. Looked over on 32 photos (20 of
ImageNet's cliffs, 12 of climbing): it follows the rock's edge in most, and goes wrong on arches and gaps between walls
(the hole or the far wall counted in), and on beaches and paths, which are counted as rock. The page draws it to be corrected.

A line of one colour and width was drawn on 31 of them, in four colours, on 1600-pixel copies (Dec 27):

| Line | Offered by itself | Traced from a tap |
|---|---|---|
| red | 30 of 31 | 27 of 31 |
| yellow | 28 of 31 | 29 of 31 |
| cyan | 30 of 31 | 29 of 31 |
| white | not looked for | 24 of 31 |

With nothing drawn, 9 of the 31 had a false line offered (10 in all: foliage, a rope, an edge against the sky), so lines are
offered, never added by themselves. Real guidebooks' topos weren't to be had for the test: their numbers, arrows and thinner lines
are tested only on made-up photos.

### Holds (`backend/flightholds.py`)

A flight's holds get what `captureplan.NEED["detail"]` asks of the phone's close-ups, as far as a drone can give it. Each
group is photographed straight on and 20° and 40° round to its left, right, above and below, then from a ladder of
distances out to the face passes', each step at most twice the last, so that the close photos match the wide ones. Holds
that fit together in half a picture are one group. The nearest distance is the further of what the settings allow and
what `hold_mm` asks. With the defaults a Mini 2 is 4 m from a hold on the plane: 1.4 mm a pixel, so 14 mm triangles from the
rock's own meshing (a bulge, by `holdsolid`'s grades) or 3.6 mm with the hold's region at full size. 1 mm triangles would need
it 1.1 m away. Untested: whether drone photos 20° apart at 4 to 9 m tie as the simulated close-ups did.

### Scenery (`backend/flightscenery.py`)

More frames from where frames already were changed nothing in a splat ("Splats of web photos, measured"), so nothing is a
turn on one spot: the same fan of views is taken from each of 6 to 16 places, about 4 m apart along the rock, by turns
near it and `scenery_out_m` out, at two or three heights. The views are 36° apart for a camera seeing 72° across, in a row near
level and a row at the ground, so every direction away from the rock is seen from three or more places. The phone's walk
is tied to the rock by its tracking; a drone's photos only by matching, so each place also takes one view square at the
face and one 45° to each side of it. That's 90 to 240 photos. The plan says which block of air to walk through and look up in
first, as the photo shows none of it. Untested: whether views that far apart match and fit as well as the walk's denser
frames, and `run_scenery()` takes only the phones' tracked frames so far, so a drone's need a way in.

### From a mesh's own photo (`backend/flightmesh.py`)

Not reachable since planning moved into the app, which has no meshes.

`photos()` ranks a mesh's placed photos by how much of its lines and holds are in frame, how big, how square on and how many
pixels. `start()` takes the camera's pitch, roll and field of view from its pose, turned by the file's EXIF orientation
(COLMAP placed the stored pixels; the page shows the photo upright), and fits the wall's distance, turn and lean to the rock
that photo sees. Lines are cut where the rock hides them. On a made-up leaning, turned wall 10 m off, a photo's point comes back
within 6 to 11 cm of the mesh's, in all four orientations. Untested on a real mesh: uneven ground, corners, and faces that
aren't planes.

### On a mesh kept on the phone (`backend/flightrock.py`, `rocks.py`, `rock.js`, `EyesMesh.kt`)

Tom, Dec 28, 2026: match the video to a mesh's shape, check every plan against it, and download meshes in advance. A trial on
Johnny Can't Lead said why. Taking the wall as flat, a plan at the usual 2 m lowest height came within 0.24 m of the mesh, and
matching to one photo on a flat wall placed 11 of 95 drawn frames by themselves (41 with earlier frames), and not the start.

- **Nothing new on the site.** `rocks.py` reads what any visitor may: the middle copy of the mesh (full where there's none), its
  textures, which pieces are hidden, its size, lines, beta and heading.
- **A drawn picture is the flight's photo.** The page draws the mesh from square in front of what's to be covered, so the camera
  is known exactly, and all of the planner and its drawing tools work as on a photo. Its scale and camera can't be changed.
- **`Solid`:** the surface as 15 cm cubes with a grid that knows the nearest, so a plan is checked in about a second here.
  Distances are told short by what a cube hides, never long (tested against the triangles). A place too near is moved off, one
  that can't be flown to (inside a boulder) or moved is left out, and a way too near goes round or stops approval.
- **It knows only what was photographed:** no rope, no branch, nothing behind the camera, nor what has changed since.
- **`EyesMesh`:** a frame's features are matched to up to 20 pictures of the mesh from near the plan's places, whose every pixel's
  distance is known: places in 3D, with no plane. The gimbal's tilt is known and the picture is level, so two matches give a place.
- **How it did** (Johnny Can't Lead, Dec 28, each frame alone, against the pictures a plan made in the app came with): 32 of 32
  frames drawn from the mesh and made to look like live video, within 3 cm; 11 of 12 real ones (a Mountain Project photo and the
  phone videos of climbers there, all from the ground) within 12 cm. The videos may have been used to make the mesh, and the
  photo's true place was itself found from it. No video from a drone has been tried, and an error in how wide its live
  picture is taken to be would put distances off by as much.

### A wall scouted by hand (`Scout.kt`, `ScoutShape.kt`, `ScoutKeep.kt`, `Scouting.kt`; `Solid.scouted()`)

Tom, Dec 28, 2026: there won't always be a mesh, nor a straight wall. One photo can't say how far rock stands out, so the
person flies along it by hand first, and the phone makes a rough shape from the live video.

- **Where the pictures were taken from** (`Scout`): up to 90 of them, their SIFT features matched between neighbours, and one
  least-squares fit of cameras, features and lens, held to the drone's own speeds, height, compass and gimbal. Those alone give
  the size. The fit creeps along size, which every camera and feature shares, so that's solved for by itself between rounds.
- **The surface, and the empty air** (`ScoutShape`): how far each pixel of a small copy is, by sweeping planes and checking
  between pictures; all put in one grid of voxels (12 cm or more). What was seen through is empty, and so is 0.8 m round where the drone went.
- **It's kept as `rocks.py` keeps a mesh,** with `empty` beside it, so the planner, its checks and `EyesMesh` need nothing else.
  The lens found goes in the plan (`live_hfov`), as the live video's own isn't given by DJI.
- **Nothing is flown where nothing's known.** `Solid.safe()` takes 0.3 m off distances from a scouted surface, and says 0
  outside what was seen to be empty or within 0.5 m of its edge. Ways between places go through its cells (`Placed._through()`).
  So a flight can't go further back than the scouting did, and `document()` asks for the face from about where that was.
- **How it did** (drawn video, made to look live, with the drone's words roughened as DJI's are; no real flight yet).
  Johnny Can't Lead from about 6.5, 9 and 13 m back, for lenses of 68, 72 and 76 degrees all taken as 71.6 at first: size within 0.5%, and
  lens within 0.1 degrees for the two looked at last; surface within 0.12 to 0.26 m of the mesh for 90% of it. Every place and way
  of the plans kept its 3 m (2 m, once) from the real mesh. 27 of 27 frames of another flight were placed within 7 cm.
  A 7 m boulder flown round in arcs: 0.4 m for 90%, size 0.6% small, plan clear, 12 of 13 planned places found, 0.2 to 0.35 m
  off in the middling case and 0.5 at worst. From 6.5 m back a 3 m limit leaves little room to fly: two thirds of the photos are left out.
- About 20 to 60 s and under 256 MB on four desktop cores.

### Sides, and how near

A flight's sides are set like its top and bottom: the outline's edge, on while there's rock (by `side_m` at most), a
place in the photo, or metres from its middle. Shots past what the photo shows say which way ("up", "left", "right"); a
corner is "up". Columns are flown seen-first, then outwards to each side, so that the first picture without rock ends
that side. A column that goes on above the photo is always flown upwards. `clear_m`, from 0.5 m, is how near anything may
come, and with `relief_m` is the file's `rules.nearest_plane_m`: no distance from the rock is written in the app.

### Round a boulder (`backend/flightaround.py`)

The photo shows one side, so the rest is taken as a convex footprint: the outline's width by a depth the user gives (or
as deep as it's wide), or a mesh's own, filled to the highest point the photo shows. Nothing comes within
`relief_m + clear_m` of it unless it's that far above its top (`rules.around_top_m`). Straight legs cut a ring's
corners, so the ring is put out until every leg is clear, not only its ends, and `flightplan.py` puts places to go by
wherever a leg between passes, or to and from the start, would come too near.

### Following a climber (`backend/flightfollow.py`)

A rail: for each half metre of the line, the one place at the asked turn, angle above and distance. Where the flying
heights, the rock or the gimbal are in the way, the angle above gives way first, then the turn towards square on, then
the distance grows, each smoothly, so the rail has no jumps. It's never nearer than `away_m` (4 m at the least, whatever
`clear_m` is) and never more than 60 degrees above, so never right over the climber. With no line, the drone keeps to the
part of the wall the outline shows.

### The flying app (`app/flyer`, `core/fly`)

**An app of its own.** DJI's Mobile SDK v4 (4.18) is 59 MB, closed, packed, built for Android 13 (target 33) where the
capture app is at 35, and asks for its own permissions; every phone with the capture app would get all that as an update,
for the few who have a drone. Apart, neither can break the other. What's worth sharing is shared: the pilot and the vision
are the shared core's. The
SDK's own terms aren't the AGPL's: whoever but the author passes on a build of the flyer needs a permission the
[licence](README.md#licence) doesn't give yet, as it does for SAM 3D Body.

**Planned in the app, not on the site** (the user, Dec 27, 2026: no flights page on boulderme.sh). The page and the planner
were made for the site first, so they're run as they are: Chaquopy puts Python 3.10, numpy and Pillow in the app, the
build copies in those of backend/'s modules they need, and `planner.py` serves the page to the app's web view from the
phone itself. A rewrite in Kotlin would have been a second planner to keep the same as the tested one. The app flies a
plan.json that `planner.py` leaves beside a flight only while it's approved as it is now. What went with the site: the
outline found by itself (skyline.py's segmenter; `topoline.face()` is kept for if it's wanted in the app) and starting from
one of a mesh's own photos (`flightmesh.py`, whose plane fitting `flightrock.py` uses). Starting from the mesh itself is above.
The planner has a process of its own: in the emulator the whole app was killed about a minute after each start, at
whatever step, because Android's web view had taken fonts from Google Play services and those restarted to update. On a
phone that could come in mid-flight. `ci/flyer-emulator.sh` restarts them on purpose and looks that the flying lives on.

**The pilot** (`Pilot.kt`) is a state machine with no clock of its own, stepped 20 times a second with the drone's
telemetry and what vision saw; it answers with stick speeds, whether it holds control at all, a photo to take and a
sentence. It adds up the drone's own speeds, corrected by vision's poses (three that agree before the first is
believed), and carries how unsure that is. Control is only taken on a button press; a touched stick hands it back until
resume, which lines up again first. It hovers on video older than a second, a lost link, poor GPS with no pose, a doubt
over a quarter of the distance it must keep, or a climber unseen for 2 s. It keeps a margin of twice its doubt, and gusts,
inside every limit, so a waypoint planned right at a limit is photographed from further out.

**When something's wrong** (the user, Dec 29, 2026: hover, or come home by a way known to be safe, whichever can be done).
What can be done depends on who can still act:
- *Unsure of its place beside rock* (doubt over the limit, video gone, GPS hover, or DJI's strong-wind warning): it backs
  straight out, to 4 m from the rock and 3 m at most, inside the plan's bounds, hovers, and goes on once it's placed again.
  Hovering where it was is DJI's GPS hover: in the near-wall simulation that touched the wall within 2 min in 61% of runs
  at 1 m in 5 m/s (11 mph) of wind.
- *Low battery, or "Return home"*: back through the pilot's own places (kept every 0.5 m while vision placed it; a flat wall's
  plan goes straight to where it took over, a boulder's or a mesh's goes back the way it came, with shortcuts of 1 m), then
  along the way flown since take-off by GPS (`Way.kt`: a point each metre, shortcuts of 1.5 m between points flown), then it
  hovers 2 m over where it took off. It lands there by itself only for a low battery, after 5 s, and only if the way was
  heard from take-off on; "Land" lands it there when asked. The battery kept back is for that way home, not a straight line.
  Not straight home: the straight line may be through the rock or a tree, and the way flown was clear once.
- *DJI flying it* (its own return or landing): the app lets go at once and says so.
- *The link lost, or the phone or app dead*: the app can do nothing. The drone does what its own setting says (hover, land,
  or return at its return height), which the app shows and sets (`Drone.setLostLink`). At a nearly empty battery it lands
  wherever it is, and nothing stops that.

Landing straight down where it is isn't done by the app: the foot of a wall is unknown ground, and where it took off is
known. The drone knows its height over take-off by air pressure, and its downward sensor's distance to the ground only
within some metres (the manual: best from 0.5 to 10 m); the app shows both, the second only if a Mini 2 gives it through
this SDK, which is untried.

**The drone's warnings** (`Warnings.kt`) are over the video as DJI Fly's are: DJI's diagnostics with their reason, advice
and code, and the flight state's flags (battery, wind, GPS, home point, its own return or landing) in words with the
flag's name as the code. A tap lists them with when each began, those now over, and what happens with the link lost.

**Vision** (`Eyes*.kt`) matches each frame to the plan's photo by SIFT, every point taken to lie on the flat wall; too
near for that, to earlier frames that were placed, their doubt adding up. Distance to the rock also comes from parallax.
Rock is told from sky and plants by colour and smoothness, crudely. People are found by YOLOX-Nano. Ultralytics' YOLOs
weren't used, though AGPL as this is: they'd stand in the way of the commercial licence.

**DJI's SDK and newer phones.** Its pom doesn't list all its classes need: okhttp3 and Apache's old http client were missing
until Dec 27, 2026, when the app crashed on a Pixel 6 with Android 17 as soon as DJI's was started. Another open project
(WenuLink) says 4.18 runs on Android 17 with a target of 34 at most. After any crash the app leaves DJI's out until asked.

**Whose sticks.** `Loop.kt` alone decides: the pilot's only while it claims control, never while a stick is touched, and
never unless DJI's simulator is running or flying for real was confirmed since the app was opened. Every axis and sign
is in `Sticks.kt`: in velocity mode DJI's "roll" is speed ahead and "pitch" speed to the right.

**On the phone.** The distances from the rock can be changed for an approved plan as it's about to be flown (`Nearer.kt`). Set nearer, only the photos of holds come in, each along its own look: the face's and lines' are spaced
for the distance they were planned at. Set further, what's now too near backs away. In DJI's simulator the camera sees a
desk, so the pilot is given the simulator's own position in vision's place. The flight is drawn over the video,
as otherwise nothing on the screen shows one (the user took a simulated take-off for a failed one). Each second the drone's place is written out
and synced, to find it by if it's lost, whatever dies.

**Tried so far (Dec 27, 2026), all of it made up.** In `Sim.kt`'s world (gusts, lag, drifting speeds, lost video, rock 0.4 m
nearer than planned), 40 flights of each of four plans kept every limit. In deliberately rough weather 4 of 40 crossed
one, by 0.12 m at most. 12 random boulder plans from `flightplan.py`, flown twice each, kept their distance from the
planned rock; in one the simulated rock, further out than the plan's `relief_m` allowed for, was 4 cm nearer than
`clear_m`. Poses were within 1 cm on a synthetic flat wall. On photos of climbers the detector finds most of them.
On the user's Mini 2 the app has connected, shown its video and taken off in DJI's simulator.
Coming home (Dec 29, 2026, `HomeTest`): in 12 simulated flights with GPS wandering 1.5 m it hovered within 2.4 m of where it
took off, and kept its distance from the rock all the way. Whether a Mini 2 reports wind warnings or a ground distance, or
takes the lost-link setting, through SDK 4.18 is unknown.
**Not tried:** a plan flown in it, a real flight, vision on real video. Known to be weak: rock that repeats itself (bands, blocks)
gave confident poses 3 m out in a test; dry grass and buildings count as rock; the video's field of view is assumed.
Try it in DJI's simulator, then far out from an open wall, before anything near rock or a climber.
