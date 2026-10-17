#!/usr/bin/env bash
# MarketMind suite install inside WSL (root). Idempotent; safe to re-run.
#   AIAD -> /opt/aiad (the aiad/ folder of /opt/marketmind, Python 3.11 venv, production web build on :3100)
#   suite units: marketmind.target, AIAD services, watchdog timer; `marketmind` operator command.
# MIA itself is installed by mia/scripts/bootstrap-wsl.sh (bootstrap.ps1 runs both).
set -Eeuo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
AIAD_SOURCE="$SUITE_DIR/aiad"; AIAD_REF="claude/market-intelligence-1"
AIAD_DIR=/opt/aiad; DATA_HOME=/var/lib/aiad; MIA_USER=mia; UPDATE=0; SKIP_MODELS=0
PROVIDERS=""; LOCAL_SHADOW=0; CLOUD_CLI=0
LOG=/var/log/marketmind-install.log
while [ $# -gt 0 ]; do
  case "$1" in
    --aiad-source) AIAD_SOURCE="$2"; shift 2 ;;
    --aiad-ref) AIAD_REF="$2"; shift 2 ;;
    --aiad-dir) AIAD_DIR="$2"; shift 2 ;;
    --user) MIA_USER="$2"; shift 2 ;;
    --update) UPDATE=1; shift ;;
    --skip-models) SKIP_MODELS=1; shift ;;
    --analysis-providers) PROVIDERS="$2"; shift 2 ;;   # e.g. claude,codex,local (opt-in cloud CLIs)
    --local-shadow) LOCAL_SHADOW=1; shift ;;            # local Qwen also answers cloud-answered requests
    --install-cloud-cli) CLOUD_CLI=1; shift ;;          # npm-install Claude Code + Codex CLIs for the service user
    *) echo "Unknown option $1"; exit 2 ;;
  esac
