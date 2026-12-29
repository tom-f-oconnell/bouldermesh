# BoulderMesh Flyer

The Android app that plans flights over a rock face and flies them on a DJI Mini 2 (DJI Mobile SDK 4.18, virtual sticks). Its own app
(`sh.boulderme.flyer`), so DJI's SDK stays out of the main one.

## The DJI app key

DJI's SDK only works with a key made for this package name:

1. Sign in at https://developer.dji.com/user/apps, Create App: Mobile SDK, Android, package name `sh.boulderme.flyer`.
2. Put the key in `app/local.properties` (never committed) as `dji.key=...`, or in the environment as `BM_DJI_KEY`.
3. `./gradlew :flyer:assembleDebug`. The phone needs the internet the first time it's opened, to register the key.

The site's own build of the APK is each "Phone apps" run's artifact on GitHub (`flyer-debug-…`); it has the key only if the
repository has a secret `DJI_KEY`.

With no key the build still works, and the app opens to say this (planning flights works).
`BM_FLYER=0` leaves the module out of the build altogether.

## Planning

**Flights**, then **Plan flights**, opens the planner: a photo, what to cover, Approve, Choose it to fly. It's Python on the phone
(`src/main/python/planner.py`, with Chaquopy) showing `src/main/assets/planner/flight.html`; the planning itself is
`backend/flightplan.py` and its neighbours, copied in by the build (`copyPlanner`). Building needs a Python 3.10 on the
computer. `python3 app/flyer/src/main/python/planner.py` serves the same page on a computer, to try a change.

**On a climb's mesh:** the planner finds climbs on boulderme.sh by name and keeps their meshes on the phone (`rocks.py`; the
site's middle-sized copy, 2 to 11 MB for those tried), with their lines, beta sets' holds and real size. That needs signal, and
planning, approving and flying then need none. Every place, and the way between, is kept as far from the mesh itself as the
plan says (`backend/flightrock.py`). Approving draws pictures of the mesh (`assets/planner/rock.js`, in the web view) that the
drone's video is matched to in flight (`EyesMesh.kt`), so such a plan's distances are only changed in the planner.
`python3 tests/test_flightrock.py` tests it without the site.

**On a wall with no mesh:** **Scout a wall**, on the flying screen, records while you fly along it by hand, from 8 to 12 m back:
up and down in columns 3 m apart, about 1 m a second, for 1 to 3 minutes, looking down once so that the ground is seen. Once
the drone has landed the phone makes a rough shape of it, without signal (`Scouting.kt`; `Scout.kt`, `ScoutShape.kt` and
`ScoutKeep.kt` in `core/fly`), which the planner then lists with the downloaded meshes. Flights on it go only where the
scouting saw there was nothing. A recording stays on the phone until its shape is made: if that fails, **Scout a wall** offers to try again.

## Flying

The screen is held sideways, either way up, like DJI's own app. **Flights** has the approved flights and the planner.

**Practice** starts DJI's simulator in the drone (on the ground, controller plugged into the phone) and takes off in it: the
motors stay still while the drone reports a simulated flight, which `PracticeView` draws over the video, from the front and
the side, with the plan, the way flown and the photos taken. The camera really tilts and takes its photos, of the desk. It
sees no wall, so the drone is placed by the simulator's own position instead, as if it had been put down under the plan's
start (`SimPlace`, never used for a real flight). It goes up to the plan's start by itself (the
yellow ring), which for real the person does. The same button lands it and ends it. If it won't take off, DJI only says
"Undefined Error"; the app adds what the drone says is wrong with it (`Drone.troubles`), and turning the drone off and on may help.

Flying for real is asked for with "Fly for real…", by typing FLY, each time the app is opened; take off and fly to the start
with the controller. STOP, or moving a stick, gives the controller back at once and the drone hovers.

**Warnings.** What the drone reports is shown over the video, as in DJI Fly; a tap, or **Drone's warnings**, gives DJI's
text, advice and code for each, those that are over, and the drone's height over take-off (`Warnings.kt`).

**When something's wrong.** Unsure of its place beside rock, or in wind DJI warns of, the pilot backs up to 3 m straight
out, hovers, and goes on when it's placed again. On a low battery, or **Return home**, it flies back the way it came and
hovers 2 m over where it took off; it lands there by itself only for a low battery, and **Land** lands it there. It needs a
chosen flight that was started, and it's a metre or two out, as GPS is. With the link lost, or the phone or app dead, the
app can do nothing: the drone does what its own setting says, shown under **Drone's warnings** and changed there (hover,
land, or return at a height you set, which must clear everything around). All of it can be rehearsed in Practice; none of
it has been tried on a drone. [design.md](../../design.md#the-flying-app-appflyer-corefly) has why.

**Distance from rock** changes the chosen plan's distances on the phone, from 0.5 m, with a warning under 2 m (`Nearer`): set
nearer, only the photos of holds come in. **Find the drone** shows the last places it was heard from, with a map: they're
kept each second it's connected, and stay on the phone if the app or the phone dies (`LastSeen.kt`).

**If it crashes**, it opens next time without DJI's SDK (planning still works) and shows a report to share: `Crash.kt`. *Try
DJI again* starts it afresh with it. DJI's SDK 4.18 is from 2024, packed, and never updated since, so what it does on each
newer Android can only be found out on one. Emulators are no help: its x86 libraries lack functions its own classes call.

- `Sticks.kt`: every sign and axis between the pilot and DJI (tests: `SticksTest`). Nothing else may build a command.
- `Loop.kt`: runs the shared pilot 20 times a second and enforces who has the sticks (tests: `LoopTest`).
- `Drone.kt`: all of DJI. `Wiring.kt`: where the shared `Pilot` and `PhotoEyes` are made. `Flights.kt`: the flights planned, and the
  planner's start. `PlannerActivity.kt`: its page, and photos for it.
