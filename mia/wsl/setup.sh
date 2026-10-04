#!/usr/bin/env bash
# Market Inteli Assist — WSL2 setup script
# Run once inside Ubuntu WSL2 to install dependencies, create the service user,
# set up all systemd units, and configure Caddy as the reverse proxy.
#
# Usage (run as your normal WSL user, not root):
#   bash wsl/setup.sh
#
# After this script completes:
#   sudo systemctl start mia.target        # start everything
#   sudo systemctl enable mia.target       # auto-start on WSL boot
#   journalctl -f -u 'mia-*'              # unified log tail
#   curl http://localhost                  # health check via Caddy

set -euo pipefail

REPO_WIN="D:/Projects/Market Inteli Assist"
REPO_WSL="/mnt/d/Projects/Market Inteli Assist"
MIA_USER="$USER"                          # run as current user (no extra user needed)
VENV_DIR="/opt/mia-venv"                  # WSL native fs — /mnt/d/ can't hold a venv (no symlinks)
NODE_PORT=3000
CADDY_PORT=80

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
info()  { echo -e "${GREEN}[setup]${NC} $*"; }
warn()  { echo -e "${YELLOW}[warn]${NC}  $*"; }
fail()  { echo -e "${RED}[fail]${NC}  $*"; exit 1; }

# ── 0. Pre-flight checks ─────────────────────────────────────────────────────

info "Checking systemd..."
if ! systemctl --version &>/dev/null; then
    fail "systemd not running. Add 'systemd=true' to %USERPROFILE%\\.wslconfig and restart WSL."
fi

info "Checking repo mount..."
[[ -d "$REPO_WSL" ]] || fail "Repo not found at $REPO_WSL. Ensure D: drive is mounted."

# ── 1. System packages ───────────────────────────────────────────────────────

info "Installing system packages (base)..."
sudo apt-get update -qq
sudo apt-get install -y -qq \
    python3 python3-pip python3-venv \
    curl wget git \
    debian-keyring debian-archive-keyring apt-transport-https

# Install Node.js 20 LTS via NodeSource (Ubuntu 22.04 default apt ships Node 12 which is too old)
if ! node --version 2>/dev/null | grep -qE '^v(1[89]|[2-9][0-9])\.'; then
    info "Installing Node.js 20 LTS via NodeSource..."
    curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
    # Remove old Node 12 packages that conflict with the NodeSource deb
    sudo apt-get remove -y nodejs libnode-dev libnode72 2>/dev/null || true
    sudo apt-get autoremove -y 2>/dev/null || true
    sudo apt-get install -y nodejs
    info "Node.js $(node --version) installed."
else
    info "Node.js $(node --version) already installed."
fi

# Install Caddy
if ! command -v caddy &>/dev/null; then
    info "Installing Caddy..."
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
        | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
        | sudo tee /etc/apt/sources.list.d/caddy-stable.list
    sudo apt-get update -qq
    sudo apt-get install -y -qq caddy
fi

# ── 2. Python virtual environment ────────────────────────────────────────────

info "Creating Python venv at $VENV_DIR (WSL native filesystem)..."
sudo python3 -m venv "$VENV_DIR"

info "Installing orchestrator dependencies..."
sudo "$VENV_DIR/bin/pip" install --quiet --upgrade pip
sudo "$VENV_DIR/bin/pip" install --quiet -r "$REPO_WSL/orchestrator/requirements.txt"
sudo "$VENV_DIR/bin/pip" install --quiet tzdata  # needed for zoneinfo on Ubuntu (no system tzdata)

info "Installing Athena API dependencies..."
sudo "$VENV_DIR/bin/pip" install --quiet -r "$REPO_WSL/athena/app/ai/requirements.txt" 2>/dev/null \
    || warn "Athena requirements.txt not found; skipping."

info "Installing Trade Tracker dependencies..."
if [[ -f "$REPO_WSL/trade_tracker/requirements.txt" ]]; then
    sudo "$VENV_DIR/bin/pip" install --quiet -r "$REPO_WSL/trade_tracker/requirements.txt"
else
    warn "Trade Tracker requirements.txt not found; skipping."
fi

