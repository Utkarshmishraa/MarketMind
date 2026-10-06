#!/usr/bin/env bash
# T-350: READ-ONLY crash evidence from inside WSL (run as root by scripts/Collect-CrashReport.ps1).
# Changes nothing, restarts nothing. Prints plain text sections "## name"; secrets are redacted.
export LC_ALL=C
redact() { sed -E 's/((token|secret|password|passwd|api[_-]?key|authorization|bearer)[A-Za-z_]*[=: ]+)[^ ]+/\1[REDACTED]/Ig; s/[A-Za-z0-9_-]{32,}/[REDACTED-LONG]/g'; }
sec() { echo; echo "## $1"; }
run() { timeout 20 "$@" 2>&1 | head -n "${LINES_MAX:-60}"; }

sec uptime;  { uptime; cat /proc/uptime | awk '{printf "uptime_seconds %d\n", $1}'; cat /proc/loadavg | awk '{print "loadavg " $1, $2, $3}'; } 2>&1
sec free;    run free -m
sec oom;     { dmesg 2>/dev/null | grep -i -E 'oom|killed process|out of memory' | tail -n 20; } 2>&1
sec failed;  run systemctl --failed --no-legend --plain
sec units
for u in $(systemctl list-units --all --plain --no-legend 'mia-*' 'aiad-*' 'marketmind-*' 2>/dev/null | awk '{print $1}' | grep -E '\.(service)$'); do
  v=$(systemctl show -p NRestarts,ExecMainStatus,ActiveState,ActiveEnterTimestamp "$u" 2>/dev/null | tr '\n' ' ')
  echo "UNIT $u $v"
done
sec journal_errors; { journalctl -p err --since '24 hours ago' -n 80 --no-pager -o cat 2>&1 | cut -c1-220 | redact | head -n 80; }
sec watchdog;  { f=$(ls -t /var/log/marketmind/watchdog* 2>/dev/null | head -1); [ -n "$f" ] && { echo "file $f"; tail -n 25 "$f" | cut -c1-220 | redact; } || { journalctl -u 'marketmind-watchdog*' -n 25 --no-pager -o cat 2>&1 | cut -c1-220 | redact; }; }
sec incidents; { ls -t /var/log/marketmind/incidents 2>/dev/null | head -5; }
sec verify;    { ls -t /var/log/marketmind/verify* 2>/dev/null | head -1; }
sec top_rss;   { ps -eo pid,rss,pcpu,comm --sort=-rss 2>/dev/null | head -n 9; }
sec top_cpu;   { ps -eo pid,rss,pcpu,comm --sort=-pcpu 2>/dev/null | head -n 9; }
sec ollama;    { command -v ollama >/dev/null && timeout 10 ollama ps 2>&1 | head -n 6 || echo "ollama not found in WSL"; }
sec orchestrator_health; { curl -s -m 5 http://127.0.0.1:8001/health 2>&1 | cut -c1-1500 | redact; echo; }
sec signal_units;        { systemctl list-units --all --plain --no-legend '*signal*' 2>/dev/null | cut -c1-160; }
