#!/usr/bin/env bash
# T-231 / R-075: home Wi-Fi (phone) access to MIA behind a login. Run as root inside WSL; normally called by
# Enable-Phone-Access.cmd / Disable-Phone-Access.cmd on Windows.
#
#   web-access.sh set-passcode            passcode on stdin (first line); stores only a salted scrypt hash
#   web-access.sh enable <LAN-IPv4>       allow that host, start the LAN gateway (127.0.0.1:3001), restart mia-client
#   web-access.sh disable                 switch access off, stop the gateway, restart mia-client
#   web-access.sh add-hosts <h>...        T-304: add Tailscale hosts (100.64.0.0/10 or *.ts.net), keep the LAN host
#   web-access.sh remove-hosts <h>...     T-304: remove only those hosts; access goes off when none are left
#   web-access.sh status                  on/off, allowed host, passcode set (never prints secrets)
#   web-access.sh enable <LAN-IPv4> --bind <WSL-IPv4>
#                                         T-380 fallback: the gateway also listens on the WSL VM address (private
#                                         172.16/12 NAT address, only this PC reaches it) when Windows cannot reach
#                                         WSL's 127.0.0.1 (localhost forwarding off/broken)
#   web-access.sh enable <LAN-IPv4> --bind <LAN-IPv4> --bind-port 3010
#                                         T-380 WSL mirrored networking: WSL shares the Windows LAN address, so the
#                                         gateway listens on <LAN IP>:3010 itself (no Windows port proxy; :3000 is
#                                         shared with WSL's Next.js under mirrored networking, so it is never reused)
#   web-access.sh selftest               T-380: gateway unit state + HTTP code from 127.0.0.1:3001 (read-only)
#   web-access.sh lan-host                T-380: the stored LAN host (DHCP change detection)
#   web-access.sh traffic-peak            T-380: highest requests/minute through the gateway in the last hour
#
# Files: /etc/mia/web-access.json (passcode hash, owner $MIA_USER, 0600)
#        /etc/mia/web-access.env  (MIA_WEB_ACCESS, MIA_WEB_ALLOWED_HOSTS, MIA_WEB_SESSION_SECRET,
#                                  MIA_WEB_SESSION_HOURS; root, 0600, read by systemd for mia-client)
#        /etc/mia/lan-gateway.env (MIA_LAN_GATEWAY_BIND, MIA_WEB_RATE_ALERT_PER_MIN, MIA_WEB_MAX_SESSIONS; no secrets;
#                                  read by systemd for mia-lan-gateway)
# Rule: nothing ever binds 0.0.0.0 or a public address (the bind address must be RFC 1918).
# Every service keeps listening on 127.0.0.1 only.
set -euo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH

CONF="${MIA_CONF:-/etc/mia/mia.conf}"
APP_DIR=""; MIA_USER="mia"
# shellcheck disable=SC1090
[ -f "$CONF" ] && . "$CONF"
APP_DIR="${APP_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
ETC="${MIA_ETC:-/etc/mia}"
HASH_FILE="$ETC/web-access.json"
ENV_FILE="$ETC/web-access.env"
GW_ENV_FILE="$ETC/lan-gateway.env"
SYSTEMD_DIR="${MIA_SYSTEMD_DIR:-/etc/systemd/system}"
NODE_BIN="${NODE_BIN:-/usr/bin/node}"
CLIENT_DIR="$APP_DIR/athena/app/client"

die() { echo "[FAILED] $*" >&2; exit 1; }
ok() { echo "[OK] $*"; }
need_root() { [ "$(id -u)" -eq 0 ] || die "run as root (wsl -u root)"; }
# Test hook (tests/ops/test_lan_access.py only): MIA_WEB_ACCESS_TEST=1 runs against MIA_ETC/MIA_SYSTEMD_DIR temp
# dirs with systemctl/chown/curl replaced by no-ops. It changes nothing on a real system.
if [ "${MIA_WEB_ACCESS_TEST:-}" = 1 ]; then
  need_root() { :; }
  systemctl() { echo "systemctl $*" >> "$ETC/.systemctl.log"; [ "${1:-}" = is-active ] && echo inactive; return 0; }
  chown() { :; }
  wait_client_override=1
fi

