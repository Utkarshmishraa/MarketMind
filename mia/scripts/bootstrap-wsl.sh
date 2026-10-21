#!/usr/bin/env bash
# MarketMind — WSL (Ubuntu 22.04) test and tool environment for the release gate. Idempotent; safe to re-run.
# The services run in Docker Desktop (deploy/docker, scripts/mm.ps1); this installs only what the gate executes
# (Python venv, Node, client build). T-1204: the Windows bootstrap.ps1, the `mia` CLI (app.sh), the /etc/mia env
# templates and the journald drop-in of the retired systemd runtime are gone. Run as root:
#   sudo bash scripts/bootstrap-wsl.sh --source /mnt/d/Projects/Market\ Inteli\ Assist --ref develop
# It never deletes data, never overwrites existing configuration or credentials, and never places orders.
set -Eeuo pipefail

SOURCE=""                 # git repository to clone from (local path or URL); defaults to this script's repo
REF="develop"             # branch or tag to deploy
APP_DIR="/opt/mia"        # production checkout (WSL-native filesystem, not /mnt/<drive>)
MIA_USER="mia"            # unprivileged service account
SKIP_MODELS=0
SKIP_OLLAMA=0
NO_START=0   # accepted, no effect: no services are started (runtime is Docker)
LOG="/var/log/mia-bootstrap.log"
NODE_MAJOR=20
PY="python3.10"

usage() {
  cat <<EOF
Usage: bootstrap-wsl.sh [--source PATH|URL] [--ref develop] [--app-dir /opt/mia] [--user mia]
                        [--skip-models] [--skip-ollama] [--no-start] [--replace-units]
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --source) SOURCE="$2"; shift 2 ;;
    --ref) REF="$2"; shift 2 ;;
    --app-dir) APP_DIR="$2"; shift 2 ;;
    --user) MIA_USER="$2"; shift 2 ;;
    --skip-models) SKIP_MODELS=1; shift ;;
    --skip-ollama) SKIP_OLLAMA=1; SKIP_MODELS=1; shift ;;
    --no-start) NO_START=1; shift ;;
    --replace-units) shift ;;   # accepted, no effect: no systemd units are installed
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 2 ;;
  esac
done

# WSL appends Windows PATH entries (/mnt/c/...): never let Windows node/npm/python leak into the Linux install.
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"
export PATH
SCRIPT_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE="${SOURCE:-$SCRIPT_REPO}"

STEP="initialising"
exec 3>&1   # original stdout: progress and failures always reach the operator, even mid-redirect
pass() { printf '\033[32m[PASS]\033[0m %s\n' "$*" | tee -a "$LOG" >&3; }
warn() { printf '\033[33m[WARN]\033[0m %s\n' "$*" | tee -a "$LOG" >&3; }
info() { printf '       %s\n' "$*" | tee -a "$LOG" >&3; }
fail() { printf '\033[31m[FAIL]\033[0m %s\n' "$*" | tee -a "$LOG" >&3; exit 1; }
trap 'printf "\033[31m[FAIL]\033[0m %s (line %s). Details: %s\n" "$STEP" "$LINENO" "$LOG" | tee -a "$LOG" >&3; exit 1' ERR
as_user() { runuser -u "$MIA_USER" -- env HOME="/var/lib/$MIA_USER" "$@"; }
git_user() { as_user git "$@"; }
# Git 2.34 (Ubuntu 22.04) honours safe.directory only from system/global config, not `-c`.
trust_repo() { git config --system --get-all safe.directory 2>/dev/null | grep -qxF "$1" || git config --system --add safe.directory "$1"; }

[ "$(id -u)" -eq 0 ] || fail "Run as root (wsl -u root)."
mkdir -p "$(dirname "$LOG")"; echo "=== bootstrap $(date -Is) ref=$REF app=$APP_DIR ===" >> "$LOG"

# ── 1. Platform ──────────────────────────────────────────────────────────────
STEP="platform checks"
. /etc/os-release
[ "${ID:-}" = ubuntu ] || fail "Ubuntu required (found ${ID:-unknown})."
[ "$VERSION_ID" = "22.04" ] || warn "Tested on Ubuntu 22.04; found $VERSION_ID."
pass "Ubuntu $VERSION_ID"

