#!/usr/bin/env bash
# T-215: ownership and modes of MarketMind runtime data (databases, -wal/-shm, logs, replay data, caches).
#
#   runtime-perms.sh check   report world-writable paths, paths not owned by the service user, wrong credential modes
#   runtime-perms.sh fix     correct them in place (idempotent; prints what changed)
#
# Options (defaults come from /etc/mia/mia.conf; tests pass a temp tree):
#   --user NAME        service user that owns runtime data (default MIA_USER from mia.conf, else mia)
#   --app-dir DIR      MIA directory (default APP_DIR from mia.conf, else /opt/mia)
#   --root DIR         runtime root to scan (repeatable; replaces the default list)
#   --cred PATH=MODE:OWNER:GROUP   credential file to check/fix (repeatable; replaces the default list)
#   --quiet            fix: print only the summary line
#
# Target state: owner <user>:<user>; directories u=rwx,g=rx,o= plus setgid (2750, T-228 / D-11: the operator is in
# the service group and reads data without sudo; new files inherit the group); files lose group write and
# every "other" bit (0640 from 0644/0777, 0600 stays 0600). The execute bit is removed only from files that were
# world-writable (the blanket 777 left by the Windows/NTFS migration); a real 0755 executable becomes 0750.
# Symlinks are never followed. Credential files are only stat'ed, chown'ed and chmod'ed: never read or printed.
# Credentials are never group-readable (D-11 puts the operator in the service group): .env.local 600 <user>:<user>,
# /etc/mia/*.env and /etc/aiad/aiad.env 600 root:root (systemd reads EnvironmentFile= as root).
#
# Safe while services run: every MIA/AIAD unit runs as the service user, which keeps read/write on every file,
# its -wal/-shm and the directory. Only processes of OTHER users (e.g. a replay started as the operator) lose
# write access, which is the point; run such jobs as the service user (sudo -u mia ...). Reading needs no sudo.
set -uo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH

CONF=/etc/mia/mia.conf
APP_DIR=""; MIA_USER=""
# shellcheck disable=SC1090
[ -r "$CONF" ] && . "$CONF"
APP_DIR="${APP_DIR:-/opt/mia}"; MIA_USER="${MIA_USER:-mia}"

cmd="${1:-check}"; shift || true
ROOTS=(); CREDS=(); QUIET=0
while [ $# -gt 0 ]; do
  case "$1" in
    --user) MIA_USER="$2"; shift 2 ;;
    --app-dir) APP_DIR="$2"; shift 2 ;;
    --root) ROOTS+=("$2"); shift 2 ;;
    --cred) CREDS+=("$2"); shift 2 ;;
    --quiet) QUIET=1; shift ;;
    *) echo "Unknown option $1"; exit 2 ;;
  esac
done
case "$cmd" in check|fix) ;; *) echo "Usage: runtime-perms.sh {check|fix} [--user U] [--app-dir D] [--root DIR]... [--cred PATH=MODE:OWNER:GROUP]..."; exit 2 ;; esac

