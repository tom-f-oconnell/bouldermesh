# BoulderMesh phone apps

Android and iPhone apps for photographing a boulder so that its mesh comes out whole, level, the right size and in the
right place. They show what's still to photograph over the camera's picture, take each photo when it's worth taking,
judge it, and record with it which way was down, where the phone was and which way it faced. **Neither has run on a
phone yet**: see [What's been checked](#whats-been-checked).

## Using it

1. **While you have signal**, open *Get meshes…* and get the boulders you'll visit (nearest first; *Get the N within
   2 km* takes them all). It asks whether to keep each with its textures or without (shown as a wireframe), saying
   what each takes. They're kept on the phone, with their holds and beta, for capturing and for the viewer, and work
   with no signal. When Home or *Get meshes* comes up with signal, each kept mesh whose holds, beta, mesh or size have
   changed on the server says so, with *Update*; one rebuilt there offers *Get the newer mesh*, which takes the old one's
   place (the old one stays while a capture still to be sent was taken to add to it). Home does either by itself, as
   *Settings* says (*Update the meshes on this phone*: *On Wi-Fi* as it comes, *Always* or *Never*), but for a mesh with
   a capture still to be sent. Searching lists the newest first;
   a mesh already on the phone has *View* beside it. On Home, *Add to a mesh* lists those kept, newest first, and folds
   away when pressed.
2. **Before a capture**, *Calibrate* the compass: half a minute of turning the phone every which way, away from metal.
   The first outdoor capture asks whether to, while it hasn't been. Each capture starts with how its kind goes (outdoor,
   adding to a mesh, hold closeups, gym, gym holds), until *Don't show again* for that kind; *Settings* shows each, and *Show tips
   again* towards its bottom brings them, the compass question and the viewer's own tips back.
3. **At the rock**, press *Capture* on its mesh. It first asks for **one slow turn all the way round on the spot**, with
   the phone held as for a photo, steadily and at the same angle to you all the way round (it needn't be upright): that's how
   it finds which way is down (below). Then a small model of the
   mesh appears in front of you:
   - tap a spot on the model that you can find on the rock, then tap the same spot on the real rock (as in the site's
     viewer, one finger turns the model, a pinch zooms in on a spot, two fingers move it; *Bring it here* puts it back);
   - the beta's holds show on the model in their colours, as on the site, to help find spots; each spot you tap is
     marked with a white cross;
   - do that once more, with a spot well to one side of the first;
   - the mesh is drawn over the rock. If it sits on it, press *It fits: start*. If not, *Add a spot* or *Start again*.
4. **Follow the words at the top.** It first walks you to a few rings in the air: where earlier photos of the rock
   were taken, to take one again from each, which is what ties your photos to those. Then red parts of the mesh still
   need photos, amber ones are part done, green ones done; rings mark holds. On the way in to a hold it asks you to
   stop for a photo at each halving of the distance. The app takes a photo by itself when you're holding still somewhere useful, and says so
   when one came out blurred or badly lit. *Skip this* leaves what can't be reached (too high, the back). *Take* takes
   one whatever is in view, as soon as you hold still (*Hold still…* while it waits, up to 8 s).
   *Steady* (in *Settings*, for every kind of capture) says how still that is: *relaxed* as it starts (for now), for a mesh as good in shape as strict's and a
   little softer to look at, and what suits a pole, hanging off the wall or a gym's soft mats; *strict* for the
   sharpest photos; *off* takes at once.
5. **Finish**, then *Upload* once you have signal. The server meshes your photos together with the mesh's own.
   It goes on with the app out of sight or the screen off (Android shows a notification while it's sending), and one
   cut off carries on by itself when the app is next opened.
   Missed the scenery or the panorama? While you're still at the rock and nothing is sent, *Add more* on the capture
   carries it on: the turn on the spot again (the panorama), line up again, then 8 or so photos of the rock before
   *Scenery*, as they place this visit's frames on the mesh.
   On *Scenery*'s walk (and the owner's *Splat only*), frames are taken as you move or turn, wherever you are: about every
   0.3 m or 8°, and within a couple of seconds however unsteady the phone. *Take* adds one of what's in view.
   A walk goes on for as long as you walk it (about half a MB a frame, 1,000 of them in twenty minutes): the longer it
   is, the longer its splat takes to fit.
6. **Once it's meshed**, it's got by itself when Home next finds that out (*Settings*: *On Wi-Fi* as it comes,
   *Always* or *Never*; each once, so one removed stays removed), or get it from *Get meshes…*; then *View*, on it or
   on its capture, shows it in the site's own viewer (`/m/<id>?app=android`
   or `ios`: the view alone, with only the settings that apply to it at its top right, and a bug report form over it).
   *Your captures* on Home, folded away until pressed, lists the captures on the phone (with their size) and the
   account's on the server. Home asks the server how each upload stands whenever it comes up and there's a connection
   (*Check if meshed* asks again); press a capture for what it holds, grouped by what each photo was for (each climb,
   the card, tying to the old photos, the scenery), with what's been sent ticked, and *View its mesh*. With no signal, the viewer shows the copy kept on the phone (as
   a wireframe if it was kept without textures); an upload's mesh can be kept too (*Keep for viewing with no signal*,
   on its screen).
