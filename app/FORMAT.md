# What passes between the phone apps and the server

Everything a phone learns goes in the photos themselves and in one record of the capture, so that a photo is still
worth its readings wherever it ends up. The server's side is `backend/captureplan.py`, `backend/phonedata.py` and
`capture_plan()`, `merge_capture()` in `backend/server.py`; the apps' is `shared/` (Plan.kt, GuideMesh.kt, Manifest.kt).
Each side's tests read files the other really wrote (`shared/src/jvmTest/resources`).

## From the server

    GET /api/capture/meshes               [{id, name, lat, lng, climbs: ["name grade"], holds, sets: [names], bytes: {plain, textured}}]:
                                          current meshes a capture can add to; bytes, what keeping one for the viewer takes
    GET /api/capture/offline/<mesh>       {mesh, v, page, files: [{url, bytes, texture, lib}], bytes}: every file the
                                          site's viewer fetches to show a mesh (its page, scripts, the CDN modules its
                                          script imports, the API it waits for, the mesh's beta, the mesh and its textures at 2048), kept
                                          by the apps (shared Offline.kt) and given back to the page by address with no
                                          signal; without its textures, the page is opened with ?notex (a wireframe)
    GET /api/capture/plan/<mesh>          the plan below
    GET /api/capture/fresh?ids=<mesh>,…   {mesh: {key} | {newer, newer_name} | {gone: true}}: whether each mesh kept on the
                                          phone is current: its plan's key now (another than the kept plan's: get the
                                          plan and the viewer's copy again), the current mesh a rebuild made of it, or
                                          gone with nothing in its place (MeshFresh in shared Listing.kt)
    GET /api/capture/guide/<mesh>.bin     the guide below, at the plan's guide_url
    GET /api/capture/status?ids=<project>,…     {project: {status, mesh, approved, left, failure, mesh_gone, area, gym, splat}}: how each of
                                          the phone's uploads stands (UploadStatus in shared Contents.kt says it in words);
                                          one that's gone, or another account's not yet approved, is {status: "gone"}.
                                          area: {name, auto, ask, choices: [{name, boulders, routes}]}, the area its photos'
                                          GPS put it in (UploadArea); with ask, its uploader is asked which of the
                                          choices it's in, and POST /api/projects/<project>/area {k} says so
                                          gym: {id, name, ask, public}, the gym a gym capture is of (UploadGym); with ask
                                          it's a new one, and its uploader is asked once whether it's a public gym:
                                          POST /api/projects/<project>/gym {public} says so
                                          splat: true for a capture of the scenery alone (below): its mesh is its splat,
                                          and status says how its fit stands ("queued", "running", "done", "failed")
                                          A mesh is then shown in the site's own viewer, /m/<mesh>, in a web view given the
                                          phone's token (as the page keeps it: localStorage bm_token)

    GET /api/gyms/near?lat=<deg>&lng=<deg>  {gym: {id, name, captures, holds, full, library} | null, radius_m}: the gym a
                                          place is in (the nearest within radius_m), for a gym capture about to start:
                                          library is where its hold library is. Only for a phone that's signed in (401
                                          otherwise); an editor's also has m, how far off the gym's middle is, and where it is
    GET /api/gyms/<gym>/library           {v, gym, name, holds: [{id, kind, r_m, h_m, full, labs: [[L, a, b]]}]}: its
                                          library as a phone takes it (shared HoldLibrary.kt): each hold's size (r_m:
                                          the radius of a circle as big as its footprint; h_m: how far it stands out),
                                          its colours (CIELAB, as the apps' Picture has them) and whether the library
                                          knows it all round (full). kind: "hold" or "volume"

**The plan** (JSON). Lengths are the mesh's own units unless they say metres; +Y is up.

    v, made, key          the format's version (3: sets, roles, need.detail and need.texture; a hold's sets, holds and detail_m); when it was made; what it was made from: a capture's record gives
                          its plan's key back, as a mesh's frame may have changed between the download and the upload
    mesh, name, lat, lng, heading_deg     the mesh, and where it is and faces as far as the server knows
    frame                 {up, ground_y, size, height, metres_per_unit, scale_guessed}: scale_guessed if its size isn't known
    guide                 {vertices, faces, patches, sha1} of the guide
    need                  {hold: {gsd_mm, views, ladder}, patch: {gsd_mm, views}, edge: {views}, view: {views}}: what makes
                          each kind of target done. ladder: on the way in to a hold, a photo wanted at each step that many
                          times coarser than gsd_mm, up to how its photos see it now
                          detail: {close_m, views, view_deg, ladder, sides_deg, ties}: the holds of the set of beta a capture
                          is for, in place of hold: from close enough that the hold (detail_m round it) fills the picture, no
                          nearer than close_m; views at least view_deg apart; besides straight on, one from its left, right,
                          above and below, sides_deg round, where a phone can get to; and ties steps of its ladder needed,
                          not only asked for on the way in: they tie the close photos to the rest
                          texture: {gsd_mm, views, facing_deg}: rock on no climb, in place of patch: one photo taken now,
                          within facing_deg of square on. Every patch wants one such, whatever its earlier photos saw
    sets                  [{id, name, climb, targets: [hold target ids]}]: the mesh's sets of beta (made on the site)
    roles                 {start, hand, finish, foot: "#rrggbb"}: what a hold of each role is drawn in, as the site draws it
    bridge                {within_m, deg}: how near a view target, and how nearly looking as it did, a photo counts as it
    view_deg, facing_deg  views closer together than view_deg are one; a target more than facing_deg off square isn't seen
    cameras               [{c, d}]: where its photos were taken, and which way they looked
    targets               [{id, kind, p, n, r, prio, role?, from?, out?, have_gsd, have_views, climbs}]
                          kind: hold (id h<i>), patch (p<k>, the guide's patch k), edge (e<i>, with out: the way past it)
                          or view (v<i>): where one of its photos (from) was taken (p) and the way it looked (n, not a
                          surface's normal), to photograph it from again first, which ties a capture's photos to the old
                          prio: 3 a hold, 2 rock on a climb or a view, 1 other rock, 0 the ground
                          have_gsd (units a pixel) and have_views: what its photos so far gave it
                          a hold: sets (the sets of beta it's in), holds (its ids in them, which outlast a plan and are
                          kept when a set is copied or carried to another mesh) and detail_m (metres round it that are the
                          hold, when it's wanted in detail)
                          anon: a hold of a set its owner keeps private: a spot to photograph, with no role, set or id;
                          the apps leave these until the rest is done, then ask
    climbs                [{id, name, grade}]

**The guide** (`guide.bin`, little-endian): a copy of the mesh of at most 60,000 faces, to draw and to cast rays at.

    "BMG1", uint32 vertices, uint32 faces, uint32 patches
    float32 x, y, z                for each vertex
    uint32 a, b, c                 for each face
    uint16 patch                   for each face (65535: none)
    float32 finest view            for each face, units a pixel (0: never seen)
    uint8 views                    for each face

## To the server

    POST /api/projects {name}                         a project for the capture
    POST /api/projects/<id>/photos                    its photos, one a request, as a form upload
    POST /api/projects/<id>/capture                   the record below
    POST /api/projects/<id>/capture/points            the points below
    POST /api/projects/<id>/reconstruct               mesh it: with the photos of the mesh the record names, if it names one

A capture of the scenery alone (the site owner's Splat only, record mode "splat"): `POST /api/projects {name, splat:
true}` (403 to anyone but the owner), its record and points, its scenery and `scenery/done` as below, and nothing to
mesh: no photos, no `reconstruct`. The server fits its frames as they were tracked (splat.splat_only_task(): the spell
of tracking with most frames, levelled by that spell's turn on the spot, but for its frames taken within 2 s of the
tracking blinking: BLINK_SETTLE_S), leaving nothing out as a rock's, and lists the
splat as a mesh of its own (source `splat:<project>`, its file `scene.splat`) that only the owner is shown (its files,
as any withheld mesh's, go by their address alone).

**Each photo** is a JPEG stored upright: a phone's sensor reads its picture out on its side, and the app turns it on
the phone (by which way was down) and writes EXIF Orientation 1. So whatever reads it, whether or not it heeds that
tag, sees the same pixels, and the networks trained on upright pictures see one. Everything below that's in "the
stored pixels' axes" (`down`, `ar.q`, `k`) is for the picture as stored. It's named `cap_<capture>_<nnn>.jpg`, with the usual GPS tags (GPSImgDirection from true north, GPSHPositioningError) and, in
EXIF UserComment, `BMSH1:` followed by JSON in plain ASCII:

    v, app, device, cap, i, t   the format's version; the app and phone; the capture; which photo of it; when (Unix seconds)
    down                  gravity, a unit vector in the stored pixels' axes: x along the rows, y down the columns, z the
                          way the camera looks. down_src: "turn" (the phone's tracking, set right by a turn on the spot in
                          the same spell of tracking), "ar" (the tracking as it was: no turn in this spell) or "accel".
                          down_exp: with "turn", how far off that turn's down likely is (degrees, 9 times in 10). down_track:
                          the tracking's own, where a turn changed it. down_acc: this photo's accelerometer alone, less what
                          the last turn found the phone adds
    turn                  how far clockwise (0, 90, 180, 270) the sensor's picture was turned to store it
    heading, heading_acc  where the camera pointed, degrees from true north, if the compass could be trusted
    gps                   {lat, lng, alt, acc, age}: the last fix, how far off it says it may be (m) and how old (s)
    ar                    {s, p, q, track}: the spell of tracking; the camera's place (m) and turn (w, x, y, z; image axes to
                          world) in its frame, +Y up; "normal" or "limited". s is the app's name for the capture's tracking,
                          with ".2", ".3"… after each time tracking was lost for over a second and came back, and (from
                          Dec 3, 2026's apps, while taking photos of a rock outdoors) after any blink of it at all, as places
                          jumped 47 cm over one of 0.07 s in The Crack V4's: its world may then be somewhere else, so places are only comparable within one s, and even there are a
                          strong hint rather than exact (tracking drifts by about a hundredth of the way walked). A
                          capture carried on after it was finished (shared Reopen.kt) goes on under the same s, its
                          later visit the next spell; its record keeps its first `started` and fit, and every visit's turns
    k                     {fx, fy, cx, cy, w, h}: the lens, for this picture's size
    exp                   {t, iso, focus_m}
    q                     {sharp, blur_px, clip_hi, clip_lo, clip_mid (clip_hi of its middle alone), ok}: how it was judged

A photo's blob may also have: `ref: "id1-card"` with `ref_hold` (a bank card, 85.60 by 53.98 mm, lies flat on the rock
beside that hold: for the hold's size, and to be left out of everything else); `still: 1` (a full-size still on a
phone whose other photos are its tracking's frames) with `ar.span: {dt_s, moved_m, turned_deg}` (its pose is between
the tracking's either side of it: how far apart those were), `ar.paused: 1` (tracking stopped for it: the pose is the
last before) and `k_src: "derived"` (its lens was worked out from the tracking camera's: a start, to be refined).

**The record** (`capture.json`, kept whole in the project):

    v, id, app, device, started, ended     v is 14 (1: no plan, level or down_agree_deg; one `ar.s` whatever happened; 2: no detail, licence or credit; 4: no marked; 5: `level`, not `levels`;
                                           8: no mode "holds", gym.all, gym.library, nor a gym hold's lab and lib;
                                           9: no gym.others, nor what the capture got of each gym hold; and a capture of
                                           holds sent every hold it found, kept or not; 10: no gym.sweep or gym.cells;
                                           11: no mode "splat", nor splat; 12: no blinks, nor a scenery frame's blink;
                                           13: no scenery frame's hand)
    plan                  {key, made, guide}: the plan the capture went by, and its guide's sha1
    mesh, climbs          the mesh it adds to (none: a rock with no mesh), and the climbs it was kept to, if any
    mode                  "plan" (guided by a mesh), "orbit" (a rock or a gym climb with none), "holds" (v 9: holds for a
                          gym's library, each photographed from every side: no turn on the spot, so `levels` is empty
                          and every photo's down_src is "ar"; they may lie on a floor. The server names its set of
                          holds "Holds added to the gym's library") or "splat" (v 12: the scenery alone, no photos)
    splat                 {centre, rock_m, ring_m, s} (v 12, mode "splat"): the middle its walk went round, where it was
                          tapped in the world of the tracking's spell s, about how far its sides reach, and how far out
                          the walk went (the owner can take it further out or nearer in as they go)
    blinks                [{t, s, lost_s, moved_m, turned_deg}] (v 13, mode "splat"): each time its tracking was lost
                          for under a second and came back with its world kept (another spell would have nothing to tie
                          it by): when it came back, in spell s, how long it was lost, and how far the phone moved and
                          turned from where it was last tracked to where it was first after (its walking in that time
                          too: a jump shows as more than that). Each scenery frame of that spell after it has a blink
                          (Scenery, below)
    fit                   {scale, rot, shift, tilt_deg, taps, matched, rms_m}: the mesh-to-world fit used; tilt_deg is how
                          far off level the mesh turned out to be, and scale its metres a unit
    place                 {lat, lng, alt, acc_m, n, seconds}: its GPS fixes averaged, the phone moving about the rock.
                          Until v 10's apps this was every fix since the app was opened, wherever the phone had been
                          since (0.9 to 1.2 km out on the first gym captures): the server goes by the photos' own fixes
    levels                [{s, down, tilt_deg, offset, offset_deg, spread_deg, sectors, samples, expected_deg, axis_tilt_deg,
                          gravity, force_mean, limit_deg, from_s}]: each turn on the spot that found down, in the world of its
                          spell of tracking s (as a photo's ar.s) and only there: which way is down there; how far the
                          tracking's own was off; what the phone adds to its accelerometer (m/s2, in the axes of the picture
                          as the sensor reads it: before any photo's `turn`) and how many degrees that's worth; how far the
                          directions faced disagreed; how far off down likely is from that and from how far the axis turned
                          about leaned (axis_tilt_deg); gravity's strength found and the accelerometer's mean reading; and
                          the agreement asked for. A blink of the tracking starts a spell whose down is the last one's (which
                          way is up doesn't jump with places): the same again, s the new spell and from_s the turn's own.
                          Empty if every turn was skipped. Before v 6, `level`: one such, without s
                          (the first spell) or what follows samples
    down_agree_deg        how far each kept photo's down was from its own accelerometer's, in the middle
    calibration           {mag_offset, mag_field_ut, mag_rms_ut}
    skipped               {target: why}
    detail                {set, holds: [{target, ids, p, r_m, gsd_mm, views, views_of, sides, sides_of, ties, ties_of, card,
                          done}]}: the set of beta it was for, if one was chosen, and what each of its holds got: its finest
                          view, the directions that count of those needed, the sides with a close view (front, left, right,
                          above, below) of those wanted, the tying photos, and whether one has a card beside it. p is in the
                          plan's mesh's coordinates; ids are the holds' own (betasets.json)
    licence, credit       what its photos are given under by whoever took them ("CC-BY-4.0") and who to credit; each
                          photo's blob says the same (lic, by). The server keeps both with the mesh's record of its photos
    progress              {total, done, skipped, holds, holds_done}
    shots                 [{name, blob, kept, why, notes, helped}]: every photo taken, kept or not, with its readings
                          (helped: the targets it counted for; round a rock with no mesh, `stop<n>`, the lap's stop it's of (before Dec 3,
                          2026's apps, `sector<k>` of the first ring, `ring<n>_sector<k>` of others))
    marked                [{id, s, p, m}]: holds marked on the phone (Mark a hold): where tapped, in the world of the
                          tracking's spell s (as a photo's ar.s; null with no photo taken), and with a mesh to go by, where
                          the phone's fit put it in that mesh's coordinates (m). Once the capture is meshed, the server puts
                          them on the mesh, by the photos of their spell it placed (phone_holds()), as a set of beta of the
                          account's, "Marked on the phone", each a hand until changed; and on the mesh it added to, once tied
                          (a gym climb's set is named after its colour: "Yellow climb (gym)"). A gym climb's holds found by
                          their colour are here too, ids g<n>, in the spell of its last photo
    gym                   {name, rgb, tolerance, finder, tapped, holds: [{id, p, r_m, photos, picked}], colour_blobs,
                          model_blobs} (v 7): a gym climb captured by its holds' colour: what the colour was called and
                          drawn in ("#rrggbb"), how widely it was taken (1 as first set), whether the colour finder's patches
                          or a hold-finding model's counted, the CIELAB colour of each hold tapped as being of it, the holds
                          found (in the tracking's world, as marked's; picked if tapped; photos: how many found it), and
                          how many patches each finder found in all its photos. v 9: all: 1 for holds of every colour
                          (mode "holds"; name is then "any", unless holds were tapped); library: {gym, holds, full,
                          new_only}, the gym's library as the phone had it (how many holds, how many known all round,
                          and 1 if only holds new to it were asked for); and each hold's lab (its colour, CIELAB) and
                          lib (the library's hold the phone took it for, by colour and size: a guess the server doesn't use).
                          v 10: others: 1 if, of holds of every colour, the others in the photos were found too (else
                          only those tapped count, and only they are here). A capture of holds sends its tapped holds
                          and those found that were kept on the phone, never the rest. And what the capture got of each
                          hold photographed from its sides: sides (those it has enough close photos of that join up: "front", "left",
                          "right", "above", "below"), sides_of (those wanted), sides_out (those left out on the phone:
                          Can't get it from…), views (photos that had it in view), front (which way the phone took it to
                          face, a unit vector in the tracking's world, which its sides were told by), front_from ("wall":
                          the tracked points round it; "view": its first close photo) and gsd_mm (its finest view). The
                          server holds these against the mesh (gymholds.json's holds' `phone`).
                          v 11: sweep: "climb" or "wall" for a gym capture with no tapping (mode "orbit"; name "any", no
                          holds, nothing marked): a climb or a section of wall framed in the picture, each part of it
                          (cells CELL_M apart) photographed from a few directions; cells: {n, done, cell_m, normal}, how
                          many parts, how many were done, how far apart, and which way the wall faced. The server finds
                          its holds in the mesh as in any gym capture's
    checked               [id] (v 8): holds of marked the app found by itself (a gym climb's, not tapped), each looked over
                          and kept by the uploader on the phone, while capturing or before sending. Those left out are gone from marked and
                          gym's holds; a capture with found holds not in checked isn't sent

**The points** (`points.bin`, kept in the project as `capture-points.bin`): what the phone's tracking found of the world,
one to each 5 cm, within 8 m of the phone across the ground (from Dec 3, 2026's apps: before, scenery up to 100 m off
could fill it before the first photo), 40,000 at most to a spell (20,000 before). Noisy to a centimetre or so, except from a lidar.

    "BMP1", uint32 how many
    float32 x, y, z, uint16 spell      for each: where, in the tracking's world (metres, +Y up), and which spell of
                                       tracking found it: 1 the first (photos' `ar.s` with no ".n"), 2 the one after ".2"

`feat` (in a photo's blob, and its `shot` line in the log): whether it looks likely to match the photos near it when
meshed, for warnings only (a photo is never left out for it) and for tuning those warnings against which photos
meshing placed. {n: corners found on a 640-pixel copy (app/shared Features.kt), tried: the kept photos near it it was
matched against, best: the most matches with one of them that agree with where the tracking put both, to: that photo,
ar_pts: points the tracking was following as it was taken, ar_cells: points it had found in what the photo shows, one
to each 5 cm}. The warnings (Session's FEW_CORNERS, FEW_LINKS, FEW_AR_POINTS) are in the photo's notes.

**Scenery** (record v 4, `scenery`): frames of what's around the rock, for the site's backdrop, never meshed: those of
a walk round it (kind "walk", `scn_<capture>_<nnn>.jpg`) and of the turn on the spot (kind "pano",
`pano_<capture>_<nn>.jpg`), each {name, kind, t, ar: {s, p, q} as a photo's, k: its lens, turn, sharp, blur_px, down,
down_src, down_exp as a photo's (record v 6), and for the scenery alone, blink: {n, after_s}, how many of its spell's
blinks came before it and how long after the last it was taken (record v 13; none before any), and hand, whether it was
asked for with Take on the walk rather than taken by itself (record v 14)}, for the picture as stored (upright, EXIF
Orientation 1, no readings in its EXIF). Frames are taken as the phone moves or turns, wherever it is, and one overdue
however smeared (SceneryWalk): blur_px says how much. Sent after the request to mesh, each to
`POST /api/projects/<id>/scenery` (multipart, kept in the project's scenery/), then `POST /api/projects/<id>/scenery/done`;
the server fits them once the capture's mesh is made (backend/splat.py) and puts `scene.splat`, `scene-small.splat`,
`scene-pano.webp` and `scene.json` in its folder.

**How it went** (`capture-log.jsonl`, sent last, to `POST /api/projects/<id>/capture/log`; kept in the project as
`capture-log.jsonl`): JSON lines, each {t: seconds since the capture's first frame, e: what, ...}, written as the
capture runs (app/shared EventLog.kt), a line for each change and not each frame: `start`, `camera` (how the app set
its camera up; Android: full_photos, whether full-size stills were tried: "on", "off" in Settings, "blocked" by an
earlier capture's failure, with full_blocked its reason, or "reopened", as the capture's photos so far are), `phase`, `tracking`, `says` and `hint` (when what's asked for changes; with the `side` of a hold it asks for and how far off the hold is, from_m), `frames` (every 5 s: fps, the
longest gap, untracked frames), `level` (each whole turn on the spot: whether taken, and everything its fit found, as
the record's levels have it, with why one was rejected: "few", "singular" or "not_gravity"), `level_redo` (a direction
of the turn cleared to face again, with the fit so far), `level_limit` (Looser or Stricter), `level_limit_refused` (Looser past the phone's own down), `level_skipped` (with the
fit so far and the phone's own down's likely error), `down_note` (the tracking lost its place after a turn: how many
photos the turn set right, and whether a turn again was offered), `turn_again`, `down_note_dismissed`,
`hold` (v 10, a capture of holds: each hold being photographed, whenever it changes: where it's taken to be (p) and how big, front and front_from, the
sides wanted and had, close and linked (its close photos, and how many join up with one from straight on), views, and for the photo that changed it photo_side, photo_from_m and photo_off_front_deg; a tapped hold
put again by the tracked points shows as a line with a new p), `drop_side` (Can't get it from…), `gym_others` (Find others),
`imu_clock` (how far the motion sensors' clock is from the camera's, found by matching the gyroscope to the tracking: the
first few tries and each change), `tap_model`, `tap_rock`, `refine`, `fit_confirmed`, `spell` (with the turn's spell and its photos; `blink` true for a blink's), `unmark` (a hold just marked taken back), `reopen` (a capture carried on: the lines after it are
the later visit's, their t from its own first frame), `ring` (another ring
round the rock asked for, before Dec 3, 2026's apps: its number), `shoot`,
`shot` (both, and `shutter_lapsed`, with the smear the phone's motion was taken to give, blur_px, in its two parts and
what they're from: turn_px from gyro_rad_s, move_px from speed_m_s across what's far_m off. `shoot`'s is the motion as
the photo was asked for, with the `steadiness` then (strict, relaxed or off); `shot`'s as the picture was taken, which
is what it's judged by, with speed_after_m_s, the speed by the time it was judged), `steadiness` (the screen's Steady
changed: `to`), `photo_ms` (Android: what a photo cost, acquire_ms and copy_ms of them on the drawing thread; its size; and what the camera says of that picture: readout_ms, the time from its first line read out to its last, and ois and eis, whether its lens and its picture were being held steady, 0 for off. For a full-size still instead: wait_ms from asking to its coming, placed (`between` the two of ARCore's frames either side of it; `frame`, one of the same moment; `near` one; `none`), exp_s and iso as taken, set (its shutter and gain were asked for), bias_ev and white (its white balance was the first photo's)), `camera_shared` (Android, full-size photos on: the camera opened by the app and lent to ARCore, with the still's size and what the camera lets be asked), `camera_shared_failed` (why that couldn't be had: the capture goes on with ARCore's frames), `stills_off` (it could, but no still came), `still_failed`, `white_kept` (the photo whose white balance the stills after it have), `still_exposure_auto` (stills' exposure left to the camera, after ones asked for came out too bright or dark), `exposure_bias` (iPhone: the stops the camera is asked to expose by off its own choice, `ev`, as that changes: less in sunlight), `no_shot`, `error`, `start_failed`, and the screen's buttons. Its upload never holds the rest up.

**Crashes**: what the app wrote as it crashed, one file each, sent with the next capture uploaded to
`POST /api/projects/<id>/capture/crash` and kept in its project's `crashes/`; the owner's phone is told.

**A gym capture's gym.** The answer to `POST /api/projects/<id>/capture` has `gym: {id, name}` when the record is a gym
capture's (it has `gym`, or `mode` "holds") or adds to a gym capture's mesh: the gym it's of, by its `place` (else its
photos' GPS): the nearest within the server's radius, else one made there.

## On the server, once a capture is meshed

A gym capture's mesh is looked over (backend/gyms.py): its wall's panels, the holds on them, and which hold of its
gym's library each is, kept beside it as `gymholds.json` (`GET /api/meshes/<mesh>/gym`). A hold the phone marked has
`phone` there: how far the phone had it from its bump (off_m), how far from square to its wall the phone took it to
face (front_off_deg), and the sides it counted, each also a line of the project's log. The holds the library
doesn't know all round become a set of beta of the uploader's on the mesh, "New to the gym's library", which a plan's
`sets` then lists like any other: a capture for that set (hold closeups) is what fills the library in.


A capture's mesh is kept beside the mesh it added to (`meshes.adds_to`), never in its place, and tied to it by
`frame.json` in its folder: how the former mesh's coordinates sit in its own. `backend/frames.py` has the format and
the one function that finds it from the cameras two meshes share; the server writes it for a mesh made by meshing
every photo afresh (`how: "cameras"`), and the incremental pipeline (experiments/mapper/incr) for its own (`"add"`,
`"add+relevel"`, `"refit"`), so that either kind is treated alike.

    v, of, how, made, note
    status                "tied", or "untied" with why
    scale, rot, shift     x_this = scale * rot @ x_of + shift   (rot: 3 rows)
    shared, of_shared     the cameras that agreed, of those in common
    rms, rms_m            how far those cameras are from where the tie puts them (this mesh's units; metres if known)
    tilt_deg, rot_deg     the angle between the two meshes' ups; and the whole turn
    carried               what was brought over from the former mesh through it (marked holds, climbs' views)

Which of the tied meshes their climbs open is an editor's choice (`POST /api/meshes/<id>/prefer`, `meshes.preferred`),
the newest until one is made. What took each upload's photos is kept as `projects.device` (and `app`): from the
record for a capture, else from the photos' own EXIF.
