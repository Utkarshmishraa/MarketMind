#!/usr/bin/env bash
# T-228 / D-11 (user 9 Oct 2026): the operator (the human's WSL login user; never root, never the service user) joins
# the service group so it can READ runtime databases and logs without sudo. Runtime directories are setgid 2750 and
# files 640 (scripts/runtime-perms.sh); credentials are 600 and never group-readable, so group membership exposes no
# secret.
#
#   operator-group.sh detect                print the operator's user name (nothing when there is none)
#   operator-group.sh apply                 add the operator to the group (root; idempotent; never fails the caller)
#
# Options: --group NAME (default mia)  --service-user NAME (default mia)  --operator NAME (explicit)
#          --passwd FILE (default /etc/passwd; tests pass a fake one)
# Detection order: --operator, MM_OPERATOR, SUDO_USER, then the first account with uid 1000-59999 and a login shell.
set -uo pipefail
cmd="${1:-detect}"; shift || true
GROUP=mia; SVC=mia; OPERATOR="${MM_OPERATOR:-}"; PASSWD=/etc/passwd
while [ $# -gt 0 ]; do
  case "$1" in
    --group) GROUP="$2"; shift 2 ;;
    --service-user) SVC="$2"; shift 2 ;;
    --operator) OPERATOR="$2"; shift 2 ;;
    --passwd) PASSWD="$2"; shift 2 ;;
    *) echo "Unknown option $1"; exit 2 ;;
  esac
done
case "$cmd" in detect|apply) ;; *) echo "Usage: operator-group.sh {detect|apply} [--group G] [--service-user U] [--operator NAME] [--passwd FILE]"; exit 2 ;; esac

# A candidate is valid when it is a real login account in PASSWD that is neither root nor the service user.
valid() {
  [ -n "$1" ] && [ "$1" != root ] && [ "$1" != "$SVC" ] || return 1
  awk -F: -v u="$1" '$1 == u && $3 >= 1000 && $3 < 60000 && $7 !~ /(nologin|false)$/ { found = 1 } END { exit !found }' "$PASSWD"
}
detect() {
  local c
  for c in "$OPERATOR" "${SUDO_USER:-}"; do valid "$c" && { echo "$c"; return 0; }; done
  c="$(awk -F: '$3 >= 1000 && $3 < 60000 && $7 !~ /(nologin|false)$/ { print $1; exit }' "$PASSWD")"
  valid "$c" && echo "$c"
  return 0
}

op="$(detect)"
if [ "$cmd" = detect ]; then [ -n "$op" ] && echo "$op"; exit 0; fi

[ "$(id -u)" -eq 0 ] || { echo "operator-group: apply must run as root"; exit 1; }
[ -n "$op" ] || { echo "operator-group: no operator account found (uid >= 1000); skipped"; exit 0; }
getent group "$GROUP" >/dev/null 2>&1 || { echo "operator-group: group $GROUP does not exist; skipped"; exit 0; }
if id -nG "$op" 2>/dev/null | tr ' ' '\n' | grep -qxF "$GROUP"; then
  echo "operator-group: $op already in group $GROUP"; exit 0
fi
if usermod -aG "$GROUP" "$op"; then
  echo "operator-group: added $op to group $GROUP (takes effect at the next WSL login: wsl --shutdown, then reopen)"
else
  echo "operator-group: could not add $op to group $GROUP"; exit 1
fi
