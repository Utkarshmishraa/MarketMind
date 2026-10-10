# Sourced by release-gate.sh and precheck.sh (T-659, 10 Oct 2026).
# The gate and precheck link the DEPLOYED node_modules into their work copy. A commit that adds or changes a dependency
# (package-lock.json differs from the deployed one) could then never be tested before it was deployed (T-648's
# @axe-core/playwright: every client e2e spec aborted with "Cannot find module"). nm_for prints the node_modules to link:
# the deployed one when the locks match, otherwise a clean `npm ci` of the commit's lock in a cache keyed by its hash.
# Never writes into the deploy. Prints nothing (caller falls back to the deployed folder) when npm is missing or fails.
NM_CACHE_ROOT="${NM_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-nm}"
nm_for() {   # nm_for <app dir in the work copy> <deployed node_modules>
  local app="$1" deployed="$2" lock hash dest tmp
  lock="$app/package-lock.json"
  if [ ! -f "$lock" ] || cmp -s "$lock" "$(dirname "$deployed")/package-lock.json"; then echo "$deployed"; return 0; fi
  hash="$(sha256sum "$lock" | cut -c1-16)"; dest="$NM_CACHE_ROOT/$(basename "$app")-$hash"
  if [ ! -x "$dest/node_modules/.bin/vitest" ] && [ ! -x "$dest/node_modules/.bin/next" ]; then
    command -v npm >/dev/null 2>&1 || return 0
    mkdir -p "$NM_CACHE_ROOT"; tmp="$(mktemp -d "$NM_CACHE_ROOT/.build.XXXXXX")"
    cp "$app/package.json" "$lock" "$tmp/"
    if (cd "$tmp" && timeout 900 npm ci --no-audit --no-fund >"$tmp/npm-ci.log" 2>&1); then
      rm -rf "$dest"; mv "$tmp" "$dest"
    else echo "[nm-cache] npm ci failed for $lock (log $tmp/npm-ci.log); using the deployed node_modules" >&2; return 0; fi
  fi
  echo "[nm-cache] $(basename "$app"): package-lock differs from the deployed one; using $dest/node_modules" >&2
  echo "$dest/node_modules"
}
