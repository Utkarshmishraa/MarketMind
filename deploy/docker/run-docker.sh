#!/usr/bin/env bash
# The release gate's Docker build context for one commit (T-979; owner 24 Oct 2026, T-1527: this is all that is left of
# the old Linux deploy runner; the deploy is deploy/docker/Run-Docker.ps1 through scripts/mm.ps1, and a cloud move
# rebuilds its own runner from git history).
#
#   run-docker.sh context [--ref SHA]  unpack the build context for a commit (default HEAD) and print its folder
#                                      (stdout's only line; no docker call). The gate then checks every Dockerfile
#                                      COPY source is in it (scripts/docker_context_check.py).
#
# The context is built only from committed source (git archive), from the one path list deploy/docker/context-paths.txt
# read from that commit (Run-Docker.ps1 reads the same list), and is refused when the committed MIA source holds a
# credential or runtime-state file path.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# T-979: the release gate runs the archived commit's copy of this script against the real repository.
REPO_ROOT="${MARKETMIND_REPO_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
CONTEXT_BASE="${MARKETMIND_CONTEXT_BASE:-/srv/marketmind/contexts}"

die() { echo "run-docker: $*" >&2; exit 1; }

usage() {
    sed -n '6,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit "${1:-0}"
}

head_sha() {
    local sha
    if [[ -n "${REF:-}" ]]; then   # context --ref SHA (the commit the release gate is testing)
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
            || printf '%s\n' mia aiad/src aiad/pyproject.toml aiad/requirements 're:^docs/BOARD\.md$' 're:^docs/designs/ux-register\.json$' \
                're:^docs/designs/[^/]+\.md$' 're:^docs/designs/design-system/tokens\.json$' \
                're:^docs/reviews/[^/]+/[^/]*prereg[^/]*\.md$')"
        paths="$(printf '%s\n' "$spec" | grep -vE '^[[:space:]]*(#|$)' | grep -v '^re:' || true)"
        pattern="$(printf '%s\n' "$spec" | sed -n 's/^re://p' | paste -sd'|' -)"
        docs="$(git -C "$REPO_ROOT" ls-tree -r --name-only "$sha" -- docs | grep -E "${pattern:-^$}" || true)"
        # shellcheck disable=SC2086 # paths and docs are newline-separated committed paths without spaces
        git -C "$REPO_ROOT" archive --format=tar "$sha" -- $paths $docs | tar -x -C "$root"
        mkdir -p "$root/mia/docs"
        [[ ! -f "$root/docs/BOARD.md" ]] || cp "$root/docs/BOARD.md" "$root/mia/docs/"
        [[ ! -d "$root/docs/designs" ]] || cp -R "$root/docs/designs" "$root/mia/docs/"
        # T-831 follow-up: the replay jobs refuse a candidate whose pre-registration is missing, so they ship with the code
        [[ ! -d "$root/docs/reviews" ]] || cp -R "$root/docs/reviews" "$root/mia/docs/"
        [[ -f "$root/mia/docs/designs/ux-register.json" ]] || die "Docker context is missing the committed UX register"
        printf '%s' "$sha" > "$root/.source-sha"
    fi
    [[ "$(cat "$root/.source-sha")" == "$sha" ]] || die "Docker context source SHA does not match $sha"
}

ACTION="${1:-}"
[[ -n "$ACTION" ]] || usage 1
shift
case "$ACTION" in
    context) ;;
    -h|--help) usage 0 ;;
    *) die "unknown command '$ACTION': only 'context' is left (T-1527); deploy with scripts/mm.ps1 deploy" ;;
esac
REF=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --ref) REF="${2:-}"; [[ -n "$REF" ]] || die "--ref needs a commit"; shift 2 ;;
        -h|--help) usage 0 ;;
        *) die "unknown option $1" ;;
    esac
done

SHA="$(head_sha)"
build_context "$SHA"
echo "$CONTEXT_BASE/$SHA"
