#!/usr/bin/env bash
# Undo migrate-legacy-mia.sh: restore the legacy unit files and /etc/mia from the migration backup and
# restart. Data copied to /opt/mia stays (nothing is deleted); the legacy checkout's data was never touched.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
BK="${1:-$(cat /root/mia-migration-backup.latest)}"
[ -d "$BK/units" ] || { echo "No backup at $BK"; exit 1; }
cp "$BK"/units/*.service /etc/systemd/system/
cp -a "$BK/etc-mia/." /etc/mia/
systemctl daemon-reload
systemctl restart mia-athena mia-orchestrator mia-tracker mia-client
echo "Restored legacy services from $BK"
