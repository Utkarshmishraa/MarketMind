#!/usr/bin/env bash
# Linux runner for the MarketMind Docker stack (T-759, C-01): the cloud VM's equivalent of Run-Docker.ps1.
#
#   run-docker.sh plan                 print the data directories with the owner and mode each must have
#   sudo run-docker.sh prepare         create the data directories with that owner and mode (once per host)
#   run-docker.sh up [--role live|dev] build images for HEAD, tag them by commit, start the stack
#                                      (--role is saved and reused; unset: hostname in deploy/live-machines.txt = live)
#   run-docker.sh rollback             start the previous deployed commit's images again (no rebuild)
#   run-docker.sh kite-redirect [URL]  show or set this host's Kite redirect URL (registered in the Kite developer app)
#   run-docker.sh down|ps|logs|build|status
#   run-docker.sh context [--ref SHA]  unpack the build context for a commit (default HEAD) and print its folder
#                                      (T-979: the release gate builds every image from it; no docker call)
#
# Images are built only from committed source (git archive of HEAD), never from the working tree, and are tagged
# with the commit so the previous deployment can be restarted. Persistent state lives in bind-mounted host
# directories under MARKETMIND_DATA_ROOT; containers run as uid 10001 (Python) and 1000 (client), so the
# directories must already exist with those owners: Docker would otherwise create them owned by root and the
# services could not save the Kite session or their databases. Volumes are never deleted.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# T-979: the release gate runs the archived commit's copy of this script against the real repository.
REPO_ROOT="${MARKETMIND_REPO_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
MARKETMIND_HOME="${MARKETMIND_HOME:-/srv/marketmind}"
DATA_ROOT="${MARKETMIND_DATA_ROOT:-$MARKETMIND_HOME/data}"
CONTEXT_BASE="${MARKETMIND_CONTEXT_BASE:-$MARKETMIND_HOME/contexts}"
DEPLOY_STATE="${MARKETMIND_DEPLOY_STATE:-$MARKETMIND_HOME/deploy}"
PROJECT="marketmind-prod"   # owner 20 Oct: stacks are prod and dev

PYTHON_UID=10001
CLIENT_UID=1000
DATA_MODE=0750
# Every bind-mount source in compose.yaml (tests/ops/test_docker_linux_runner.py keeps the two lists equal).
PYTHON_DIRS=(athena-state athena-candles insight-session orchestrator-state tracker-state insight-data-state
             replay-data kite-limiter aiad-state aiad-client archive-outbox)
CLIENT_DIRS=(client-cache)

die() { echo "run-docker: $*" >&2; exit 1; }

usage() {
    sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit "${1:-0}"
}

owner_of() {  # uid of a directory name
    local name="$1" d
    for d in "${CLIENT_DIRS[@]}"; do [[ "$d" == "$name" ]] && { echo "$CLIENT_UID"; return; }; done
    echo "$PYTHON_UID"
}

all_dirs() { printf '%s\n' "${PYTHON_DIRS[@]}" "${CLIENT_DIRS[@]}"; }

plan() {
    local name uid
    while read -r name; do
        uid="$(owner_of "$name")"
        printf '%s %s:%s %s\n' "$DATA_ROOT/$name" "$uid" "$uid" "$DATA_MODE"
    done < <(all_dirs)
}

prepare() {
    [[ "$(id -u)" -eq 0 ]] || die "prepare must run as root (sudo) to set directory owners"
    install -d -m 0755 "$DATA_ROOT"
    local name uid
    while read -r name; do
        uid="$(owner_of "$name")"
        install -d -o "$uid" -g "$uid" -m "$DATA_MODE" "$DATA_ROOT/$name"
    done < <(all_dirs)
    echo "Data directories ready under $DATA_ROOT"
}

check_data_dirs() {  # refuse to start when a directory is missing or has the wrong owner
    local name uid actual
    while read -r name; do
        uid="$(owner_of "$name")"
        [[ -d "$DATA_ROOT/$name" ]] || die "missing $DATA_ROOT/$name; run: sudo $0 prepare"
        actual="$(stat -c '%u' "$DATA_ROOT/$name")"
        [[ "$actual" == "$uid" ]] || die "$DATA_ROOT/$name is owned by uid $actual, not $uid; run: sudo $0 prepare"
    done < <(all_dirs)
}

