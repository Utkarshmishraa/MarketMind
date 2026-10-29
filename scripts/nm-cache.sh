# Sourced by release-gate.sh and precheck.sh (T-659, 10 Oct 2026).
# The gate and precheck link the DEPLOYED node_modules into their work copy. A commit that adds or changes a dependency
# (package-lock.json differs from the deployed one) could then never be tested before it was deployed (T-648's
# @axe-core/playwright: every client e2e spec aborted with "Cannot find module"). nm_for prints the node_modules to link:
# the deployed one when the locks match, otherwise a clean `npm ci` of the commit's lock in a cache keyed by its hash.
# Never writes into the deploy. Prints nothing (caller falls back to the deployed folder) when npm is missing or fails.
# T-2135 (29 Oct 2026): "matches" means the INSTALLED packages match the commit's lock (scripts/nm-check.cjs), not that
# a lock file sits beside them: the shared WSL node_modules had xlsx 0.18.5 while the lock pins 0.20.3. Falling back to
# a mismatched folder prints nm-check's [FAIL] line naming each package. Without node it compares the lock files.
NM_CHECK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/nm-check.cjs"
NM_CACHE_ROOT="${NM_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-nm}"
nm_for() {   # nm_for <app dir in the work copy> <deployed node_modules>
  local app="$1" deployed="$2" lock hash dest tmp
  lock="$app/package-lock.json"
  [ -f "$lock" ] || { echo "$deployed"; return 0; }
  if command -v node >/dev/null 2>&1 && [ -f "$NM_CHECK" ]; then
    node "$NM_CHECK" "$lock" "$deployed" 2>/dev/null && { echo "$deployed"; return 0; }
  elif cmp -s "$lock" "$(dirname "$deployed")/package-lock.json"; then echo "$deployed"; return 0; fi
  hash="$(sha256sum "$lock" | cut -c1-16)"; dest="$NM_CACHE_ROOT/$(basename "$app")-$hash"
  if [ ! -x "$dest/node_modules/.bin/vitest" ] && [ ! -x "$dest/node_modules/.bin/next" ]; then
    command -v npm >/dev/null 2>&1 || return 0
    mkdir -p "$NM_CACHE_ROOT"; tmp="$(mktemp -d "$NM_CACHE_ROOT/.build.XXXXXX")"
    cp "$app/package.json" "$lock" "$tmp/"
    if (cd "$tmp" && timeout 900 npm ci --no-audit --no-fund >"$tmp/npm-ci.log" 2>&1); then
      rm -rf "$dest"; mv "$tmp" "$dest"
    else echo "[nm-cache] npm ci failed for $lock (log $tmp/npm-ci.log); using the deployed node_modules" >&2
      command -v node >/dev/null 2>&1 && [ -f "$NM_CHECK" ] && node "$NM_CHECK" "$lock" "$deployed"; return 0; fi
  fi
  echo "[nm-cache] $(basename "$app"): the deployed node_modules do not match package-lock; using $dest/node_modules" >&2
  echo "$dest/node_modules"
}
