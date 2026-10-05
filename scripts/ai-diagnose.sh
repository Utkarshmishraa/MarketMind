#!/usr/bin/env bash
# Append a local-AI analysis to an incident report. AIAD (our AI system) first, Ollama directly as a
# fallback; local models only, never a remote LLM. Advisory text — it never changes the system.
#
# T-221 (5 Oct 2026):
# - The model sees the report's head (summary), its error-looking lines and its tail (the journal ends there),
#   not just the first 7000 bytes: the decisive line of a real incident sat past byte 10 000.
# - The Ollama fallback respects AIAD's admission: a model already loaded is reused and keeps its own expiry
#   (so the market-session model is neither shortened nor unloaded); a cold model is loaded only when AIAD's
#   admission does not refuse it, and with keep_alive 0 so it is unloaded right after the answer. When the
#   admission view is unreachable (AIAD down) the cold load still uses keep_alive 0.
set -uo pipefail
file="${1:-}"
[ -n "$file" ] && [ -f "$file" ] || exit 0

AIAD_API="${AIAD_API_URL:-http://127.0.0.1:8766}"
AIAD_WEB="${AIAD_WEB_URL:-http://127.0.0.1:3100}"
OLLAMA="${OLLAMA_URL:-http://127.0.0.1:11434}"
HEAD_BYTES="${AI_DIAGNOSE_HEAD_BYTES:-2500}"
ERROR_BYTES="${AI_DIAGNOSE_ERROR_BYTES:-2500}"
TAIL_BYTES="${AI_DIAGNOSE_TAIL_BYTES:-3500}"

utf8() { iconv -f utf-8 -t utf-8 -c 2>/dev/null || cat; }   # drop a character cut in half by a byte limit

size="$(wc -c < "$file")"
if [ "$size" -le $((HEAD_BYTES + ERROR_BYTES + TAIL_BYTES)) ]; then
  excerpt="$(utf8 < "$file")"
else
  errors="$(grep -inE 'error|fail|fatal|exception|traceback|refused|denied|timed? ?out|address already in use|killed|oom|panic|exit(ed)? (code|status)' "$file" \
    | tail -n 40 | tail -c "$ERROR_BYTES" | utf8)"
  excerpt="$(head -c "$HEAD_BYTES" "$file" | utf8)

[... report shortened ($size bytes). Error-looking lines, as line-number:text ...]
${errors:-(none matched)}

[... last $TAIL_BYTES bytes of the report ...]
$(tail -c "$TAIL_BYTES" "$file" | utf8)"
fi

prompt="You are the on-call engineer for MarketMind (MIA trading-research services + AIAD). Read this incident report and answer in at most 12 short lines: 1) most likely cause, 2) the exact evidence lines that support it (quote them), 3) exact next commands to verify or fix (systemctl/journalctl/curl inside WSL). Facts: services run under systemd and log to the journal (journalctl -u <unit>), not to files; AIAD health is GET http://127.0.0.1:8766/v1/health. Say 'unknown' rather than guessing. Never suggest placing or changing broker orders.

$excerpt"
answer=""; source=""; skip=""
token="$(cat /var/lib/aiad/AIAD/session_token 2>/dev/null)"
if [ -n "$token" ]; then
  body="$(jq -n --arg p "$prompt" '{messages:[{role:"user",content:$p}], max_tokens:600}')"
  answer="$(curl -s -N -m 180 -H "x-aiad-token: $token" -H 'Content-Type: application/json' \
      -d "$body" "$AIAD_API/v1/chat" 2>/dev/null \
    | sed -n 's/^data: //p' | jq -j 'select(.type=="token") | .text' 2>/dev/null)"
  [ -n "$answer" ] && source="AIAD (local router)"
fi
if [ -z "$answer" ]; then
  # A Qwen that is already loaded needs no new memory; otherwise qwen3:8b, another qwen3, or any model.
  resident="$(curl -s -m 5 "$OLLAMA/api/ps" \
    | jq -r '[.models[]? | select(.name | startswith("qwen3"))][0] // empty | "\(.name)\t\(.expires_at)"' 2>/dev/null)"
  if [ -n "$resident" ]; then
    model="${resident%%$'\t'*}"; expires="${resident#*$'\t'}"
    # Ollama resets a model's expiry to the keep_alive of the latest request: pass the time it has left.
    left=$(( $(date -d "$expires" +%s 2>/dev/null || echo 0) - $(date +%s) ))
    if [ "$left" -gt 0 ]; then keep="$left"; else keep=-1; fi   # unparseable: leave it loaded (aiad-cool unloads)
    options='{"num_predict":600}'   # no num_ctx: a different context would reload the model
    how="already loaded, expiry kept"
  else
    model="$(curl -s -m 5 "$OLLAMA/api/tags" \
      | jq -r '[.models[].name] | (map(select(startswith("qwen3:8b"))) + map(select(startswith("qwen3"))) + .)[0] // empty' 2>/dev/null)"
    keep=0; options='{"num_predict":600,"num_ctx":4096}'; how="cold load, unloaded after the answer"
    if [ -n "$model" ]; then
      verdict="$(curl -s -m 10 "$AIAD_WEB/api/aiad/admission" 2>/dev/null | jq -r --arg m "$model" \
        '[.models[]? | select(.id == $m) | .plans[]? | select(.num_ctx == 4096)][0] // empty
         | "\(.outcome)\t\(.reasons | join("; "))"' 2>/dev/null)"
      if [ "${verdict%%$'\t'*}" = "reject" ]; then
        skip="AIAD admission refused $model (${verdict#*$'\t'})"
      elif [ -z "$verdict" ]; then
        how="$how; AIAD admission unavailable"
      fi
    fi
  fi
  if [ -n "$model" ] && [ -z "$skip" ]; then
    body="$(jq -n --arg m "$model" --arg p "$prompt" --argjson k "$keep" --argjson o "$options" \
      '{model:$m, stream:false, think:false, keep_alive:$k, messages:[{role:"user",content:$p}], options:$o}')"
    answer="$(curl -s -m 180 -d "$body" "$OLLAMA/api/chat" | jq -r '.message.content // empty' 2>/dev/null)"
    [ -n "$answer" ] && source="Ollama $model (direct fallback; $how)"
  fi
fi
{
  echo; echo "## AI analysis — ${source:-unavailable} (advisory only)"; echo
  if [ -n "$answer" ]; then echo "$answer" | sed 's/<think>.*<\/think>//g'
  elif [ -n "$skip" ]; then echo "No analysis: $skip. Use the evidence above."
  else echo "No local model answered (AIAD and Ollama unavailable). Use the evidence above."; fi
} >> "$file"
echo "AI analysis appended to $file (${source:-none})"