if [ ${#ROOTS[@]} -eq 0 ]; then
  for d in orchestrator/data trade_tracker/data telegram_bot/data athena/data athena/app/ai/data \
           replay_lab/data replay_lab/reports insight_data/.cache logs; do ROOTS+=("$APP_DIR/$d"); done
  ROOTS+=(/var/lib/mia/insight-data /var/lib/mia/athena-data /var/lib/aiad)
fi
if [ ${#CREDS[@]} -eq 0 ]; then
  CREDS=("/var/lib/mia/kite.env=600:$MIA_USER:$MIA_USER"
         "$APP_DIR/athena/app/ai/.env.local=600:$MIA_USER:$MIA_USER"
         "/etc/mia/athena.env=600:root:root" "/etc/mia/orchestrator.env=600:root:root"   # D-11: hold AIAD_CLIENT_TOKEN
         "/etc/aiad/aiad.env=600:root:root")   # F-7: may hold a provider key one day; systemd (root) still reads it
fi

id "$MIA_USER" >/dev/null 2>&1 || { echo "perms: service user '$MIA_USER' does not exist"; exit 2; }
GROUP="$(id -gn "$MIA_USER")"
IS_ROOT=0; [ "$(id -u)" -eq 0 ] && IS_ROOT=1
if [ "$cmd" = fix ] && [ "$IS_ROOT" -eq 0 ] && [ "$(id -un)" != "$MIA_USER" ]; then
  echo "perms: fix must run as root (or as $MIA_USER on a test tree); Update MarketMind and Repair MarketMind run it for you"; exit 1
fi

G='\033[32m'; Y='\033[33m'; R='\033[31m'; N='\033[0m'
problems=0; changed=0
say() { [ "$QUIET" -eq 1 ] || printf "$@"; }

# Refuse anything that is not a dedicated data directory (a bad --root or APP_DIR must never chmod a system tree).
safe_root() {
  case "$1" in /*) ;; *) return 1 ;; esac
  case "$1" in /etc/*|/usr/*|/bin/*|/sbin/*|/lib*|/boot/*|/proc/*|/sys/*|/dev/*|/mnt/*|/root/*) return 1 ;; esac
  # At least three path components (/var/lib/aiad, /opt/marketmind/mia/...): never /, /opt, /var/lib, /opt/mia.
  [ "$(printf '%s' "$1" | tr -cd / | wc -c)" -ge 3 ] || return 1
  [ "$1" != "$(readlink -f "$APP_DIR")" ] || return 1
  [ "$1" != "$(readlink -f "${HOME:-/nonexistent}")" ]
}

for root in "${ROOTS[@]}"; do
  [ -e "$root" ] || continue
  real="$(readlink -f "$root")"
  if ! safe_root "$real" || [ ! -d "$real" ]; then
    printf "${R}[SKIP]${N} %s -> %s is not a dedicated data directory\n" "$root" "$real"; problems=$((problems+1)); continue
  fi
  if [ "$cmd" = check ]; then
    ww="$(find "$real" \( -type f -o -type d \) -perm -0002 2>/dev/null | wc -l)"
    oth="$(find "$real" ! -type l -perm /0007 2>/dev/null | wc -l)"
    foreign="$(find "$real" ! -type l \( ! -user "$MIA_USER" -o ! -group "$GROUP" \) 2>/dev/null | wc -l)"
    nosgid="$(find "$real" -type d ! -perm -2000 2>/dev/null | wc -l)"
    unreadable="$(find "$real" -type d ! -readable -print -quit 2>/dev/null)"
    if [ "$ww" -eq 0 ] && [ "$foreign" -eq 0 ] && [ "$oth" -eq 0 ] && [ "$nosgid" -eq 0 ]; then
      printf "${G}[PASS]${N} %s\n" "$real"
    else
      problems=$((problems+1))
      printf "${R}[FAIL]${N} %s: %s world-writable, %s other-accessible, %s not owned by %s:%s, %s directories without setgid\n" \
        "$real" "$ww" "$oth" "$foreign" "$MIA_USER" "$GROUP" "$nosgid"
      find "$real" \( -type f -o -type d \) -perm -0002 2>/dev/null | head -5 | sed 's/^/         world-writable: /'
      find "$real" ! -type l \( ! -user "$MIA_USER" -o ! -group "$GROUP" \) -printf '         owner %u:%g: %p\n' 2>/dev/null | head -5
    fi
    [ -n "$unreadable" ] && printf "${Y}[WARN]${N} %s: cannot read %s (run as root for a full check)\n" "$real" "$unreadable"
    continue
  fi
  # fix: ownership first (so the service user keeps access), then modes. Each find touches only paths that differ.
  n=0
  if [ "$IS_ROOT" -eq 1 ]; then
    c="$(find "$real" \( ! -user "$MIA_USER" -o ! -group "$GROUP" \) -print -exec chown -h "$MIA_USER:$GROUP" {} + 2>/dev/null | wc -l)"
    n=$((n+c))
  fi
  # World-writable regular files: the NTFS blanket mode; no real executable is 0777, so drop x as well.
  c="$(find "$real" -type f -perm -0002 -print -exec chmod u=rw,g=r,o= {} + 2>/dev/null | wc -l)"; n=$((n+c))
  c="$(find "$real" ! -type l ! -type d \( -perm /0027 -o ! -perm -0600 \) -print -exec chmod u+rw,g-w,o-rwx {} + 2>/dev/null | wc -l)"; n=$((n+c))
  c="$(find "$real" -type d \( -perm /0027 -o ! -perm -2750 \) -print -exec chmod u+rwx,g+rxs,g-w,o-rwx {} + 2>/dev/null | wc -l)"; n=$((n+c))
  changed=$((changed+n))
  if [ "$n" -gt 0 ]; then say "${Y}[FIX]${N}  %s: %s change(s)\n" "$real" "$n"; else say "${G}[OK]${N}   %s\n" "$real"; fi
done

# Credential files: stat, chown and chmod only — the contents are never opened.
for spec in "${CREDS[@]}"; do
  path="${spec%%=*}"; rest="${spec#*=}"; mode="${rest%%:*}"; rest="${rest#*:}"; owner="${rest%%:*}"; group="${rest#*:}"
  [ -e "$path" ] || continue
  [ -L "$path" ] && { printf "${R}[FAIL]${N} %s is a symlink; fix by hand\n" "$path"; problems=$((problems+1)); continue; }
  have="$(stat -c '%a %U %G' "$path")"
  if [ "$have" = "$mode $owner $group" ]; then
    [ "$cmd" = check ] && printf "${G}[PASS]${N} %s (%s)\n" "$path" "$have"; continue
  fi
  if [ "$cmd" = check ]; then
    printf "${R}[FAIL]${N} %s is %s; expected %s %s %s\n" "$path" "$have" "$mode" "$owner" "$group"; problems=$((problems+1)); continue
  fi
  if [ "$IS_ROOT" -eq 1 ]; then chown "$owner:$group" "$path"; fi
  chmod "$mode" "$path"
  changed=$((changed+1)); say "${Y}[FIX]${N}  %s: %s -> %s\n" "$path" "$have" "$(stat -c '%a %U %G' "$path")"
done

if [ "$cmd" = check ]; then
  if [ "$problems" -eq 0 ]; then echo "perms: runtime data is owned by $MIA_USER and not world-accessible"; exit 0; fi
  echo "perms: $problems problem(s). Update MarketMind (or Repair MarketMind) fixes them in place; safe while services run"; exit 1
fi
echo "perms: $changed change(s) applied (owner $MIA_USER:$GROUP, directories 2750, files 0640, credentials 600)"
[ "$problems" -eq 0 ]
