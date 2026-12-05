#!/usr/bin/env bash
# T-2123: the syntax check of changed files, one copy for every gate (scripts/dev-gate.sh, scripts/impact-gate.sh).
#   bash scripts/syntax-check.sh <tree> <changed list file>      (exit 0 = every changed file parses, 1 = one does not)
# Python py_compile, node --check, bash -n, YAML / JSON load, and PowerShell's own parser through WSL interop (T-1136:
# a broken scripts/mm.ps1 was committed; skipped where there is no Windows PowerShell). A deleted file is skipped.
set -u
TREE="${1:?usage: syntax-check.sh <tree> <changed list file>}"; LIST="${2:?changed list file}"
CORE_PY="${CORE_PY:-/opt/marketmind/mia/.venv/bin/python}"
ps_parse() {
  command -v powershell.exe >/dev/null 2>&1 || return 0
  local w; w="$(cygpath -w "$1" 2>/dev/null || wslpath -w "$1" 2>/dev/null || echo "$1")"
  powershell.exe -NoProfile -NonInteractive -Command "\$e = \$null; [void][System.Management.Automation.Language.Parser]::ParseFile('$w', [ref]\$null, [ref]\$e); exit [int](\$e.Count -gt 0)" >/dev/null 2>&1
}
bad=0; n=0
while IFS= read -r f; do
  [ -n "$f" ] && [ -f "$TREE/$f" ] || continue
  case "$f" in
    *.py) n=$((n + 1)); "$CORE_PY" -m py_compile "$TREE/$f" 2>/dev/null || { echo "[FAIL] python syntax: $f"; bad=1; } ;;
    *.js|*.cjs|*.mjs) n=$((n + 1)); node --check "$TREE/$f" >/dev/null 2>&1 || { echo "[FAIL] js syntax: $f"; bad=1; } ;;
    *.sh) n=$((n + 1)); bash -n "$TREE/$f" 2>/dev/null || { echo "[FAIL] shell syntax: $f"; bad=1; } ;;
    *.ps1) n=$((n + 1)); ps_parse "$TREE/$f" || { echo "[FAIL] powershell syntax: $f"; bad=1; } ;;
    *.yaml|*.yml) n=$((n + 1)); "$CORE_PY" -c "import sys,yaml; yaml.safe_load(open(sys.argv[1]))" "$TREE/$f" 2>/dev/null || { echo "[FAIL] yaml: $f"; bad=1; } ;;
    *.json) n=$((n + 1)); "$CORE_PY" -c "import sys,json; json.load(open(sys.argv[1]))" "$TREE/$f" 2>/dev/null || { echo "[FAIL] json: $f"; bad=1; } ;;
  esac
done <"$LIST"
[ "$bad" = 0 ] && echo "[PASS] syntax — $n changed file(s) parse"
exit "$bad"
