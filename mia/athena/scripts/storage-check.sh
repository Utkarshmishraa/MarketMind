#!/bin/bash
set -e

source "$(dirname "$0")/../.env"

used_bytes=$(du -sb "$DATA_DIR" 2>/dev/null | awk '{print $1}')
used_bytes=${used_bytes:-0}
used_gb=$(awk -v b="$used_bytes" 'BEGIN { printf "%.2f", b/1024/1024/1024 }')
limit_gb=${STORAGE_MAX_GB:-200}

echo "Athena data usage: ${used_gb} GB / ${limit_gb} GB"

warn_threshold=180
if awk -v u="$used_gb" -v w="$warn_threshold" 'BEGIN { exit (u > w ? 0 : 1) }'; then
	echo "WARNING: storage usage above ${warn_threshold} GB"
fi
