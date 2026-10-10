#!/usr/bin/env bash
# MarketMind operator command (installed as /usr/local/bin/marketmind inside WSL).
#   marketmind drill coldstart [--restart]   (T-332: cold-start drill)
#   marketmind demo-check [--no-ai]   (read-only demo readiness, 9 Oct 2026)
#   marketmind status | health | incidents [N] | incident [file] | watch mia|aiad | start | stop | restart | update
#   marketmind perms check|fix   (T-215: runtime data owned by the service user, nothing world-writable)
#   marketmind session export [--date D] <file.tgz> | import <file.tgz> | list   (one session's evidence to another machine)
#   marketmind session report <study|latest> [--out DIR]   (aggregate study report from an imported study, T-230)
#   marketmind overview | post-update | archive ensure | ban-list fetch|load|status | engine mode observe|submit|status
#       (all of these are run for you by Windows icons or by Update: nobody has to type them)
set -uo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="${MARKETMIND_SUITE_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
source "$SUITE_DIR/scripts/deployed-marker.sh"
INC=/var/log/marketmind/incidents
MAINT=/var/lib/marketmind/maintenance
UNITS=(mia-athena mia-orchestrator mia-tracker mia-client mia-insight-data aiad-api aiad-web)
need_root() { [ "$(id -u)" -eq 0 ] || { echo "Run as root: wsl -u root -- marketmind $1"; exit 1; }; }
code() { curl -s -o /dev/null -m "${3:-8}" -w '%{http_code}' ${2:+-H "$2"} "$1" 2>/dev/null || echo 000; }

health() {
  local bad=0 line
  # AIAD's API is checked through its web proxy, which attaches the session token server-side.
  for line in "MIA Athena|http://127.0.0.1:8000/health|" "MIA Orchestrator|http://127.0.0.1:8001/health|" \
      "MIA Tracker|http://127.0.0.1:8002/api/tracker/status|" "MIA Dashboard|http://127.0.0.1:3000/dashboard|" \
      "AIAD API (via web)|http://127.0.0.1:3100/api/aiad/health|" "AIAD Web|http://127.0.0.1:3100/|" \
      "Insight data (Kite-built)|http://127.0.0.1:8004/health|" "Project Insight|http://127.0.0.1:4173/|"; do
    IFS='|' read -r name url hdr <<<"$line"; c="$(code "$url" "$hdr")"
    if [ "$c" = 200 ]; then printf '\033[32m[PASS]\033[0m %s\n' "$name"
    # AIAD / local AI are advisory (R-069): a failure is shown but never fails the platform health (T-255).
    elif case "$name" in AIAD*|Ollama*|Insight*|Project\ Insight*) true ;; *) false ;; esac; then printf '\033[33m[WARN]\033[0m %s (HTTP %s) - advisory, not required\n' "$name" "$c"
    else printf '\033[31m[FAIL]\033[0m %s (HTTP %s)\n' "$name" "$c"; bad=1; fi
  done
  # T-518 One Ollama: the port answering is not enough, the WSL ollama.service must be the one serving it. Local AI
  # stays advisory (R-069/T-255): a wrong runtime is shown as FAIL but does not fail the platform health.
  case "$(bash "$SUITE_DIR/scripts/ollama-port-guard.sh" owner 2>/dev/null)" in
    WSL)     printf '\033[32m[PASS]\033[0m Ollama (local AI): served by the WSL ollama.service\n' ;;
    FOREIGN) printf '\033[31m[FAIL]\033[0m Ollama (local AI): 127.0.0.1:11434 is served by a second Ollama outside ollama.service (Windows app?): quit it from the tray and its Startup entry, then systemctl reset-failed ollama; systemctl start ollama - advisory, platform health unaffected\n' ;;
    *)       printf '\033[33m[WARN]\033[0m Ollama (local AI) not answering on 127.0.0.1:11434 - advisory, not required\n' ;;
  esac
  # Real readiness of the Orchestrator (ADR-2): a failed worker or unwritable database is a FAIL even at HTTP 200.
  ready="$(curl -s -m 8 http://127.0.0.1:8001/health 2>/dev/null | jq -r 'if has("ready") then (.ready|tostring) else "n/a" end' 2>/dev/null)"
  case "$ready" in true) printf '\033[32m[PASS]\033[0m MIA Orchestrator ready (workers, database)\n' ;;
                   false) printf '\033[31m[FAIL]\033[0m MIA Orchestrator not ready (see /health ready_detail)\n'; bad=1 ;; esac
  # Optional signal collector (:8005): reported only, never required.
  if [ "$(systemctl is-enabled mia-collector 2>/dev/null)" = enabled ]; then
    c="$(code http://127.0.0.1:8005/health)"; printf 'Optional mia-collector: %s\n' "$([ "$c" = 200 ] && echo ok || echo "HTTP $c")"
  fi
  # Which code each service is running (T-088): a process older than the deployed commit needs a restart.
  deployed="$(git -C /opt/mia rev-parse --short HEAD 2>/dev/null || echo unknown)"
  running=""
  for svc in "athena|8000" "orchestrator|8001" "tracker|8002"; do
    IFS='|' read -r name port <<<"$svc"
    c="$(curl -s -m 3 "http://127.0.0.1:$port/version" 2>/dev/null | jq -r '.commit // empty' 2>/dev/null)"
    running="$running $name=${c:-?}"
    if [ -n "$c" ] && [ "$deployed" != unknown ] && [ "$c" != "$deployed" ]; then
      printf '\033[33m[WARN]\033[0m %s runs %s but %s is deployed: restart it (marketmind restart)\n' "$name" "$c" "$deployed"
    fi
  done
  printf 'Deployed: %s · running:%s\n' "$deployed" "$running"
  printf 'Watchdog last check: %s\n' "$(jq -r '"\(.checked_at) \(.results)"' /var/lib/marketmind/status.json 2>/dev/null || echo 'not yet run')"
  return $bad
}

