# Sourced by release-gate.sh and precheck.sh (T-659, 10 Oct 2026).
# The gate and precheck link the DEPLOYED node_modules into their work copy. A commit that adds or changes a dependency
# (package-lock.json differs from the deployed one) could then never be tested before it was deployed (T-648's
# @axe-core/playwright: every client e2e spec aborted with "Cannot find module"). nm_for prints the node_modules to link:
# the deployed one when the locks match, otherwise a clean `npm ci` of the commit's lock in a cache keyed by its hash.
# Never writes into the deploy. Prints nothing (caller falls back to the deployed folder) when npm is missing or fails.
# T-2135 (29 Oct 2026): "matches" means the INSTALLED packages match the commit's lock (scripts/nm-check.cjs), not that
# a lock file sits beside them: the shared WSL node_modules had xlsx 0.18.5 while the lock pins 0.20.3. Falling back to
# a mismatched folder prints nm-check's [FAIL] line naming each package. Without node it compares the lock files.
# T-2290 (29 Oct 2026): the candidate is optional. Every script calls `nm_for <app dir>` with none (or a CLIENT_NM
# override) and gets the cached `npm ci` of its own lock; no script reads the stale shared WSL web
# node_modules (COMMANDS.md known problem 21).
NM_CHECK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/nm-check.cjs"
NM_CACHE_ROOT="${NM_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-nm}"
nm_for() {   # nm_for <app dir in the work copy> [candidate node_modules, e.g. a CLIENT_NM override]
  local app="$1" deployed="${2:-}" lock hash dest tmp
  lock="$app/package-lock.json"
  [ -f "$lock" ] || { echo "$deployed"; return 0; }
  if [ -z "$deployed" ] || [ ! -d "$deployed" ]; then deployed=""
  elif command -v node >/dev/null 2>&1 && [ -f "$NM_CHECK" ]; then
    node "$NM_CHECK" "$lock" "$deployed" 2>/dev/null && { echo "$deployed"; return 0; }
  elif cmp -s "$lock" "$(dirname "$deployed")/package-lock.json"; then echo "$deployed"; return 0; fi
  # T-3026 (owner 6 Nov 2026: 53 GB of copies slowed the PC): the cache is keyed by the lock's hash ONLY. It was keyed by
  # "<work-copy folder name>-<hash>", so every agent / gate work copy (vt2873, t3010-web, ...) installed the same lock
  # again (105 folders, ~0.5 GB each, never removed). Each use refreshes the folder's time; nm_prune keeps the newest
  # NM_CACHE_KEEP (default 3) and drops the rest, old-style names included. A cache, not data: npm ci rebuilds it.
  hash="$(sha256sum "$lock" | cut -c1-16)"; dest="$NM_CACHE_ROOT/$hash"
  if [ ! -x "$dest/node_modules/.bin/vitest" ] && [ ! -x "$dest/node_modules/.bin/next" ]; then
    command -v npm >/dev/null 2>&1 || return 0
    mkdir -p "$NM_CACHE_ROOT"; tmp="$(mktemp -d "$NM_CACHE_ROOT/.build.XXXXXX")"
    cp "$app/package.json" "$lock" "$tmp/"
    if (cd "$tmp" && timeout 900 npm ci --no-audit --no-fund >"$tmp/npm-ci.log" 2>&1); then
      rm -rf "$dest"; mv "$tmp" "$dest"
    else echo "[nm-cache] npm ci failed for $lock (log $tmp/npm-ci.log)${deployed:+; using $deployed}" >&2
      [ -n "$deployed" ] && command -v node >/dev/null 2>&1 && [ -f "$NM_CHECK" ] && node "$NM_CHECK" "$lock" "$deployed"
      return 0; fi
  fi
  [ -n "$deployed" ] && echo "[nm-cache] $(basename "$app"): $deployed does not match package-lock; using $dest/node_modules" >&2
  touch "$dest"; nm_prune "$dest"
  echo "$dest/node_modules"
}
nm_prune() {   # nm_prune [folder to keep]: keep the NM_CACHE_KEEP most recently used cache folders, never the one in use
  local keep="${NM_CACHE_KEEP:-3}" inuse="${1:-}" n=0 d
  [ -d "$NM_CACHE_ROOT" ] || return 0
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    n=$((n + 1)); [ "$d" = "$inuse" ] && continue
    [ "$n" -le "$keep" ] && continue
    rm -rf -- "$d"
  done < <(ls -1dt "$NM_CACHE_ROOT"/*/ 2>/dev/null | sed 's#/$##')
  find "$NM_CACHE_ROOT" -maxdepth 1 -name '.build.*' -mmin +60 -exec rm -rf -- {} + 2>/dev/null
  return 0
}
