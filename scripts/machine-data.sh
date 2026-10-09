#!/usr/bin/env bash
# Per-machine data (gitignored, so never shared through git): replay catalogue + universe bars, 1-minute history,
# backtest cache. Two machines on the same commit differ when one of them lacks this data (T-206).
#
#   marketmind data status              what this machine has (same lines as `marketmind verify` readiness)
#   marketmind data bootstrap [--now]   build it from this machine's own Kite login (runs the after-close batch
#                                       once; it catches up every missed session). Refused 08:45-15:45 IST on
#                                       weekdays (shares the live session's Kite limits) unless --now.
#   marketmind data export <file.tgz>   copy it to another machine (no databases, no .env or token files)
#   marketmind data import <file.tgz>
set -u
DATA=/opt/marketmind/mia/replay_lab/data
cmd="${1:-status}"; shift || true
case "$cmd" in
  status)
    for d in catalogue universe/day universe/15minute minute_history/minute backtest; do
      n=$(find "$DATA/$d" -maxdepth 1 -type f 2>/dev/null | wc -l)
      newest=$(find "$DATA/$d" -maxdepth 1 -type f -printf '%TY-%Tm-%Td\n' 2>/dev/null | sort | tail -1)
      printf '%-24s %6s files  newest %s\n' "$d" "$n" "${newest:-—}"
    done ;;
  bootstrap)
    hm=$(TZ=Asia/Kolkata date +%H%M); dow=$(TZ=Asia/Kolkata date +%u)
    if [ "${1:-}" != "--now" ] && [ "$dow" -le 5 ] && [ "$hm" -ge 0845 ] && [ "$hm" -le 1545 ]; then
      echo "Refusing during the market session (Kite limits are shared with the live scanner). Run after 15:45, or add --now."
      exit 2
    fi
    echo "Building this machine's data from its own Kite login (Kite must be logged in today) ..."
    systemctl start --wait mia-batches.service; rc=$?
    journalctl -u mia-batches --since '-3h' --no-pager | grep -E 'job|SUCCEEDED|FAILED|SKIPPED|complete' | tail -25
    # User 8 Oct 2026 (T-410): the nightly batch keeps only the last few sessions, which leaves the signal engine in
    # WARMUP for weeks (its 15m EMA200 needs ~26 sessions of 1-minute history). Fetch ~30 trading sessions once
    # (45 calendar days; merges with stored files, read-only Kite historical calls through the shared limiter).
    days="${BOOTSTRAP_HISTORY_DAYS:-45}"
    from=$(TZ=Asia/Kolkata date -d "-${days} days" +%F); to=$(TZ=Asia/Kolkata date -d "-1 day" +%F)
    echo "Fetching 1-minute history $from .. $to (about 30 sessions) ..."
    u=$(systemctl show mia-batches -p User --value); u=${u:-mia}
    # D-11: orchestrator.env is 600 root:root, so root loads it and runuser (no login shell) keeps the environment.
    R=""; [ "$(id -u)" -eq 0 ] || R=sudo
    $R bash -c "set -a; [ -r /etc/mia/orchestrator.env ] && . /etc/mia/orchestrator.env; set +a; cd /opt/mia && exec runuser -u $u -- .venv/bin/python -m replay_lab.tools.fetch_minute_history --from $from --to $to"       || { echo "1-minute history fill FAILED (see above); the nightly batch keeps adding sessions."; rc=1; }
    "$0" status; exit $rc ;;
  export)
    out="${1:?usage: marketmind data export <file.tgz>}"
    tar -C "$DATA" --exclude='*.sqlite3*' --exclude='*.db' --exclude='.env*' --exclude='*token*' -czf "$out" . \
      && echo "Wrote $out ($(du -h "$out" | cut -f1)). Copy it to the other machine and run: marketmind data import $out" ;;
  import)
    in="${1:?usage: marketmind data import <file.tgz>}"
    if tar -tzf "$in" | grep -qE '(\.sqlite3|\.db|\.env|token)'; then echo "Refusing: the archive contains databases or secrets."; exit 1; fi
    tar -C "$DATA" -xzf "$in" && chown -R mia:mia "$DATA" && echo "Imported into $DATA" && "$0" status ;;
  *) echo "Usage: marketmind data {status|bootstrap [--now]|export <file>|import <file>}"; exit 2 ;;
esac