# Private IPv4 (RFC 1918) only: the home Wi-Fi, never a public address.
valid_lan_ipv4() {
  local ip="$1" a b c d
  [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  a=${BASH_REMATCH[1]}; b=${BASH_REMATCH[2]}; c=${BASH_REMATCH[3]}; d=${BASH_REMATCH[4]}
  for o in "$a" "$b" "$c" "$d"; do [ "$o" -le 255 ] || return 1; done
  [ "$a" -eq 10 ] || { [ "$a" -eq 172 ] && [ "$b" -ge 16 ] && [ "$b" -le 31 ]; } || { [ "$a" -eq 192 ] && [ "$b" -eq 168 ]; }
}

# T-304: Tailscale hosts only: CGNAT range 100.64.0.0/10 or a MagicDNS *.ts.net name. Never a public address.
valid_tailnet_host() {
  local h="$1"
  if [[ "$h" =~ ^100\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]]; then
    local b=${BASH_REMATCH[1]}
    [ "$b" -ge 64 ] && [ "$b" -le 127 ] && [ "${BASH_REMATCH[2]}" -le 255 ] && [ "${BASH_REMATCH[3]}" -le 255 ]
    return
  fi
  [[ "$h" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*\.ts\.net$ ]]
}

env_value() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | tail -1 || true; }
new_secret() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

write_env() {   # access(on|off) hosts secret
  local hours; hours="$(env_value MIA_WEB_SESSION_HOURS)"; [[ "$hours" =~ ^[0-9]+$ ]] || hours=12
  [ -d "$ETC" ] || install -d -m 0751 "$ETC"
  local tmp; tmp="$(mktemp "$ETC/.web-access.env.XXXXXX")"
  chmod 0600 "$tmp"
  printf '# T-231 home Wi-Fi access (written by web-access.sh; do not share)\nMIA_WEB_ACCESS=%s\nMIA_WEB_ALLOWED_HOSTS=%s\nMIA_WEB_SESSION_SECRET=%s\nMIA_WEB_SESSION_HOURS=%s\n' \
    "$1" "$2" "$3" "$hours" > "$tmp"
  chown root:root "$tmp"; mv -f "$tmp" "$ENV_FILE"
}

install_units() {
  install -d "$SYSTEMD_DIR/mia-client.service.d"
  printf '[Service]\n# T-231: home Wi-Fi access settings (web-access.sh)\nEnvironmentFile=-%s\n' "$ENV_FILE" \
    > "$SYSTEMD_DIR/mia-client.service.d/web-access.conf"
  sed -e "s#@APP_DIR@#$APP_DIR#g" -e "s#@USER@#$MIA_USER#g" -e "s#@NODE@#$NODE_BIN#g" \
    "$APP_DIR/deploy/systemd/mia-lan-gateway.service.in" > "$SYSTEMD_DIR/mia-lan-gateway.service.tmp"
  mv -f "$SYSTEMD_DIR/mia-lan-gateway.service.tmp" "$SYSTEMD_DIR/mia-lan-gateway.service"
  install -d "$SYSTEMD_DIR/mia-lan-gateway.service.d"
  printf '[Service]\n# T-380: optional WSL VM bind address and traffic limits (no secrets)\nEnvironmentFile=-%s\n' "$GW_ENV_FILE" \
    >"$SYSTEMD_DIR/mia-lan-gateway.service.d/lan.conf"
  systemctl daemon-reload
}

wait_client() {
  local i
  [ "${wait_client_override:-0}" = 1 ] && return 0
  for i in $(seq 1 40); do
    [ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:3000/login 2>/dev/null || echo 000)" = 200 ] && return 0
    sleep 3
  done
  return 1
}

set_passcode() {
  need_root
  [ -f "$CLIENT_DIR/scripts/web-access-passcode.mjs" ] || die "this MIA version has no phone access yet: run Update MarketMind first"
  local tmp; tmp="$(mktemp "$ETC/.web-access.json.XXXXXX")"
  chmod 0600 "$tmp"
  # The passcode stays on stdin; only the hash record reaches the file.
  if ! (cd "$CLIENT_DIR" && "$NODE_BIN" scripts/web-access-passcode.mjs) > "$tmp"; then rm -f "$tmp"; die "passcode not stored"; fi
  chown "$MIA_USER:$MIA_USER" "$tmp"; mv -f "$tmp" "$HASH_FILE"
  # A new passcode ends every existing session: rotate the signing key, keep the other settings.
  local access; access="$(env_value MIA_WEB_ACCESS)"; [ "$access" = on ] || access=off
  write_env "$access" "$(env_value MIA_WEB_ALLOWED_HOSTS)" "$(new_secret)"
  if [ "$access" = on ] && systemctl is-active --quiet mia-client.service; then
    systemctl restart mia-client.service; wait_client || die "mia-client did not come back on :3000"
  fi
  ok "passcode stored as a salted scrypt hash in $HASH_FILE (owner $MIA_USER, 0600); existing sessions ended"
}

