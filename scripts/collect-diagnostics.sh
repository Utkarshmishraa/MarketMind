#!/usr/bin/env bash
# Collect what the developers need to debug a machine (GPU/model loading, 500s on News and other pages) in one
# file, without secrets. Run on the machine with the problem, then send the file's contents:
#
#   wsl -d Ubuntu-22.04 -u root -- bash /opt/marketmind/scripts/collect-diagnostics.sh
#
# Never prints tokens, keys or env files; journal lines are filtered for key/token/secret patterns.
set -u
OUT="/tmp/marketmind-diagnostics-$(date +%Y%m%d-%H%M%S).txt"
redact() { sed -E 's/((api[_-]?key|access[_-]?token|secret|password|authorization|bearer|token)["'\'' :=]+)[^"'\'' ,}]+/\1<redacted>/Ig'; }
section() { echo; echo "===== $* ====="; }
run() { echo "\$ $*"; timeout 120 "$@" 2>&1 | redact | tail -n 80; }
if [ -r /etc/mia/orchestrator.env ]; then
  MARKETMIND_API_TOKEN="$(sed -n 's/^MARKETMIND_API_TOKEN=//p' /etc/mia/orchestrator.env | tail -1)"
  export MARKETMIND_API_TOKEN
fi

{
  section "machine"
  run date -Is
  run uname -r
  run free -g
  run df -h /opt /var/lib
  run git -c safe.directory='*' -C /opt/marketmind log --oneline -1

  section "GPU as seen from WSL"
  if command -v nvidia-smi >/dev/null 2>&1; then run nvidia-smi
  elif [ -x /usr/lib/wsl/lib/nvidia-smi ]; then run /usr/lib/wsl/lib/nvidia-smi
  else echo "nvidia-smi NOT FOUND inside WSL (AIAD then cannot see free VRAM)"; fi
  run ls -l /usr/lib/wsl/lib/

  section "Ollama"
  if command -v ollama >/dev/null 2>&1; then
    run ollama --version
    run systemctl status ollama --no-pager -n 0
    run ollama list
    echo "--- loading the analysis model with a short prompt (watch PROCESSOR: GPU vs CPU) ---"
    model="$(ollama list 2>/dev/null | awk 'NR>1 && $1 ~ /qwen3.5:9b-q8_0|qwen3.5:9b|qwen3:14b|qwen3:8b/ {print $1; exit}')"
    if [ -n "$model" ]; then
      ( timeout 180 ollama run "$model" "reply with the single word ok" --verbose >/tmp/ollama-run.txt 2>&1 & )
      sleep 25; run ollama ps
      sleep 20; run tail -n 15 /tmp/ollama-run.txt
    else echo "no qwen3 model pulled"; fi
    run bash -c "journalctl -u ollama --since '-2h' --no-pager | grep -iE 'cuda|gpu|compute|vram|library|offload|error' | tail -n 40"
  else
    echo "ollama NOT installed in WSL; API at 127.0.0.1:11434:"
    run curl -s -m 5 http://127.0.0.1:11434/api/version
    run curl -s -m 5 http://127.0.0.1:11434/api/ps
  fi

  section "AIAD model admission (why a model is allowed or refused)"
  run curl -s -m 20 http://127.0.0.1:3100/api/aiad/admission
  run bash -c "journalctl -u aiad-api --since '-2h' --no-pager | grep -iE 'admission|refus|reject|unavailable|error|traceback' | tail -n 40"

  section "HTTP status of key routes (from WSL)"
  for url in \
    "http://127.0.0.1:8000/health" \
    "http://127.0.0.1:8000/news?window_hours=72&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit=18&refresh=false" \
    "http://127.0.0.1:8000/news/consolidated" \
    "http://127.0.0.1:8001/health" \
    "http://127.0.0.1:8001/api/orchestrator/contract-facts" \
    "http://127.0.0.1:8001/api/orchestrator/inbox?limit=5" \
    "http://127.0.0.1:8002/api/tracker/risk-day" \
    "http://127.0.0.1:8004/api/sources" \
    "http://127.0.0.1:3000/news" \
    "http://127.0.0.1:3000/mia-backend/athena/health" \
    "http://127.0.0.1:3100/" ; do
    printf '%s  %s\n' "$(curl -s -o /tmp/diag-body -w '%{http_code} %{time_total}s' -m 60 "$url")" "$url"
    case "$(head -c 1 /tmp/diag-body)" in '{'|'[') head -c 300 /tmp/diag-body | redact; echo;; esac
  done

  section "Recent errors per service (last 2 h)"
  for unit in mia-athena mia-orchestrator mia-tracker mia-insight-data mia-client aiad-api aiad-web; do
    echo "--- $unit ---"
    journalctl -u "$unit" --since '-2h' --no-pager 2>/dev/null \
      | grep -iE -A6 'traceback|error|exception|500 ' | redact | tail -n 40
  done

  section "Release check"
  run python3 /opt/marketmind/scripts/verify.py
} > "$OUT" 2>&1

echo "Diagnostics written to $OUT ($(wc -l < "$OUT") lines). Send its contents:"
echo "  wsl -d Ubuntu-22.04 -u root -- cat $OUT"
