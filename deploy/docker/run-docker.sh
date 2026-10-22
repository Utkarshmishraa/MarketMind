#!/usr/bin/env bash
# Linux runner for the MarketMind Docker stack (T-759, C-01): the cloud VM's equivalent of Run-Docker.ps1.
#
#   run-docker.sh plan                 print the data directories with the owner and mode each must have
#   sudo run-docker.sh prepare         create the data directories with that owner and mode (once per host)
#   run-docker.sh up [--role live|dev] build images for HEAD, tag them by commit, start the stack
#                                      (--role is saved and reused; unset: hostname in deploy/live-machines.txt = live)
#       [--ai-mode always|on-demand] [--news-writer aiad|server]
#                                      T-1258: this host's AI mode and news writer, saved and reused (same rule as
#                                      deploy/docker/AiMode.ps1; default on-demand + server; on-demand + aiad refused)
#   run-docker.sh rollback             start the previous deployed commit's images again (no rebuild)
#   run-docker.sh kite-redirect [URL]  show or set this host's Kite redirect URL (registered in the Kite developer app)
#   run-docker.sh down|ps|logs|build|status
#   run-docker.sh context [--ref SHA]  unpack the build context for a commit (default HEAD) and print its folder
#                                      (T-979: the release gate builds every image from it; no docker call)
#
# Images are built only from committed source (git archive of HEAD), never from the working tree, and are tagged
# with the commit so the previous deployment can be restarted. Secrets and host-written files live in bind-mounted host
# directories under MARKETMIND_DATA_ROOT; containers run as uid 10001 (Python) and 1000 (client), so the
# directories must already exist with those owners: Docker would otherwise create them owned by root and the
# services could not save the Kite session. T-946: the live data is in named volumes <project>-<key>, given the same
# owners before every up. Volumes are never deleted.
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
# Every bind-mount source in compose.yaml (tests/ops/test_docker_linux_runner.py keeps the two lists equal). T-946: the
# live data is in named volumes (DATA_VOLUMES, the list of deploy/docker/data-volumes.json); the binds left are secrets,
# host-written and hand-edited files.
PYTHON_DIRS=(server-state server-candles/config server-candles/tickers insight-session orchestrator-state/morning-check
             aiad-client archive-outbox secrets watchdog)
CLIENT_DIRS=()
# T-946: <volume key>:<uid>:<old host folder> (tests/ops/test_t946_volumes.py keeps it equal to data-volumes.json)
DATA_VOLUMES=(orchestrator-state:10001:orchestrator-state tracker-state:10001:tracker-state
              insight-data-state:10001:insight-data-state replay-data:10001:replay-data server-state:10001:server-state
              server-candles:10001:server-candles/zerodha kite-limiter:10001:kite-limiter aiad-state:10001:aiad-state
              client-cache:1000:client-cache)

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

all_dirs() { printf '%s\n' "${PYTHON_DIRS[@]}" ${CLIENT_DIRS[@]+"${CLIENT_DIRS[@]}"}; }

plan() {
    local name uid
    while read -r name; do
        uid="$(owner_of "$name")"
        printf '%s %s:%s %s\n' "$DATA_ROOT/$name" "$uid" "$uid" "$DATA_MODE"
    done < <(all_dirs)
}

# T-1200 one-time host folder rename, removed by T-1202: the server's data folders had the old product name.
LEGACY_DIR_RENAMES=("athena-state server-state" "athena-candles server-candles")  # T-1202
PENDING_RENAMES=()
find_pending_renames() {  # fills PENDING_RENAMES with "old new" per folder still to rename; both present = stop (never merge)
    local pair old new
    PENDING_RENAMES=()
    for pair in "${LEGACY_DIR_RENAMES[@]}"; do
        read -r old new <<< "$pair"
        [[ -e "$DATA_ROOT/$old" ]] || continue
        [[ ! -e "$DATA_ROOT/$new" ]] || die "T-1200: both $DATA_ROOT/$old and $DATA_ROOT/$new exist. Nothing was changed: keep the right one, move the other out of $DATA_ROOT, then run again."
        PENDING_RENAMES+=("$pair")
    done
}

