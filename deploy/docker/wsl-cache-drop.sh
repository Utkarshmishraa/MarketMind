#!/bin/sh
# The one WSL memory reclaim step (T-1279, T-1511, T-1671). Called by scripts/wsl-run.sh after every run (--always)
# and every 30 minutes by the host watchdog's memory step (deploy/docker/watchdog.py, thresholds below). Clean caches only: no data is lost, later
# reads come from disk.
# T-1671 (24 Oct, owner: "memory is still 82%"): WSL hands free memory back to Windows only in blocks of
# 2^page_reporting_order pages (128 KB here). Dropping the page cache alone left 5.7 GB free in smaller pieces, held
# apart by reclaimable kernel slab (directory/inode caches from test runs and file copies), and the WSL kernel runs
# with compaction_proactiveness=0, so nothing merged them: vmmemWSL stayed at 11.5 GB while Linux used ~4 GB.
# So: drop page cache AND reclaimable slab (3), then compact, which makes those blocks whole again (11.5 -> 7.2 GB).
# Runs when forced, when the page cache holds over a quarter of the VM, or when over an eighth of the VM is free but
# stranded below the reporting size. Paths are overridable for tests (MM_MEMINFO, MM_BUDDYINFO, MM_VM_DIR, MM_REPORT_ORDER).
meminfo="${MM_MEMINFO:-/proc/meminfo}"
buddyinfo="${MM_BUDDYINFO:-/proc/buddyinfo}"
vm="${MM_VM_DIR:-/proc/sys/vm}"
order_file="${MM_REPORT_ORDER:-/sys/module/page_reporting/parameters/page_reporting_order}"
order=$(cat "$order_file" 2>/dev/null || echo 9)
total_kb=$(awk '/^MemTotal:/ {print $2}' "$meminfo")
cached_kb=$(awk '/^Cached:/ {print $2}' "$meminfo")
# free kB in buddy blocks smaller than the reporting order (column 5 is order 0; 4 kB pages)
stranded_kb=$(awk -v o="$order" '{for (i = 5; i <= NF && i - 5 < o; i++) s += $i * 4 * 2 ^ (i - 5)} END {printf "%d", s}' "$buddyinfo" 2>/dev/null)
if [ "${1:-}" != "--always" ]; then
  [ "${cached_kb:-0}" -gt $(( ${total_kb:-0} / 4 )) ] || [ "${stranded_kb:-0}" -gt $(( ${total_kb:-0} / 8 )) ] || exit 0
fi
sync
echo 3 > "$vm/drop_caches" 2>/dev/null || exit 0
echo 1 > "$vm/compact_memory" 2>/dev/null || true
