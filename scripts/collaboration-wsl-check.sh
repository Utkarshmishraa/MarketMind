#!/usr/bin/env bash
# Windows native .git worktree pointers are not readable by Linux Git. Use a
# disposable Linux repo with read-only object alternates, retaining the exact SHA.
# Never export GIT_DIR/GIT_WORK_TREE to tests or rewrite the original .git pointer.
set -euo pipefail
objects="$1"; sha="$2"; script="$3"; shift 3
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 2
case "$script" in dev-gate.sh|precheck.sh|release-gate.sh) ;; *) exit 2;; esac
test -d "$objects"
# T-1628: an inherited GIT_DIR / GIT_WORK_TREE would turn the `git init` below into a re-init of the real repository
# (the same rule as scripts/git_env.py strip_git_env: every GIT_* variable goes)
for v in $(compgen -e); do case "$v" in GIT_*) unset "$v" ;; esac; done
# the gate's shared-config guard checks the real repository's config, not this disposable copy's
export MARKETMIND_GUARD_GIT_CONFIG="$(cd "$objects/.." && pwd)/config"
work="$(mktemp -d /tmp/collaboration-check.XXXXXX)"
trap 'rm -rf -- "$work"' EXIT
git init -q "$work"
printf '%s\n' "$objects" > "$work/.git/objects/info/alternates"
git -C "$work" cat-file -e "$sha^{commit}"
git -C "$work" update-ref refs/heads/validation "$sha"
git -C "$work" symbolic-ref HEAD refs/heads/validation
git -C "$work" archive "$sha" | tar -x -C "$work"
git -C "$work" read-tree "$sha"
git -C "$work" config core.autocrlf false
test "$(git -C "$work" rev-parse HEAD)" = "$sha"
bash "$work/scripts/$script" "$@"
