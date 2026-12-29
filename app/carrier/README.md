# BoulderMesh Carrier

The Android app that rides in the larger drone (github.com/tom-f-oconnell/drone-carrier) with a Mini 3's controller plugged into it. It runs the
dock, turns the Mini on, flies it off and back onto the tray, charges it where it stands, and tells a person at home what's going on.
**A first version: nothing here has met a real drone, dock or autopilot.** It has only run in the simulator that its tests are.

Its own app, because the Mini 3 needs DJI's Mobile SDK 5, which can't be in one app with the flyer's SDK 4.

## What's where

All the deciding is in `app/shared`, `core/carrier`, with no Android in it:

| File | What |
|---|---|
| `Visit.kt` | One visit from landing to leaving, as a state machine. The one to read first |
| `Dock.kt` | The dock's movements, what must be true before each, and plugging the Mini in as a list of them |
| `TagLanding.kt`, `Marks.kt` | Landing on the tray by its printed marks |
| `Gate.kt` | What says no: fire danger, wind, rain, cold, too little energy. What charges when, and when Starlink is on |
| `Link.kt` | What goes to and from home |
| `Mav.kt` | As much MAVLink as is needed to hear the carrier's autopilot and ask it to go home |

Here: `Aboard.kt` (the service that runs it all ten times a second), `Mini.kt` (DJI's SDK), `Tags.kt` (OpenCV), `DockLink.kt`
(Bluetooth to the dock's ESP32, which passes on the autopilot's MAVLink too), `Eyes.kt` (the two docking cameras'
computer, over Wi-Fi: drone-carrier's `aboard/eyes.py`), `Home.kt` (the relay).

## What a person can and can't do from home

Orders, not sticks: open, shut, fly, stop, back off, come back, fly home. Charging needs no order. Starlink can stall for seconds, so nobody can fly
beside rock over it. An order more than 20 seconds old isn't carried out. If nobody's page has been open for 15 seconds while the Mini is
out, it comes back and lands by itself. The Mini never takes off, and the carrier never leaves, without an order made just then.

## Fire danger

Neither the Mini nor the carrier takes off while the relay's fire check (drone-carrier's `ground/fire.py`, rules in its `docs/fire.md`) has a reason against it,
or hasn't been heard for an hour. If a reason comes while the Mini is out, it comes back.

## Building

`BM_CARRIER=1 ./gradlew :carrier:assembleDebug` (without `BM_CARRIER` it's left out of the build). It needs its own key from
https://developer.dji.com/user/apps: Mobile SDK, Android, package name `sh.boulderme.carrier`; in `app/local.properties` as
`dji.carrier.key=...`, or the environment's `BM_DJI_CARRIER_KEY`. On GitHub: the secret `DJI_CARRIER_KEY`.

`./gradlew :shared:jvmTest --tests 'sh.boulderme.core.carrier.*'` runs the simulated visits and landings.

## Before it flies anything, in this order

1. **The sticks' meaning.** DJI doesn't say which way SDK 5's four numbers go in this mode; `Mini.kt` takes them to be SDK 4's. Propellers off,
   DJI's simulator on: ask for ahead, right, up and turn, one at a time, and read the simulated position.
2. **The charging slide** on the bench: that the plug finds the port every time, that the Mini charges through it, and that the finger turns the Mini on and off with the plug in.
3. **Landing** on the printed marks, on a table outdoors, someone holding the controller. Moving a stick or pressing pause takes it back.
4. **The docking cameras**: calibrated, then the Mini moved about over the tray by hand, watching what they say.
5. The whole visit on the bench, then with the dock in the parked carrier.

## Not done yet

- Photo flights: the errand is a 20-second hover. The flyer's `Pilot` fits (`Errand` is its shape), but its vision has to be fed from SDK 5.
- The ESP32's program. It must refuse the same things as `Dock.mayNot()`, by itself. Its lines are `Wire.tell()` and `Wire.said()`.
- The way home is taken as 380 Wh whatever the wind.
- In gusts of about 0.3 m/s beyond what the Mini itself takes out, the simulated landing mostly gives up. The wind limit is there for that.