gw_env_value() { [ -f "$GW_ENV_FILE" ] && sed -n "s/^$1=//p" "$GW_ENV_FILE" | tail -1 || true; }

write_gw_env() {   # bind-address (may be empty) [bind-port: 3010 under mirrored networking, empty = gateway port]
  local rate max; rate="$(gw_env_value MIA_WEB_RATE_ALERT_PER_MIN)"; [[ "$rate" =~ ^[0-9]+$ ]] || rate=300
  max="$(gw_env_value MIA_WEB_MAX_SESSIONS)"; [[ "$max" =~ ^[0-9]+$ ]] || max=5
  [ -d "$ETC" ] || install -d -m 0751 "$ETC"
  local tmp; tmp="$(mktemp "$ETC/.lan-gateway.env.XXXXXX")"
  chmod 0644 "$tmp"
  printf '# T-380 LAN gateway settings (written by web-access.sh; no secrets)\nMIA_LAN_GATEWAY_BIND=%s\nMIA_LAN_GATEWAY_BIND_PORT=%s\nMIA_WEB_RATE_ALERT_PER_MIN=%s\nMIA_WEB_MAX_SESSIONS=%s\n' \
    "$1" "${2:-}" "$rate" "$max" > "$tmp"
  chown root:root "$tmp"; mv -f "$tmp" "$GW_ENV_FILE"
}

enable_access() {
  need_root
  local host="${1:-}" bind="" bport=""
  if [ "${2:-}" = --bind ]; then
    bind="${3:-}"
    # Never 0.0.0.0 or a public address: the WSL VM address (NAT) or the shared LAN address (mirrored) is private.
    valid_lan_ipv4 "$bind" || die "'$bind' is not a private address; refusing to bind the gateway to it"
    if [ "${4:-}" = --bind-port ]; then
      bport="${5:-}"
      case "$bport" in 3010|3001) ;; *) die "--bind-port must be 3010 or 3001" ;; esac
      # T-380 mirrored networking only: the gateway itself takes the phone's port on the shared LAN address.
      [ "$bport" != 3010 ] || [ "$bind" = "$host" ] || die "--bind-port 3010 needs --bind equal to the LAN host (mirrored networking)"
    fi
  fi
  valid_lan_ipv4 "$host" || die "'$host' is not a private home-network IPv4 address (10.x, 172.16-31.x, 192.168.x)"
  [ -s "$HASH_FILE" ] || die "no passcode set: run set-passcode first"
  [ -f "$APP_DIR/deploy/systemd/mia-lan-gateway.service.in" ] || die "this MIA version has no phone access yet: run Update MarketMind first"
  local secret; secret="$(env_value MIA_WEB_SESSION_SECRET)"; [ "${#secret}" -ge 32 ] || secret="$(new_secret)"
  write_env on "$host" "$secret"
  write_gw_env "$bind" "$bport"
  install_units
  systemctl enable --now mia-lan-gateway.service >/dev/null 2>&1 || die "mia-lan-gateway did not start (journalctl -u mia-lan-gateway)"
  systemctl restart mia-lan-gateway.service
  systemctl restart mia-client.service
  wait_client || die "mia-client did not come back on :3000 (journalctl -u mia-client)"
  local pub=3000; [ "$bport" = 3010 ] && pub=3010
  ok "LAN access on for http://$host:$pub (gateway 127.0.0.1:3001${bind:+ and $bind:${bport:-3001}}, login required, read-only)"
}

add_hosts() {
  need_root
  [ $# -gt 0 ] || die "no host given"
  local h; for h in "$@"; do valid_tailnet_host "$h" || die "'$h' is not a Tailscale address (100.64.0.0/10) or *.ts.net name"; done
  [ -s "$HASH_FILE" ] || die "no passcode set: run set-passcode first"
  [ -f "$APP_DIR/deploy/systemd/mia-lan-gateway.service.in" ] || die "this MIA version has no phone access yet: run Update MarketMind first"
  local hosts; hosts="$(env_value MIA_WEB_ALLOWED_HOSTS)"
  for h in "$@"; do case ",$hosts," in *",$h,"*) ;; *) hosts="${hosts:+$hosts,}$h" ;; esac; done
  local secret; secret="$(env_value MIA_WEB_SESSION_SECRET)"; [ "${#secret}" -ge 32 ] || secret="$(new_secret)"
  write_env on "$hosts" "$secret"
  install_units
  systemctl enable --now mia-lan-gateway.service >/dev/null 2>&1 || die "mia-lan-gateway did not start (journalctl -u mia-lan-gateway)"
  systemctl restart mia-lan-gateway.service
  systemctl restart mia-client.service
  wait_client || die "mia-client did not come back on :3000 (journalctl -u mia-client)"
  ok "remote hosts allowed: $hosts (gateway 127.0.0.1:3001, login required)"
}

