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
flying() { adb shell pidof $ID; }                # the process that flies the drone, and the planner's
planner() { adb shell pidof $ID:planner; }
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
open_planner() {
    for j in $(seq 10); do sleep 2; tap "(Plan flights|PLAN FLIGHTS)" && break; tap "Wait" || tap "Flights"; done
    [ "$j" -lt 10 ] || { screen | grep -oE 'text="[^"]+"' | head -30; end 1 "the flights didn't show"; }
    sleep 15; [ -n "$(planner)" ] || end 1 "the app died opening the planner"
}
open_planner
# Google Play services restart to update whenever they like, and Android then kills whoever has fonts of theirs, as a web
# view has: the planner may go with them, the flying mustn't
was=$(flying); play=$(adb shell pidof com.google.android.gms.persistent); had=$(planner)
if [ -n "$play" ]; then
    adb shell su 0 kill -9 $play; sleep 5
    [ -n "$was" ] && [ "$(flying)" = "$was" ] || end 1 "the flying died with Play services"
    echo "Play services restarted: the flying lived on, the planner $([ "$(planner)" = "$had" ] && echo did too || echo "didn't")"
else echo "::warning::no Play services running to restart"; fi
# and off for the rest, as a new emulator's restart about a minute in, on whichever step that is
adb shell pm disable-user --user 0 com.google.android.gms; sleep 3
if [ -z "$(planner)" ] || [ "$(planner)" != "$had" ]; then tap "Flights"; open_planner; fi
picture 2-planner
adb forward tcp:9222 "localabstract:webview_devtools_remote_$(planner)"
node "$HERE/flyer-planner.mjs" "$OUT" || end 1 "the planner's page failed"
sleep 5; picture 5-chosen
for i in $(seq 8); do now=$(screen); echo "$now" | grep -qE "Chosen: |Getting the mesh ready|Ready: " && break; sleep 2; done    # a screen that's changing can't always be read
echo "$now" | grep -qE "Chosen: |Getting the mesh ready|Ready: " || { echo "on the screen: $(echo "$now" | grep -oE 'text="[^"]+"' | head -20)"; end 1 "the app didn't take the flight chosen"; }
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
[ -n "$(planner)" ] || end 1 "the app died offline"
echo "planned, approved, chosen and kept, in the app"
# a scouting flight recorded before (made up: flyer_scouting.py): its shape is made on the phone, and flights can be planned on it
MADE=5c0075c0075c
python3 "$HERE/flyer_scouting.py" "$OUT/scouting" && adb push "$OUT/scouting" /data/local/tmp/$MADE > /dev/null &&
    adb shell "run-as $ID sh -c 'mkdir -p files/scouting && cp -r /data/local/tmp/$MADE files/scouting/'" || end 1 "the scouting flight couldn't be put on the phone"
rm -rf "$OUT/scouting"
adb shell am force-stop $ID; adb shell am start -W -n $ID/.MainActivity; sleep 4
tap "Scout a wall"; sleep 2; picture 8-scout
tap "(Make its shape|MAKE ITS SHAPE)" || end 1 "the scouting flight wasn't found"
from=$(date +%s)
for i in $(seq 100); do sleep 3; screen | grep -qE "shape is ready|No shape could|couldn.t be made" && break; done
picture 9-shape
screen | grep -q "shape is ready" || { screen | grep -oE 'text="[^"]+"' | head -20; end 1 "the wall's shape wasn't made"; }
echo "a scouted wall's shape made in $(($(date +%s) - from)) s, the app using $(adb shell dumpsys meminfo $ID | grep -m1 'TOTAL' | xargs)"
tap "Flights"; open_planner; picture 10-planner
adb forward tcp:9222 "localabstract:webview_devtools_remote_$(planner)"
node "$HERE/flyer-planner.mjs" "$OUT" "$MADE" || end 1 "no flight could be planned on the scouted wall"
end 0
