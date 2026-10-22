#!/bin/sh
# T-1279: drop the WSL VM's clean page cache when it holds more than a quarter of the VM's memory (Linux keeps file cache
# from test runs, builds and data reads; Windows sees it as vmmemWSL memory). Clean cache only: no data is lost, later
# reads come from disk. 22 Oct: was a fixed 3 GB - never reached once the owner set WSL to 6 GB (.wslconfig), so the
# threshold follows the VM size.
total_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
cached_kb=$(awk '/^Cached:/ {print $2}' /proc/meminfo)
[ "${cached_kb:-0}" -gt $(( ${total_kb:-0} / 4 )) ] || exit 0
sync
echo 1 > /proc/sys/vm/drop_caches
