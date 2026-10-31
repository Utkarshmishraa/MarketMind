#!/usr/bin/env bash
# MarketMind: provision a new machine's WSL Ubuntu-22.04 test environment (T-2440; COMMANDS.md known problem 21,
# docs/MIGRATION_CHECKLIST.md). The services run in Docker Desktop (scripts/mm.ps1); WSL holds only what the tests,
# the guards and the gates run, at the paths docs/COMMANDS.md uses:
#   /opt/marketmind/mia/.venv   core's Python: core/requirements/runtime.lock.txt + the test tools below + the signal
#                               engine's optional packages (best effort, core/scripts/install-signal-engine-optional.sh)
#   /opt/marketmind/aiad/.venv  ai's Python: ai/requirements/runtime.lock.txt + pytest
#   /opt/node                   Node.js (NODE_VERSION, the official linux-x64 build, checksum-verified)
#   system packages             jq (the watchdog helpers read the calendar with it), sqlite3, git, xz-utils, ...
# The web app's node_modules are never provisioned here: every script takes them from nm_for (scripts/nm-cache.sh, a
# cached `npm ci` of the commit's lock; known problem 21), never a shared /opt folder.
# Python: a RELEASED 3.11 only, never a release candidate (T-2297: Ubuntu 22.04's own python3.11 package is
# 3.11.0rc1). When the system python3.11 is missing or a candidate, the deadsnakes PPA's python3.11 replaces it.
# Idempotent: every step checks first, says OK / WOULD / DONE, and changes only what differs. A venv is rebuilt beside
# the old one and swapped in at the end, so a test that is running keeps its interpreter.
# Usage (as root, from PowerShell):
#   wsl -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh core/scripts/bootstrap-wsl.sh --dry-run
#   wsl -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh core/scripts/bootstrap-wsl.sh
# Options: --dry-run (print what would change, change nothing, no root or network needed); --root DIR (install under
# DIR instead of /, for tests); --check-python PATH (print whether PATH is a released Python; exit 0 released, 3 not).
# It never touches Docker, Kite, secrets or the Windows checkout, and never deletes data.
set -Eeuo pipefail

DRY=0
ROOT=""
CHECK_PY=""
NODE_VERSION="20.19.5"   # the live machine's /opt/node (29 Oct 2026); the web image is node:20
PY_SERIES="3.11"         # the services' python:3.11-slim
CORE_TEST_TOOLS=(pytest==8.3.2 pytest-asyncio==0.26.0 pytest-mock==3.16.0)   # the live venv's versions (31 Oct 2026)
AI_TEST_TOOLS=(pytest==9.1.1)
APT_PKGS=(git curl ca-certificates jq sqlite3 zstd xz-utils build-essential software-properties-common)

usage() { echo "Usage: bootstrap-wsl.sh [--dry-run] [--root DIR] [--check-python PATH]"; }
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --root) ROOT="${2%/}"; shift 2 ;;
    --check-python) CHECK_PY="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 2 ;;
  esac
done

# WSL appends Windows PATH entries (/mnt/c/...): never let Windows node/npm/python leak into the Linux install.
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"
export PATH
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CORE_VENV="$ROOT/opt/marketmind/mia/.venv"
AI_VENV="$ROOT/opt/marketmind/aiad/.venv"
NODE_DIR="$ROOT/opt/node"
CHANGED=0

ok()    { printf '[OK]    %s\n' "$*"; }
would() { printf '[WOULD] %s\n' "$*"; CHANGED=$((CHANGED + 1)); }
done_() { printf '[DONE]  %s\n' "$*"; CHANGED=$((CHANGED + 1)); }
warn()  { printf '[WARN]  %s\n' "$*"; }
fail()  { printf '[FAIL]  %s\n' "$*"; exit 1; }
trap 'printf "[FAIL]  line %s: %s\n" "$LINENO" "$BASH_COMMAND"; exit 1' ERR

# released <python>: exit 0 when it is a final release of PY_SERIES; prints its version either way
released() {
  local py="$1" info
  info="$("$py" -c 'import sys; v = sys.version_info; print("%d.%d.%d %s" % (v.major, v.minor, v.micro, v.releaselevel))' 2>/dev/null)" || { echo "not runnable"; return 1; }
  echo "$info"
  case "$info" in "$PY_SERIES".*" final") return 0 ;; *) return 1 ;; esac
}

