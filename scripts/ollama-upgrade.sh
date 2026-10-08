#!/usr/bin/env bash
# Upgrade the WSL Ollama to the latest stable release when the installed one is older (user, 8 Oct 2026).
#
# Called by install-suite.sh (so by Update, which already refuses to run inside the 08:15-15:45 freeze).
# "Latest stable" = GitHub's /releases/latest, which never returns drafts or prereleases; a release marked
# prerelease is refused anyway. Offline or GitHub unreachable -> a warning and exit 3; nothing changes.
# The official installer (pinned to that version with OLLAMA_VERSION) replaces the binary and keeps the models
# and /etc/systemd/system/ollama.service.d/ drop-ins.
#
# Exit: 0 up to date or upgraded, 3 skipped (offline / unknown version / change freeze), 1 the upgrade failed.
# Test hooks: OLLAMA_RELEASES_API, OLLAMA_INSTALL_URL (file:// works), OLLAMA_BIN.
set -u
API="${OLLAMA_RELEASES_API:-https://api.github.com/repos/ollama/ollama/releases/latest}"
INSTALL_URL="${OLLAMA_INSTALL_URL:-https://ollama.com/install.sh}"
BIN="${OLLAMA_BIN:-ollama}"

# Session rule (user, 8 Oct): never inside the 08:15-15:45 trading-day freeze, also when run by hand or through a
# forced (hotfix-lane) Update. The window comes from deploy/ops.conf via scripts/mm_policy.py.
# Test hook: OLLAMA_GUARD_NOW (ISO time passed to mm_policy --now).
POLICY="$(dirname "$(readlink -f "$0")")/mm_policy.py"
if [ -f "$POLICY" ]; then
  state="$(python3 "$POLICY" state ${OLLAMA_GUARD_NOW:+--now "$OLLAMA_GUARD_NOW"} 2>/dev/null)"
  case "$state" in FROZEN:*)
    echo "WARN: Ollama upgrade refused inside the trading-day change freeze; run Update after the freeze ends"; exit 3 ;;
  esac
fi

version_of() { "$BIN" --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | tail -1; }

installed="$(version_of)"
if [ -z "$installed" ]; then echo "WARN: Ollama version unknown; not upgrading"; exit 3; fi
release="$(curl -fsSL -m 15 -H 'Accept: application/vnd.github+json' "$API" 2>/dev/null)"
latest="$(printf '%s' "$release" | tr -d '\n' | sed -nE 's/.*"tag_name"[[:space:]]*:[[:space:]]*"v?([0-9]+\.[0-9]+\.[0-9]+)".*/\1/p')"
if [ -z "$latest" ]; then
  echo "WARN: latest Ollama release unknown (offline or GitHub unreachable); keeping $installed"; exit 3
fi
if printf '%s' "$release" | tr -d '\n' | grep -qE '"prerelease"[[:space:]]*:[[:space:]]*true'; then
  echo "WARN: GitHub's latest Ollama release $latest is a prerelease; keeping $installed"; exit 3
fi
if [ "$installed" = "$latest" ] || [ "$(printf '%s\n%s\n' "$installed" "$latest" | sort -V | tail -1)" = "$installed" ]; then
  echo "OK: Ollama $installed is the latest stable ($latest)"; exit 0
fi
echo "UPGRADE: Ollama $installed -> $latest (official installer)"
tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
if ! curl -fsSL -m 120 "$INSTALL_URL" -o "$tmp"; then echo "FAIL: could not download the Ollama installer"; exit 1; fi
if ! OLLAMA_VERSION="$latest" sh "$tmp"; then echo "FAIL: the Ollama installer failed; $installed stays"; exit 1; fi
now="$(version_of)"
if [ "$now" != "$latest" ]; then echo "FAIL: Ollama reports ${now:-nothing} after the upgrade, expected $latest"; exit 1; fi
echo "OK: Ollama upgraded $installed -> $now"