7. **Adding beta**, signed in from an invite: *View* a mesh, then **+** beside *Beta* and tap the rock, as on the site.
   With no signal it's kept on the phone, shown in the viewer and used by captures, and sent once Home comes up with
   signal. The first time, it asks whether others see your beta under your name or anonymously (as anonymous-1, …;
   anonymous unless you say), which your account (your name at the top of the site) changes later.
   *Capture hold closeups…* on a mesh opens it in the viewer: tick any of its sets of beta (yours, others', and each
   video's as found by the pose model, below a line), tap any hold on the rock to leave it out (it goes faint), then
   *Capture N holds*.
8. **Captures no longer on the phone** (deleted, sent from another phone, or lost when the app was uninstalled) are
   listed under *Your captures on the server*, with how each stands, once the phone is signed in to
   your account. Uninstalling deletes the captures on the phone: on Android 10 and later, tick *Keep app data* in the
   uninstall prompt to keep them. Updating keeps them.

Meshes and captures go over Wi-Fi or mobile data alike unless *Settings* says *only over Wi-Fi* for either: then the
app waits for unmetered Wi-Fi (not a phone's hotspot) and carries on by itself once there is one, while it's open.
The app asks nothing of the server by itself with no connection, and never checks on a timer: only when a screen
comes up or a button is pressed (and, on Android, a look for a newer build at most every 10 minutes it's opened).
A mesh being got shows a bar of how much of it has come.

A rock with no mesh: *Outdoor capture…* (under *From scratch*), then one lap of stops round it. At each stop, feet
planted 2-3 m out, fan the phone across the rock and up and down, some high and some low (about ten photos, closeups
of what you can reach among them); then a step along, about a metre, and on round to two stops past where you began.
The map by the photo count shows your stops from above, turned the way you face, with gaps round the rock in orange.
The words at the top nudge you where joining up is in doubt: a big step (*one on the way*), only closeups (*one from a
step back*), a stop that may not join the last. *Mark a hold*, then a tap, adds a hold of yours to the mesh's beta;
*Undo mark* takes it back for half a minute after.

A gym climb: *Gym capture…*, then tap one of its holds. The others of its colour are found in each photo as
you take them, ringed in that colour, and asked for close up (from the ground: one too high asks only for what a phone
held up can do). *Not part of it*, then a ring, leaves out another climb's hold of the same colour; *Add a … hold* adds
one it missed; *Colour: narrower* / *wider* change how near a colour has to be. Once meshed, its holds are a set of beta
of yours named after the colour ("Yellow climb (gym)"). *Found by: colour* goes by colour alone, so holds the colour
of the wall behind them aren't found; *Found by: model* first has a small model (experiments/holds) say which pixels
are holds, which leaves out painted walls and clutter, and finds a blue hold on a blue wall. Climbs marked with tape,
and holds two climbs share, aren't told apart either way. Holds found (not tapped) are only guesses: they're ringed grey and
not asked for close up until checked. *Check them* lists each with where it came from (colour or model, in how many
photos) and a piece of the photo it's clearest in, ringed, to keep or reject; *Keep all* and *Reject all* do so at once.
Any still unchecked at the end are asked about on *Check its holds* before uploading, and Upload stays off until then.

*Gym capture…* also offers two ways with no tapping: *all holds of a climb*, or *a section of wall* (a board, a
panel). After the turn on the spot, step back until the climb or the section fills the picture: rings appear on the
wall where the phone has found it, one for each part (40 cm apart). Hold still and that's what's captured. Each part is
then asked for from three directions about a metre off (parts out of reach from below, with the phone held up); *Skip
this* passes over one. Nothing is found on the phone: the server finds the holds in the mesh, and they join the gym's
library as any gym capture's do. A climb's holds aren't told from the others around it yet.

Holds for a gym's library: *Add gym holds…*, then tap a hold. There's no turn on the spot, no compass and no scenery:
a hold's model is the same however it's bolted on, so only the hold matters. The holds may be on a wall, or laid out
on a floor or a table.

- **Only the holds you tap are photographed.** *Add a hold*, then a tap, adds another: as many as you like in one
  capture. Tap from where you see all of the hold, a step or two back. A hold tapped from further off is put again
  where the tap's line meets the points the phone tracks, as you walk up to it.
- **Photos take themselves on the way in and round it**, wherever the hold is seen from somewhere new. Those are what
  join the close ones together when it's meshed.
- **Within arm's length it's asked for from each side**: straight on first (no close photo from a side is taken
  before it, as those join up only through it), then its left, its right, above and below, about 40° round each way,
  whichever still wanted is nearest where the phone is. Where a move is both across and up or down, the words say both. The mesh comes from these photos alone, so
  a side takes three that overlap, each a step on from the last, with most of the hold in the picture: about 13 photos
  in all. The line under the hint lists the sides it has and those still wanted, with how many photos of each. *Can't get it from…* leaves out the side being asked for (another hold or a wall in the
  way); *Skip this* leaves the hold.
- **Steady starts at relaxed** in these captures: a phone held at arm's length round a hold isn't as still as one
  pointed at a rock.
- *Find others* (off as it comes) has the app find the other holds in the photos too, of any colour with the phone's
  hold-finding model, of the colours tapped without it: grey rings until kept (*Check them*). Close to a hold it takes
  the hold's chalked and shaded parts for several holds, which is why it's off. Those not kept aren't sent.
- The server puts the capture in the gym it was taken in (the nearest within a quarter of a mile, else a new one),
  and its holds in that gym's library, once it's meshed. The site's *Indoor > Gyms* (`/gyms`) shows each gym's library. The first capture of a new gym asks, on its upload's page, whether it's a public gym: everyone sees a public one; any other only you and the site's editors.
- *New holds only* (in either kind of gym capture, where the gym has a library): the holds the library already knows
  all round are left, drawn faint, and the rest are ringed in magenta and asked for from every side. The phone gets
  the library when the capture starts, by where it is (the last one got is kept for no signal). It goes by colour and
  size alone, so it leans towards calling a hold new; the server tells holds apart by shape, and keeps any it didn't
  know as a set of beta on the capture's mesh, *New to the gym's library*, for *Capture hold closeups…*.
- On a phone signed in to the site, a gym's library on the site has *Capture more* on each hold it wants close up:
  it opens the app on that hold alone (getting the capture's mesh first if the phone hasn't it), by a
  `bouldermesh://capture` link (CaptureLink.kt).
- Closeups of a hold the library wants ask, besides straight on, only for the sides that what it hasn't seen of the
  hold faces (its holes and the mesher's guesses, as the library's model has them now, from every capture of it), where
  a phone can get to them; every side if it can't say, or can get to none of them.

*Mark a hold* (with or without a mesh): tap a hold on the rock, and it's asked for close up. Once the capture is meshed,
the holds you marked are on the mesh as a set of beta of yours, *Marked on the phone* (each a hand hold: change the
roles in the site's list of beta over the view), and on the mesh you were adding to as well.

While photos are taken, a small cyan camera outline hangs in the air where each kept photo was taken, opening the way
it looked (fainter for those from before the phone last lost its place), and, once it's lined up, a grey one for each of the
mesh's own photos of the part of the rock in view, so you can see which angles are done. *Add more* on a capture
not yet sent shows its first visit's photos in cyan too, once the mesh is lined up again. That, and
the hints on where to go next (the arrow and the words saying to turn, come nearer or walk round), can each be turned
off in *Settings*, under *Drawn over the camera*: with hints off you go where you like, and *Hold still*, *Done* and
what a photo lacked are still said.

For a phone out of sight, *Settings* has two sounds, both off at first: a bell
when a photo is kept, and a tick over and over while a photo from where the phone is would add nothing. With Auto on,
move until the ticking stops, hold still, and wait for the bell.

Uploading needs an account or the site's editing token. The first time the app opens, it asks to be signed in, with
both ways below, until it is or *Not now* is pressed. On a phone signed in to the site, your account's *Sign the app in*
opens the app signed in, with your photos credited to your account's name (the app's *Open boulderme.sh* opens the site
on that panel). Otherwise, in *Settings*,
paste an invite link, a code from *Sign in another device* on the site, or the link from the admin page's *Pair a
phone*. The app's own *Sign in another device* (in *Settings*) gives a code for signing in on a computer: there, *Edit…*,
*Sign in with a code*.

Signed in, *Settings*' *Profile and sharing* has your picture, height and wingspan, and whom you share everything you add
with, as the site's account panel does: who shares with you, uploads shown to you (*View*), and videos you're said to
climb in (*Not me*).

**A phone with the lower part of its screen broken:** give its account the role *george* (admin page, *People*; or
invite as one). Signed in with it, both apps draw everything, dialogs too, in the top 60% of the screen (`HALF_SHARE`
in Terms.kt), from the next start (or at once when signing in). The phone's own keyboard still comes up at the bottom.

## More

- **The site owner's debug tools** (Android; at the top of *Settings* when the phone is signed in as the owner):
  *Line up: phone only* / *Server only* on a kept mesh lines up by itself, that way alone, with no turn on the spot and
  no taps (it keeps trying); *Leave* keeps the test apart from captures, listed there with when it began and, until it's been sent, *Upload for debugging*
  (to the server's debug/lineup/: on the public server, `~/bouldermesh/debug` on its system disk).
  *Features drawn while lining up* (on unless turned off there) shows, in those tests and in the owner's captures on a
  mesh alike, what the last view placed against the mesh came to, until photos start:
  - **dots** over the camera's picture are that view's features, and **rings** on the mesh are the mesh's points
    (on the small model while lining up; over the rock once lined up, where a feature's dot sits inside its point's
    ring wherever the fit is right, and apart from it by how far out it is);
  - small and faint: matched to nothing (the strongest 300 of the view's; the 300 of the mesh's points seen in the
    most photos); magenta dots and cyan rings: matched to one another; green: matched, and agreeing with other matches
    on where the camera was (at most 500 matches are drawn, those first);
  - a line joins each matched feature to its point (green if it agrees, else magenta at the feature and cyan at
    the point) while the mesh as drawn is near the features: the small model moved and turned over the rock, or the
    mesh once lined up, where a line is how far out the fit is there. *Lines between matches* sets how near: the
    middle one of the green matches (of them all, with fewer than 4 green) within 5, 10 (at first), 20 or 40% of
    the picture's shorter side of its point, or never, or always;
  - the top of the screen counts them (features, matched, agreeing, against the 25 that must agree for a view to be
    placed), says which view it was and whether the phone or the server placed it, and how many views are placed
    so far, with why they haven't lined the mesh up yet.

  The server says what it made of a view's features only when the request asks (`seen`), which only this does.

  *Hold finding* shows each finder's patches (colour, A; the model, B) in a photo taken then or one of a capture's, or
  *Live* over the camera, with the colour's tolerance, the model's margin (and mask, in a photo); a tap starts again
  from that hold. Live keeps each tap's frame (and *Keep frame*'s) with what was found in it, in the app's files under
  `holdlive/`, listed as photos to look at again.
  *Timing traces of captures* (on unless turned off there) keeps, for each capture, how long each part took and how it
  came out (`Trace`): each phase, lining up by the phone and by the server (each step's ms, the server's own part, and
  which placed the frame), each target asked for (a hold close up, with its photos kept and not), each photo's work and
  a gym climb's holds found in it. It's held in memory while the capture runs, written when it pauses or ends, and sent
  by itself afterwards (never during one) to the server's debug/capture/<capture id>/, unless *Sent by themselves* is
  off; the latest are listed there with *Send*. With it go each change to the fit and where the phone was then, the
  capture's log and the points tracked, also for a capture left with no photos kept (which is otherwise deleted).

- **What counts as done** comes with each mesh from the server (`need` in its plan): a hold seen at 0.5 mm of rock a
  pixel from 4 directions at least 15° apart, other rock on a climb at 1.5 mm from 3, and each edge where the mesh
  ends from 3. What the mesh's existing photos already gave counts. *Doing: its climbs / whole rock* switches between
  holds and the rock on climbs, and everything but the ground. A hold too high to be had that finely from the ground
  asks for the best a phone held up can do.
- **Which way is down** sets how steep the mesh's walls are, and no one sensor reading can be trusted for it: an
  accelerometer's zero is typically off by a degree or so, and it doesn't sit exactly square to the camera. Both are
  fixed to the phone, though, and gravity to the world: so over a turn on the spot the phone's errors point every way in
  turn and cancel, as a spirit level's does when it's turned end for end. Nothing level or plumb is needed. The screen
  says afterwards how far off down likely is, how far the phone's own tracking had been off, and how far one reading
  would have been.
  - During the turn, a ring shows each direction (green once read), a bar how still the phone is now against what it
    should stay under, and how well the directions read so far agree. From five directions on, one that spoils the
    rest is cleared as soon as it shows (orange on the ring, with which way to turn to face it again); the rest are kept.
  - **Looser / Stricter** set how closely the directions must agree (0.4° at first, up to 2.5°; the phone remembers
    the choice). Each says what down then likely comes to (about 0.4 times the agreement), against the phone's own
    down without the turn. It won't go looser than where the turn would do no better than the phone's own, and warns
    (orange) if the phone's own turns out better than what's asked for mid-turn.
  - **Skip** asks first, saying how far off the phone's own down likely is: from this turn so far, the phone's
    earlier turns, or a guess of 0.5° (three Pixel 6 captures' photos put it at 0.3-0.4°).
  - **Down holds only while the phone keeps its place.** If it loses it for over a second, its world may move, so
    photos from then on aren't given the turn's down, and the screen says so. With fewer than 8 photos taken since the
    turn, it offers **Turn again**, in the new world; the mesh is levelled by the photos a turn set right.
  Each photo carries down as the turn found it, and its own accelerometer's beside it, and the screen says if the two
  drift apart. In simulation this finds down to about 0.1°. On a Pixel 6 the turn never finished until a fix in
  Nov 2026 (every one came out "didn't add up"); since then it's untried on a phone.
- **A photo isn't kept** if the phone's own motion would have smeared it by more than 1.5 pixels (from its gyroscope
  and its speed as the picture was taken, and the shutter time) or the phone was turning faster than 0.135 rad/s (8° a
  second), if it's much softer than this capture's others, if
  more than 5% of its middle (half its width by half its height) is blown out, or 25% of all of it, or 25% of it is
  black, or if the phone had lost track of where it was. Sky and sunlit ground at a picture's edges are let be. After
  one not kept for its light, Auto takes no other until the phone has moved 10 cm or turned 8°.
- **Steady** (the capture screen's button, kept from one capture to the next; *relaxed* until it's pressed): *strict* takes a photo once that smear
  has been under 1 pixel for 0.3 s; *relaxed* at the first frame it's under 2, and keeps a photo by what its pixels
  show (softer than half this capture's usual isn't kept, which is about 3 pixels of smear) and not by the smear or
  the turning expected; *off* takes at once and keeps likewise. Strict and relaxed both take none while the phone
  turns faster than 0.09 rad/s (5° a second): a camera reads its picture out a line at a time, and turning bends it
  however short the shutter, which in sunlight strict's pixel of smear alone let through at two to four times that. What relaxed gives up, measured: [experiments/steady](../experiments/steady/README.md).
- **Each photo carries** its readings in its EXIF (`BMSH1:` in UserComment, and the usual GPS tags), and the capture a
  record (`capture.json`): [FORMAT.md](FORMAT.md). The server uses them to level the mesh, size it (from how far the
  phone moved between photos), turn it to north and put it on the map.
- **Android photos are small**: ARCore only gives the frames it tracks with (1920 x 1080 on most phones), so a hold
  needs photographing from about 70 cm or nearer. An iPhone gives its full 12 megapixels while tracking, and its
  shutter is kept to 1/120 s or shorter; in sunlight (its own shutter at 1/250 s or shorter) it's asked to expose
  half a stop less, for sunlit rock not to blow out.
- **Full-size photos on Android** (Settings, off as it comes: new, and as of Nov 30, 2026 never run on a phone): the
  app opens the camera itself and lends it to ARCore, and a photo is a still asked of the camera between ARCore's
  frames (4080 x 3072 on a Pixel 6), placed between the frames either side of it. Its shutter is kept to
  1/120 s with the gain making it up, half a stop less in sunlight, and the first kept photo's white balance is held
  for the rest, where the camera lets these be asked. A camera that can't be had so, gives no frame in 8 s or no still
  in two tries puts the capture back on ARCore's frames by itself, says so, and Settings then says why until it's
  turned off and on. A capture carried on takes photos the size its first were.
- A capture's mesh is new, beside the one it adds to, and linked to the same climbs: which to keep is yours.
- **The web views' JavaScript bridges**: Android's `window.BoulderMeshApp` (the share sheet, and keeping beta marked
  with no signal) and iOS's `bmBeta` message (`WKScriptMessageHandler`, with the drafts given back as
  `BM_BETA_DRAFTS`). The page's error reports drop messages naming `WKWebView` (Brave on iOS throws one from its own
  bridge) only outside the apps (`NOT_OURS` in frontend/index.html, `NOISE` in backend/sitehealth.py).

## Building

Android, anywhere with a JDK (17 or later) and the Android SDK (`ANDROID_HOME`, or `sdk.dir` in `local.properties`):

    ./gradlew :android:assembleDebug        # android/build/outputs/apk/debug/android-debug.apk
    adb install -r android/build/outputs/apk/debug/android-debug.apk

or `./apk.sh` (`--install` to put it on the phone `adb` sees), which keeps a copy named by its commit in `dist/`. Every
push that changes `app/` also builds one on GitHub, kept 30 days as the run's `android-debug-<commit>` artifact, and
on main, when the Android app's own code or build changed since the last (not for docs, tests, CI's scripts or the
iPhone app alone, so phones aren't offered updates that change nothing), as the release [android-latest](https://github.com/tom-f-oconnell/bouldermesh/releases/tag/android-latest):
open that on the phone, tap the `.apk` and allow installing it, with no USB and no sign-in. Its `bouldermesh.apk` is the same file
under a name that stays, a direct download: https://github.com/tom-f-oconnell/bouldermesh/releases/download/android-latest/bouldermesh.apk
(the volunteer page's *Data collection* links to it, with how testers install, sign in and use the apps).

Every build is signed with one key, so each installs over the last, keeping captures not yet sent, and the app updates
itself: it looks for a newer build each time it comes to the front, at most every 10 minutes (the release's title says
its build number, CI's run number, which is its `versionCode`), and offers *Update* on its Home screen and in *Settings*
(which shows the build and commit installed, and has *Check for updates*), which downloads it and hands it to Android's installer (the
person confirms; the first time, Android asks them to let the app install apps). The key is the repo's secrets
`ANDROID_SIGNING_KEYSTORE` (base64 of a PKCS12 file, alias `bouldermesh`) and `ANDROID_SIGNING_PASSWORD`; its copy on hal
is in `/data/tom/android-toolchain/signing/` (`signing.env` gives Gradle `BM_SIGNING_KEYSTORE` and
`BM_SIGNING_PASSWORD_FILE`), and should be kept somewhere else safe too: a build signed with another key can't update an
installed one, so losing it means every phone uninstalls once. Without the key, a build is signed with the SDK's debug
key, which installs over nothing else.

iPhone, on a Mac with Xcode 15 or later (no Android SDK needed):

    brew install xcodegen && brew install --cask temurin       # XcodeGen, and a JDK for the Kotlin build Xcode runs
    cd ios/xcode && xcodegen && open BoulderMesh.xcodeproj     # set your team under Signing, then run on a phone

Without a Mac, or for someone else's iPhone: TestFlight, below. The icon is the site's favicon
(`make_icons.py`, which makes the Android app's too).

### TestFlight: an iPhone without a Mac

`.github/workflows/testflight.yml` builds the iPhone app on GitHub's Macs, signs it for the App Store and uploads it to
TestFlight, from which any tester's iPhone installs it: no Mac, no cable, no registering the phone. It runs on every
push to main that changes the iPhone app's own code or build (`app/shared/src/commonMain`, `app/ios`, the Gradle files;
not docs, tests, CI's scripts or the Android app), or `gh workflow run testflight.yml`, each upload numbered by the run. Until its
secrets are set it only says so. Setting them up, once, with an Apple developer account:

1. [App Store Connect](https://appstoreconnect.apple.com) → *Users and Access* → *Integrations* → *App Store Connect
   API*: generate a key (role *App Manager*), note its issuer ID, and download `AuthKey_<key id>.p8` (only once).
2. [Identifiers](https://developer.apple.com/account/resources/identifiers/list): register an App ID with the bundle ID
   `sh.boulderme.app` (explicit; no capabilities needed).
3. A distribution certificate, made without a Mac: `app/ci/ios-signing.sh csr`, upload the `.csr` it makes as an
   [*Apple Distribution*](https://developer.apple.com/account/resources/certificates/add) certificate, download it,
   then `app/ci/ios-signing.sh p12 <downloaded .cer>`. Its key stays in `~/.bouldermesh-ios-signing`: keep it private.
4. [Profiles](https://developer.apple.com/account/resources/profiles/add): *App Store Connect* distribution, for
   `sh.boulderme.app`, with that certificate; download it.
5. App Store Connect → *Apps* → *+* → *New App*: iOS, bundle ID `sh.boulderme.app`, any SKU; a name not taken on the App
   Store (it needn't be the one under the icon).
6. `app/ci/ios-signing.sh secrets AuthKey_<key id>.p8 <issuer id> <team id> <profile>.mobileprovision` (the team ID is
   under *Membership details*) sets the workflow's seven secrets with `gh`; then `gh workflow run testflight.yml`.
7. Optional: `gh secret set NTFY_TOPIC` with the admin page's ntfy topic (or a whole `https://<server>/<topic>`), and
   `.github/workflows/notify.yml` sends a notification to it as each run of this and *Phone apps* ends.

**Giving it to the people you invite:** in App Store Connect's *TestFlight* tab, make an *external* group, add a build
to it (Apple reviews the first build of each version, usually within a day), and turn on its *Public Link*. Put that
link (`https://testflight.apple.com/join/…`) in the admin page's *The iPhone app's TestFlight public link*: the site
then shows it, with the Android app's latest build, to whoever joins from an invite (right after joining) and under
their name at the top of the page. All they do: install TestFlight, open the link on the phone, *Accept*, *Install*.
The link stays the same: each later upload is added to the external groups and sent for beta review by the workflow
itself, once Apple has processed it, with the commit's subject as its *What to Test*.

A build shows in App Store Connect's *TestFlight* tab a few minutes after the run, once Apple has processed it. To put it
on someone's iPhone, add them as a tester: an *internal* tester (a user of your App Store Connect team, up to 100)
gets builds at once; an *external* one (any email, in a group) after Apple's beta review of the first build of each
version, usually within a day. They install Apple's *TestFlight* app and accept the invitation; later builds reach
them by themselves. Each build lasts 90 days. The camera screen needs a real iPhone (ARKit doesn't run in a
simulator); what it does there comes back to the server with each capture (`capture-log.jsonl`), and TestFlight sends
crash reports to App Store Connect.

To try either against a test server rather than the site, set its address in *Settings*, under *Advanced*. Plain `http://` works for one
on your own network (a debug build on Android; local addresses on an iPhone); anything else has to be https.

The iPhone app is Kotlin too (`ios/src/iosMain`, on UIKit, ARKit and SceneKit), started by a few lines of Swift, so
all but its linking is checked on any machine: `./gradlew :ios:compileKotlinIosArm64`.

[design.md](../design.md#the-phone-apps-app) has why it's built this way.

    ./gradlew :shared:jvmTest               # the logic both apps share
    python3 ../tests/test_capture.py        # the server's side, and that each side still reads what the other writes

### What's been checked

| | |
|---|---|
| the shared logic (`shared/`): lining up, coverage, hints, photo and sensor judging, a whole capture | tested (JVM) |
| the server: plans, guides, readings in photos, size and place from them, captures meshed with their mesh | tested |
| the files that pass between them | each side's tests read what the other really writes |
| the Android app's camera screen | starts ARCore and draws the camera's picture in the emulator; tracking never begins there (too few frames a second), so lining up, the overlay and taking photos are unchecked |
| the Android app | never run on a phone |
| the iPhone app | built and linked for the simulator on GitHub's Macs; never run on an iPhone |
| both apps starting up, and every screen but the camera's | run in a simulator and an emulator on GitHub against a test server, a picture kept of each screen (`.github/workflows/apps.yml`): see its last run |

The thresholds for sharpness are guesses until they've met real photos.