cmd="${1:-status}"; shift || true
case "$cmd" in
  status)   systemctl --no-pager --lines=0 status "${UNITS[@]}" mia-insight marketmind-watchdog.timer 2>/dev/null | grep -E '●|Active:'
            echo 'Deployment marker:'; read_deployed_marker
            # ADR-12: which kind of machine this is, and whether a change would be refused right now.
            echo "Machine role: $(python3 "$SUITE_DIR/scripts/mm_policy.py" role 2>/dev/null || echo unknown)  ·  $(python3 "$SUITE_DIR/scripts/mm_policy.py" state 2>/dev/null || echo 'freeze state unknown')" ;;
  health)   health ;;
  go-no-go) exec bash "$SUITE_DIR/scripts/go-no-go.sh" "$@" ;;   # morning check, changes nothing
  demo-check) exec bash "$SUITE_DIR/scripts/demo-readiness.sh" "$@" ;;   # 9 Oct demo readiness: GETs only, PASS/WARN/FAIL, exit 1 on FAIL
  settings) exec python3 "$SUITE_DIR/scripts/settings_overview.py" "$@" ;;   # R-091: every setting explained, read-only, works with services down
  drill)    need_root drill
            # T-332: `marketmind drill coldstart [--restart]` = is everything running after a launch, no browser (read-only without --restart)
            if [ "${1:-}" = coldstart ]; then shift; exec bash "$SUITE_DIR/scripts/coldstart_drill.sh" "$@"; fi
            exec bash "$SUITE_DIR/scripts/fault-drill.sh" "$@" ;;   # "Run Fault Drills" icon (refuses in market hours)
  overview) exec python3 "$SUITE_DIR/scripts/status_all.py" "$@" ;;   # "Status MarketMind" icon: one read-only screen
  post-update) need_root post-update; exec bash "$SUITE_DIR/scripts/post-update.sh" "$@" ;;   # run by Update itself: perms, timers, journald, engine packages
  archive)  need_root archive; [ "${1:-ensure}" = ensure ] || { echo "Usage: marketmind archive ensure"; exit 2; }; exec bash "$SUITE_DIR/scripts/ensure-archive.sh" ;;
  ban-list) # fetch (one NSE attempt) | load [--file F|--symbols "A B"|--none] | status   ("Load F&O Ban List" icon)
            [ "${1:-status}" = status ] || need_root ban-list
            exec python3 "$SUITE_DIR/scripts/ban_list_cli.py" "${@:-status}" ;;
  engine)   # engine mode observe|submit|status   ("Signal Engine Mode" icon)
            [ "${1:-mode}" = mode ] || { echo "Usage: marketmind engine mode [observe|submit|status]"; exit 2; }; shift || true
            [ "${1:-status}" = status ] || need_root engine
            exec python3 "$SUITE_DIR/scripts/engine_mode.py" "$@" ;;
  incidents) ls -1t "$INC" 2>/dev/null | head -"${1:-15}" || echo "No incidents recorded." ;;
  incident) f="${1:-}"
            if [ -z "$f" ]; then f="$(ls -1t "$INC"/*.md 2>/dev/null | head -1)"; elif [ ! -f "$f" ]; then f="$INC/$f"; fi
            if [ -n "$f" ] && [ -f "$f" ]; then cat "$f"; else echo "No incident file."; fi ;;
  watch)    exec bash "$SUITE_DIR/scripts/watch-stack.sh" "${1:-mia}" ;;
  start)    need_root start; rm -f "$MAINT"; systemctl start marketmind.target "${UNITS[@]}" marketmind-watchdog.timer; sleep 5; health ;;
  stop)     need_root stop; echo "stopped by operator $(date -Is)" > "$MAINT"; systemctl stop "${UNITS[@]}"
            echo "Stopped. Watchdog paused (maintenance) until 'marketmind start' or 2 hours pass." ;;
  # F-01-06: a deliberate restart is not a failure for the watchdog (it used to see "deactivating" and restart again).
  restart)  need_root restart; echo "restart $(date -Is)" > "$MAINT"; systemctl restart "${UNITS[@]}"; rm -f "$MAINT"; sleep 8; health ;;
  maintenance) need_root maintenance
            case "${1:-}" in on) echo "manual $(date -Is)" > "$MAINT"; echo "Watchdog healing paused (max 2 h)." ;;
                             off) rm -f "$MAINT"; echo "Watchdog healing resumed." ;;
                             *) [ -f "$MAINT" ] && echo "maintenance: on ($(cat "$MAINT"))" || echo "maintenance: off" ;; esac ;;
  update)   need_root update
            # Change freeze (docs/PROCESS.md, deploy/ops.conf): refused 08:30-15:45 IST on a trading day unless
            # --force-reason "text" (or the Windows tool's base64 form) is given; a forced run is logged as an incident.
            if [ -z "${MARKETMIND_REEXEC:-}" ]; then
              pass=()
              while [ $# -gt 0 ]; do
                case "$1" in
                  --force-reason) export MARKETMIND_FORCE_REASON_B64="$(printf '%s' "${2:-}" | base64 -w0)"; shift 2 || shift ;;
                  --force-reason-b64) export MARKETMIND_FORCE_REASON_B64="${2:-}"; shift 2 || shift ;;
                  *) pass+=("$1"); shift ;;
                esac
              done
              set -- "${pass[@]}"
              if [ -f "$SUITE_DIR/scripts/mm_policy.py" ]; then
                python3 "$SUITE_DIR/scripts/mm_policy.py" check-freeze --action "marketmind update" || exit $?
              fi
            fi
            # The update rewrites this very file (it lives in the deployed tree) while bash is still reading it,
            # so run the whole update from a private copy (T-172: the first verify-enabled update ran the old text).
            if [ -z "${MARKETMIND_REEXEC:-}" ]; then
              find /tmp -maxdepth 1 -name 'marketmind-update.*' -mmin +60 -delete 2>/dev/null   # earlier private copies
              tmp="$(mktemp /tmp/marketmind-update.XXXXXX)"; cp "$(readlink -f "${BASH_SOURCE[0]}")" "$tmp"
              MARKETMIND_REEXEC=1 MARKETMIND_SUITE_DIR="$SUITE_DIR" exec bash "$tmp" update "$@"
            fi
            # One update at a time (8 Oct 2026: two overlapping Update clicks restarted the services under the
            # other run's verify, which then failed 11 checks). The lock is held until this update and its children end.
            exec 9>/run/marketmind-update.lock
            if ! flock -n 9; then
              echo "Another MarketMind update is already running. Wait for it to finish (about 3-5 minutes), then check"
              echo "Status MarketMind; run Update again only if that one failed."; exit 75
            fi
            if [ ! -L /opt/mia ]; then
              echo "This machine still uses separate MIA/AIAD clones. Switch once (stops services ~2 min):"
              echo "  sudo bash $SUITE_DIR/scripts/migrate-to-monorepo.sh"; exit 1
            fi
            echo "update $(date -Is)" > "$MAINT"
            prev="$(git -C /opt/mia rev-parse HEAD 2>/dev/null)"
            if [ -x /usr/local/bin/mia ] && ! /usr/local/bin/mia update "${1:-develop}"; then
              rm -f "$MAINT"; echo "MIA update failed (see above); AIAD left unchanged. Nothing new is running."; exit 1
            fi
            bash "$SUITE_DIR/scripts/install-suite.sh" --update; rc=$?; rm -f "$MAINT"
            # T-172: a release is only kept when every service, route, page and the news path pass.
            echo; echo "Verifying the new release (services, routes, pages, news) ..."
            if python3 "$SUITE_DIR/scripts/verify.py" && [ "$rc" -eq 0 ]; then exit 0; fi
            if [ -n "$prev" ] && [ "$prev" != "$(git -C /opt/mia rev-parse HEAD)" ] && [ "${MARKETMIND_NO_ROLLBACK:-0}" != 1 ]; then
              echo; echo "Release check FAILED — rolling back to $(git -C /opt/mia rev-parse --short "$prev") (report above)."
              echo "update-rollback $(date -Is)" > "$MAINT"
              if ! { /usr/local/bin/mia update "$prev" && bash "$SUITE_DIR/scripts/install-suite.sh" --update; }; then
                rm -f "$MAINT"
                echo "ROLLBACK FAILED — services may be broken. Follow docs/OPERATIONS.md (rollback to known-good) and send this window."
                exit 1
              fi
              rm -f "$MAINT"
              if python3 "$SUITE_DIR/scripts/verify.py"; then echo "Rolled back; the previous release passes. Send the FAIL report to the developers."
              else echo "ROLLED BACK, BUT THE PREVIOUS RELEASE ALSO FAILS VERIFY — see docs/OPERATIONS.md and send this window."; fi
            fi
            exit 1 ;;
  verify)   need_root verify; exec python3 "$SUITE_DIR/scripts/verify.py" ;;
  perms)    need_root perms   # T-215: check|fix ownership/modes of runtime data; safe while services run
            sub="${1:-check}"; shift || true
            case "$sub" in check|fix) ;; *) echo "Usage: marketmind perms {check|fix}"; exit 2 ;; esac
            exec bash "$SUITE_DIR/scripts/runtime-perms.sh" "$sub" "$@" ;;
  data)     need_root data; exec bash "$SUITE_DIR/scripts/machine-data.sh" "$@" ;;   # T-206 per-machine data
  session)  # after-market study across machines: export [--date D] <file.tgz> | import <file.tgz> | list
            [ "${1:-list}" = list ] || need_root session
            [ $# -gt 0 ] || set -- list
            # report <study|latest> [--out DIR]: aggregate REPORT.md + summary.json from an imported study (T-230)
            if [ "$1" = report ]; then shift; exec python3 "$SUITE_DIR/scripts/session_report.py" "$@"; fi
            # T-251: nightly bundle (the permanent record): bundle [--date D] [--no-wait] [--force] | bundles | bundle-status | bundle-verify
            case "$1" in
              bundle)        shift; exec python3 "$SUITE_DIR/scripts/session_bundle.py" run "$@" ;;
              bundles)       exec python3 "$SUITE_DIR/scripts/session_bundle.py" list ;;
              bundle-status) shift; exec python3 "$SUITE_DIR/scripts/session_bundle.py" status "$@" ;;
              bundle-verify|verify) shift; exec python3 "$SUITE_DIR/scripts/session_bundle.py" verify "$@" ;;   # T-265: exit 1 on a checksum mismatch
            esac
            [ "$1" = export ] && bash "$SUITE_DIR/scripts/ensure-archive.sh"   # the Insight archive must exist first; no manual systemctl
            exec python3 "$SUITE_DIR/scripts/session_transfer.py" "$@" ;;
  logs)     # T-251: show [--service X --since .. --grep ..] | coverage | journald-conf [--install] | archive-incidents | archive-ops
            need_root logs; exec python3 "$SUITE_DIR/scripts/mm_logs.py" "$@" ;;
  attach)   need_root attach   # let AIAD's Repository tab read a project (read-only), default: this MarketMind
            target="${1:-$SUITE_DIR}"
            exec runuser -u mia -- env HOME=/var/lib/mia XDG_DATA_HOME=/var/lib/aiad /opt/aiad/.venv/bin/ai-router attach "$target" ;;
  detach)   need_root detach   # forget an attached repository and its AIAD index (the repository is not touched, T-156)
            [ -n "${1:-}" ] || { echo "Usage: marketmind detach <path|project-id>"; exit 2; }
            exec runuser -u mia -- env HOME=/var/lib/mia XDG_DATA_HOME=/var/lib/aiad /opt/aiad/.venv/bin/ai-router detach "$1" ;;
  ai)       need_root ai   # providers: check (does Claude/Codex answer or are they limited?) | compare (local vs cloud)
            sub="${1:-check}"; case "$sub" in check|compare) ;; *) echo "Usage: marketmind ai {check|compare}"; exit 2 ;; esac
            exec runuser -u mia -- env HOME=/var/lib/mia XDG_DATA_HOME=/var/lib/aiad \
              $(grep -hE '^[A-Z_]+=' /etc/aiad/aiad.env 2>/dev/null) /opt/aiad/.venv/bin/ai-router providers "$sub" ;;
  *) echo "Usage: marketmind {status|health|verify|incidents [N]|incident [file]|watch mia|aiad|start|stop|restart|maintenance [on|off]|go-no-go|demo-check [--no-ai]|settings [--group g] [--changed] [--json]|drill [coldstart [--restart]]|overview|post-update|archive ensure|ban-list fetch|load|status|engine mode observe|submit|status|update [mia-ref] [--force-reason "why"]|perms check|fix|ai check|compare|attach [path]|detach <path>|data status|bootstrap|export|import|session export|import|list|report|bundle|bundles|verify|logs show|coverage}"; exit 2 ;;
esac
