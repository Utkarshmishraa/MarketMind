#!/usr/bin/env bash
# Make sure the Insight training-data archive for finished sessions exists before a session export / study
# (replaces the manual `systemctl start mia-insight-archive`). Idempotent: the archiver only handles pending sessions.
# Starts the oneshot unit and waits for it (it is one process; `systemctl start` returns when it has finished).
# Never fails the caller: a problem is printed and the export goes ahead (the report then lists the archive as missing).
# Must run as root (marketmind session export already does).
#   marketmind archive ensure
UNIT=mia-insight-archive.service
if [ "$(id -u)" -ne 0 ]; then echo "archive: run as root (the Windows icons do this for you)."; exit 0; fi
if ! systemctl list-unit-files "$UNIT" 2>/dev/null | grep -q "$UNIT"; then
  echo "Insight archive: unit not installed on this machine (a dev machine without the Kite data service?) - skipped."; exit 0
fi
echo "Insight archive: archiving finished sessions first (can take a few minutes) ..."
if timeout 1500 systemctl start "$UNIT"; then
  echo "Insight archive: up to date."
else
  echo "Insight archive: the run reported a problem; see: journalctl -u mia-insight-archive -n 20 (the export continues)."
fi
exit 0