rename_legacy_dirs() {  # prepare (root): stop this stack's containers so nothing holds the old folders, then rename them
    local pair old new ids
    find_pending_renames
    [[ ${#PENDING_RENAMES[@]} -gt 0 ]] || return 0
    ids="$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT")"
    # shellcheck disable=SC2086 # one container id per word
    [[ -z "$ids" ]] || docker stop $ids >/dev/null || die "T-1200: docker stop failed; the data folders were not renamed"
    for pair in "${PENDING_RENAMES[@]}"; do
        read -r old new <<< "$pair"
        mv -T -- "$DATA_ROOT/$old" "$DATA_ROOT/$new" || die "T-1200: could not rename $DATA_ROOT/$old"
        echo "T-1200: renamed $DATA_ROOT/$old to $DATA_ROOT/$new"
    done
}

prepare() {
    [[ "$(id -u)" -eq 0 ]] || die "prepare must run as root (sudo) to set directory owners"
    install -d -m 0755 "$DATA_ROOT"
    rename_legacy_dirs
    local name uid
    while read -r name; do
        uid="$(owner_of "$name")"
        install -d -o "$uid" -g "$uid" -m "$DATA_MODE" "$DATA_ROOT/$name"
    done < <(all_dirs)
    echo "Data directories ready under $DATA_ROOT"
    ensure_service_token
}

# T-1190: the machine's service token (every write route of decisions, trades and server needs it). Created once, only
# when absent: 32 random bytes as hex, owner and group 10001 (the Python services; the client reads it through
# group_add 10001), mode 0640, in the 0750 secrets folder. Never printed; an existing file is never read or replaced.
SERVICE_TOKEN_FILE_NAME=service-token
ensure_service_token() {
    local file="$DATA_ROOT/secrets/$SERVICE_TOKEN_FILE_NAME" tmp
    [[ -s "$file" ]] && return 0
    [[ -d "$DATA_ROOT/secrets" ]] || die "missing $DATA_ROOT/secrets; run: sudo $0 prepare"
    [[ -w "$DATA_ROOT/secrets" ]] || die "T-1190: no service token yet and $DATA_ROOT/secrets is not writable; run: sudo $0 prepare"
    tmp="$(mktemp "$DATA_ROOT/secrets/.service-token.XXXXXX")"
    chmod 0600 "$tmp"
    head -c 32 /dev/urandom | od -An -tx1 | tr -d '[:space:]' > "$tmp"
    [[ "$(wc -c < "$tmp")" -eq 64 ]] || { rm -f "$tmp"; die "T-1190: could not generate the service token"; }
    if [[ "$(id -u)" -eq 0 ]]; then chown "$PYTHON_UID:$PYTHON_UID" "$tmp"; fi
    chmod 0640 "$tmp"
    mv -f "$tmp" "$file"
    echo "T-1190: service token created at $file (not shown)"
}

check_data_dirs() {  # refuse to start when a directory is missing or has the wrong owner
    local name uid actual
    find_pending_renames
    [[ ${#PENDING_RENAMES[@]} -eq 0 ]] || die "T-1200: the server's data folders still have their old names; run: sudo $0 prepare"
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
            || printf '%s\n' mia aiad/src aiad/pyproject.toml 're:^docs/BOARD\.md$' 're:^docs/designs/ux-register\.json$' \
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

ai_host_mode() {  # T-1258: same rule as AiMode.ps1: --ai-mode/--news-writer (saved) > saved > on-demand / derived writer
    local mode writer
    mkdir -p "$DEPLOY_STATE"
    [[ -z "${AI_MODE:-}" ]] || printf '%s' "$AI_MODE" > "$DEPLOY_STATE/ai-mode"
    [[ -z "${NEWS_WRITER:-}" ]] || printf '%s' "$NEWS_WRITER" > "$DEPLOY_STATE/news-writer"
    mode="$(tr -d '[:space:]' < "$DEPLOY_STATE/ai-mode" 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
    mode="${mode:-on-demand}"
    [[ "$mode" == always || "$mode" == on-demand ]] || die "T-1258: $DEPLOY_STATE/ai-mode holds '$mode'; it must be always or on-demand"
    writer="$(tr -d '[:space:]' < "$DEPLOY_STATE/news-writer" 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
    if [[ -z "$writer" ]]; then if [[ "$mode" == always ]]; then writer=aiad; else writer=server; fi; fi
    [[ "$writer" == aiad || "$writer" == server ]] || die "T-1258: $DEPLOY_STATE/news-writer holds '$writer'; it must be aiad or server"
    if [[ "$mode" == on-demand && "$writer" == aiad ]]; then
        die "T-1258: refused: AI is on demand on this host (ai-mode=on-demand) but AIAD is set as the news writer (news-writer=aiad), so news would stop whenever AI is off. Use --ai-mode always or --news-writer server."
    fi
    export MARKETMIND_AI_MODE="$mode" MARKETMIND_NEWS_WRITER="$writer"
}

export_env() {  # compose variables for one commit
    local sha="$1"
    export MARKETMIND_DOCKER_CONTEXT="$CONTEXT_BASE/$sha"
    export MARKETMIND_BUILD_SHA="${sha:0:8}"
    export MARKETMIND_IMAGE_TAG="${sha:0:12}"
    export MARKETMIND_DATA_ROOT="$DATA_ROOT"
    export MARKETMIND_ROLE="$(machine_role)"   # resolved on the host: a container's hostname is its id
    export MARKETMIND_KITE_REDIRECT_URL="$(cat "$DEPLOY_STATE/kite-redirect-url" 2>/dev/null || true)"
    ai_host_mode
}

compose() {  # T-1258: ai-mode always adds the ai service's internet egress and limits (compose.ai-always.yaml)
    local extra=()
    [[ "${MARKETMIND_AI_MODE:-on-demand}" != always ]] || extra=(--file "$SCRIPT_DIR/compose.ai-always.yaml")
    docker compose --project-name "$PROJECT" --file "$SCRIPT_DIR/compose.yaml" "${extra[@]}" "$@"
}
# T-1172 (tier 3 on demand): ai sits behind the compose profile 'ai'. Builds always include it (same commit as
# the rest); up/rollback recreate it only when it is running now, so "AI off" stays off and is never a failure.
# T-1201: the old name aiad counts too (T-1225: the ai-web page container is retired), so the first deploy after the rename keeps AI on.
ai_profile() {
    local svc
    # T-1258: on an ai-mode always host ai is a required service: always in the profile set
    if [[ "${MARKETMIND_AI_MODE:-on-demand}" == always ]]; then echo --profile ai; return; fi
    for svc in ai aiad; do
        if [[ -n "$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=$svc")" ]]; then
            echo --profile ai; return
        fi
    done
}

# T-1201 (owner 21 Oct: services renamed to their role, no compat aliases): containers still labelled with an old service
# name hold the container names the renamed services need; the first up after the rename removes them (data directories
# are bind mounts and stay; nothing is deleted).
RENAMED_SERVICES=(client athena orchestrator tracker insight-data signal-engine scheduler aiad aiad-web)  # T-1202
remove_renamed() {
    local svc ids
    for svc in "${RENAMED_SERVICES[@]}"; do
        ids="$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=$svc")"
        # shellcheck disable=SC2086 # one container id per word
        [[ -z "$ids" ]] || docker rm --force $ids >/dev/null
    done
}

# T-946: before 'up'/'rollback': each data volume exists (compose labels) and its top folder has the service owner
# (every mount is nocopy, so nothing from the image lands in it). Refused when a volume is empty while its old host
# folder still holds data: that data has not been migrated, and starting would give the services empty databases.
prepare_volumes() {
    local entry key uid dir name image="marketmind/decisions:${MARKETMIND_IMAGE_TAG}" fix=() mounts=() missing=()
    for entry in "${DATA_VOLUMES[@]}"; do
        IFS=: read -r key uid dir <<< "$entry"
        name="$PROJECT-$key"
        docker volume inspect "$name" >/dev/null 2>&1 || docker volume create --label "com.docker.compose.project=$PROJECT" \
            --label "com.docker.compose.volume=$key" "$name" >/dev/null || die "T-946: docker volume create $name failed"
        if [[ "$key" != client-cache && -n "$(ls -A "$DATA_ROOT/$dir" 2>/dev/null)" ]] &&
           [[ "$(docker run --rm --network none -v "$name:/v:ro" "$image" sh -c 'ls -A /v | wc -l')" == 0 ]]; then
            missing+=("$name (from $DATA_ROOT/$dir)")
        fi
        mounts+=(-v "$name:/v/$key")
        fix+=("[ \"\$(stat -c %u /v/$key)\" = $uid ] || chown $uid:$uid /v/$key")
    done
    [[ ${#missing[@]} -eq 0 ]] || die "T-946: empty volumes while their host folders hold data: ${missing[*]}. Copy the data in first (docs/COMMANDS.md, data volumes); nothing was started."
    local IFS=';'
    docker run --rm --network none --user 0 "${mounts[@]}" "$image" sh -c "${fix[*]}" || die "T-946: could not set the data volumes' owners"
}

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
AI_MODE=""
NEWS_WRITER=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --role) ROLE="${2:-}"; shift 2 ;;
        --ai-mode) AI_MODE="${2:-}"; shift 2 ;;
        --news-writer) NEWS_WRITER="${2:-}"; shift 2 ;;
        --ref) REF="${2:-}"; [[ -n "$REF" ]] || die "--ref needs a commit"; shift 2 ;;
        -h|--help) usage 0 ;;
        *) die "unknown option $1" ;;
    esac
done
case "$ROLE" in ""|live|dev) ;; *) die "--role must be live or dev" ;; esac
case "$AI_MODE" in ""|always|on-demand) ;; *) die "--ai-mode must be always or on-demand" ;; esac
case "$NEWS_WRITER" in ""|aiad|server) ;; *) die "--news-writer must be aiad or server" ;; esac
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
        [[ "$ACTION" == build ]] || { check_data_dirs; ensure_service_token; }
        SHA="$(head_sha)"
        build_context "$SHA"
        export_env "$SHA"
        compose --profile ai build
        if [[ "$ACTION" == up ]]; then
            profile="$(ai_profile)"
            remove_renamed
            prepare_volumes
            # shellcheck disable=SC2086  # ai_profile prints zero or two words
            compose $profile up --detach --no-build --remove-orphans
            record_deploy "$SHA"
            echo "MarketMind ${SHA:0:12} is up on http://127.0.0.1:3300 (remote: tailscale serve --bg http://127.0.0.1:3300)"
            [[ -n "$MARKETMIND_KITE_REDIRECT_URL" ]] || echo "Kite redirect not set: Settings shows NOT CONFIGURED (run: $0 kite-redirect URL)"
        fi
        ;;
    rollback)
        check_data_dirs
        ensure_service_token
        [[ -f "$DEPLOY_STATE/previous" ]] || die "no previous deployment recorded in $DEPLOY_STATE"
        SHA="$(cat "$DEPLOY_STATE/previous")"
        [[ -f "$CONTEXT_BASE/$SHA/.source-sha" ]] || die "context for ${SHA:0:12} is missing; cannot roll back without a rebuild"
        export_env "$SHA"
        prepare_volumes
        # shellcheck disable=SC2046
        compose $(ai_profile) up --detach --no-build --remove-orphans
        record_deploy "$SHA"
        echo "Rolled back to ${SHA:0:12}"
        ;;
    down|ps|logs|status)
        SHA="$(cat "$DEPLOY_STATE/current" 2>/dev/null || head_sha)"
        export_env "$SHA"
        case "$ACTION" in
            down) compose --profile ai down --remove-orphans ;;
            ps|status) compose --profile ai ps ;;
            logs) compose --profile ai logs --follow ;;
        esac
        ;;
    *) usage 1 ;;
esac
