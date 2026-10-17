#!/usr/bin/env bash
# T-350: READ-ONLY crash evidence from inside WSL (run as root by scripts/Collect-CrashReport.ps1).
# Changes nothing, restarts nothing. Prints plain text sections "## name"; secrets are redacted.
# T-382: REPORT_DATE (YYYY-MM-DD, default today) selects the market-hours window (the F&O session of that day, T-906)
# for the restart sections.
export LC_ALL=C
redact() { sed -E 's/((token|secret|password|passwd|api[_-]?key|authorization|bearer)[A-Za-z_]*[=: ]+)[^ ]+/\1[REDACTED]/Ig; s/[A-Za-z0-9_-]{32,}/[REDACTED-LONG]/g'; }
sec() { echo; echo "## $1"; }
run() { timeout 20 "$@" 2>&1 | head -n "${LINES_MAX:-60}"; }
REPORT_DATE="${REPORT_DATE:-$(date +%F)}"
# T-906 (SSOT-07): the window is the F&O session of REPORT_DATE from mia/config/session_schedule.yaml (mm_policy
# fo-window; the F&O session runs past the cash close since the 3 Aug 2026 closing auction). Unknown schedule: the
# whole day, labelled so.
# Collect-CrashReport.ps1 pipes this file to bash (no path of its own): the WSL clone /opt/marketmind then has the schedule.
if [ -z "${SUITE_DIR:-}" ] && [ -f "${BASH_SOURCE[0]:-}" ]; then SUITE_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"; fi
SUITE_DIR="${SUITE_DIR:-/opt/marketmind}"
MH_WIN="$(python3 "$SUITE_DIR/scripts/mm_policy.py" fo-window --date "$REPORT_DATE" 2>/dev/null | grep -E '^[0-9]{4} [0-9]{4}$')"
if [ -n "$MH_WIN" ]; then
  MH_START="$REPORT_DATE ${MH_WIN:0:2}:${MH_WIN:2:2}:00"; MH_END="$REPORT_DATE ${MH_WIN:5:2}:${MH_WIN:7:2}:00"
else
  MH_START="$REPORT_DATE 00:00:00"; MH_END="$REPORT_DATE 23:59:59"; MH_UNKNOWN=1
fi

sec uptime;  { uptime; cat /proc/uptime | awk '{printf "uptime_seconds %d\n", $1}'; cat /proc/loadavg | awk '{print "loadavg " $1, $2, $3}'; } 2>&1
# WSL (the Linux VM) boot time: Windows uptime is compared against it by the PowerShell side.
sec wsl_boot; { up=$(awk '{print int($1)}' /proc/uptime 2>/dev/null); now=$(date +%s); echo "boot_epoch $((now - up))"; echo "boot_local $(date -d "@$((now - up))" '+%Y-%m-%d %H:%M:%S' 2>/dev/null)"; echo "report_date $REPORT_DATE"; } 2>&1
sec free;    run free -m
sec oom;     { dmesg 2>/dev/null | grep -i -E 'oom|killed process|out of memory' | tail -n 20; } 2>&1
sec failed;  run systemctl --failed --no-legend --plain
sec units
UNITS=$(systemctl list-units --all --plain --no-legend 'mia-*' 'aiad-*' 'marketmind-*' 2>/dev/null | awk '{print $1}' | grep -E '\.(service)$')
for u in $UNITS; do
  v=$(systemctl show -p NRestarts,ExecMainStatus,ActiveState,ActiveEnterTimestamp "$u" 2>/dev/null | tr '\n' ' ')
  echo "UNIT $u $v"
done
# T-382: every start/stop/restart/failure of each mia-*/aiad-*/marketmind-* unit INSIDE market hours of REPORT_DATE, from
# systemd's own journal messages (not the apps' logs). Line format: "RESTART <unit> <ISO time> <what happened>".
sec restarts_market_hours
{
  echo "window $MH_START .. $MH_END${MH_UNKNOWN:+ (session schedule unreadable: whole day)}"
  for u in $UNITS; do
    journalctl --no-pager -o short-iso -u "$u" --since "$MH_START" --until "$MH_END" 2>/dev/null \
      | grep -E 'systemd\[1\]: ' | grep -E 'Started|Stopped|Stopping|Starting|Scheduled restart|Failed to start|Main process exited|Failed with result' \
      | sed -E "s/^([^ ]+) [^ ]+ systemd\[1\]: /RESTART $u \1 /" \
      | cut -c1-200 | redact | head -n 40
  done
} 2>&1
sec journal_errors; { journalctl -p err --since '24 hours ago' -n 80 --no-pager -o cat 2>&1 | cut -c1-220 | redact | head -n 80; }
sec watchdog;  { f=$(ls -t /var/log/marketmind/watchdog* 2>/dev/null | head -1); [ -n "$f" ] && { echo "file $f"; tail -n 25 "$f" | cut -c1-220 | redact; } || { journalctl -u 'marketmind-watchdog*' -n 25 --no-pager -o cat 2>&1 | cut -c1-220 | redact; }; }
sec incidents; { ls -t /var/log/marketmind/incidents 2>/dev/null | head -5; }
sec verify;    { ls -t /var/log/marketmind/verify* 2>/dev/null | head -1; }
sec top_rss;   { ps -eo pid,rss,pcpu,comm --sort=-rss 2>/dev/null | head -n 9; }
sec top_cpu;   { ps -eo pid,rss,pcpu,comm --sort=-pcpu 2>/dev/null | head -n 9; }
sec ollama;    { command -v ollama >/dev/null && timeout 10 ollama ps 2>&1 | head -n 6 || echo "ollama not found in WSL"; }
sec orchestrator_health; { curl -s -m 5 http://127.0.0.1:8001/health 2>&1 | cut -c1-1500 | redact; echo; }
sec signal_units;        { systemctl list-units --all --plain --no-legend '*signal*' 2>/dev/null | cut -c1-160; }
