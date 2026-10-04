#!/usr/bin/env bash
# start-mia.sh — start the full MIA stack (run inside WSL2 Ubuntu)
#
# Usage:
#   bash start-mia.sh          # start all services via systemd
#   bash start-mia.sh stop     # stop all services
#   bash start-mia.sh status   # show status
#   bash start-mia.sh logs     # tail all service logs (colour-coded by service)
#   bash start-mia.sh restart  # restart all services

set -euo pipefail

CMD="${1:-start}"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; CYAN='\033[0;36m'
MAGENTA='\033[0;35m'; BLUE='\033[0;34m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[OK]${NC}  $*"; }
warn() { echo -e "${YELLOW}[!!]${NC}  $*"; }
fail() { echo -e "${RED}[XX]${NC}  $*"; exit 1; }

# Verify systemd
if ! systemctl --version &>/dev/null; then
    fail "systemd not running. Ensure systemd=true in ~/.wslconfig and restart WSL."
fi

# Colour-coded live log stream: each service gets its own colour prefix
stream_logs() {
    # Uses journalctl short format then sed to add a coloured [SERVICE] prefix
    journalctl -f -o short-iso \
        -u mia-athena -u mia-orchestrator -u mia-tracker -u mia-client -u mia-insight \
        --no-hostname 2>/dev/null | \
    sed --unbuffered \
        -e "s/ mia-athena\[/ ${CYAN}[ATHENA :8000]${NC} /" \
        -e "s/ mia-orchestrator\[/ ${GREEN}[ORCH   :8001]${NC} /" \
        -e "s/ mia-tracker\[/ ${BLUE}[TRACKER:8002]${NC} /" \
        -e "s/ mia-client\[/ ${MAGENTA}[CLIENT :3000]${NC} /" \
        -e "s/ mia-insight\[/ ${YELLOW}[INSIGHT:4173]${NC} /"
}

case "$CMD" in
    start)
        echo ""
        echo "Starting Market Inteli Assist..."
        sudo systemctl start mia.target
        sleep 3
        bash "$0" status
        echo ""
        ok "Dashboard: http://localhost:3000"
        ok "Orchestrator: http://localhost:8001"
        ok "Health: http://localhost:8001/health"
        echo ""
        echo "Streaming logs — colour-coded by service (Ctrl-C to detach, services keep running)..."
        echo "  ${CYAN}[ATHENA]${NC}  ${GREEN}[ORCH]${NC}  ${BLUE}[TRACKER]${NC}  ${MAGENTA}[CLIENT]${NC}  ${YELLOW}[INSIGHT]${NC}"
        echo ""
        stream_logs
        ;;

    stop)
        echo "Stopping Market Inteli Assist..."
        sudo systemctl stop mia.target
        ok "Stack stopped."
        ;;

    restart)
        echo "Restarting Market Inteli Assist..."
        sudo systemctl restart mia.target
        sleep 3
        bash "$0" status
        ;;

    status)
        echo ""
        echo "=== Service Status ==="
        systemctl status mia-athena mia-orchestrator mia-tracker mia-client mia-insight \
            --no-pager -l 2>/dev/null | \
            grep -E 'mia-|Active:|Main PID' | sed 's/^/  /'
        echo ""
        echo "=== Health Check ==="
        curl -s http://127.0.0.1:8001/health 2>/dev/null | python3 -m json.tool 2>/dev/null \
            || warn "Orchestrator not responding yet."
        echo ""
        ;;

    logs)
        echo "Tailing all MIA service logs — colour-coded (Ctrl-C to stop)..."
        echo ""
        stream_logs
        ;;

    logs-athena)    journalctl -f -u mia-athena ;;
    logs-orch)      journalctl -f -u mia-orchestrator ;;
    logs-tracker)   journalctl -f -u mia-tracker ;;
    logs-client)    journalctl -f -u mia-client ;;
    logs-insight)   journalctl -f -u mia-insight ;;

    *)
        echo "Usage: bash start-mia.sh [start|stop|restart|status|logs]"
        echo "       bash start-mia.sh [logs-athena|logs-orch|logs-tracker|logs-client|logs-insight]"
        exit 1
        ;;
esac