done
exec 3>&1
STEP=init
pass() { printf '\033[32m[PASS]\033[0m %s\n' "$*" | tee -a "$LOG" >&3; }
info() { printf '       %s\n' "$*" | tee -a "$LOG" >&3; }
fail() { printf '\033[31m[FAIL]\033[0m %s\n' "$*" | tee -a "$LOG" >&3; exit 1; }
warn_() { printf '\033[33m[WARN]\033[0m %s\n' "$*" | tee -a "$LOG" >&3; }
trap 'printf "\033[31m[FAIL]\033[0m %s (line %s). Details: %s\n" "$STEP" "$LINENO" "$LOG" | tee -a "$LOG" >&3; exit 1' ERR
as_user() { runuser -u "$MIA_USER" -- env HOME="/var/lib/$MIA_USER" "$@"; }
trust() { git config --system --get-all safe.directory 2>/dev/null | grep -qxF "$1" || git config --system --add safe.directory "$1"; }
# A submodule's .git is a file pointing at the real git dir (e.g. ../.git/modules/aiad); trust that too.
trust_checkout() {
  trust "$1"; trust "$1/.git"
  if [ -f "$1/.git" ]; then local gd; gd="$(sed -n 's/^gitdir: //p' "$1/.git")"
    case "$gd" in /*) ;; *) gd="$(cd "$1" && cd "$gd" && pwd)";; esac; trust "$gd"; fi
}
[ "$(id -u)" -eq 0 ] || fail "Run as root."
echo "=== suite install $(date -Is) aiad=$AIAD_REF ===" >> "$LOG"

STEP="Python 3.11"
if ! command -v python3.11 >/dev/null 2>&1 || ! dpkg -s python3.11-venv >/dev/null 2>&1; then
  info "Installing Python 3.11 (deadsnakes PPA; Ubuntu 22.04 ships 3.10)"
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq software-properties-common >>"$LOG" 2>&1
  add-apt-repository -y ppa:deadsnakes/ppa >>"$LOG" 2>&1
  apt-get update -qq >>"$LOG" 2>&1
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3.11 python3.11-venv >>"$LOG" 2>&1
fi
pass "Python $(python3.11 -V | cut -d' ' -f2)"
id "$MIA_USER" >/dev/null 2>&1 || useradd --system --create-home --home-dir "/var/lib/$MIA_USER" --shell /usr/sbin/nologin "$MIA_USER"

STEP="AIAD checkout"
# Monorepo layout: MIA's bootstrap cloned the suite to /opt/marketmind and linked /opt/mia to its mia/
# folder. AIAD is the aiad/ folder of that same clone (updated together by `mia update`).
MONO_DIR=""
[ -L /opt/mia ] && MONO_DIR="$(dirname "$(readlink -f /opt/mia)")"
if [ -n "$MONO_DIR" ] && [ -d "$MONO_DIR/aiad" ]; then
  trust "$MONO_DIR"; trust "$MONO_DIR/.git"
  if [ -e "$AIAD_DIR" ] && [ ! -L "$AIAD_DIR" ]; then
    fail "$AIAD_DIR is a separate checkout; migrate first: sudo bash $SUITE_DIR/scripts/migrate-to-monorepo.sh"
  fi
  ln -sfn "$MONO_DIR/aiad" "$AIAD_DIR"
elif [ -d "$AIAD_SOURCE/.git" ] || [ -f "$AIAD_SOURCE/.git" ]; then
  trust_checkout "$AIAD_SOURCE"; trust "$AIAD_DIR"
else
  fail "Legacy layout ($AIAD_DIR is a separate clone) but $AIAD_SOURCE is no longer a git repository. Migrate: sudo bash $SUITE_DIR/scripts/migrate-to-monorepo.sh"
fi
if [ -n "$MONO_DIR" ] && [ -L "$AIAD_DIR" ]; then
  :
elif [ ! -d "$AIAD_DIR/.git" ]; then
  install -d -o "$MIA_USER" -g "$MIA_USER" "$AIAD_DIR"
  as_user git clone --quiet --branch "$AIAD_REF" "$AIAD_SOURCE" "$AIAD_DIR" >>"$LOG" 2>&1
elif [ "$UPDATE" -eq 1 ]; then
  as_user git -C "$AIAD_DIR" fetch --quiet origin >>"$LOG" 2>&1
  as_user git -C "$AIAD_DIR" checkout --quiet --detach "origin/$AIAD_REF" >>"$LOG" 2>&1
fi
pass "AIAD $AIAD_DIR @ $(as_user git -C "$AIAD_DIR" rev-parse --short HEAD)"

STEP="AIAD Python environment"
[ -x "$AIAD_DIR/.venv/bin/python" ] || as_user python3.11 -m venv "$AIAD_DIR/.venv"
head="$(as_user git -C "$AIAD_DIR" log -1 --format=%H -- .)"   # last commit touching AIAD only
if [ "$(cat "$AIAD_DIR/.venv/.mm-commit" 2>/dev/null || true)" != "$head" ]; then
  info "pip install AIAD"
  as_user "$AIAD_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check "$AIAD_DIR" >>"$LOG" 2>&1
  echo "$head" | as_user tee "$AIAD_DIR/.venv/.mm-commit" >/dev/null
fi
[ -x "$AIAD_DIR/.venv/bin/ai-router" ] || fail "ai-router missing after install (see $LOG)"
pass "AIAD venv (ai-router)"

STEP="AIAD web build"
cd "$AIAD_DIR/apps/web"
lock="$(sha256sum package-lock.json | cut -d' ' -f1)"
if [ ! -d node_modules ] || [ "$(cat node_modules/.mm-lock 2>/dev/null || true)" != "$lock" ]; then
  info "npm ci (AIAD web)"
  as_user env PATH="/usr/bin:$PATH" /usr/bin/npm ci --no-audit --no-fund --loglevel=error >>"$LOG" 2>&1
  echo "$lock" | as_user tee node_modules/.mm-lock >/dev/null
fi
if [ "$(cat .next/.mm-commit 2>/dev/null || true)" != "$head" ]; then
  info "Building AIAD web (production)"
  rm -rf .next-new
  as_user env PATH="/usr/bin:$PATH" NEXT_TELEMETRY_DISABLED=1 NEXT_DIST_DIR=.next-new /usr/bin/node node_modules/next/dist/bin/next build >>"$LOG" 2>&1 \
    || as_user env PATH="/usr/bin:$PATH" NEXT_TELEMETRY_DISABLED=1 /usr/bin/node node_modules/next/dist/bin/next build >>"$LOG" 2>&1
  if [ -f .next-new/BUILD_ID ]; then rm -rf .next-prev; [ -d .next ] && mv .next .next-prev; mv .next-new .next; fi
  [ -f .next/BUILD_ID ] || fail "AIAD web build failed (see $LOG)"
  echo "$head" | as_user tee .next/.mm-commit >/dev/null
fi
cd /
pass "AIAD web build ($(cat "$AIAD_DIR/apps/web/.next/BUILD_ID"))"

STEP="suite units"
install -d -o "$MIA_USER" -g "$MIA_USER" -m 2750 "$DATA_HOME"   # D-11: setgid, group-readable by the operator
install -d -m 0755 /var/lib/marketmind /var/lib/marketmind/watchdog /var/log/marketmind \
  /var/log/marketmind/incidents /var/log/marketmind/verify
# Services run the suite's scripts from the WSL clone (/opt/marketmind) in the single-repository layout:
# no spaces from a Windows path such as /mnt/c/Users/First Last, and moving the Windows folder breaks nothing.
RUN_DIR="${MONO_DIR:-$SUITE_DIR}"
render() { sed -e "s#@AIAD_DIR@#$AIAD_DIR#g" -e "s#@USER@#$MIA_USER#g" -e "s#@NODE@#/usr/bin/node#g" -e "s#@DATA_HOME@#$DATA_HOME#g" -e "s#@SUITE_DIR@#$RUN_DIR#g" "$1"; }
ROOT_TIMER_DIR=/usr/local/lib/marketmind
ROOT_TIMER_SCRIPTS=(watchdog.sh watchdog-lib.sh ai-diagnose.sh launch_tasks.py go_no_go.py disk_guard.py mm_policy.py session_bundle.py session_transfer.py)
ROOT_TIMER_MODULES=(__init__.py settings.py archive.py)
# Root timers must never execute code out of the mia-writable checkout. Keep their entrypoints and
# directly imported/source'd helper scripts in a root-owned snapshot; the timer units point here.
install -d -o root -g root -m 0755 "$ROOT_TIMER_DIR/scripts" "$ROOT_TIMER_DIR/deploy" \
  "$ROOT_TIMER_DIR/mia/config" "$ROOT_TIMER_DIR/mia/market_observability"
for script in "${ROOT_TIMER_SCRIPTS[@]}"; do
  install -o root -g root -m 0755 "$SUITE_DIR/scripts/$script" "$ROOT_TIMER_DIR/scripts/$script"
done
for module in "${ROOT_TIMER_MODULES[@]}"; do
  install -o root -g root -m 0644 "$SUITE_DIR/mia/market_observability/$module" \
    "$ROOT_TIMER_DIR/mia/market_observability/$module"
done
install -o root -g root -m 0644 "$SUITE_DIR/deploy/ops.conf" "$ROOT_TIMER_DIR/deploy/ops.conf"
install -o root -g root -m 0644 "$SUITE_DIR/mia/config/logging.yaml" "$ROOT_TIMER_DIR/mia/config/logging.yaml"
# T-906 (SSOT-07): the watchdog's market-session hold reads the F&O session from the schedule (mm_policy fo-window), so
# the snapshot carries the schedule reader, the schedule and the holiday calendar it checks against.
install -o root -g root -m 0644 "$SUITE_DIR/mia/market_schedule.py" "$ROOT_TIMER_DIR/mia/market_schedule.py"
for cfg in session_schedule.yaml market_calendar.json; do
  install -o root -g root -m 0644 "$SUITE_DIR/mia/config/$cfg" "$ROOT_TIMER_DIR/mia/config/$cfg"
done
render_root_timer() {
  sed -e "s#@SUITE_DIR@#$ROOT_TIMER_DIR#g" "$1"
}
for unit in aiad-api aiad-web aiad-knowledge-intake aiad-reference-daily aiad-warm aiad-cool; do render "$SUITE_DIR/deploy/systemd/$unit.service.in" > "/etc/systemd/system/$unit.service"; done
render_root_timer "$SUITE_DIR/deploy/systemd/marketmind-watchdog.service" > /etc/systemd/system/marketmind-watchdog.service
render_root_timer "$SUITE_DIR/deploy/systemd/marketmind-preopen-check.service" > /etc/systemd/system/marketmind-preopen-check.service   # R-095
install -m 0644 "$SUITE_DIR/deploy/systemd/marketmind-watchdog.timer" "$SUITE_DIR/deploy/systemd/marketmind.target" \
  "$SUITE_DIR/deploy/systemd/aiad-knowledge-intake.timer" "$SUITE_DIR/deploy/systemd/aiad-knowledge-intake-offhours.timer" \
  "$SUITE_DIR/deploy/systemd/aiad-reference-daily.timer" \
  "$SUITE_DIR/deploy/systemd/aiad-warm.timer" "$SUITE_DIR/deploy/systemd/aiad-cool.timer" "$SUITE_DIR/deploy/systemd/marketmind-preopen-check.timer" /etc/systemd/system/
install -d /etc/systemd/system/mia.target.d
printf '[Unit]\nPartOf=marketmind.target\n' > /etc/systemd/system/mia.target.d/marketmind.conf
# T-594 (D-34): retire the old remote-backed Insight comparison service and timer on upgrades. Idempotent: units that
# are not installed are skipped; each removal is logged.
RETIRED_REMOVED=""
# T-899: mia-insight (:4173 Project insight copy) retired too
for unit in mia-insight-compare.timer mia-insight-compare.service mia-insight-reference.service mia-insight.service; do
  if [ -e "/etc/systemd/system/$unit" ] || [ -d "/etc/systemd/system/$unit.d" ] || systemctl cat "$unit" >/dev/null 2>&1; then
    systemctl disable --now "$unit" >>"$LOG" 2>&1 || true
    rm -f "/etc/systemd/system/$unit"
    rm -rf "/etc/systemd/system/$unit.d"
    systemctl reset-failed "$unit" >/dev/null 2>&1 || true
    RETIRED_REMOVED="$RETIRED_REMOVED $unit"
  fi
done
if [ -n "$RETIRED_REMOVED" ]; then info "Retired Insight comparison units removed (D-34):$RETIRED_REMOVED"
else printf 'T-594: retired Insight comparison units already absent
' >>"$LOG"; fi
# AI CPU guard (specialist decision 8 Oct, docs/reviews/2026-10/ai-resource-panel-2026-10-08.md): the AI units get a
# low cgroup v2 CPU weight (20 vs the default 100 of the MIA units) and nice 10. Work-conserving: idle CPU is still
# used, but under contention the trading services win. No hard CPUQuota (it throttles even when the CPU is idle).
# aiad-api / aiad-web are restarted by the "start AIAD" step below, so writing the drop-in is enough here.
AI_CPU_GUARD="$(printf '%s\n' '# Written by MarketMind install-suite.sh: AI yields CPU to the trading services (CPUWeight 20, nice 10).' \
  '[Service]' 'CPUWeight=20' 'Nice=10')"
for unit in aiad-api aiad-web aiad-knowledge-intake aiad-reference-daily; do
  install -d -m 0755 "/etc/systemd/system/$unit.service.d"
  printf '%s\n' "$AI_CPU_GUARD" > "/etc/systemd/system/$unit.service.d/zz-resources.conf"
done
# Executable bits come from git; never chmod inside the /opt clone (a mode change makes it "dirty").
if [ "$RUN_DIR" = "$SUITE_DIR" ]; then chmod 0755 "$SUITE_DIR"/scripts/*.sh 2>/dev/null || true; fi
# T-653: an old install left /usr/local/bin/marketmind as a symlink into the checkout; `cat >` followed it and
# overwrote scripts/marketmind.sh with this self-exec wrapper (every update then looped). Remove the path first.
rm -f /usr/local/bin/marketmind
cat > /usr/local/bin/marketmind <<'MARKETMIND'
#!/usr/bin/env bash
exec env MARKETMIND_SUITE_DIR=/opt/marketmind bash /opt/marketmind/scripts/marketmind.sh "$@"
MARKETMIND
chown root:root /usr/local/bin/marketmind
chmod 0755 /usr/local/bin/marketmind
systemctl daemon-reload
systemctl enable marketmind.target aiad-api.service aiad-web.service marketmind-watchdog.timer \
  aiad-knowledge-intake.timer aiad-reference-daily.timer aiad-warm.timer aiad-cool.timer marketmind-preopen-check.timer >>"$LOG" 2>&1
printf 'SUITE_DIR=%s\nAIAD_DIR=%s\nAIAD_REF=%s\n' "$RUN_DIR" "$AIAD_DIR" "$AIAD_REF" > /etc/mia/marketmind.conf 2>/dev/null || true
pass "Suite units installed (marketmind.target, AIAD, watchdog timer)"
STEP="logging and retention"
# T-251 (R-077): keep all logs. Archive root (writable by the service user: the Orchestrator archives Operations rows
# there before pruning), nightly session-bundle timer, and the journald limits rendered from mia/config/logging.yaml
# (enforced on every install/update, not only when a file is absent). Never fails the install.
ARCHIVE_ROOT="$(python3 - "$SUITE_DIR" <<'PY' 2>/dev/null
import sys; sys.path.insert(0, sys.argv[1] + "/mia")
from market_observability import settings; print(settings.get("archive", "root"))
PY
)"
install -d -o "$MIA_USER" -g "$MIA_USER" -m 2750 "${ARCHIVE_ROOT:-/var/lib/mia/archive}"   # D-11: setgid
render_root_timer "$SUITE_DIR/deploy/systemd/marketmind-session-bundle.service" > /etc/systemd/system/marketmind-session-bundle.service
install -m 0644 "$SUITE_DIR/deploy/systemd/marketmind-session-bundle.timer" /etc/systemd/system/
render_root_timer "$SUITE_DIR/deploy/systemd/marketmind-disk-guard.service" > /etc/systemd/system/marketmind-disk-guard.service   # R-095: daily disk-growth sample
install -m 0644 "$SUITE_DIR/deploy/systemd/marketmind-disk-guard.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now marketmind-session-bundle.timer >>"$LOG" 2>&1 || warn_ "Session bundle timer not enabled (see $LOG)"
systemctl enable --now marketmind-disk-guard.timer >>"$LOG" 2>&1 || warn_ "Disk guard timer not enabled (see $LOG)"
if python3 "$SUITE_DIR/scripts/mm_logs.py" journald-conf --install >>"$LOG" 2>&1; then
  pass "Logging: journald limits from config/logging.yaml, session bundle timer, archive ${ARCHIVE_ROOT:-/var/lib/mia/archive}"
else
  warn_ "journald limits not applied (see $LOG): marketmind logs journald-conf --install"
fi

STEP="local AI runtime"
# AIAD's model runtime (MIA runs no models). An Ollama already answering on loopback, e.g. the Windows app
# reached through mirrored networking, is reused; otherwise Ollama is installed inside WSL.
# Under WSL the NVIDIA tools come from the Windows driver in /usr/lib/wsl/lib, which services and some shells do
# not search: link nvidia-smi so the VRAM check below, AIAD and mia doctor all see the GPU.
if [ -x /usr/lib/wsl/lib/nvidia-smi ] && [ "$(readlink /usr/local/bin/nvidia-smi)" != /usr/lib/wsl/lib/nvidia-smi ]; then
  ln -sfn /usr/lib/wsl/lib/nvidia-smi /usr/local/bin/nvidia-smi
fi
VRAM_MB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -dc 0-9)"
if [ -z "$VRAM_MB" ]; then
  warn_ "No NVIDIA GPU visible inside WSL (nvidia-smi): local AI runs on CPU with qwen3:8b only. Run 'Repair MarketMind'."
fi
# Models (8 Oct, RTX 5070 Ti 12 GB): qwen3.5:9b-q8_0 is the session model (fully on the GPU, ~8.4 GiB at 4k
# context, ~27 tok/s) and qwen3.5:9b (Q4_K_M, ~45 tok/s) the fast fallback. Larger candidates measured on the
# laptop (qwen3.5:27b, mistral-small3.2:24b) spill 37-45 % to the CPU and generate 3-6 tok/s: too slow for the desk.
MODELS="qwen3.5:9b"; [ "${VRAM_MB:-0}" -ge 10000 ] && MODELS="qwen3.5:9b qwen3.5:9b-q8_0"
# Session rule (user, 8 Oct): no model pull, Ollama upgrade or benchmark 08:15-15:45 on a trading day, even when an
# Update is forced through the hotfix lane (a pull saturates disk and network; an upgrade restarts the runtime).
AI_FROZEN=0
case "$(python3 "$SUITE_DIR/scripts/mm_policy.py" state 2>/dev/null)" in FROZEN:*) AI_FROZEN=1 ;; esac
# T-518 One Ollama (user decision 9 Oct: the WSL ollama.service serves). A Windows ollama.exe holding 127.0.0.1:11434
# (mirrored networking) made ollama.service crash-loop on "address already in use" while this step passed, because it
# only asked the port. The guard is ollama.service's ExecStartPre and tells who serves the port (owner: WSL/FOREIGN/NONE).
OLLAMA_GUARD=/usr/local/lib/marketmind/ollama-port-guard.sh
install -D -m 0755 "$SUITE_DIR/scripts/ollama-port-guard.sh" "$OLLAMA_GUARD"
OLLAMA_FOREIGN=0
if command -v ollama >/dev/null 2>&1 && [ "$(bash "$OLLAMA_GUARD" owner 2>/dev/null)" = FOREIGN ]; then OLLAMA_FOREIGN=1; fi
if ! command -v ollama >/dev/null 2>&1 && curl -fsS -m 3 http://127.0.0.1:11434/api/version >/dev/null 2>&1; then
  pass "Reusing the Ollama already running on this machine"
else
  if ! command -v ollama >/dev/null 2>&1; then
    info "Installing Ollama (official installer)"
    curl -fsSL https://ollama.com/install.sh -o /tmp/ollama-install.sh && sh /tmp/ollama-install.sh >>"$LOG" 2>&1
  else
    # Already installed: move to the latest stable release when older (user, 8 Oct). Update itself never runs
    # inside the trading-day freeze, so neither does this; offline it is skipped with a warning.
    # 9 Oct 2026: capture the exit code without tripping `set -E` + the ERR trap (exit 3 = freeze/offline skip is a
    # warning, not a failure; a bare `; rc=$?` made every hotfix-lane deploy inside the freeze fail and roll back).
    rc=0; up="$(bash "$SUITE_DIR/scripts/ollama-upgrade.sh" 2>>"$LOG")" || rc=$?
    printf '%s\n' "$up" >>"$LOG"
    case "$rc" in
      0) case "$up" in *UPGRADE:*) pass "$(printf '%s\n' "$up" | tail -1 | sed 's/^OK: //')" ;; esac ;;
      3) warn_ "$(printf '%s\n' "$up" | tail -1 | sed 's/^WARN: //')" ;;
      *) warn_ "Ollama upgrade failed, the installed version keeps running: $(printf '%s\n' "$up" | tail -1) (see $LOG)" ;;
    esac
  fi
  # Model pulls (8 Oct, live laptop): WSL's DNS proxy (10.255.255.254, mirrored networking / DNS tunnelling) answers
  # registry.ollama.ai with a truncated UDP reply and never answers the TCP retry. Ollama's built-in Go resolver
  # then times out and /api/pull returns 500 ("lookup registry.ollama.ai ... i/o timeout"), while curl (glibc)
  # works. netdns=cgo makes Ollama resolve through glibc like every other program here.
  if [ -f /etc/systemd/system/ollama.service ] || [ -f /lib/systemd/system/ollama.service ]; then
    DROPIN=/etc/systemd/system/ollama.service.d/marketmind.conf
    want="$(printf '%s\n' '# Written by MarketMind install-suite.sh: resolve DNS through glibc (WSL DNS proxy has no TCP fallback).' \
      '[Service]' 'Environment="GODEBUG=netdns=cgo"')"
    if [ "$(cat "$DROPIN" 2>/dev/null)" != "$want" ]; then   # restart only when the drop-in changes
      install -d -m 0755 /etc/systemd/system/ollama.service.d
      printf '%s\n' "$want" > "$DROPIN"
      systemctl daemon-reload
      systemctl is-active --quiet ollama && systemctl restart ollama >>"$LOG" 2>&1
    fi
    # Resources (specialist decision 8 Oct): one resident model, one request slot, the same 8192 context for
    # callers that send none (the warm load and AIAD send 8192 explicitly), and the CPU guard above.
    RDROPIN=/etc/systemd/system/ollama.service.d/zz-resources.conf
    rwant="$(printf '%s\n' '# Written by MarketMind install-suite.sh: one model, one slot, 8192 context, AI yields CPU (CPUWeight 20, nice 10).' \
      '[Service]' 'Environment="OLLAMA_MAX_LOADED_MODELS=1"' 'Environment="OLLAMA_NUM_PARALLEL=1"' \
      'Environment="OLLAMA_CONTEXT_LENGTH=8192"' 'CPUWeight=20' 'Nice=10')"
    if [ "$(cat "$RDROPIN" 2>/dev/null)" != "$rwant" ]; then   # restart only when the drop-in changes
      install -d -m 0755 /etc/systemd/system/ollama.service.d
      printf '%s\n' "$rwant" > "$RDROPIN"
      systemctl daemon-reload
      # Inside the trading-day freeze (hotfix lane) the restart waits; the values apply at the next restart.
      if [ "$AI_FROZEN" -eq 0 ]; then systemctl is-active --quiet ollama && systemctl restart ollama >>"$LOG" 2>&1
      else warn_ "Ollama resource settings written; they apply when Ollama restarts after the freeze (Update after 15:45)"; fi
    fi
    # T-518: refuse to start while another Ollama holds the port, and give up after 5 failed starts in 5 minutes
    # (10 s apart) instead of restarting forever. The stock unit's 3 s RestartSec never reaches the default limit
    # (5 starts in 10 s), so the old unit looped 3361 times. Applies at the next start: daemon-reload only, no restart.
    GDROPIN=/etc/systemd/system/ollama.service.d/zz-single-runtime.conf
    gwant="$(printf '%s\n' '# Written by MarketMind install-suite.sh (T-518): one Ollama; no endless restart loop on a held port.' \
      '[Unit]' 'StartLimitIntervalSec=300' 'StartLimitBurst=5' \
      '[Service]' "ExecStartPre=$OLLAMA_GUARD pre-start" 'RestartSec=10')"
    if [ "$(cat "$GDROPIN" 2>/dev/null)" != "$gwant" ]; then
      install -d -m 0755 /etc/systemd/system/ollama.service.d
      printf '%s\n' "$gwant" > "$GDROPIN"
      systemctl daemon-reload
    fi
  fi
  if [ "$OLLAMA_FOREIGN" -eq 1 ]; then
    # Never kill the user's Windows app from here: stop our looping unit, say exactly what to do, keep the install going
    # (local AI is advisory, R-069). Models are not pulled into the foreign runtime either.
    systemctl stop ollama >>"$LOG" 2>&1 || true
    systemctl reset-failed ollama >>"$LOG" 2>&1 || true
    warn_ "A second Ollama (probably the Windows Ollama app) holds 127.0.0.1:11434, so the WSL ollama.service cannot serve. MarketMind runs exactly one Ollama, inside WSL (T-518): quit Ollama from the Windows tray, remove it from Windows Startup, then run Update MarketMind again."
  else
    systemctl enable --now ollama >>"$LOG" 2>&1 || true
    for _ in $(seq 1 30); do curl -fsS -m 2 http://127.0.0.1:11434/api/version >/dev/null 2>&1 && break; sleep 1; done
    curl -fsS -m 2 http://127.0.0.1:11434/api/version >/dev/null 2>&1 || fail "Ollama API did not start (journalctl -u ollama)"
    pass "Ollama $(ollama --version 2>/dev/null | awk '{print $NF}')"
  fi
fi
if [ "$SKIP_MODELS" -eq 0 ] && [ "$OLLAMA_FOREIGN" -eq 1 ]; then
  warn_ "Model check/pull skipped: the WSL Ollama is not the one serving 127.0.0.1:11434 (T-518)"
elif [ "$SKIP_MODELS" -eq 0 ] && [ "$AI_FROZEN" -eq 1 ]; then
  warn_ "Model check/pull skipped: trading-day freeze 08:15-15:45 (the next Update after 15:45 pulls missing models)"
elif [ "$SKIP_MODELS" -eq 0 ]; then
  have="$(curl -fsS -m 5 http://127.0.0.1:11434/api/tags | jq -r '.models[].name' 2>/dev/null)"
  for model in $MODELS; do
    if printf '%s\n' "$have" | grep -qx "$model"; then pass "Model $model present"
    else
      info "Pulling $model (several GB, first run only)"
      # No -f: on a 500 Ollama's JSON body carries the reason (DNS, disk, registry), which goes into the warning.
      # 3 h: a 19 GB model at 2-5 MB/s outlasts one hour, and a client timeout cancels the pull.
      out="$(curl -sS -m 10800 http://127.0.0.1:11434/api/pull -d "{\"model\":\"$model\",\"stream\":false}" 2>&1)"
      printf '%s %s\n' "$model" "$out" >>"$LOG"
      if printf '%s' "$out" | grep -q '"status":"success"'; then pass "Model $model pulled"
      else
        reason="$(printf '%s' "$out" | jq -r '.error // empty' 2>/dev/null)"; [ -n "$reason" ] || reason="$out"
        warn_ "could not pull $model (${reason:0:160}); AI answers stay unavailable until it is present"
      fi
    fi
  done
fi

STEP="AI machine settings"
# /etc/aiad/aiad.env holds this machine's AI choices; existing values are kept unless an option sets them.
install -d -m 0755 /etc/aiad
ENVA=/etc/aiad/aiad.env; touch "$ENVA"; chown root:root "$ENVA"; chmod 0600 "$ENVA"   # F-7 + D-11: not group-readable (operator is in group mia)
setenv_a() { grep -q "^$1=" "$ENVA" && sed -i "s|^$1=.*|$1=$2|" "$ENVA" || echo "$1=$2" >> "$ENVA"; }
# auto: AIAD picks the largest installed instruct Qwen that fits this GPU fully; a tag pins one. On a 10 GB+ GPU
# the session model is pinned to qwen3.5:9b-q8_0 (user, 8 Oct) when the setting is unset or still "auto"; a tag
# the user chose is kept. If it cannot run, the router falls back to another installed Qwen (qwen3.5:9b).
# Keep-alive holds the model on the GPU between requests (Ollama's default unloads it after 5 minutes).
if [ "${VRAM_MB:-0}" -ge 10000 ] && { ! grep -q '^AIAD_PREFERRED_LOCAL_MODEL=' "$ENVA" \
     || grep -qE '^AIAD_PREFERRED_LOCAL_MODEL=(auto)?$' "$ENVA"; }; then
  setenv_a AIAD_PREFERRED_LOCAL_MODEL qwen3.5:9b-q8_0
fi
grep -q '^AIAD_PREFERRED_LOCAL_MODEL=' "$ENVA" || setenv_a AIAD_PREFERRED_LOCAL_MODEL auto
# Market session (user, 5 Oct): the model stays loaded 08:55-15:45 IST on weekdays (aiad-warm/aiad-cool timers and
# AIAD_SESSION_KEEP_ALIVE=-1 on every request in that window); outside it AIAD_KEEP_ALIVE applies.
grep -q '^AIAD_KEEP_ALIVE=' "$ENVA" || setenv_a AIAD_KEEP_ALIVE 30m
grep -q '^AIAD_MARKET_WINDOW_IST=' "$ENVA" || setenv_a AIAD_MARKET_WINDOW_IST 08:55-15:45
grep -q '^AIAD_SESSION_KEEP_ALIVE=' "$ENVA" || setenv_a AIAD_SESSION_KEEP_ALIVE -1
grep -q '^AIAD_ANALYSIS_PROVIDERS=' "$ENVA" || setenv_a AIAD_ANALYSIS_PROVIDERS local
# CPU threads for llama.cpp (specialist decision 8 Oct): a fixed 6, not derived from nproc. The session model is
# 100 % on the GPU, so more threads do not help (llama.cpp: more threads can be slower even fully offloaded); the
# CPU guard is the systemd weight above. Every AIAD request and the warm load send this value, so the model loads
# once. Written on every install. A machine that needs another value sets AIAD_NUM_THREAD_PINNED=1 in
# /etc/aiad/aiad.env next to its own AIAD_NUM_THREAD, which is then kept.
grep -q '^AIAD_NUM_THREAD_PINNED=1$' "$ENVA" || setenv_a AIAD_NUM_THREAD 6
[ -n "$PROVIDERS" ] && setenv_a AIAD_ANALYSIS_PROVIDERS "$PROVIDERS"
[ "$LOCAL_SHADOW" -eq 1 ] && setenv_a AIAD_LOCAL_SHADOW 1
# Request detail kept this many days, then compacted to a summary (R-070: 30 by default, 90 on the RTX 2060 machine).
grep -q '^AIAD_REQUEST_DETAIL_DAYS=' "$ENVA" || setenv_a AIAD_REQUEST_DETAIL_DAYS 30
if [ "$CLOUD_CLI" -eq 1 ]; then
  info "Installing Claude Code and Codex CLIs (log in once as the service user: see docs/AI_PROVIDERS.md)"
  /usr/bin/npm install -g --no-audit --no-fund @anthropic-ai/claude-code @openai/codex >>"$LOG" 2>&1 \
    || warn_ "CLI install failed; cloud providers stay unavailable (local Qwen still answers)"
fi
pass "AI settings: $(grep -E '^AIAD_(PREFERRED_LOCAL_MODEL|KEEP_ALIVE|NUM_THREAD|ANALYSIS_PROVIDERS|LOCAL_SHADOW|REQUEST_DETAIL_DAYS)=' "$ENVA" | tr '\n' ' ')"

STEP="runtime data permissions"
# T-215: runtime data (databases + -wal/-shm, logs, replay data) owned by the service user, directories 2750 (setgid),
# files 0640, credentials 600; data migrated from NTFS arrived as 0777. In place and idempotent: every unit
# runs as $MIA_USER, which keeps read/write, so this is safe while services run. Never fails the install.
# T-228 / D-11 (user 9 Oct 2026): the operator (SUDO_USER, else the first uid >= 1000 login account; never root or
# $MIA_USER) joins group $MIA_USER and reads runtime DBs/logs without sudo. Credentials stay 600 (never group-readable).
if op_out="$(bash "$SUITE_DIR/scripts/operator-group.sh" apply --group "$(id -gn "$MIA_USER")" --service-user "$MIA_USER" 2>&1)"; then
  echo "$op_out" >>"$LOG"; pass "Operator access: ${op_out#operator-group: }"
else
  echo "$op_out" >>"$LOG"; warn_ "Operator not added to group $MIA_USER (see $LOG); reads need sudo -u $MIA_USER"
fi
if bash "$SUITE_DIR/scripts/runtime-perms.sh" fix --user "$MIA_USER" --quiet >>"$LOG" 2>&1; then
  pass "Runtime data permissions ($(tail -1 "$LOG" | sed 's/^perms: //'))"
else
  warn_ "Runtime data permissions not fully corrected: wsl -u root -- marketmind perms check"
fi

STEP="start AIAD"
systemctl restart aiad-api aiad-web
systemctl start marketmind-watchdog.timer aiad-knowledge-intake.timer aiad-knowledge-intake-offhours.timer aiad-reference-daily.timer aiad-warm.timer aiad-cool.timer marketmind-preopen-check.timer
code=000
for _ in $(seq 1 40); do
  token="$(cat "$DATA_HOME/AIAD/session_token" 2>/dev/null || true)"
  a=$(curl -s -o /dev/null -m 5 -w '%{http_code}' -H "x-aiad-token: $token" http://127.0.0.1:8766/v1/health || true)
  code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:3100/ || true)
  [ "$a" = 200 ] && [ "$code" = 200 ] && break; sleep 3
done
[ "${a:-000}" = 200 ] || fail "AIAD API not healthy (journalctl -u aiad-api)"
[ "$code" = 200 ] || fail "AIAD web not answering on :3100 (journalctl -u aiad-web)"
pass "AIAD running: http://127.0.0.1:3100 (API :8766)"

STEP="register MIA with AIAD"
# MIA (Orchestrator signal analysis, Athena text features and knowledge) calls AIAD as service client
# `mia`. The token goes straight into MIA's root-owned env files and is never printed. Re-run safe.
ENVF=/etc/mia/orchestrator.env; ATHF=/etc/mia/athena.env
AI=(sudo -u "$MIA_USER" env XDG_DATA_HOME="$DATA_HOME" "$AIAD_DIR/.venv/bin/ai-router")
# 8 Oct 2026: a token present in the files but no longer known to AIAD (HTTP 401 since 05:08) silently disabled every
# MIA -> AIAD call. Check it through Athena's own /ai/status (the token never leaves the env files) and re-issue it.
aiad_rejected() {
  local st i; for i in 1 2 3 4 5 6; do
    st="$(curl -s -m 8 http://127.0.0.1:8000/ai/status 2>/dev/null)" && [ -n "$st" ] && break; sleep 5; done
  printf '%s' "$st" | grep -q 'AIAD HTTP 401'
}
if [ -f "$ENVF" ] && grep -q '^AIAD_CLIENT_TOKEN=' "$ENVF" && aiad_rejected; then
  warn_ "AIAD rejects MIA's client token (HTTP 401): issuing a new one"
  sed -i '/^AIAD_CLIENT_TOKEN=/d' "$ENVF"
fi
if [ -f "$ENVF" ] && grep -q '^AIAD_CLIENT_TOKEN=' "$ENVF"; then
  if [ -f "$ATHF" ] && ! grep -q '^AIAD_CLIENT_TOKEN=' "$ATHF"; then
    grep -E '^AIAD_(URL|CLIENT_TOKEN)=' "$ENVF" >> "$ATHF"; systemctl try-restart mia-athena
  fi
  pass "MIA already registered with AIAD"
elif [ -f "$ENVF" ]; then
  # revoke whatever `mia` token exists (a revoked one is replaced by `client add`, 8 Oct 2026)
  "${AI[@]}" client list 2>/dev/null | grep -qE '^mia +active' && "${AI[@]}" client revoke mia >>"$LOG" 2>&1
  tok="$("${AI[@]}" client add mia 2>>"$LOG" | tail -1)"
  [ "${#tok}" -ge 20 ] || fail "could not create AIAD client token for MIA (see $LOG)"
  for f in "$ENVF" "$ATHF"; do
    [ -f "$f" ] || continue
    sed -i '/^AIAD_CLIENT_TOKEN=/d;/^AIAD_URL=/d' "$f"
    printf 'AIAD_URL=http://127.0.0.1:8766\nAIAD_CLIENT_TOKEN=%s\n' "$tok" >> "$f"
  done; unset tok
  systemctl try-restart mia-orchestrator mia-athena
  pass "MIA registered with AIAD (AI features on; signal analysis can be disabled with AIAD_VALIDATION=off)"
else
  echo "  MIA not installed yet ($ENVF missing): run this installer again after MIA's bootstrap"  >&3
fi
