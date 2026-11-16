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
DRY_ARG="$DRY"            # --dry-run itself (a fixture table forces DRY, not DRY_ARG)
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
    cmd="$(tr '\0' ' ' 2>/dev/null <"$P/$pid/cmdline")"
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
# Owner, 16 Nov 2026 ("make sure no running process is left idle; a lot of tail and sleep processes fill up memory", then
# "idle processes: check if there are any others and add them to the list"): beside the test-server reaper above, ONE
# data-driven list, REAPER_RULES in deploy/ops.conf, names every other kind of idle leftover the reaper ends. Each rule is
#   where | names | must match (ERE pieces, comma = or; empty = any) | condition | minimum age (minutes, or an ops.conf key)
# where: win (the Windows process list), wsl (this distro's /proc), docker (container / volume). The conditions:
#   parent-gone        its parent process is gone (no such pid, or the pid now belongs to a younger process)
#   parent-gone-alone  the same, no other process of that parent still runs (a console it may serve), and nothing of
#                      Docker Desktop (parent / grandparent com.docker.backend.exe or Docker Desktop.exe, or "docker" in
#                      its command line)
#   claude-task-wait   a polling loop on a file under a Claude tasks folder (the 16 Nov loop ran 17 hours on a task that
#                      had ended): ended with its children after the age, or at once when the polled file already holds
#                      the end marker it greps for
#   wrapper-gone       (wsl) its wrapper shell is gone (adopted by systemd / init); never in a container, in /opt, below a
#                      held heavy-run slot; the wsl and docker parts pause while a release gate's gate.pid lives
#   one-off            (docker container) a container whose name / compose project does NOT match "must match" (the
#                      stacks): stopped and removed; never one named in a live heavy-run slot
#   unused             (docker volume) a throwaway volume matching "must match" that no container uses
# Never a marketmind-prod container or volume and never the safety volume, whatever the list says. Each end is one plain
# line (what, how old, why) printed and kept in REAP_LOG; --dry-run prints what would be ended and ends nothing.
# The Windows table comes from powershell.exe through WSL interop (pid, parent pid, minutes running, name, program,
# command line, tab separated). Tests: WIN_PROC_TABLE=<file> reads it from a file and REAP_DOCKER=<cmd> replaces docker;
# with a fixture table nothing real is ended (only a WIN_TASKKILL / REAP_DOCKER stand-in is called).
WIN_PS="${WIN_POWERSHELL:-/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe}"
rules_for() {   # where -> "names match condition age" (unit separator 0x1f: empty fields kept) per rule of REAPER_RULES
  local all r w n m c a
  all="${REAPER_RULES:-$(heavy__conf REAPER_RULES "")}"
  IFS=';' read -ra _rules <<<"$all"
  for r in "${_rules[@]}"; do
    IFS='|' read -r w n m c a <<<"$r"
    w="${w//[[:space:]]/}"; [ "$w" = "$1" ] || continue
    a="${a//[[:space:]]/}"
    case "$a" in *[!0-9]*) a="$(heavy__conf "$a" "")";; esac
    m="${m#"${m%%[![:space:]]*}"}"; m="${m%"${m##*[![:space:]]}"}"
    printf '%s\x1f%s\x1f%s\x1f%s\n' "${n//[[:space:]]/}" "${m//,/|}" "${c//[[:space:]]/}" "$a"
  done
}
name_in() {   # name comma-globs -> 0 when the name matches one glob (case-insensitive)
  local g; IFS=',' read -ra _g <<<"$2"
  for g in "${_g[@]}"; do [[ "${1,,}" == ${g,,} ]] && return 0; done; return 1
}
end_line() {   # dry how-to-end description -> prints (and logs when ended) one plain line
  local line; line="$(date -u +%Y-%m-%dT%H:%M:%SZ) $3"
  if [ "$1" = 1 ]; then echo "would stop $line"; return 1; fi
  if eval "$2" >/dev/null 2>&1; then echo "stopped $line"; echo "stopped $line" >>"$REAP_LOG" 2>/dev/null; return 0; fi
  return 1
}
gate_alive() {
  local g; for g in "$GATE_RUNS"/run.*/gate.pid; do
    [ -f "$g" ] && [ -d "$P/$(cut -d' ' -f1 "$g" 2>/dev/null)" ] && return 0
  done; return 1
}
to_linux_path() {   # a Git Bash or Windows path -> the WSL path
  local f="$1" d
  case "$f" in
    /[a-zA-Z]/*) d="${f:1:1}"; echo "/mnt/${d,,}/${f:3}";;
    [a-zA-Z]:[\\/]*) d="${f:0:1}"; f="${f:3}"; echo "/mnt/${d,,}/${f//\\//}";;
    *) echo "$f";;
  esac
}
task_wait_done() {   # command line -> 0 when the polled file already holds the marker the loop greps for
  local c="${1//\\\"/\"}" re1 re2 marker file
  re1="grep[[:space:]]+-[A-Za-z]*q[A-Za-z]*[[:space:]]+'([^']+)'[[:space:]]+\"?([^\"'; ]+)"
  re2="grep[[:space:]]+-[A-Za-z]*q[A-Za-z]*[[:space:]]+\"([^\"]+)\"[[:space:]]+'?([^\"'; ]+)"
  if [[ "$c" =~ $re1 ]] || [[ "$c" =~ $re2 ]]; then marker="${BASH_REMATCH[1]}"; file="${BASH_REMATCH[2]}"; else return 1; fi
  file="$(to_linux_path "$file")"
  [ -f "$file" ] && grep -qF -- "$marker" "$file"
}
win_table() {
  if [ -n "${WIN_PROC_TABLE:-}" ]; then cat "$WIN_PROC_TABLE"; return; fi
  [ -x "$WIN_PS" ] || return 1
  timeout 60 "$WIN_PS" -NoProfile -NonInteractive -Command '$n = Get-Date; Get-CimInstance Win32_Process | ForEach-Object { "{0}`t{1}`t{2}`t{3}`t{4}`t{5}" -f $_.ProcessId, $_.ParentProcessId, [int](($n - $_.CreationDate).TotalMinutes), $_.Name, $_.ExecutablePath, ("" + $_.CommandLine -replace "[`t`r`n]", " ") }' 2>/dev/null | tr -d '\r'
}
reap_windows() {
  local dry="$DRY_ARG" kill_cmd stopped=0 pid ppid age name exe cmd why rules names match cond min a hop dock rows
  heavy_run_enabled || return 0
  [ "$P" != /proc ] && [ -z "${WIN_PROC_TABLE:-}" ] && return 0   # a fixture Linux table: no real Windows list either
  kill_cmd="${WIN_TASKKILL:-/mnt/c/Windows/System32/taskkill.exe}"
  [ -n "${WIN_PROC_TABLE:-}" ] && [ -z "${WIN_TASKKILL:-}" ] && dry=1
  rules="$(rules_for win)"
  declare -A age_of=() ppid_of=() name_of=() kids=()
  rows="$(win_table)" || { echo "windows leftover reaper: no Windows process list (powershell.exe not reachable)"; return 0; }
  while IFS=$'\t' read -r pid ppid age name exe cmd; do
    case "$pid" in ''|*[!0-9]*) continue;; esac
    age_of[$pid]="${age:-0}"; ppid_of[$pid]="$ppid"; name_of[$pid]="${name,,}"; kids[$ppid]=$(( ${kids[$ppid]:-0} + 1 ))
  done <<<"$rows"
  runs() { [ -n "${age_of[$1]:-}" ] && [ "${age_of[$1]}" -ge "$2" ]; }   # pid, a child's age -> that parent still runs
  while IFS=$'\t' read -r pid ppid age name exe cmd; do
    case "$pid" in ''|*[!0-9]*) continue;; esac
    age="${age:-0}"
    while IFS=$'\x1f' read -r names match cond min; do
      [ -n "$names" ] && name_in "$name" "$names" || continue
      [ -z "$match" ] || printf '%s' " $exe $cmd " | grep -qiE -- "$match" || continue
      why=""
      case "$cond" in
        parent-gone|parent-gone-alone)
          [ "$age" -ge "${min:-0}" ] 2>/dev/null || break
          runs "$ppid" "$age" && break
          if [ "$cond" = parent-gone-alone ]; then
            [ "${kids[$ppid]:-0}" -gt 1 ] && break                    # the console may still serve another process
            printf '%s' "$exe $cmd" | grep -qi docker && break
            dock=0; a="$ppid"
            for hop in 1 2; do
              [ -n "${name_of[$a]:-}" ] || break
              case "${name_of[$a]}" in com.docker.backend.exe|"docker desktop.exe") dock=1;; esac
              a="${ppid_of[$a]:-0}"
            done
            [ "$dock" = 1 ] && break
          fi
          why="its parent process $ppid is gone, running ${age} min (limit ${min})";;
        claude-task-wait)
          printf '%s' "$cmd" | grep -qiE 'claude[/\\].*[/\\]tasks[/\\]' || break
          if [ "$age" -ge "${min:-0}" ] 2>/dev/null; then why="a wait loop on a Claude task file, running ${age} min (limit ${min})"
          elif task_wait_done "$cmd"; then why="a wait loop whose task already ended (its file holds the end marker), running ${age} min"
          else break; fi;;
        *) break;;
      esac
      end_line "$dry" "\"\$kill_cmd\" /PID $pid /T /F" "Windows pid $pid ($name), $why: ${cmd:0:160}" && stopped=$((stopped + 1))
      break
    done <<<"$rules"
  done <<<"$rows"
  echo "windows leftover reaper: stopped $stopped idle leftover process(es)"
}
reap_wsl() {   # REAPER_RULES "wsl": test runners, sleep and tail whose wrapper is gone
  local stopped=0 pid st r comm ppid cmd cwd age hz up rules names match cond min a pcomm skip
  heavy_run_enabled || return 0
  rules="$(rules_for wsl)"; [ -n "$rules" ] || return 0
  gate_alive && { echo "wsl leftover reaper: paused, a release gate runs"; return 0; }
  hz="$(getconf CLK_TCK 2>/dev/null || echo 100)"
  up="$(cut -d' ' -f1 "$P/uptime" 2>/dev/null)"; up="${up%.*}"
  declare -A parent=() comm_of=() keep=()
  for st in "$P"/[0-9]*/stat; do
    pid="${st#"$P"/}"; pid="${pid%/stat}"
    r="$(cat "$st" 2>/dev/null)" || continue
    comm="${r#*(}"; comm_of[$pid]="${comm%)*}"
    set -- ${r##*) }; parent[$pid]="${2:-0}"
  done
  for a in "$HEAVY_DIR"/slot.*.owner; do
    [ -f "$a" ] || continue
    pid="$(cut -d' ' -f1 "$a" 2>/dev/null)"; [ -n "$pid" ] && [ -d "$P/$pid" ] && keep[$pid]=1
  done
  for pid in "${!comm_of[@]}"; do
    [ "$pid" = $$ ] && continue
    comm="${comm_of[$pid]}"
    while IFS=$'\x1f' read -r names match cond min; do
      [ -n "$names" ] && name_in "$comm" "$names" || continue
      cmd="$(tr '\0' ' ' 2>/dev/null <"$P/$pid/cmdline")"
      [ -z "$match" ] || printf '%s' "$cmd" | grep -qE -- "$match" || continue
      [ "$cond" = wrapper-gone ] || break
      ppid="${parent[$pid]:-0}"; pcomm="${comm_of[$ppid]:-}"
      [ "$ppid" -le 1 ] || [[ "$pcomm" =~ ^(systemd|init) ]] || break        # its wrapper still runs
      grep -qE 'docker|containerd|kubepods|libpod' "$P/$pid/cgroup" 2>/dev/null && break   # a container's process
      cwd="$(readlink "$P/$pid/cwd" 2>/dev/null)"
      case "$cwd" in /opt|/opt/*) break;; esac
      skip=0; a="$pid"
      for _ in $(seq 1 64); do
        [ -n "${keep[$a]:-}" ] && { skip=1; break; }
        case "${comm_of[$a]:-}" in containerd-shim*|dockerd) skip=1; break;; esac
        a="${parent[$a]:-0}"; [ "$a" -le 1 ] && break
      done
      [ "$skip" = 1 ] && break
      set -- $(stat_fields "$pid")
      age=$(( ( ${up:-0} - ${20:-0} / hz ) / 60 ))
      [ "$age" -ge "${min:-0}" ] 2>/dev/null || break
      end_line "$DRY" "kill -TERM $pid" "WSL pid $pid ($comm), its wrapper is gone, running ${age} min (limit ${min}): ${cmd:0:160}" \
        && stopped=$((stopped + 1))
      break
    done <<<"$rules"
  done
  echo "wsl leftover reaper: stopped $stopped leftover test / sleep / tail process(es)"
}
DK=""
dk() { timeout 60 "$DK" "$@" 2>/dev/null | tr -d '\r'; return "${PIPESTATUS[0]}"; }
find_docker() {   # the engine this PC runs: WSL's docker if it answers, else Docker Desktop's docker.exe (WSL interop)
  local c
  if [ -n "${REAP_DOCKER:-}" ]; then DK="$REAP_DOCKER"; return 0; fi
  for c in docker /mnt/c/Users/*/AppData/Local/Programs/DockerDesktop/resources/bin/docker.exe \
           "/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"; do
    command -v "$c" >/dev/null 2>&1 || [ -x "$c" ] || continue
    DK="$c"; dk version --format '{{.Server.Version}}' >/dev/null && return 0
  done
  DK=""; return 1
}
reap_docker() {   # REAPER_RULES "docker": one-off containers and their throwaway volumes
  local dry="$DRY_ARG" rules names match cond min rows n created proj age now slots v used gone=0
  heavy_run_enabled || return 0
  [ "$P" != /proc ] && [ -z "${REAP_DOCKER:-}" ] && return 0     # a fixture table: no real Docker either
  rules="$(rules_for docker)"; [ -n "$rules" ] || return 0
  find_docker || { echo "docker leftover reaper: no docker engine answers"; return 0; }
  gate_alive && { echo "docker leftover reaper: paused, a release gate runs"; return 0; }
  slots="$(cat "$HEAVY_DIR"/slot.*.owner 2>/dev/null)"
  now="$(date +%s)"
  while IFS=$'\x1f' read -r names match cond min; do
    case "$names:$cond" in
      container:one-off)
        rows="$(dk ps -a --format '{{.Names}}\t{{.CreatedAt}}\t{{.Label "com.docker.compose.project"}}')" \
          || { echo "docker leftover reaper: docker ps failed"; return 0; }
        while IFS=$'\t' read -r n created proj; do
          [ -n "$n" ] || continue
          case "$n $proj" in *marketmind-prod*|*safety*) continue;; esac       # never, whatever the list says
          [ -n "$match" ] && printf '%s\n%s\n' "$n" "$proj" | grep -qE -- "$match" && continue
          [ -n "$slots" ] && printf '%s' "$slots" | grep -qF -- "$n" && continue
          created="$(date -d "${created% *}" +%s 2>/dev/null)" || continue
          age=$(( (now - created) / 60 ))
          [ "$age" -ge "${min:-0}" ] 2>/dev/null || continue
          end_line "$dry" "dk rm -f '$n'" "container $n, a one-off container (not part of a stack) ${age} min old (limit ${min})" \
            && gone=$((gone + 1))
        done <<<"$rows";;
      volume:unused)
        [ -n "$match" ] || continue
        rows="$(dk volume ls --format '{{.Name}}')" || continue
        while IFS= read -r v; do
          [ -n "$v" ] || continue
          case "$v" in *marketmind-prod*|*safety*) continue;; esac
          printf '%s' "$v" | grep -qE -- "$match" || continue
          used="$(dk ps -a -q --filter "volume=$v")" || continue           # no answer: keep it
          [ -n "$used" ] && continue
          end_line "$dry" "dk volume rm '$v'" "volume $v, a throwaway volume no container uses" && gone=$((gone + 1))
        done <<<"$rows";;
    esac
  done <<<"$rules"
  echo "docker leftover reaper: removed $gone one-off container(s) / volume(s)"
}
# T-3786 (16-17 Nov 2026: a full core run left 1.6 GB of pytest temp trees in /dev/shm, the VM's RAM, for hours and held
# Windows free memory at the 20% line; two pytest.ini retention settings broke live runs and were reverted): the reaper,
# not pytest, removes old test temp folders in the memory disk:
#   <root>/pytest-of-*/pytest-N          older than WSL_RUN_MAX_MINUTES (a wsl-run script is ended by then)
#   <root>/mm-guards*.*, impact-gate*.*, guards.*, hotfix.*   (the guards / gate temp roots) older than
#                                        WSL_RUN_LONG_MAX_MINUTES, and never while a release gate runs
# Never one a live run still uses: pytest's .lock names a live pid, or a live process works in it (its working folder),
# holds a file in it open, or names it in TMPDIR / on its command line. PYTEST_TMP_ROOTS=<dirs> (tests: a fake tree,
# with REAP_PROC a fake process table) replaces /dev/shm; a fixture table without it skips this step.
proc_uses() {   # one pass over the process table -> every path a live process uses (cwd, open files, TMPDIR, arguments)
  local d f
  for d in "$P"/[0-9]*; do
    [ -d "$d" ] || continue
    readlink "$d/cwd" 2>/dev/null; echo
    for f in "$d"/fd/*; do readlink "$f" 2>/dev/null; echo; done
    tr '\0' '\n' 2>/dev/null <"$d/environ" | sed -n 's/^\(TMPDIR\|PYTEST_DEBUG_TEMPROOT\|TEMP\|TMP\)=//p'
    tr '\0' '\n' 2>/dev/null <"$d/cmdline" | grep -o '/[^ =]*' 2>/dev/null
  done | sed 's/ (deleted)$//' | grep -v '^$' | sort -u
}
reap_test_tmp() {
  local dry="$DRY" roots root max longmax p pid used why gate=0 cleared=0
  heavy_run_enabled || return 0
  if [ -n "${PYTEST_TMP_ROOTS:-}" ]; then roots="$PYTEST_TMP_ROOTS"; dry="$DRY_ARG"
  elif [ "$P" != /proc ]; then return 0      # a fixture process table must never judge the real memory disk
  else roots=/dev/shm; fi
  max="$(heavy__conf WSL_RUN_MAX_MINUTES 45)"; longmax="$(heavy__conf WSL_RUN_LONG_MAX_MINUTES 240)"
  gate_alive && gate=1
  mapfile -t used < <(proc_uses)
  in_use_by_proc() { local u; for u in "${used[@]}"; do case "$u" in "$1"|"$1"/*) return 0;; esac; done; return 1; }
  for root in $roots; do
    [ -d "$root" ] || continue
    while IFS= read -r p; do
      [ -n "$p" ] || continue
      case "${p##*/}" in
        pytest-[0-9]*) why="older than ${max} min";;
        *) [ "$gate" = 1 ] && continue; why="older than ${longmax} min";;
      esac
      if [ -f "$p/.lock" ]; then
        pid="$(tr -dc '0-9' <"$p/.lock" 2>/dev/null)"
        [ -n "$pid" ] && [ -d "$P/$pid" ] && continue                  # a live run holds pytest's lock
        why="$why, its lock names pid ${pid:-?}, which has ended"
      else
        case "${p##*/}" in pytest-[0-9]*) why="$why, its run finished (no lock)";; esac
      fi
      in_use_by_proc "$p" && continue
      end_line "$dry" "rm -rf -- '$p'" "test temp folder $p ($(du -sm "$p" 2>/dev/null | cut -f1) MB), $why, no live process uses it" \
        && cleared=$((cleared + 1))
    done < <({ find "$root"/pytest-of-* -mindepth 1 -maxdepth 1 -type d -name 'pytest-[0-9]*' -mmin +"$max" 2>/dev/null
               find "$root" -mindepth 1 -maxdepth 1 -type d \( -name 'mm-guards*.*' -o -name 'impact-gate*.*' \
                 -o -name 'guards.*' -o -name 'hotfix.*' \) -mmin +"$longmax" 2>/dev/null; } | sort)
  done
  echo "test temp reaper: removed $cleared old test temp folder(s)"
}
reap
reap_windows
reap_wsl
reap_docker
reap_test_tmp
[ "$ONLY_PROC" = 1 ] && exit 0
rm_old() {  # $1 = folder; removes direct children older than AGE minutes
  [ -d "$1" ] || return 0
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    if [ "$DRY" = 1 ]; then echo "would remove $p"; else rm -rf -- "$p" && gone=$((gone + 1)); fi
  done < <(find "$1" -mindepth 1 -maxdepth 1 -mmin +"$AGE" 2>/dev/null)
}
for sp in /mnt/c/Users/*/AppData/Local/Temp/claude/*/*/scratchpad; do rm_old "$sp"; done
# Frozen test archives under .collaboration/snapshots (recreated from git when missing).
# 23 Oct: 115 folders, 36.5 GB, each a full tree with .next builds. Keep the last day.
REPO="$(cd "$(dirname "$0")/.." && pwd)"
AGE_SAVED="$AGE"; AGE="${SNAPSHOT_MAX_AGE_MIN:-1440}"; rm_old "$REPO/.collaboration/snapshots"; AGE="$AGE_SAVED"
# WSL copies (agent test copies vt-*, mm-guards.*, *-run and the rest): skip a live gate's run folder (T-1561 keeps its pid
# in gate.pid) and, owner 16 Nov 2026, any folder a live process still works in (its working folder is inside it).
mapfile -t live_cwds < <(for c in "$P"/[0-9]*/cwd; do readlink "$c" 2>/dev/null; done)
in_use() { local c; for c in "${live_cwds[@]}"; do case "$c" in "$1"|"$1"/*) return 0;; esac; done; return 1; }
for base in /var/tmp /dev/shm; do
  [ -d "$base" ] || continue
  while IFS= read -r p; do
    case "$p" in */marketmind-gate-runs|*/systemd-*) continue;; esac
    if [ -f "$p/gate.pid" ] && kill -0 "$(cat "$p/gate.pid" 2>/dev/null)" 2>/dev/null; then continue; fi
    in_use "$p" && continue
    if [ "$DRY" = 1 ]; then echo "would remove $p"; else rm -rf -- "$p" && gone=$((gone + 1)); fi
  done < <(find "$base" -mindepth 1 -maxdepth 1 -mmin +"$AGE" 2>/dev/null)
done
echo "agent scratch cleanup: removed $gone item(s) older than $AGE min"