remove_hosts() {
  need_root
  local cur new="" h x keep; cur="$(env_value MIA_WEB_ALLOWED_HOSTS)"
  for h in ${cur//,/ }; do
    keep=1; for x in "$@"; do [ "$h" = "$x" ] && keep=0; done
    [ "$keep" = 1 ] && new="${new:+$new,}$h"
  done
  if [ -z "$new" ]; then disable_access; return; fi
  local secret; secret="$(env_value MIA_WEB_SESSION_SECRET)"; [ "${#secret}" -ge 32 ] || secret="$(new_secret)"
  write_env on "$new" "$secret"
  systemctl restart mia-client.service
  wait_client || die "mia-client did not come back on :3000 (journalctl -u mia-client)"
  ok "remote hosts removed; still allowed: $new"
}

disable_access() {
  need_root
  local secret; secret="$(env_value MIA_WEB_SESSION_SECRET)"; [ "${#secret}" -ge 32 ] || secret="$(new_secret)"
  write_env off "" "$secret"
  write_gw_env "" ""
  systemctl disable --now mia-lan-gateway.service >/dev/null 2>&1 || true
  if [ -f "$SYSTEMD_DIR/mia-client.service.d/web-access.conf" ]; then
    systemctl restart mia-client.service
    wait_client || die "mia-client did not come back on :3000 (journalctl -u mia-client)"
  fi
  ok "LAN access off (passcode hash kept; Enable LAN Access switches it on again)"
}

selftest() {   # read-only; one line per layer
  echo "gateway-unit: $(systemctl is-active mia-lan-gateway.service 2>/dev/null || true)"
  local g c
  g="$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:3001/login 2>/dev/null || true)"
  c="$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:3000/login 2>/dev/null || true)"
  echo "gateway-http: ${g:-000}"
  echo "client-http:  ${c:-000}"
  local b bp
  b="$(gw_env_value MIA_LAN_GATEWAY_BIND)"; bp="$(gw_env_value MIA_LAN_GATEWAY_BIND_PORT)"
  echo "gateway-bind: $b"
  echo "gateway-bind-port: ${bp:-3001}"
  if [ -n "$b" ] && valid_lan_ipv4 "$b"; then
    echo "gateway-lan-http: $(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://$b:${bp:-3001}/login" 2>/dev/null || true)"
  fi
  echo "wsl-address:  $(hostname -I 2>/dev/null | awk '{print $1}')"
  echo "wsl-addresses: $(hostname -I 2>/dev/null | xargs || true)"
}

traffic_peak() {   # highest total in the last hour from the gateway's per-minute lines (journald)
  local peak warn
  peak="$(journalctl -u mia-lan-gateway.service --since '-1h' -o cat 2>/dev/null \
    | sed -n 's/.*"event":"mia-lan-gateway-traffic".*"total":\([0-9]*\).*/\1/p' | sort -n | tail -1)"
  warn="$(journalctl -u mia-lan-gateway.service --since '-1h' -o cat 2>/dev/null | grep -c '"level":"WARNING"' || true)"
  echo "peak-per-minute: ${peak:-0}"
  echo "warnings: ${warn:-0}"
}

status() {
  echo "access:   $( [ "$(env_value MIA_WEB_ACCESS)" = on ] && echo on || echo off )"
  echo "hosts:    $(env_value MIA_WEB_ALLOWED_HOSTS)"
  echo "passcode: $( [ -s "$HASH_FILE" ] && echo set || echo 'not set' )"
  echo "gateway:  $(systemctl is-active mia-lan-gateway.service 2>/dev/null || true)"
}

case "${1:-}" in
  set-passcode) set_passcode ;;
  enable) shift; enable_access "$@" ;;
  disable) disable_access ;;
  add-hosts) shift; add_hosts "$@" ;;
  remove-hosts) shift; remove_hosts "$@" ;;
  is-tailnet-host) valid_tailnet_host "${2:-}" ;;   # used by the tests
  status) status ;;
  selftest) selftest ;;
  lan-host) env_value MIA_WEB_ALLOWED_HOSTS | tr ',' '\n' | grep -E '^(10|172|192)\.' | head -1 || true ;;
  traffic-peak) traffic_peak ;;
  is-bind-ok) valid_lan_ipv4 "${2:-}" ;;   # used by the tests
  is-lan-ipv4) valid_lan_ipv4 "${2:-}" ;;   # used by the tests
  *) sed -n '2,28p' "$0"; exit 2 ;;
esac
