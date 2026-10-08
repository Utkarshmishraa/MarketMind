# Demo day runbook — 9 Oct 2026 (Claude is away until ~21:30 IST)

All commands: open **Windows Terminal → Ubuntu** (or prefix with `wsl -d Ubuntu-22.04 -u root --`).

## Before the market (any time 06:00–09:00)
1. **Log in to Kite**: MIA → Settings → Connect Zerodha (after 06:00). The only manual step.
2. Double-click **Morning Check** → expect GO (WARNs are fine: AI model loads 08:55, NIFTY context after 09:15).
3. Run `marketmind demo-check` → every line PASS or an expected pre-open WARN.
4. Open the desk: **http://localhost:3000/orchestrator** (or full page **http://127.0.0.1:8001/**). Click once anywhere,
   then **Sound test** (browsers block sound until you click). Volume is 100% by default.
5. Automatic: 06:26 release task, ban list from 07:30 (yesterday's list is used and labelled if today's is late),
   AI warm-up 08:55, health check every 15 min from 09:00. Keep the Claude app open for the scheduled tasks.

## During the demo
| You see | Do this |
|---|---|
| Desk blank / odd | Reload; or open the old desk: `http://127.0.0.1:8001/?desk=v1` |
| "AI assistant unavailable: …" | Desk still works without AI. Check `curl -s localhost:8000/ai/status` → if `AIAD HTTP 401`: `marketmind update $(git -C /opt/mia rev-parse HEAD)` after 15:45 re-registers |
| Prices say "delayed" | Live stream dropped; prices still update from Kite every few seconds. Usually recovers on its own |
| "Kite not logged in" / stale everywhere | Log in to Kite again (MIA → Settings) |
| No sound | Click the page once, check the mute button and volume, press Sound test |
| TEST button disabled | Correct: no test data while the market is live (09:00–15:40). Show TEST before/after |
| Approve asks for a reason | Ban list or live quote missing — type a short reason or skip that idea |
| A service is down | `marketmind status` then `marketmind restart` (≈1 min; hotfix-lane trial week allows it) |

## Something is badly broken → roll back (≈3 min)
```
marketmind update 327e35ef5be0e9825521b8706cbbc283a0237dff --force-reason "demo: <what broke>"
```
327e35e = last night's verified build (no live prices / desk AI / NIFTY bias, but stable). Logged as an incident.

## Codex (back today) can help with
Small fixes only, following `docs/CODEX-ONBOARDING.md`; never `--no-verify`; Claude reviews at 21:30.

## After 15:45
- Rotate the Kite API secret (Kite developer console), paste it in MIA → Settings on this PC.
- Note anything odd in the session for Claude (time + screen); the session bundle runs at 19:20.