valid_redirect() {  # the Settings page's rule (settings-v2/server-config.js): https, or http only on this machine
    local url="$1"
    [[ "$url" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?/kite-callback/?$ ]] && return 0
    [[ "$url" =~ ^http://(localhost|127\.0\.0\.1)(:[0-9]+)?/kite-callback/?$ ]] && return 0
    return 1
}

kite_redirect() {  # show, or validate and store, this host's redirect URL (kept outside git)
    local file="$DEPLOY_STATE/kite-redirect-url"
    if [[ $# -eq 0 ]]; then
        [[ -f "$file" ]] && cat "$file" && echo || echo "not set (Settings shows NOT CONFIGURED)"
        return 0
    fi
    valid_redirect "$1" || die "Kite redirect must be https://<host>/kite-callback (http only for localhost), got '$1'"
    mkdir -p "$DEPLOY_STATE"
    printf '%s' "$1" > "$file"
    echo "Kite redirect set to $1; register the same URL in the Kite developer app, then run: $0 up"
}

head_sha() {
    local sha
    if [[ -n "${REF:-}" ]]; then   # T-979: context --ref SHA (the commit the release gate is testing)
        sha="$(git -C "$REPO_ROOT" rev-parse --verify "$REF^{commit}")" || die "unknown commit '$REF'"
    else
        sha="$(git -C "$REPO_ROOT" rev-parse --verify HEAD)" || die "could not identify the committed source revision"
    fi
    [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || die "unexpected revision '$sha'"
    echo "$sha"
}

refuse_unsafe_paths() {  # same rule as Run-Docker.ps1: no credential or runtime-state file in committed source
    local sha="$1" unsafe
    unsafe="$(git -C "$REPO_ROOT" ls-tree -r --name-only "$sha" -- mia \
        | grep -E '(^|/)\.env($|\.)|\.(sqlite|sqlite3|db|pem|key)$' | grep -Ev '(^|/)\.env\.example$' | head -n 1 || true)"
    [[ -z "$unsafe" ]] || die "refusing to build: committed MIA source contains a credential or runtime-state file path"
}

build_context() {  # unpack mia/ plus the UI's runtime docs at $sha into $CONTEXT_BASE/$sha (reused when present)
    local sha="$1" root="$CONTEXT_BASE/$1"
    if [[ ! -f "$root/.source-sha" ]]; then
        [[ ! -e "$root" ]] || die "Docker context is incomplete at $root; preserve it for inspection"
        refuse_unsafe_paths "$sha"
        mkdir -p "$root"
        local spec paths docs pattern
        # T-1025: the one path list (deploy/docker/context-paths.txt) read from the commit being built; a commit from
        # before that file falls back to the list it would have used
        spec="$(git -C "$REPO_ROOT" show "$sha:deploy/docker/context-paths.txt" 2>/dev/null \
            || printf '%s\n' mia aiad/src aiad/pyproject.toml aiad/apps/web 're:^docs/BOARD\.md$' 're:^docs/designs/ux-register\.json$' \
                're:^docs/designs/[^/]+\.md$' 're:^docs/designs/design-system/tokens\.json$')"
        paths="$(printf '%s\n' "$spec" | grep -vE '^[[:space:]]*(#|$)' | grep -v '^re:' || true)"
        pattern="$(printf '%s\n' "$spec" | sed -n 's/^re://p' | paste -sd'|' -)"
        docs="$(git -C "$REPO_ROOT" ls-tree -r --name-only "$sha" -- docs | grep -E "${pattern:-^$}" || true)"
        # shellcheck disable=SC2086 # paths and docs are newline-separated committed paths without spaces
        git -C "$REPO_ROOT" archive --format=tar "$sha" -- $paths $docs | tar -x -C "$root"
        mkdir -p "$root/mia/docs"
        [[ ! -f "$root/docs/BOARD.md" ]] || cp "$root/docs/BOARD.md" "$root/mia/docs/"
        [[ ! -d "$root/docs/designs" ]] || cp -R "$root/docs/designs" "$root/mia/docs/"
        [[ -f "$root/mia/docs/designs/ux-register.json" ]] || die "Docker context is missing the committed UX register"
        printf '%s' "$sha" > "$root/.source-sha"
    fi
    [[ "$(cat "$root/.source-sha")" == "$sha" ]] || die "Docker context source SHA does not match $sha"
}

machine_role() {  # T-917: same order as Run-Docker.ps1: --role (saved) > saved role > hostname in live-machines.txt
    local file="$DEPLOY_STATE/machine-role" saved host
    if [[ -n "${ROLE:-}" ]]; then
        mkdir -p "$DEPLOY_STATE" && printf '%s' "$ROLE" > "$file"
        echo "$ROLE"; return 0
    fi
    saved="$(tr -d '[:space:]' < "$file" 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
    if [[ "$saved" == live || "$saved" == dev ]]; then echo "$saved"; return 0; fi
    host="$(hostname | tr '[:lower:]' '[:upper:]')"
    if tr -d '\r' < "$REPO_ROOT/deploy/live-machines.txt" 2>/dev/null | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' \
        | grep -v '^#' | tr '[:lower:]' '[:upper:]' | grep -qxF "$host"; then
        echo live
    fi
}

export_env() {  # compose variables for one commit
    local sha="$1"
    export MARKETMIND_DOCKER_CONTEXT="$CONTEXT_BASE/$sha"
    export MARKETMIND_BUILD_SHA="${sha:0:8}"
    export MARKETMIND_IMAGE_TAG="${sha:0:12}"
    export MARKETMIND_DATA_ROOT="$DATA_ROOT"
    export MARKETMIND_ROLE="$(machine_role)"   # resolved on the host: a container's hostname is its id
    export MARKETMIND_KITE_REDIRECT_URL="$(cat "$DEPLOY_STATE/kite-redirect-url" 2>/dev/null || true)"
}

compose() { docker compose --project-name "$PROJECT" --file "$SCRIPT_DIR/compose.yaml" "$@"; }

record_deploy() {  # current -> previous, new -> current
    local sha="$1"
    mkdir -p "$DEPLOY_STATE"
    if [[ -f "$DEPLOY_STATE/current" && "$(cat "$DEPLOY_STATE/current")" != "$sha" ]]; then
        cp "$DEPLOY_STATE/current" "$DEPLOY_STATE/previous"
    fi
    printf '%s' "$sha" > "$DEPLOY_STATE/current"
}

ACTION="${1:-}"
[[ -n "$ACTION" ]] || usage 1
shift
if [[ "$ACTION" == kite-redirect ]]; then
    [[ $# -le 1 ]] || die "usage: $0 kite-redirect [URL]"
    if [[ $# -eq 1 ]]; then kite_redirect "$1"; else kite_redirect; fi
    exit 0
fi
ROLE=""
REF=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --role) ROLE="${2:-}"; shift 2 ;;
        --ref) REF="${2:-}"; [[ -n "$REF" ]] || die "--ref needs a commit"; shift 2 ;;
        -h|--help) usage 0 ;;
        *) die "unknown option $1" ;;
    esac
done
case "$ROLE" in ""|live|dev) ;; *) die "--role must be live or dev" ;; esac
[[ -z "$REF" || "$ACTION" == context ]] || die "--ref is only for: context"

case "$ACTION" in
    plan) plan ;;
    prepare) prepare ;;
    context)   # T-979: the same context `up` builds from, for one commit; prints its folder (stdout's only line)
        SHA="$(head_sha)"
        build_context "$SHA"
        echo "$CONTEXT_BASE/$SHA"
        ;;
    build|up)
        [[ "$ACTION" == build ]] || check_data_dirs
        SHA="$(head_sha)"
        build_context "$SHA"
        export_env "$SHA"
        compose build
        if [[ "$ACTION" == up ]]; then
            compose up --detach --no-build --remove-orphans
            record_deploy "$SHA"
            echo "MarketMind ${SHA:0:12} is up on http://127.0.0.1:3300 (remote: tailscale serve --bg http://127.0.0.1:3300)"
            [[ -n "$MARKETMIND_KITE_REDIRECT_URL" ]] || echo "Kite redirect not set: Settings shows NOT CONFIGURED (run: $0 kite-redirect URL)"
        fi
        ;;
    rollback)
        check_data_dirs
        [[ -f "$DEPLOY_STATE/previous" ]] || die "no previous deployment recorded in $DEPLOY_STATE"
        SHA="$(cat "$DEPLOY_STATE/previous")"
        [[ -f "$CONTEXT_BASE/$SHA/.source-sha" ]] || die "context for ${SHA:0:12} is missing; cannot roll back without a rebuild"
        export_env "$SHA"
        compose up --detach --no-build --remove-orphans
        record_deploy "$SHA"
        echo "Rolled back to ${SHA:0:12}"
        ;;
    down|ps|logs|status)
        SHA="$(cat "$DEPLOY_STATE/current" 2>/dev/null || head_sha)"
        export_env "$SHA"
        case "$ACTION" in
            down) compose down --remove-orphans ;;
            ps|status) compose ps ;;
            logs) compose logs --follow ;;
        esac
        ;;
    *) usage 1 ;;
esac