# ── 2. System packages (only what the stack needs) ───────────────────────────
STEP="system packages"
PKGS=(git curl ca-certificates gnupg build-essential rsync jq sqlite3 "$PY" "${PY}-venv" python3-pip zstd pciutils)
MISSING=()
for p in "${PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || MISSING+=("$p"); done
if [ ${#MISSING[@]} -gt 0 ]; then
  info "Installing: ${MISSING[*]}"
  DEBIAN_FRONTEND=noninteractive apt-get update -qq >>"$LOG" 2>&1
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${MISSING[@]}" >>"$LOG" 2>&1
fi
pass "System packages"

# ── 3. Node.js (pinned major, matches .nvmrc) ────────────────────────────────
STEP="Node.js $NODE_MAJOR"
# Services use the system NodeSource install (/usr/bin), never a per-user nvm copy the service account cannot read.
NODE_BIN=/usr/bin/node; NPM_BIN=/usr/bin/npm
current_major="$("$NODE_BIN" -v 2>/dev/null | sed -E 's/^v([0-9]+).*/\1/' || true)"
if [ "$current_major" != "$NODE_MAJOR" ] || [ ! -x "$NPM_BIN" ]; then
  info "Installing Node.js $NODE_MAJOR from NodeSource"
  # Ubuntu's libnode-dev conflicts with NodeSource nodejs.
  dpkg -s libnode-dev >/dev/null 2>&1 && apt-get remove -y -qq libnode-dev >>"$LOG" 2>&1
  # Reuse an existing NodeSource source (e.g. from NodeSource's own setup script); a second
  # definition with a different keyring makes apt refuse to read its sources.
  if ! grep -rqs "deb.nodesource.com/node_${NODE_MAJOR}.x" /etc/apt/sources.list /etc/apt/sources.list.d/; then
    install -d -m 0755 /etc/apt/keyrings
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor --yes -o /etc/apt/keyrings/nodesource.gpg
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_${NODE_MAJOR}.x nodistro main" > /etc/apt/sources.list.d/nodesource.list
  fi
  apt-get update -qq >>"$LOG" 2>&1
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nodejs >>"$LOG" 2>&1
fi
pass "Node $("$NODE_BIN" -v), npm $("$NPM_BIN" -v) (system install)"

# ── 4. Service account ───────────────────────────────────────────────────────
STEP="service account"
if ! id "$MIA_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "/var/lib/$MIA_USER" --shell /usr/sbin/nologin "$MIA_USER"
fi
pass "Service account '$MIA_USER'"

# ── 5. Application checkout (WSL-native; production tracks an explicit ref) ───
STEP="application checkout"
trust_repo "$APP_DIR"
if [ -d "$SOURCE" ]; then
  trust_repo "$SOURCE"; trust_repo "$SOURCE/.git"
  # Submodule checkout (MarketMind): .git is a file pointing at the real git dir; trust that too.
  if [ -f "$SOURCE/.git" ]; then
    gd="$(sed -n 's/^gitdir: //p' "$SOURCE/.git")"; case "$gd" in /*) ;; *) gd="$(cd "$SOURCE" && cd "$gd" && pwd)";; esac
    trust_repo "$gd"
  fi
fi
# MarketMind monorepo: MIA is the mia/ folder of the suite repository. Production then is one clone of
# the suite (/opt/marketmind) and APP_DIR a symlink to its mia/ folder, so every path stays /opt/mia.
MONO_TOP=""
if [ -d "$SOURCE" ]; then
  d="$(cd "$SOURCE" && pwd -P)"; src_real="$d"
  while [ "$d" != / ] && [ ! -e "$d/.git" ]; do d="$(dirname "$d")"; done
  if [ -d "$d/.git" ] && [ "$d" != "$src_real" ]; then
    MONO_TOP="$d"; MONO_SUB="${src_real#"$d"/}"
    # Git 2.34 checks both the work tree and its .git directory when cloning from a folder owned by
    # the Windows user (e.g. /mnt/c/...): trust both, or the clone fails with "dubious ownership".
    trust_repo "$MONO_TOP"; trust_repo "$MONO_TOP/.git"
  fi
fi
if [ -n "$MONO_TOP" ] && ! git_user -C "$APP_DIR" rev-parse --git-dir >/dev/null 2>&1; then
  MONO_DIR="${MONO_DIR:-$(dirname "$APP_DIR")/marketmind}"; trust_repo "$MONO_DIR"; trust_repo "$MONO_DIR/.git"
  if [ ! -d "$MONO_DIR/.git" ]; then
    install -d -o "$MIA_USER" -g "$MIA_USER" "$MONO_DIR"
    [ -z "$(ls -A "$MONO_DIR")" ] || fail "$MONO_DIR exists, is not a git checkout and is not empty."
    info "Cloning MarketMind $REF from $MONO_TOP"
    if ! out="$(git_user clone --quiet --branch "$REF" "$MONO_TOP" "$MONO_DIR" 2>&1)"; then
      echo "$out" >>"$LOG"
      fail "Could not clone MarketMind $REF from $MONO_TOP: $(echo "$out" | grep -m1 -E 'fatal|error' || echo "$out" | tail -1)"
    fi
    github_url="$(git -C "$MONO_TOP" remote get-url origin 2>/dev/null || true)"
    [ -n "$github_url" ] && git_user -C "$MONO_DIR" remote add upstream "$github_url" 2>/dev/null || true
  fi
  if [ -e "$APP_DIR" ] && [ ! -L "$APP_DIR" ]; then
    [ -z "$(ls -A "$APP_DIR")" ] || fail "$APP_DIR exists and is not part of $MONO_DIR. Move it aside or choose --app-dir."
    rmdir "$APP_DIR"
  fi
  ln -sfn "$MONO_DIR/$MONO_SUB" "$APP_DIR"
  info "$APP_DIR -> $MONO_DIR/$MONO_SUB"
elif ! git_user -C "$APP_DIR" rev-parse --git-dir >/dev/null 2>&1; then
  install -d -o "$MIA_USER" -g "$MIA_USER" "$APP_DIR"
  [ -z "$(ls -A "$APP_DIR")" ] || fail "$APP_DIR exists, is not a git checkout and is not empty. Move it aside or choose --app-dir."
  info "Cloning $REF from $SOURCE"
  git_user clone --quiet --branch "$REF" "$SOURCE" "$APP_DIR" >>"$LOG" 2>&1
  # origin stays the local (Windows) checkout: no GitHub credentials are needed inside WSL.
  github_url="$(git -C "$SOURCE" remote get-url origin 2>/dev/null || true)"
  [ -n "$github_url" ] && git_user -C "$APP_DIR" remote add upstream "$github_url" 2>/dev/null || true
else
  info "Existing checkout kept as-is"
fi
DEPLOYED="$(git_user -C "$APP_DIR" describe --tags --always --dirty 2>/dev/null || git_user -C "$APP_DIR" rev-parse --short HEAD)"
pass "Checkout $APP_DIR @ $DEPLOYED ($(git_user -C "$APP_DIR" rev-parse --abbrev-ref HEAD))"
install -d -o "$MIA_USER" -g "$MIA_USER" "$APP_DIR/orchestrator/data" "$APP_DIR/trade_tracker/data" "$APP_DIR/server/candles" "$APP_DIR/logs"

# ── 6. Python environment (deterministic lock) ───────────────────────────────
STEP="Python environment"
LOCK="$APP_DIR/requirements/runtime.lock.txt"
[ -f "$LOCK" ] || fail "Missing $LOCK"
[ -x "$APP_DIR/.venv/bin/python" ] || as_user "$PY" -m venv "$APP_DIR/.venv"
lock_hash="$(sha256sum "$LOCK" | cut -d' ' -f1)"
if [ "$(cat "$APP_DIR/.venv/.lock-hash" 2>/dev/null || true)" != "$lock_hash" ]; then
  info "Installing Python dependencies from requirements/runtime.lock.txt"
  as_user "$APP_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$LOCK" >>"$LOG" 2>&1
  echo "$lock_hash" | as_user tee "$APP_DIR/.venv/.lock-hash" >/dev/null
fi
as_user env PYTHONPATH="$APP_DIR:$APP_DIR/server" "$APP_DIR/.venv/bin/python" -c \
  "import fastapi, uvicorn, httpx, pandas, kiteconnect, PIL; import orchestrator.config, trade_tracker.api" >>"$LOG" 2>&1 \
  || fail "Python import check failed (see $LOG)."
pass "Python $("$APP_DIR/.venv/bin/python" -V | cut -d' ' -f2) venv with locked dependencies"
# R-084 signal engine packages: best effort and NEVER fatal (the helper always exits 0 and is also guarded by `||`),
# installed outside runtime.lock.txt but constrained by it, so a failure can neither fail nor roll back an Update.
bash "$APP_DIR/scripts/install-signal-engine-optional.sh" "$APP_DIR" "$MIA_USER" "$LOG" || warn "Signal engine optional packages step failed (ignored; the engine reports DISABLED)."

# ── 7. GPU + Ollama (local AI only) ──────────────────────────────────────────
STEP="GPU / Ollama"
VRAM_MB=0
# WSL exposes the Windows driver's nvidia-smi here; it is not always on root's PATH.
NVSMI="$(command -v nvidia-smi || echo /usr/lib/wsl/lib/nvidia-smi)"
if [ -x "$NVSMI" ] && "$NVSMI" >/dev/null 2>&1; then
  GPU="$("$NVSMI" --query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits | head -1)"
  VRAM_MB="$(echo "$GPU" | awk -F', ' '{print int($3)}')"
  pass "GPU: $(echo "$GPU" | awk -F', ' '{print $1" (driver "$2", "$3" MiB)"}')"
else
  warn "No NVIDIA GPU visible in WSL. AI explanations will run on CPU (slow). Install the latest Windows NVIDIA driver; do not install a Linux driver inside WSL."
fi
# The local AI runtime (Ollama + models) is installed by the MarketMind suite installer for AIAD;
# MIA itself runs no models (AI goes through AIAD). --skip-ollama/--skip-models are accepted and ignored.

# ── 9. Client production build ───────────────────────────────────────────────
STEP="client build"
CLIENT="$APP_DIR/web"
lock_hash="$(sha256sum "$CLIENT/package-lock.json" | cut -d' ' -f1)"
cd "$CLIENT"
if [ ! -d node_modules ] || [ "$(cat node_modules/.lock-hash 2>/dev/null || true)" != "$lock_hash" ]; then
  info "npm ci (package-lock.json)"
  as_user env PATH="/usr/bin:$PATH" "$NPM_BIN" ci --no-audit --no-fund --loglevel=error >>"$LOG" 2>&1
  echo "$lock_hash" | as_user tee node_modules/.lock-hash >/dev/null
fi
built="$(cat .next/.mia-commit 2>/dev/null || true)"
head_commit="$(git_user -C "$APP_DIR" rev-parse HEAD)"
if [ "$built" != "$head_commit" ]; then
  info "Building Next.js production bundle"
  # The live build's generated route types would reference pages removed in this release.
  rm -rf .next-new .next/types
  as_user env PATH="/usr/bin:$PATH" NEXT_TELEMETRY_DISABLED=1 NEXT_DIST_DIR=.next-new "$NODE_BIN" node_modules/next/dist/bin/next build >>"$LOG" 2>&1
  [ -f "$CLIENT/.next-new/BUILD_ID" ] || fail "Client build produced no BUILD_ID (see $LOG)."
  echo "$head_commit" | as_user tee "$CLIENT/.next-new/.mia-commit" >/dev/null
  rm -rf "$CLIENT/.next-prev"; [ -d "$CLIENT/.next" ] && mv "$CLIENT/.next" "$CLIENT/.next-prev"
  mv "$CLIENT/.next-new" "$CLIENT/.next"
fi
pass "Client production build ($(cat "$CLIENT/.next/BUILD_ID"))"

# T-1162/T-1178/T-1204 (21-22 Oct 2026): the WSL systemd runtime tier is retired; the services run in Docker
# (deploy/docker/compose.yaml) and the batch schedule lives only in config/batches.yaml (the jobs container).
# ── 10. Done ─────────────────────────────────────────────────────────────────
# --no-start is accepted for older callers; nothing is started here (the runtime is Docker: scripts/mm.ps1 deploy).
pass "WSL test and tool environment ready at $APP_DIR (services run in Docker)"
