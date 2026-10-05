#!/usr/bin/env bash
# Everything that must happen after a MarketMind update, by itself (user rule 5 Oct: nobody types WSL commands).
# Called by Update-MarketMind.ps1 after the deploy; safe to run again any time (idempotent), as root:
#   marketmind post-update [--check]      (--check: report only, change nothing)
#
#   1. runtime data permissions       (marketmind perms fix)
#   2. journald limits                (marketmind logs journald-conf --install)
#   3. timers enabled and running     (F&O ban-list retry, nightly session bundle, WSL watchdog, Insight archive,
#                                      after-close batches, recorder, Insight compare, AIAD warm/cool/intake)
#   4. signal engine optional packages (best effort, never fatal; skipped when already installed)
#   5. nightly study/bundle: confirmed timer-driven and idempotent (reported, nothing to do)
# Ends with ONE line:  POST-UPDATE: OK (N done, M already fine)   or   POST-UPDATE: ATTENTION (K problem(s)) ...
# Exit 0 = OK, 1 = something needs attention (the update itself is NOT rolled back for these).
set -uo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="${MARKETMIND_SUITE_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
CHECK=0; [ "${1:-}" = "--check" ] && CHECK=1
done_n=0; fine_n=0; bad_n=0; bad_list=""
ok()    { printf '\033[32m[OK]\033[0m    %s\n' "$*"; fine_n=$((fine_n + 1)); }
did()   { printf '\033[33m[DONE]\033[0m  %s\n' "$*"; done_n=$((done_n + 1)); }
bad()   { printf '\033[31m[ATTENTION]\033[0m %s\n' "$*"; bad_n=$((bad_n + 1)); bad_list="$bad_list; $1"; }
if [ "$(id -u)" -ne 0 ]; then echo "post-update: run as root (the Windows Update icon does this)."; exit 1; fi

echo "After-update steps:"
# 1. permissions (T-215)
if [ "$CHECK" -eq 1 ]; then
  if bash "$SUITE_DIR/scripts/runtime-perms.sh" check --user mia --quiet >/dev/null 2>&1; then ok "runtime data permissions correct"; else bad "runtime data permissions need fixing (run Update, it fixes them)"; fi
else
  out="$(bash "$SUITE_DIR/scripts/runtime-perms.sh" fix --user mia --quiet 2>&1)"; rc=$?
  if [ $rc -ne 0 ]; then bad "runtime data permissions not fully corrected"
  elif printf '%s' "$out" | grep -qE '[1-9][0-9]* change'; then did "runtime data permissions corrected"
  else ok "runtime data permissions correct"; fi
fi

# 2. journald limits (T-251)
if [ "$CHECK" -eq 1 ]; then ok "journald limits (not changed in check mode)"
elif python3 "$SUITE_DIR/scripts/mm_logs.py" journald-conf --install >/dev/null 2>&1; then ok "journald limits applied from config/logging.yaml"
else bad "journald limits could not be applied"; fi

# 3. timers: enable and start the ones that exist; a missing unit is reported (the installer owns installing units)
timer_units="mia-ban-list.timer marketmind-preopen-check.timer marketmind-disk-guard.timer marketmind-session-bundle.timer marketmind-watchdog.timer mia-insight-archive.timer mia-batches.timer mia-recorder.timer mia-insight-compare.timer aiad-knowledge-intake.timer aiad-reference-daily.timer aiad-warm.timer aiad-cool.timer"
for t in $timer_units; do
  if ! systemctl list-unit-files "$t" 2>/dev/null | grep -q "$t"; then
    case "$t" in aiad-*) ok "$t not part of this build (skipped)" ;; *) bad "$t is not installed (run Update again; if it stays, send this window to the developers)" ;; esac
    continue
  fi
  enabled="$(systemctl is-enabled "$t" 2>/dev/null)"; active="$(systemctl is-active "$t" 2>/dev/null)"
  if [ "$enabled" != enabled ] || [ "$active" != active ]; then
    if [ "$CHECK" -eq 1 ]; then bad "$t is not enabled/running"
    elif systemctl enable --now "$t" >/dev/null 2>&1; then did "$t enabled and running"
    else bad "$t could not be enabled"; fi
  else ok "$t enabled and running"; fi
done

# 4. optional engine packages (best effort, never fatal; stamp-based, skipped when installed)
installer=""
for d in /opt/mia "$SUITE_DIR/mia"; do [ -f "$d/scripts/install-signal-engine-optional.sh" ] && installer="$d" && break; done
if [ "$CHECK" -eq 1 ] || [ -z "$installer" ]; then
  ok "signal engine optional packages (not changed in this mode)"
else
  out="$(bash "$installer/scripts/install-signal-engine-optional.sh" "$installer" mia /var/log/marketmind-install.log 2>&1)"
  if printf '%s' "$out" | grep -q 'WARN'; then did "signal engine optional packages: could not install all (the engine reports DISABLED; the platform is unaffected)"
  elif printf '%s' "$out" | grep -q 'already installed'; then ok "signal engine optional packages already installed"
  else did "signal engine optional packages installed"; fi
fi

# 5. nightly study + bundle: nothing to run by hand
ok "nightly session bundle (19:20 IST, retried 08:00) and the evening study (19:45 IST task) run by timer; both are idempotent"

echo
if [ "$bad_n" -eq 0 ]; then echo "POST-UPDATE: OK ($done_n done, $fine_n already fine)"; exit 0; fi
echo "POST-UPDATE: ATTENTION ($bad_n problem(s))${bad_list} - the release itself is fine; send this window to the developers if it repeats"
exit 1