if [ -n "$CHECK_PY" ]; then
  if v="$(released "$CHECK_PY")"; then echo "released: $v"; exit 0; fi
  echo "not a released Python $PY_SERIES (found: $v): release candidates are refused (T-2297)"; exit 3
fi

[ "$DRY" = 1 ] || [ "$(id -u)" -eq 0 ] || fail "Run as root (wsl -u root), or use --dry-run."
echo "MarketMind WSL provisioning$( [ "$DRY" = 1 ] && echo ' (DRY RUN: nothing is changed)'); root '${ROOT:-/}', repo $REPO"

# 1. Platform
if [ -r /etc/os-release ]; then . /etc/os-release; fi
if [ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = "22.04" ]; then ok "Ubuntu 22.04"; else warn "tested on Ubuntu 22.04; found ${ID:-unknown} ${VERSION_ID:-}"; fi

# 2. System packages
missing=()
for p in "${APT_PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if [ ${#missing[@]} -eq 0 ]; then ok "system packages (${APT_PKGS[*]})"
elif [ "$DRY" = 1 ]; then would "apt-get install ${missing[*]}"
else
  DEBIAN_FRONTEND=noninteractive apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}"
  done_ "apt-get install ${missing[*]}"
fi

# 3. A released Python 3.11 (never a release candidate)
SYS_PY="/usr/bin/python$PY_SERIES"
if [ -x "$SYS_PY" ] && v="$(released "$SYS_PY")"; then ok "$SYS_PY is Python $v"
else
  have="missing"; [ -x "$SYS_PY" ] && have="$(released "$SYS_PY" || true)"
  if [ "$DRY" = 1 ]; then would "replace $SYS_PY ($have) with the deadsnakes PPA's released python$PY_SERIES (+ -venv)"
  else
    add-apt-repository -y ppa:deadsnakes/ppa >/dev/null
    DEBIAN_FRONTEND=noninteractive apt-get update -qq
    # 31 Oct: over Ubuntu's 3.11.0~rc1 packages the upgrade stops on a file that moved between packages
    # (/usr/lib/python3.11/sre_compile.py, libpython3.11-minimal -> -stdlib); allow that overwrite for this one install
    DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Options::=--force-overwrite install -y -qq "python$PY_SERIES" "python$PY_SERIES-venv"
    v="$(released "$SYS_PY")" || fail "$SYS_PY is still not a released Python $PY_SERIES ($v)"
    done_ "$SYS_PY is Python $v (deadsnakes PPA)"
  fi
fi
[ "$DRY" = 1 ] || dpkg -s "python$PY_SERIES-venv" >/dev/null 2>&1 || {
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "python$PY_SERIES-venv"; done_ "apt-get install python$PY_SERIES-venv"; }

