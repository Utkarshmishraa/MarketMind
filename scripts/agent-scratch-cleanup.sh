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
#   bash scripts/agent-scratch-cleanup.sh --processes [--dry-run]   only the orphan reaper (the host watchdog, every
#                                                                    REAPER_EVERY_MINUTES; light: one /proc pass)
# T-1665 orphan reaper (owner 24 Oct: memory throttling; an orphan next-server from a deleted /var/tmp copy had run
# 5.7 h): stops leftover test processes (next-server, Playwright and its headless Chromium, node test runners) whose
# working folder was deleted, or that are older than ORPHAN_MAX_AGE_MIN (deploy/ops.conf, 90) - never one below a
# running release gate or a run holding a heavy-run slot (scripts/heavy-run.sh), or under a live gate's folder, never one
# working in /opt. Each stop is printed and appended to REAP_LOG. Part of the dev memory guard (DEV_MEMORY_GUARD in
# deploy/ops.conf; retirement: docs/OPERATIONS.md "Dev memory guard").
set -u
DRY=0; ONLY_PROC=0
for a in "$@"; do case "$a" in --dry-run) DRY=1;; --processes) ONLY_PROC=1;; esac; done
AGE="${MAX_AGE_MIN:-120}"
gone=0
source "$(dirname "$0")/heavy-run.sh"
GATE_RUNS="${GATE_RUNS:-/var/tmp/marketmind-gate-runs}"
REAP_LOG="${REAP_LOG:-/var/log/marketmind-reaper.log}"
P="${REAP_PROC:-/proc}"   # a fixture process table in tests: then nothing is ever signalled
[ "$P" = /proc ] || DRY=1
REAP_PATTERN='next-server|next start|ms-playwright|chromium_headless_shell|headless_shell|chrome-headless-shell|playwright test|@playwright/test|vitest|node --test'
stat_fields() { local r; r="$(cat "$P/$1/stat" 2>/dev/null)"; echo "${r##*) }"; }   # the fields after "(comm) "
reap() {
  local max hz up pid st cwd cmd age why stopped=0 a d protected line
  heavy_run_enabled || { echo "orphan reaper: off (DEV_MEMORY_GUARD=0)"; return 0; }
  max="${ORPHAN_MAX_AGE_MIN:-$(heavy__conf ORPHAN_MAX_AGE_MIN 90)}"
  hz="$(getconf CLK_TCK 2>/dev/null || echo 100)"
  up="$(cut -d' ' -f1 "$P/uptime" 2>/dev/null)"; up="${up%.*}"
  declare -A parent=() keep=()
  for st in "$P"/[0-9]*/stat; do
    pid="${st#"$P"/}"; pid="${pid%/stat}"
    set -- $(stat_fields "$pid"); parent[$pid]="${2:-0}"
  done
  # roots to keep: a live run holding a heavy-run slot, a live release gate (its work folder's gate.pid)
  for a in "$HEAVY_DIR"/slot.*.owner "$GATE_RUNS"/run.*/gate.pid; do
    [ -f "$a" ] || continue
    pid="$(cut -d' ' -f1 "$a" 2>/dev/null)"
    [ -n "$pid" ] && [ -d "$P/$pid" ] && keep[$pid]=1
  done
  for st in "$P"/[0-9]*/stat; do
    pid="${st#"$P"/}"; pid="${pid%/stat}"
    [ "$pid" = $$ ] && continue
    cmd="$(tr '\0' ' ' <"$P/$pid/cmdline" 2>/dev/null)"
    printf '%s' "$cmd" | grep -qE -- "$REAP_PATTERN" || continue
    cwd="$(readlink "$P/$pid/cwd" 2>/dev/null)" || continue      # not readable: not ours to judge
    case "$cwd" in /opt|/opt/*) continue;; esac
    protected=0; a="$pid"
    for _ in $(seq 1 64); do
      [ -n "${keep[$a]:-}" ] && { protected=1; break; }
      a="${parent[$a]:-0}"; [ "$a" -le 1 ] && break
    done
    case "$cwd" in "$GATE_RUNS"/run.*)
      d="${cwd#"$GATE_RUNS"/}"; d="$GATE_RUNS/${d%%/*}"; d="${d% (deleted)}"
      [ -f "$d/gate.pid" ] && [ -d "$P/$(cat "$d/gate.pid" 2>/dev/null)" ] && protected=1;;
    esac
    [ "$protected" = 1 ] && continue
    set -- $(stat_fields "$pid")
    age=$(( ( ${up:-0} - ${20:-0} / hz ) / 60 ))
    why=""
    case "$cwd" in *" (deleted)") why="its folder was deleted";; esac
    [ -z "$why" ] && [ ! -d "$cwd" ] && why="its folder was deleted"
    [ -z "$why" ] && [ "$age" -ge "$max" ] && why="running ${age} min (limit ${max})"
    [ -n "$why" ] || continue
    line="$(date -u +%Y-%m-%dT%H:%M:%SZ) pid $pid, $why: ${cmd:0:160}"
    if [ "$DRY" = 1 ]; then echo "would stop $line"
    elif kill -TERM "$pid" 2>/dev/null; then
      echo "stopped $line"; echo "stopped $line" >>"$REAP_LOG" 2>/dev/null; stopped=$((stopped + 1))
    fi
  done
  if [ "$stopped" -gt 0 ] && tail -n 500 "$REAP_LOG" >"$REAP_LOG.tmp" 2>/dev/null; then mv -f "$REAP_LOG.tmp" "$REAP_LOG"; fi
  echo "orphan reaper: stopped $stopped leftover test process(es)"
}
reap
[ "$ONLY_PROC" = 1 ] && exit 0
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
