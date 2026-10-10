#!/usr/bin/env bash
# Windows native .git worktree pointers are not readable by Linux Git. Use a
# disposable Linux repo with read-only object alternates, retaining the exact SHA.
# Never export GIT_DIR/GIT_WORK_TREE to tests or rewrite the original .git pointer.
set -euo pipefail
objects="$1"; sha="$2"; script="$3"; shift 3
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 2
case "$script" in dev-gate.sh|precheck.sh|release-gate.sh) ;; *) exit 2;; esac
test -d "$objects"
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
