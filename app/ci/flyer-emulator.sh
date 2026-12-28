#!/bin/bash
# Tries the drone app's planner in the emulator that's up: opens it, plans a flight on a made-up photo through its page
# (flyer-planner.mjs), chooses it to fly, and looks that the app took it. Keeps a picture of each screen.
#
#   flyer-emulator.sh <the debug apk, built with no DJI key for x86_64> <folder for the pictures>
set -u
APK=$1; OUT=$2; ID=sh.boulderme.flyer; HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$OUT"
picture() { adb exec-out screencap -p > "$OUT/$1.png"; }
screen() { adb shell uiautomator dump /sdcard/s.xml > /dev/null 2>&1; adb shell cat /sdcard/s.xml; }
tap() {     # tap <a button's text>
    local at; at=$(screen | grep -oE "text=\"$1\"[^>]*bounds=\"[^\"]*\"" | head -1 | grep -oE 'bounds=.*' | grep -oE '[0-9]+' | tail -4 | xargs)
    [ -n "$at" ] || { echo "no \"$1\" on the screen"; return 1; }
    set -- $at; adb shell input tap $((($1 + $3) / 2)) $((($2 + $4) / 2))
}
play_restarts() {       # play_restarts <when>: Google Play services restart to update whenever they like, and the app must live through it
    local was play; was=$(adb shell pidof $ID); play=$(adb shell pidof com.google.android.gms.persistent)
    adb shell dumpsys activity provider com.google.android.gms/.fonts.provider.FontsProvider | grep -E "$ID" | head -5
    [ -n "$play" ] || { echo "::warning::no Play services running to restart $1"; return; }
    adb shell su 0 kill -9 $play; sleep 4
    [ "$(adb shell pidof com.google.android.gms.persistent)" != "$play" ] || { echo "::warning::Play services couldn't be stopped $1"; return; }
    [ -n "$was" ] && [ "$(adb shell pidof $ID)" = "$was" ] || end 1 "the app died with Play services $1"
    echo "lived through Play services restarting $1"
}
end() {
    adb logcat -d > "$OUT/logcat.txt"
    [ "$1" = 0 ] || { echo "::error::$2"; picture failed; grep -E "AndroidRuntime: |python|chromium|planner|F DEBUG|F libc|lmkd|lowmemorykiller|has died|Killing|$ID" "$OUT/logcat.txt" | grep -vE "avc: |AppsFilter" | cut -c1-300 | tail -90; }
    exit "$1"
}
adb install -r "$APK" || end 1 "it doesn't install"
adb logcat -c
adb shell settings put secure immersive_mode_confirmations confirmed     # else Android explains full screen over the app
adb shell am start -W -n $ID/.MainActivity; sleep 4; picture 1-open
for i in $(seq 10); do tap "Flights" && break; tap "Wait"; sleep 3; done     # an emulator just started is slow, and may say its launcher is too
[ "$i" -lt 10 ] || end 1 "the app didn't open"
play_restarts "at the first screen"
for j in $(seq 10); do sleep 2; tap "(Plan flights|PLAN FLIGHTS)" && break; tap "Wait"; done
[ "$j" -lt 10 ] || end 1 "the flights didn't show"
sleep 15; picture 2-planner
pid=$(adb shell pidof $ID); [ -n "$pid" ] || end 1 "the app died opening the planner"
play_restarts "in the planner"
adb forward tcp:9222 "localabstract:webview_devtools_remote_$pid"
node "$HERE/flyer-planner.mjs" "$OUT" || end 1 "the planner's page failed"
sleep 5; picture 5-chosen
screen | grep -qE "Chosen: |Getting the mesh ready|Ready: " || end 1 "the app didn't take the flight chosen"
if screen | grep -qE "Getting the mesh ready|Ready: "; then      # planned on a mesh: its pictures are read for the drone to be placed by
    for i in $(seq 40); do screen | grep -q "Ready: " && break; sleep 3; done
    picture 5b-ready
    screen | grep -q "Ready: " || end 1 "the mesh's pictures weren't made ready"
fi
# with no signal, and the app started afresh: the approved flight is still there to fly
adb shell cmd connectivity airplane-mode enable; adb shell am force-stop $ID; adb shell am start -W -n $ID/.MainActivity; sleep 4; picture 6-again
tap "Flights"; sleep 1; picture 6-flights
screen | grep -q "Fly: " || end 1 "the approved flight wasn't kept"
tap "(Plan flights|PLAN FLIGHTS)"; sleep 10; picture 7-offline
[ -n "$(adb shell pidof $ID)" ] || end 1 "the app died offline"
echo "planned, approved, chosen and kept, in the app"
end 0
