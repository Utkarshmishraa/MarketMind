#!/bin/sh
# T-1279: drop the WSL VM's clean page cache when it holds more than 3 GB (Linux keeps file cache from test runs,
# builds and data reads; Windows sees it as vmmemWSL memory). Clean cache only: no data is lost, later reads come from disk.
cached_kb=$(awk '/^Cached:/ {print $2}' /proc/meminfo)
[ "${cached_kb:-0}" -gt 3145728 ] || exit 0
sync
echo 1 > /proc/sys/vm/drop_caches
