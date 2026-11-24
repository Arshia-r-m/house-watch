#!/usr/bin/env bash
# Deploy house-watch from origin/main.
#
#   deploy/deploy.sh               deploy origin/main now (manual "deploy")
#   deploy/deploy.sh --if-changed  deploy only if origin/main moved since the
#                                  last deploy (used by the systemd timer)
#
# Steps: fetch -> fast-forward main -> build a candidate image and run the unit
# tests in it -> docker compose up -d --build -> check every container is
# running. If the tests fail nothing running is touched. If containers fail
# after the update, the previous commit is redeployed and the bad commit is
# remembered so the timer does not retry it until main moves again.
#
# Trust model: whatever is on origin/main gets deployed. Protect main with a
# GitHub ruleset (PRs required, no force-push); no signature check here.
#
# State lives inside .git/ so it is never committed:
#   .git/deploy/deployed   commit currently running
#   .git/deploy/failed     last commit that failed to deploy
#   .git/deploy/lock       prevents two deploys running at once

# Everything is inside main() so bash parses the whole script before running
# it: the fast-forward below may replace this very file mid-run.
main() {
    set -euo pipefail

    local mode=always
    case "${1:-}" in
        "") ;;
        --if-changed) mode=if-changed ;;
        -h|--help) sed -n '2,20p' "$0"; return 0 ;;
        *) echo "unknown option: $1 (try --help)" >&2; return 2 ;;
    esac

    local repo
    repo="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
    cd "$repo"

    local state=.git/deploy
    mkdir -p "$state"

    # One deploy at a time; a timer run that overlaps a manual one just skips.
    exec 9>"$state/lock"
    if ! flock -n 9; then
        log "another deploy is running; skipping"
        return 0
    fi

    # Never fail on an ssh prompt when run from the timer.
    export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o BatchMode=yes}"

    git fetch --quiet origin main
    local target current deployed failed
    target="$(git rev-parse origin/main)"
    current="$(git rev-parse HEAD)"
    deployed="$(cat "$state/deployed" 2>/dev/null || echo "$current")"
    failed="$(cat "$state/failed" 2>/dev/null || true)"

    if [[ $mode == if-changed ]]; then
        if [[ $target == "$deployed" ]]; then
            return 0                       # main has not moved: stay quiet
        fi
        if [[ $target == "$failed" ]]; then
            log "origin/main ${target:0:7} failed to deploy before; waiting for a new commit"
            return 0
        fi
    fi

    log "deploying ${target:0:7} (was ${deployed:0:7}, mode $mode)"

    # The checkout must be a clean copy of main, or we would clobber local work.
    if [[ "$(git symbolic-ref --short -q HEAD)" != main ]]; then
        fail "checkout is not on branch main"
    fi
    if ! git diff --quiet HEAD --; then
        fail "uncommitted changes to tracked files; commit or stash them first"
    fi
    if ! git merge --ff-only --quiet "$target"; then
        fail "origin/main is not a fast-forward of local main (history rewritten?)"
    fi

    # Build the watcher as a separate candidate tag and test it before touching
    # the running containers. The real build below then hits the build cache.
    docker build --quiet -t house-watch-watcher:candidate ./watcher >/dev/null
    if ! docker run --rm --network none -e PYTHONPATH=/app \
            -v "$repo/tests:/tests:ro" house-watch-watcher:candidate \
            python -m unittest discover -s /tests >"$state/test.log" 2>&1; then
        cat "$state/test.log" >&2
        echo "$target" >"$state/failed"
        rollback_checkout "$deployed"
        fail "tests failed for ${target:0:7}; running containers left untouched"
    fi
    docker image rm house-watch-watcher:candidate >/dev/null 2>&1 || true

    if compose_up && containers_ok; then
        echo "$target" >"$state/deployed"
        rm -f "$state/failed"
        log "deployed ${target:0:7}"
        return 0
    fi

    log "containers not healthy after deploying ${target:0:7}; rolling back to ${deployed:0:7}"
    docker compose ps -a >&2 || true
    echo "$target" >"$state/failed"
    rollback_checkout "$deployed"
    { compose_up && containers_ok; } || log "WARNING: still unhealthy after rollback; check 'docker compose ps' and logs"
    fail "deploy of ${target:0:7} failed; rolled back to ${deployed:0:7}"
}

log()  { printf '%s house-watch-deploy: %s\n' "$(date '+%F %T')" "$*"; }
fail() { log "ERROR: $*"; exit 1; }

# Point local main back at the last good commit (tracked files only; .env,
# data/ and models/ are ignored by git and never touched).
rollback_checkout() {
    git reset --hard --quiet "$1"
}

compose_up() {
    docker compose up -d --build --quiet-pull 2>&1 | sed 's/^/  compose: /'
}

# All services up and staying up: wait, then require every container to be
# "running" and not stuck restarting (and "healthy" where a healthcheck exists).
containers_ok() {
    local expected i bad
    expected="$(docker compose config --services | wc -l)"
    for i in $(seq 1 12); do          # up to 2 min
        sleep 10
        bad="$(docker compose ps -a --format '{{.Service}} {{.State}} {{.Health}}' |
               awk '$2 != "running" || $3 == "unhealthy" || $3 == "starting"')"
        if [[ -z $bad ]] &&
           [[ "$(docker compose ps --status running -q | wc -l)" -eq $expected ]] &&
           (( i >= 3 )); then        # stable for at least 30 s
            return 0
        fi
    done
    [[ -n $bad ]] && log "not ready: $bad"
    return 1
}

main "$@"
exit
