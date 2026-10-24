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
# T-1379: Codex's native worktrees are Windows folders (gitdir file says C:/Users/...). From WSL they look "non-existent"
# and a real prune from there would delete their records. A record counts as stale only when its folder is missing on
# BOTH sides: the gitdir path is tried as written and with the drive letter mapped to <CLEANUP_WIN_MOUNT:-/mnt>/<drive>.
win_gitdir_exists() {  # $1 = worktree record name; true when its gitdir points at a folder that exists (as a Windows path)
  local file target drive rest
  file="$("${G[@]}" rev-parse --git-common-dir)/worktrees/$1/gitdir"
  [ -f "$file" ] || return 1
  target="$(tr -d '\r' < "$file" | head -n 1)"
  [ -e "$target" ] && return 0
  if [[ "$target" =~ ^([A-Za-z]):[\\/](.*)$ ]]; then
    drive="$(printf '%s' "${BASH_REMATCH[1]}" | tr 'A-Z' 'a-z')"; rest="${BASH_REMATCH[2]//\\//}"
    [ -e "${CLEANUP_WIN_MOUNT:-/mnt}/$drive/$rest" ] && return 0
  fi
  return 1
}
stale=""
while IFS= read -r line; do
  [ -n "$line" ] || continue
  name="$(printf '%s' "$line" | sed -n 's#^Removing worktrees/\([^:]*\):.*#\1#p')"
  if [ -n "$name" ] && win_gitdir_exists "$name"; then continue; fi
  stale+="$line"$'\n'
done < <("${G[@]}" worktree prune --dry-run 2>&1)
stale="${stale%$'\n'}"
[ -z "$stale" ] || say "stale worktree records (git worktree prune):"$'\n'"$(printf '%s\n' "$stale" | sed 's/^/  /')"

# 4. local branches whose work is fully in develop and that no worktree uses (delete with git branch -d)
if "${G[@]}" rev-parse -q --verify develop >/dev/null; then
  used="$("${G[@]}" worktree list --porcelain | sed -n 's#^branch refs/heads/##p')"
  merged="$("${G[@]}" branch --format='%(refname:short)' --merged develop | grep -vxE 'develop|main|product-review-2026-10' || true)"
  dead="$(comm -23 <(printf '%s\n' "$merged" | sort -u) <(printf '%s\n' "$used" | sort -u) | grep -v '^$' || true)"
  [ -z "$dead" ] || say "merged local branches (git branch -d): $(echo $dead)"
fi

# 5. committed debris (repo cleanup, 22 Oct 2026): patches, merge leftovers, backups, logs and screenshots belong in
#    git history or the ignored evidence folders, not in the tree. Allowed: the historical records (docs/audit,
#    docs/reviews, docs/designs, evidence, mia/evidence) and test baselines / static web assets.
debris="$("${G[@]}" ls-files | grep -Ei '\.(png|jpe?g|gif|webp|patch|orig|rej|bak|log)$' \
  | grep -vE '^(docs/(audit|reviews|designs)/|evidence/|mia/evidence/)|/__screenshots__/|-snapshots/|/public/' \
  | while IFS= read -r f; do [ -e "$f" ] && printf '%s\n' "$f"; done)"
[ -z "$debris" ] || say "committed debris (delete it; git history keeps it):"$'\n'"$(printf '%s\n' "$debris" | head -20 | sed 's/^/  /')"

# 6. dated one-off notes at the top of docs/ (owner, 21-22 Oct: session notes and hand-offs go into
#    docs/CURRENT_STATE.md, commands into docs/COMMANDS.md, ticket history into the task database)
dated="$(ls -1 docs/*.md 2>/dev/null | grep -Ei '/(.*(RUNBOOK|CHECKLIST|HANDOFF|HANDOVER|QUEUE|NOTES?)|RELEASE-.*|.*20[0-9]{2}-[0-9]{2}-[0-9]{2}.*)\.md$' \
  | grep -vE '^docs/(MONDAY_RUNBOOK|MIGRATION_CHECKLIST)\.md$')"
[ -z "$dated" ] || say "one-off notes in docs/ (merge into docs/CURRENT_STATE.md and delete): $(echo $dated)"

# 7. T-1661 (owner 24 Oct: "i dont want unnecessary things left around without cleanup"): the dev perf probe keeps the
#    newest PERF_PROBE_KEEP files (deploy/ops.conf) plus latest.json; more = its trimming stopped (writeProbeFiles in post-deploy-smoke.cjs)
perf_dir="${CLEANUP_PERF_DIR:-$REPO/local-data/perf-probe}"
if [ -d "$perf_dir" ]; then
  perf_keep="$(sed -n 's/^PERF_PROBE_KEEP=\([0-9][0-9]*\).*/\1/p' deploy/ops.conf 2>/dev/null | head -n 1)"
  perf_keep="${perf_keep:-48}"
  perf_n="$(ls -1 "$perf_dir" 2>/dev/null | grep -cE '^[0-9]{8}T[0-9]{6}Z\.json$')"
  [ "$perf_n" -le "$perf_keep" ] || say "local-data/perf-probe holds $perf_n probe files, limit $perf_keep (the probe trims it after every run: check scripts/perf-probe.sh)"
fi

if [ "$bad" = 0 ]; then echo "CLEANUP PASSED"; else echo "CLEANUP FAILED: remove the debris above before pushing"; fi
exit "$bad"
