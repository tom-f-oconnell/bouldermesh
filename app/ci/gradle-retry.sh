#!/usr/bin/env bash
# ./gradlew with these arguments, run once more after a minute if it failed on a repository's rate limit (HTTP 429).
# GitHub's runners share addresses, and Maven Central sometimes turns them away. Each time this happens a warning goes
# on the run's page and its summary, so a 429 that keeps coming back can be seen there.
set -o pipefail
log=$(mktemp)
for try in 1 2; do
  ./gradlew "$@" 2>&1 | tee "$log" && exit 0
  status=$?
  grep -q 'status code 429' "$log" || exit $status
  repo=$(grep -o "Could not GET '[^']*'" "$log" | head -1 | sed -E "s|Could not GET 'https?://([^/]*)/.*|\1|")
  if [ $try = 1 ]; then
    msg="Gradle was rate-limited (HTTP 429) by ${repo:-a repository}: trying again in a minute"
  else
    msg="Gradle was rate-limited (HTTP 429) by ${repo:-a repository} again, after one retry"
  fi
  echo "::warning title=Rate-limited::$msg"
  echo "- $msg" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
  [ $try = 1 ] && sleep 60
done
exit $status