# ── 3. Next.js production build ──────────────────────────────────────────────
# Build in WSL native filesystem — /mnt/d/ (NTFS) blocks chmod during npm ci.
# We copy the client dir to ~, build there, then copy .next back.

info "Copying client to WSL native fs for build..."
BUILD_DIR="$HOME/mia-client-build"
rm -rf "$BUILD_DIR"
cp -r "$REPO_WSL/athena/app/client" "$BUILD_DIR"

info "Installing Next.js dependencies..."
pushd "$BUILD_DIR" >/dev/null
npm ci --silent 2>/dev/null || npm install --silent
info "Building Next.js in production mode..."
npm run build
popd >/dev/null

info "Symlinking build dir to /root/mia-client-build for systemd unit..."
sudo cp -r "$BUILD_DIR" /root/mia-client-build 2>/dev/null || true
# .next is already inside /root/mia-client-build; also copy back to repo for reference
cp -r "$BUILD_DIR/.next" "$REPO_WSL/athena/app/client/.next" 2>/dev/null || true

# ── 4. Caddy configuration ───────────────────────────────────────────────────

info "Writing Caddy config..."
sudo mkdir -p /etc/caddy
sudo cp "$REPO_WSL/wsl/Caddyfile" /etc/caddy/Caddyfile

# ── 5. Systemd unit files ─────────────────────────────────────────────────────

UNIT_DIR=/etc/systemd/system
UNITS=(
    mia-athena.service
    mia-orchestrator.service
    mia-tracker.service
    mia-notifier.service
    mia-client.service
    mia-insight.service
    mia.target
)

info "Installing systemd unit files..."
for unit in "${UNITS[@]}"; do
    sudo cp "$REPO_WSL/wsl/units/$unit" "$UNIT_DIR/$unit"
done

# ── 6. Environment files ──────────────────────────────────────────────────────

sudo mkdir -p /etc/mia

# Orchestrator env — copied to /etc/mia/orchestrator.env for the systemd unit.
# IMPORTANT: the systemd service reads /etc/mia/orchestrator.env, NOT the project .env.
# Any later change to orchestrator/.env (e.g. a new INSIGHT_API_BASE_URL) requires
# re-running this block or running manually:
#   sudo cp "$REPO_WSL/orchestrator/.env" /etc/mia/orchestrator.env
#   sudo systemctl restart mia-orchestrator
ORCH_ENV="$REPO_WSL/orchestrator/.env"
if [[ -f "$ORCH_ENV" ]]; then
    sudo cp "$ORCH_ENV" /etc/mia/orchestrator.env
    info "Orchestrator env copied from $ORCH_ENV"
else
    warn "No orchestrator/.env found. Copy and fill orchestrator/.env.example:"
    warn "  cp '$REPO_WSL/orchestrator/.env.example' '$REPO_WSL/orchestrator/.env'"
    warn "  then re-run this script."
fi

# Athena env — credentials must stay in the original location
ATHENA_ENV="$REPO_WSL/athena/app/ai/.env.local"
if [[ -f "$ATHENA_ENV" ]]; then
    sudo cp "$ATHENA_ENV" /etc/mia/athena.env
    sudo chmod 600 /etc/mia/athena.env
    info "Athena env copied (credentials protected, chmod 600)."
else
    warn "Athena .env.local not found. Copy it manually to /etc/mia/athena.env before starting."
fi

# ── 7. Reload and verify ──────────────────────────────────────────────────────

info "Reloading systemd..."
sudo systemctl daemon-reload

info ""
info "Setup complete! Next steps:"
echo ""
echo "  1. Start the stack:"
echo "       sudo systemctl start mia.target"
echo ""
echo "  2. Enable auto-start on WSL boot:"
echo "       sudo systemctl enable mia.target"
echo ""
echo "  3. Check status:"
echo "       systemctl status 'mia-*'"
echo ""
echo "  4. Tail logs:"
echo "       journalctl -f -u 'mia-*'"
echo ""
echo "  5. From Windows, run setup-network-access.ps1 (as Administrator)"
echo "     to enable LAN and Tailscale access."
echo ""
echo "  Local URL:   http://localhost       (from this machine)"
echo "  LAN URL:     http://<YOUR_LAN_IP>   (after running setup-network-access.ps1)"
echo ""
