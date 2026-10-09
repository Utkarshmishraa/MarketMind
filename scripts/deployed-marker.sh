#!/usr/bin/env bash
# Shared .deployed marker writer/reader. Override path only for isolated tests.
MM_DEPLOY_MARKER_PATH="${MM_DEPLOY_MARKER_PATH:-/opt/marketmind/.deployed}"

write_deployed_marker() {
  local sha="${1:-}" gate_result="${2:-}" tmp
  [[ "$sha" =~ ^[0-9a-f]{7,40}$ ]] || { echo "invalid deployed SHA" >&2; return 2; }
  [[ "$gate_result" == PASS ]] || { echo "gate result must be PASS" >&2; return 2; }
  mkdir -p "$(dirname "$MM_DEPLOY_MARKER_PATH")"
  tmp="${MM_DEPLOY_MARKER_PATH}.tmp.$$"
  {
    printf 'sha=%s\n' "$sha"
    printf 'deployed_at=%s\n' "$(date -Is)"
    printf 'gate_result=%s\n' "$gate_result"
  } > "$tmp"
  chmod 0644 "$tmp"
  mv -f "$tmp" "$MM_DEPLOY_MARKER_PATH"
}

read_deployed_marker() {
  if [[ -r "$MM_DEPLOY_MARKER_PATH" ]]; then
    cat "$MM_DEPLOY_MARKER_PATH"
  else
    printf 'not recorded\n'
  fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  case "${1:-}" in
    write) write_deployed_marker "${2:-}" "${3:-}" ;;
    read) read_deployed_marker ;;
    *) echo "Usage: $0 {write SHA PASS|read}" >&2; exit 2 ;;
  esac
fi
