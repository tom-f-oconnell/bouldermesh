#!/bin/bash
# What bouldermesh.service runs: starts the Compose stack in the background, then shows each container's log (for the
# journal) until it's stopped. The stack isn't run in the foreground, as replacing one container (systemctl reload, as
# deploy.sh does) must leave the rest, and this, running. Each log is taken up again from the container that replaces it.
set -euo pipefail
cd "$(dirname "$0")/.."
since=$(date +%s)
docker compose up -d --no-build --remove-orphans

follow() {    # a service's log, from each of its containers in turn
    local service=$1 from=$since id last='' began
    while true; do
        id=$(docker compose ps -aq "$service" 2>/dev/null | head -1 || true)
        if [ -n "$id" ]; then
            # a container not seen yet, from its start: it may have written before this found it
            [ "$id" = "$last" ] && began=$from || began=$since
            last=$id
            docker logs -f --since "$began" "$id" 2>&1 | sed -u "s/^/$service  | /" || true
            from=$(date +%s)
        fi
        sleep 1
    done
}
for service in $(docker compose config --services); do
    follow "$service" &
done
wait
