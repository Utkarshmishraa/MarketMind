#!/usr/bin/env bash
# Append a local-AI analysis to an incident report. AIAD (our AI system) first, Ollama directly as a
# fallback; local models only, never a remote LLM. Advisory text — it never changes the system.
set -uo pipefail
file="$1"
[ -f "$file" ] || exit 0
excerpt="$(head -c 7000 "$file")"
prompt="You are the on-call engineer for MarketMind (MIA trading-research services + AIAD). Read this incident report and answer in at most 12 short lines: 1) most likely cause, 2) evidence lines that support it, 3) exact next commands to verify or fix (systemctl/journalctl/curl inside WSL). Say 'unknown' rather than guessing. Never suggest placing or changing broker orders.

$excerpt"
answer=""; source=""
token="$(cat /var/lib/aiad/AIAD/session_token 2>/dev/null)"
if [ -n "$token" ]; then
  body="$(jq -n --arg p "$prompt" '{messages:[{role:"user",content:$p}], max_tokens:600}')"
  answer="$(curl -s -N -m 180 -H "x-aiad-token: $token" -H 'Content-Type: application/json' \
      -d "$body" http://127.0.0.1:8766/v1/chat 2>/dev/null \
    | sed -n 's/^data: //p' | jq -j 'select(.type=="token") | .text' 2>/dev/null)"
  [ -n "$answer" ] && source="AIAD (local router)"
fi
if [ -z "$answer" ]; then
  model="$(curl -s -m 5 http://127.0.0.1:11434/api/tags | jq -r '[.models[].name] | (map(select(startswith("qwen3:8b"))) + map(select(startswith("qwen3"))) + .)[0] // empty' 2>/dev/null)"
  if [ -n "$model" ]; then
    body="$(jq -n --arg m "$model" --arg p "$prompt" '{model:$m, stream:false, think:false, messages:[{role:"user",content:$p}], options:{num_predict:600}}')"
    answer="$(curl -s -m 180 -d "$body" http://127.0.0.1:11434/api/chat | jq -r '.message.content // empty' 2>/dev/null)"
    [ -n "$answer" ] && source="Ollama $model (direct fallback)"
  fi
fi
{
  echo; echo "## AI analysis — ${source:-unavailable} (advisory only)"; echo
  if [ -n "$answer" ]; then echo "$answer" | sed 's/<think>.*<\/think>//g'; else echo "No local model answered (AIAD and Ollama unavailable). Use the evidence above."; fi
} >> "$file"
echo "AI analysis appended to $file (${source:-none})"
