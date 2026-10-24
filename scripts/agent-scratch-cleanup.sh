#!/usr/bin/env bash
# T-1571 (owner 24 Oct 2026: "my C drive is getting full ... why we keep piling up things"): agent scratch removal.
# Claude Code / Codex sessions and their subagents leave scratch scripts, Linux test copies, Playwright reports and
# gate copies behind. This removes, older than MAX_AGE_MIN (default 120 min, so a running agent keeps its files):
#   - files and folders under every Claude scratchpad (C:\Users\<user>\AppData\Local\Temp\claude\*\*\scratchpad)
#   - WSL test copies and leftovers in /var/tmp and /dev/shm (never a running gate's folder, never /opt)
# Never touches the repo, local-data, Docker, worktrees or anything outside those folders. Finished agent worktrees
# need git, which must never run in WSL (COMMANDS.md Known problem 19): Daily-Cleanup.ps1 step 6 removes them with
# Windows git (deploy/docker/AgentWorktrees.ps1).
#   bash scripts/agent-scratch-cleanup.sh [--dry-run]       (WSL, root; mm.ps1 cleanup runs it too)
set -u
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
AGE="${MAX_AGE_MIN:-120}"
gone=0
rm_old() {  # $1 = folder; removes direct children older than AGE minutes
  [ -d "$1" ] || return 0
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    if [ "$DRY" = 1 ]; then echo "would remove $p"; else rm -rf -- "$p" && gone=$((gone + 1)); fi
  done < <(find "$1" -mindepth 1 -maxdepth 1 -mmin +"$AGE" 2>/dev/null)
}
for sp in /mnt/c/Users/*/AppData/Local/Temp/claude/*/*/scratchpad; do rm_old "$sp"; done
# Codex/collaboration frozen test archives (scripts/collaboration.py targeted(): recreated from git when missing).
# 23 Oct: 115 folders, 36.5 GB, each a full tree with .next builds. Keep the last day.
REPO="$(cd "$(dirname "$0")/.." && pwd)"
AGE_SAVED="$AGE"; AGE="${SNAPSHOT_MAX_AGE_MIN:-1440}"; rm_old "$REPO/.collaboration/snapshots"; AGE="$AGE_SAVED"
# WSL copies: skip a live gate's run folder (T-1561 keeps its pid in gate.pid)
for base in /var/tmp /dev/shm; do
  [ -d "$base" ] || continue
  while IFS= read -r p; do
    case "$p" in */marketmind-gate-runs|*/systemd-*) continue;; esac
    if [ -f "$p/gate.pid" ] && kill -0 "$(cat "$p/gate.pid" 2>/dev/null)" 2>/dev/null; then continue; fi
    if [ "$DRY" = 1 ]; then echo "would remove $p"; else rm -rf -- "$p" && gone=$((gone + 1)); fi
  done < <(find "$base" -mindepth 1 -maxdepth 1 -mmin +"$AGE" 2>/dev/null)
done
echo "agent scratch cleanup: removed $gone item(s) older than $AGE min"
