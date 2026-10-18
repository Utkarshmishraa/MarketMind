#!/bin/bash
# Owner, 18 Oct 2026: "cleanup is not being followed properly by any agent. project is piled up again." Part of DONE for
# Claude, Codex and every agent: this check fails when work leaves debris behind. scripts/precheck.sh runs it (ops / all).
#   bash scripts/cleanup-check.sh            report and fail on debris
# It never deletes anything itself; the agent that made the debris removes it (or commits it if it belongs).
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 9
G=(git -c safe.directory='*')
bad=0
say() { echo "CLEANUP: $*"; bad=1; }

# 1. untracked files (not ignored): finished work is committed or deleted
untracked="$("${G[@]}" status --porcelain --untracked-files=all | sed -n 's/^?? //p')"
[ -z "$untracked" ] || say "untracked files (commit them or delete them):"$'\n'"$(printf '%s\n' "$untracked" | head -20 | sed 's/^/  /')"

# 2. scratch scripts a session forgot (docs/COMMANDS.md: scratch files are deleted afterwards)
scratch="$(ls -1 scripts/.tmp_* 2>/dev/null)"
[ -z "$scratch" ] || say "scratch scripts left in scripts/: $(echo $scratch)"

# 3. worktree records whose folder is gone (a session ended without removing its worktree)
stale="$("${G[@]}" worktree prune --dry-run 2>&1)"
[ -z "$stale" ] || say "stale worktree records (git worktree prune):"$'\n'"$(printf '%s\n' "$stale" | sed 's/^/  /')"

# 4. local branches whose work is fully in develop and that no worktree uses (delete with git branch -d)
if "${G[@]}" rev-parse -q --verify develop >/dev/null; then
  used="$("${G[@]}" worktree list --porcelain | sed -n 's#^branch refs/heads/##p')"
  merged="$("${G[@]}" branch --format='%(refname:short)' --merged develop | grep -vxE 'develop|main|product-review-2026-10' || true)"
  dead="$(comm -23 <(printf '%s\n' "$merged" | sort -u) <(printf '%s\n' "$used" | sort -u) | grep -v '^$' || true)"
  [ -z "$dead" ] || say "merged local branches (git branch -d): $(echo $dead)"
fi

if [ "$bad" = 0 ]; then echo "CLEANUP PASSED"; else echo "CLEANUP FAILED: remove the debris above before pushing"; fi
exit "$bad"
