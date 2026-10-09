#!/usr/bin/env bash
# Market Inteli Assist operator command (installed as /usr/local/bin/mia by bootstrap-wsl.sh).
#   mia status | start | stop | restart | logs [service] | health [--wait SECONDS]
#   mia doctor | version | update <branch-or-tag>
# Never prints secret values.
set -uo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH

CONF=/etc/mia/mia.conf
APP_DIR=""; MIA_USER="mia"; REF="develop"
# shellcheck disable=SC1090
[ -f "$CONF" ] && . "$CONF"
APP_DIR="${APP_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
UNITS=(mia-athena mia-orchestrator mia-tracker mia-client)
systemctl list-unit-files mia-insight.service >/dev/null 2>&1 && UNITS+=(mia-insight)
systemctl list-unit-files mia-insight-data.service >/dev/null 2>&1 && UNITS+=(mia-insight-data)

G='\033[32m'; Y='\033[33m'; R='\033[31m'; N='\033[0m'
PASSES=0; WARNS=0; FAILS=0
pass() { printf "${G}[PASS]${N} %s\n" "$*"; PASSES=$((PASSES+1)); }
warn() { printf "${Y}[WARN]${N} %s\n" "$*"; WARNS=$((WARNS+1)); }
fail() { printf "${R}[FAIL]${N} %s\n" "$*"; FAILS=$((FAILS+1)); }
need_root() { [ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo mia $*"; exit 1; }; }
git_app() { git -C "$APP_DIR" "$@"; }

http_code() { curl -s -o /dev/null -m "${2:-5}" -w '%{http_code}' "$1" 2>/dev/null || echo 000; }

health() {
  local wait=0
  [ "${1:-}" = "--wait" ] && wait="${2:-60}"
  local deadline=$(( $(date +%s) + wait )) ok
  local checks=("Athena API|http://127.0.0.1:8000/health" "Orchestrator|http://127.0.0.1:8001/health"
    "Trade tracker|http://127.0.0.1:8002/api/tracker/status" "Web client|http://127.0.0.1:3000/dashboard")
  while :; do
    ok=1
    for check in "${checks[@]}"; do [ "$(http_code "${check#*|}")" = 200 ] || ok=0; done
    [ "$ok" = 1 ] || [ "$(date +%s)" -ge "$deadline" ] && break
    sleep 3
  done
  PASSES=0; FAILS=0; WARNS=0
  for check in "${checks[@]}"; do
    code="$(http_code "${check#*|}")"
    [ "$code" = 200 ] && pass "${check%%|*} (${check#*|})" || fail "${check%%|*} returned HTTP $code"
  done
  platform="$(curl -s -m 5 http://127.0.0.1:8001/health 2>/dev/null | jq -r '.platform // empty' 2>/dev/null)"
  [ -n "$platform" ] && { [ "$platform" = healthy ] && pass "Platform: healthy" || warn "Platform: $platform (see: mia doctor)"; }
  [ "$(http_code http://127.0.0.1:11434/api/version 2)" = 200 ] && pass "Ollama (local AI)" || warn "Ollama not responding: AI explanations unavailable"
  [ "$FAILS" -eq 0 ]
}

doctor() {
  echo "Market Inteli Assist doctor — $APP_DIR"
  [ "$(ps -p 1 -o comm=)" = systemd ] && pass "systemd is PID 1" || fail "systemd not running (set [boot] systemd=true in /etc/wsl.conf)"
  . /etc/os-release; [ "$VERSION_ID" = 22.04 ] && pass "Ubuntu $VERSION_ID" || warn "Ubuntu $VERSION_ID (tested on 22.04)"

  want="$(tr -d 'v \n' < "$APP_DIR/.nvmrc" 2>/dev/null)"; have="$(/usr/bin/node -v 2>/dev/null | sed -E 's/^v([0-9]+).*/\1/')"
  [ -n "$have" ] && [ "$have" = "$want" ] && pass "Node $(/usr/bin/node -v) (/usr/bin, used by services) matches .nvmrc" || fail "System Node ${have:-missing} at /usr/bin, expected $want"

  if [ -x "$APP_DIR/.venv/bin/python" ]; then
    lock="$(sha256sum "$APP_DIR/requirements/runtime.lock.txt" | cut -d' ' -f1)"
    [ "$(cat "$APP_DIR/.venv/.lock-hash" 2>/dev/null)" = "$lock" ] && pass "Python venv matches runtime.lock.txt" || warn "Python venv differs from runtime.lock.txt (re-run bootstrap)"
  else fail "Python venv missing at $APP_DIR/.venv"; fi

  for f in /etc/mia/athena.env /etc/mia/orchestrator.env; do
    if [ -f "$f" ]; then perm="$(stat -c %a "$f")"; [ "$perm" = 600 ] && pass "$f (mode $perm)" || warn "$f mode $perm; expected 600 root:root (D-11; marketmind perms fix)"
    else fail "$f missing"; fi
  done
  creds="$APP_DIR/athena/app/ai/.env.local"
  if [ -f "$creds" ]; then
    [ "$(stat -c %a "$creds")" = 600 ] && pass "Kite credential file mode 600" || warn "Kite credential file mode $(stat -c %a "$creds"); expected 600"
    if [ -r "$creds" ]; then grep -qE '^(ZERODHA|KITE)_API_KEY=.+' "$creds" && pass "Kite API key present (value hidden)" || warn "Kite not connected: Settings -> Connect Zerodha"; else pass "Kite credential file present (run as root to check the key itself)"; fi
  else warn "No Kite credential file yet"; fi
  kite="$(curl -s -m 8 http://127.0.0.1:8000/broker/kite/status 2>/dev/null | jq -r 'if .tokenValid == true then "valid" elif .hasAccessToken == true then "expired" else "missing" end' 2>/dev/null)"
  case "$kite" in valid) pass "Kite session valid" ;; expired) warn "Kite token expired — log in again (Settings) before 09:15 IST" ;; missing) warn "Kite not connected" ;; *) warn "Kite status unavailable (Athena down?)" ;; esac

  for unit in "${UNITS[@]}"; do
    state="$(systemctl is-active "$unit" 2>/dev/null)"; restarts="$(systemctl show "$unit" -p NRestarts --value 2>/dev/null)"
    [ "$state" = active ] && pass "$unit active (restarts: ${restarts:-0})" || fail "$unit is $state (mia logs ${unit#mia-})"
  done
  for port in 3000 8000 8001 8002; do
    ss -ltnH "sport = :$port" | grep -qE '127\.0\.0\.1|\[::1\]' && pass "Port $port listening on loopback only" \
      || { ss -ltnH "sport = :$port" | grep -q . && warn "Port $port listening beyond loopback" || fail "Port $port not listening"; }
  done

  nvsmi="$(command -v nvidia-smi || echo /usr/lib/wsl/lib/nvidia-smi)"
  if [ -x "$nvsmi" ] && "$nvsmi" >/dev/null 2>&1; then pass "GPU: $("$nvsmi" --query-gpu=name,memory.total --format=csv,noheader | head -1)"
  else warn "No GPU visible in WSL (AI runs on CPU)"; fi
  # MIA runs no models: AI features come from AIAD (its API answers 401 without a token, which still proves it is up).
  aiad="$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:8766/v1/intelligence/status 2>/dev/null)"
  if [ "$aiad" = 401 ] || [ "$aiad" = 200 ]; then pass "AIAD reachable (AI features)"
  else warn "AIAD not reachable on 127.0.0.1:8766 (AI features off; market features unaffected)"; fi

  free_gb="$(df -BG --output=avail "$APP_DIR" | tail -1 | tr -dc 0-9)"
  [ "${free_gb:-0}" -ge 5 ] && pass "Disk: ${free_gb} GB free" || warn "Disk: only ${free_gb} GB free"
  [ -f /etc/systemd/journald.conf.d/mia.conf ] && pass "Journal retention capped" || warn "Journal retention not capped"

  if git_app rev-parse HEAD >/dev/null 2>&1; then
    dirty=""; git_app diff --quiet || dirty=" (local changes!)"
    pass "Deployed $(git_app describe --tags --always) on $(git_app rev-parse --abbrev-ref HEAD)$dirty"
  fi
  echo; echo "Summary: $PASSES pass, $WARNS warn, $FAILS fail"
  [ "$FAILS" -eq 0 ]
}

update() {
  need_root update; local ref="${1:-}"; [ -n "$ref" ] || { echo "Usage: sudo mia update <branch-or-tag>"; exit 2; }
  # Generated build output that older commits still tracked (aiad/build, untracked since T-140) is rewritten by
  # every install; discard it so it never blocks a deploy. Real local edits still refuse the update.
  runuser -u "$MIA_USER" -- git -C "$APP_DIR" checkout --quiet -- ':(top)aiad/build' 2>/dev/null || true
  # T-202: the installer chmods scripts; a mode flip is never a local edit.
  runuser -u "$MIA_USER" -- git -C "$APP_DIR" config core.fileMode false
  git_app diff --quiet && git_app diff --cached --quiet || { echo "Refusing: $APP_DIR has local changes:"; git_app status --short --untracked-files=no | head -10; exit 1; }
  local prev; prev="$(git_app rev-parse HEAD)"
  runuser -u "$MIA_USER" -- git -C "$APP_DIR" fetch --quiet --tags origin || { echo "git fetch failed"; exit 1; }
  local target; target="$(git_app rev-parse --verify --quiet "origin/$ref^{commit}" || git_app rev-parse --verify --quiet "$ref^{commit}")" \
    || { echo "Unknown branch or tag: $ref"; exit 1; }
  echo "Deploying $ref ($(git_app rev-parse --short "$target")) over $(git_app rev-parse --short "$prev")"
  runuser -u "$MIA_USER" -- git -C "$APP_DIR" checkout --quiet --detach "$target"
  if bash "$APP_DIR/scripts/bootstrap-wsl.sh" --app-dir "$APP_DIR" --user "$MIA_USER" --ref "$ref" --skip-models; then
    echo "$(date -Is) $prev -> $target ($ref) OK" >> /var/log/mia-deploy.log; echo "Update complete."
  else
    echo "Update failed — rolling back to $(git_app rev-parse --short "$prev")"
    runuser -u "$MIA_USER" -- git -C "$APP_DIR" checkout --quiet --detach "$prev"
    bash "$APP_DIR/scripts/bootstrap-wsl.sh" --app-dir "$APP_DIR" --user "$MIA_USER" --ref "$ref" --skip-models
    echo "$(date -Is) $prev -> $target ($ref) FAILED, rolled back" >> /var/log/mia-deploy.log; exit 1
  fi
}

cmd="${1:-status}"; shift || true
case "$cmd" in
  status)  systemctl --no-pager --lines=0 status "${UNITS[@]}" $(systemctl list-unit-files ollama.service >/dev/null 2>&1 && echo ollama) 2>/dev/null | grep -E "●|Active:" ;;
  start)   need_root start; systemctl start mia.target "${UNITS[@]}" && health --wait 120 ;;
  stop)    need_root stop; systemctl stop mia.target "${UNITS[@]}" ;;
  restart) need_root restart; systemctl restart "${UNITS[@]}" && health --wait 120 ;;
  logs)    if [ -n "${1:-}" ]; then journalctl -u "mia-${1#mia-}" -n 200 -f --no-pager; else journalctl -u 'mia-*' -n 200 -f --no-pager; fi ;;
  health)  health "$@" ;;
  doctor)  doctor ;;
  version) echo "$(git_app describe --tags --always) ($(git_app rev-parse HEAD)) client build $(cat "$APP_DIR/athena/app/client/.next/BUILD_ID" 2>/dev/null || echo none)" ;;
  update)  update "$@" ;;
  *) echo "Usage: mia {status|start|stop|restart|logs [service]|health [--wait N]|doctor|version|update <ref>}"; exit 2 ;;
esac
