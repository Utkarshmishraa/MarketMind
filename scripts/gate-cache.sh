# T-1708: the incremental release gate (sourced by scripts/release-gate.sh after its job table; bash only).
#
# A suite that PASSED is stamped with a key; a later gate whose key for that suite is the same skips it and prints
# "[PASS] <suite> — cached: ...". The key is a sha256 of:
#   * the suite's inputs: the git tree ids (git ls-tree) of the directories it can read in the gated commit. Python
#     suites, ops, smoke, the Docker context and the Windows script tests read across the whole repository (their tests
#     open docs/, deploy/, core/web/, ai/ ...), so their input is the commit's root tree: any change re-runs them. The
#     browser / JavaScript jobs read FRONT_INPUTS only (tests/ops/test_t1708_gate_cache.py fails when a JavaScript file
#     there names a path outside it), so a Python-only change skips them;
#   * the interpreters and installed packages (MIA_PY / AIAD_PY distributions, node, the client node_modules, the
#     Playwright browsers), the suite's command line, and the UTC day (date-driven tests never pass from yesterday).
# Never a false pass: when anything is unsure the suite runs. The cache is OFF (everything runs) with GATE_NO_CACHE=1,
# when no full uncached gate passed in the last GATE_CACHE_MAX_AGE_DAYS (7) days, or when the commit changes a compose
# file, a Dockerfile or a dependency manifest since that run. The guards (step 0) never come from the cache.

FRONT_INPUTS=(core/web core/ideas/ai_text.py core/ideas/regime_vocab.py core/config core/tests tests/e2e docs/designs
              docs/architecture deploy scripts tools/channel-extension)   # T-2522: fact-homes reads the regime codes the server sends; T-4238: the extension's reader is run by a Vitest file
# job ids whose inputs are FRONT_INPUTS (the rest: the whole tree)
gate_cache_front() { case "$1" in clientbuild|cliente2e|vitest|djs|e2enode|ui-*) return 0 ;; esac; return 1; }
# files whose change turns the cache off until the next full uncached pass (git pathspecs)
CACHE_OFF_PATHS=(':(glob)**/compose*.yaml' ':(glob)**/Dockerfile*' ':(glob)**/package.json' ':(glob)**/package-lock.json'
                 ':(glob)**/requirements*.txt' ':(glob)**/pyproject.toml' 'core/requirements')

_gc_git() { git -c safe.directory='*' -C "$REPO" "$@"; }
_gc_sha() { sha256sum | cut -c1-64; }