# 4. The two venvs. Stamp = hash of what was installed; a venv on a release candidate, or with another stamp, is
# rebuilt beside the old one (<venv>.new) and swapped in.
venv_stamp() { cat "$@" | sha256sum | cut -c1-16; }
provision_venv() {   # provision_venv <label> <venv> <stamp> <lock> <test tools...>
  local label="$1" venv="$2" stamp="$3" lock="$4"; shift 4
  local why=""
  if [ ! -x "$venv/bin/python" ]; then why="missing"
  elif ! v="$(released "$venv/bin/python")"; then why="on $v (a release candidate or not $PY_SERIES)"
  elif [ "$(cat "$venv/.provision-stamp" 2>/dev/null || true)" != "$stamp" ]; then why="packages differ from the locks"
  fi
  if [ -z "$why" ]; then ok "$label venv $venv (Python $v, stamp $stamp)"; return 0; fi
  if [ "$DRY" = 1 ]; then would "build the $label venv $venv ($why) from $SYS_PY: pip install -r $lock, then $*"; return 0; fi
  # a venv's scripts name their own folder, so it is built under its final name: the old one moves aside first (a
  # running test keeps its open interpreter) and comes back when the build fails
  mkdir -p "$(dirname "$venv")"; rm -rf "$venv.old"; [ -d "$venv" ] && mv "$venv" "$venv.old"
  # the lock first, the test tools in a second call: a hashed lock turns on --require-hashes for its whole call
  local pip=("$venv/bin/pip" install --quiet --disable-pip-version-check)
  if ! { "$SYS_PY" -m venv "$venv" && "${pip[@]}" -r "$lock" && "${pip[@]}" "$@"; }; then
    rm -rf "$venv"; [ -d "$venv.old" ] && mv "$venv.old" "$venv"
    fail "$label venv: the install failed; the old venv was put back"
  fi
  echo "$stamp" > "$venv/.provision-stamp"
  rm -rf "$venv.old"
  done_ "$label venv $venv ($why -> Python $(released "$venv/bin/python"))"
}
CORE_LOCK="$REPO/core/requirements/runtime.lock.txt"
AI_LOCK="$REPO/ai/requirements/runtime.lock.txt"
[ -f "$CORE_LOCK" ] && [ -f "$AI_LOCK" ] || fail "locks missing under $REPO (run from a MarketMind checkout)"
core_stamp="$(printf '%s\n' "${CORE_TEST_TOOLS[@]}" | venv_stamp "$CORE_LOCK" -)"
ai_stamp="$(printf '%s\n' "${AI_TEST_TOOLS[@]}" | venv_stamp "$AI_LOCK" -)"
provision_venv core "$CORE_VENV" "$core_stamp" "$CORE_LOCK" "${CORE_TEST_TOOLS[@]}"
provision_venv ai "$AI_VENV" "$ai_stamp" "$AI_LOCK" "${AI_TEST_TOOLS[@]}"
# the signal engine's optional packages (never fatal; its own stamp makes a re-run a no-op)
if [ "$DRY" = 1 ]; then
  [ "$(cat "$CORE_VENV/.optional-hash" 2>/dev/null || true)" = "$(cat "$REPO/core/requirements/signal-engine.optional.txt" "$CORE_LOCK" | sha256sum | cut -d' ' -f1)" ] \
    && ok "signal engine optional packages" || would "install the signal engine optional packages (best effort)"
else
  SE_NO_RUNUSER=1 SE_PIP="$CORE_VENV/bin/pip" SE_PYTHON="$CORE_VENV/bin/python" \
    bash "$REPO/core/scripts/install-signal-engine-optional.sh" "$REPO/core" || true
fi

# 5. Node.js at /opt/node (official build, SHA-256 checked against nodejs.org's SHASUMS256.txt)
if [ "$("$NODE_DIR/bin/node" -v 2>/dev/null || true)" = "v$NODE_VERSION" ]; then ok "Node v$NODE_VERSION at $NODE_DIR"
elif [ "$DRY" = 1 ]; then would "install Node v$NODE_VERSION (linux-x64, checksum-verified) into $NODE_DIR (found: $("$NODE_DIR/bin/node" -v 2>/dev/null || echo none))"
else
  tmp="$(mktemp -d)"; tarball="node-v$NODE_VERSION-linux-x64.tar.xz"
  curl -fsSL -o "$tmp/$tarball" "https://nodejs.org/dist/v$NODE_VERSION/$tarball"
  curl -fsSL -o "$tmp/SHASUMS256.txt" "https://nodejs.org/dist/v$NODE_VERSION/SHASUMS256.txt"
  (cd "$tmp" && grep " $tarball\$" SHASUMS256.txt | sha256sum -c --quiet -) || fail "Node $tarball checksum mismatch"
  rm -rf "$NODE_DIR.new"; mkdir -p "$NODE_DIR.new"
  tar -xJf "$tmp/$tarball" -C "$NODE_DIR.new" --strip-components=1
  rm -rf "$NODE_DIR.old"; [ -d "$NODE_DIR" ] && mv "$NODE_DIR" "$NODE_DIR.old"
  mv "$NODE_DIR.new" "$NODE_DIR"; rm -rf "$NODE_DIR.old" "$tmp"
  done_ "Node $("$NODE_DIR/bin/node" -v) at $NODE_DIR"
fi

# 6. Done
if [ "$DRY" = 1 ]; then echo "DRY RUN: $CHANGED change(s) would be made; nothing was changed."
else echo "WSL test environment ready: $CHANGED change(s) made. Next: scripts\\mm.ps1 guards <worktree>."; fi
