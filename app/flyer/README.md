# BoulderMesh Flyer

The Android app that flies an approved flight plan on a DJI Mini 2 (DJI Mobile SDK 4.18, virtual sticks). Its own app
(`sh.boulderme.flyer`), so DJI's SDK stays out of the main one.

## The DJI app key

DJI's SDK only works with a key made for this package name:

1. Sign in at https://developer.dji.com/user/apps, Create App: Mobile SDK, Android, package name `sh.boulderme.flyer`.
2. Put the key in `app/local.properties` (never committed) as `dji.key=...`, or in the environment as `BM_DJI_KEY`.
3. `./gradlew :flyer:assembleDebug`. The phone needs the internet the first time it's opened, to register the key.

The site's own build of the APK is each "Phone apps" run's artifact on GitHub (`flyer-debug-…`); it has the key only if the
repository has a secret `DJI_KEY`.

With no key the build still works, and the app opens to say this (signing in and fetching flights work).
`BM_FLYER=0` leaves the module out of the build altogether.

## Flying

It always starts for DJI's simulator: "Simulator on" (drone on the ground, controller plugged into the phone), and the
drone's motors stay still while it reports a simulated flight. Flying for real is asked for with "Fly for real…", by
typing FLY, each time the app is opened; take off and fly to the start with the controller. STOP, or moving a stick,
gives the controller back at once and the drone hovers.

In the simulator the camera sees no wall, so the drone is placed by the simulator's own position instead, as if it had
been put down under the plan's start (`SimPlace`, never used for a real flight).

**Distance from rock** changes the chosen plan's distances on the phone, from 0.5 m, with a warning under 2 m (`Nearer`): set
nearer, only the photos of holds come in. **Find the drone** shows the last places it was heard from, with a map: they're
kept each second it's connected, and stay on the phone if the app or the phone dies (`LastSeen.kt`).

- `Sticks.kt`: every sign and axis between the pilot and DJI (tests: `SticksTest`). Nothing else may build a command.
- `Loop.kt`: runs the shared pilot 20 times a second and enforces who has the sticks (tests: `LoopTest`).
- `Drone.kt`: all of DJI. `Wiring.kt`: where the shared `Pilot` and `PhotoEyes` are made. `Server.kt`: the site.