gate_cache_init() {   # sets CACHE_ON (0/1), CACHE_WHY, CACHE_DIR and, when they can be computed, CACHE_ENV / ALL / FRONT
  # (the keys are computed even with the cache off, so the suites that pass are stamped for the next gate)
  CACHE_ON=0; CACHE_ENV=""; CACHE_DIR="$GATE_CACHE/stamps"
  mkdir -p "$CACHE_DIR" 2>/dev/null || { CACHE_DIR=""; CACHE_WHY="cannot create $GATE_CACHE/stamps"; return 0; }
  find "$CACHE_DIR" -maxdepth 1 -type f -name 'k-*' -mtime +8 -delete 2>/dev/null
  CACHE_ALL="$(_gc_git rev-parse "$COMMIT^{tree}")" || { CACHE_WHY="no tree for $COMMIT"; return 0; }
  CACHE_FRONT="$(_gc_git ls-tree "$COMMIT" -- "${FRONT_INPUTS[@]}" | _gc_sha)"
  CACHE_ENV="$( {
      date -u +%F
      for py in "$MIA_PY" "$AIAD_PY"; do
        echo "$py $(readlink -f "$py" 2>/dev/null)"
        "$py" -c 'import sys, importlib.metadata as m; print(sys.version); print(sorted((d.metadata["Name"] or "", d.version) for d in m.distributions()))' 2>&1
      done
      node --version 2>&1
      echo "$CLIENT_NM $(readlink -f "$CLIENT_NM" 2>/dev/null) $(stat -c %Y "$CLIENT_NM/.package-lock.json" 2>/dev/null)"
      # T-1708 (live 25 Oct: an unset variable here under set -u left no key, 0 of 21 suites reused): the Playwright
      # package versions from the client node_modules and the installed browser builds
      cat "$CLIENT_NM/playwright-core/package.json" "$CLIENT_NM/@playwright/test/package.json" 2>/dev/null | _gc_sha
      echo "browsers $(ls "${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" 2>/dev/null | tr '\n' ' ')"
      echo "SIGNAL_ENGINE_REQUIRE_STACK=${SIGNAL_ENGINE_REQUIRE_STACK:-}"
    } | _gc_sha)"
  local marker="$CACHE_DIR/uncached-pass" when last age max="${GATE_CACHE_MAX_AGE_DAYS:-7}" dep
  if [ "${GATE_NO_CACHE:-0}" = 1 ]; then CACHE_WHY="GATE_NO_CACHE=1"; return 0; fi
  if ! read -r when last <"$marker" 2>/dev/null || ! [[ "$when" =~ ^[0-9]+$ ]]; then
    CACHE_WHY="no full uncached gate has passed yet"; return 0; fi
  age=$(( ($(date +%s) - when) / 86400 ))
  if [ "$age" -ge "$max" ]; then CACHE_WHY="the last full uncached gate is $age days old (weekly full run)"; return 0; fi
  if ! _gc_git cat-file -e "$last^{commit}" 2>/dev/null; then CACHE_WHY="the last uncached commit ${last:0:8} is unknown"; return 0; fi
  dep="$(_gc_git diff --name-only "$last" "$COMMIT" -- "${CACHE_OFF_PATHS[@]}" 2>/dev/null)" \
    || { CACHE_WHY="cannot diff against ${last:0:8}"; return 0; }
  if [ -n "$dep" ]; then CACHE_WHY="compose / Docker / dependency files changed since ${last:0:8}: $(echo $dep | cut -c1-120)"; return 0; fi
  CACHE_ON=1; CACHE_WHY="stamps of passing suites with unchanged inputs (last full uncached gate ${last:0:8}, $age d ago)"
}

gate_cache_units() {   # the cacheable units in ORDER: suites and single browser scripts (not plans, shards, uiagg)
  local id
  for id in "${ORDER[@]}"; do
    case "$id" in *-plan|uiagg) continue ;; esac
    [[ "$id" =~ ^(.+)-s[0-9]+$ ]] && [ -n "${SHARDED[${BASH_REMATCH[1]}]:-}" ] && continue
    echo "$id"
  done
}
gate_cache_subjobs() {   # unit -> the unit and its plan / shard jobs
  local k; echo "$1"
  if [ -n "${SHARDED[$1]:-}" ]; then echo "$1-plan"; for k in $(seq 1 "${SHARDED[$1]}"); do echo "$1-s$k"; done; fi
}
gate_cache_key() {   # unit -> its key
  local id="$1" inputs="$CACHE_ALL"
  gate_cache_front "$id" && inputs="front:$CACHE_FRONT"
  printf '%s\n' "v1" "$id" "$inputs" "$CACHE_ENV" "${PYDEF[$id]:-${JC[$id]}}" "${SPLITCMD[$id]:+split}" | sed "s#$ROOT#@#g" | _gc_sha
}

gate_cache_plan() {   # fills CKEY[unit] and CHIT[unit]; a unit some running job depends on is never taken from the cache
  local id d changed=1
  [ -n "$CACHE_ENV" ] || return 0
  while IFS= read -r id; do
    CKEY[$id]="$(gate_cache_key "$id")"
    [ "$CACHE_ON" = 1 ] && [ -f "$CACHE_DIR/k-${CKEY[$id]}" ] && CHIT[$id]=1
  done < <(gate_cache_units)
  while [ "$changed" = 1 ]; do   # e.g. the client e2e needs this run's next build: a cached build with a running e2e runs
    changed=0
    for id in "${ORDER[@]}"; do
      [ -n "${CHIT[$id]:-}" ] && continue
      [[ "$id" =~ ^(.+)-(plan|s[0-9]+)$ ]] && [ -n "${CHIT[${BASH_REMATCH[1]}]:-}" ] && continue
      [ "$id" = uiagg ] && continue   # it only reads the scripts' status files
      for d in ${JD[$id]}; do
        [ -n "${CHIT[$d]:-}" ] && { unset "CHIT[$d]"; changed=1; }
      done
    done
  done
}
