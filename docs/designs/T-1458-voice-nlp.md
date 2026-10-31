# T-1458 Spoken alerts and "talk to the app": recommendation (25 Oct 2026)

Recommendation only. No code. Decision support only: nothing spoken or typed ever approves, sizes or places a trade.

## What exists today (checked in the repository, 25 Oct)
- **No speech code at all.** A search of `ai/src`, `core/web/components`, `core/web/lib` and `core/web/hooks` for
  speechSynthesis / TTS / Whisper / Piper finds nothing.
- **Alert sound exists:** the Desk plays its CRITICAL siren from the first read (`core/web/tests/e2e/t1601-react-desk-part-b.spec.ts`
  "sound" test), and there is one sounding tab across the app (global-alert-sound).
- **Alert text exists as templates:** idea and alert messages are built in code (`orchestrator/ideas/messages.py`
  `render`, `render_index_levels`), so a spoken line can reuse the same words. No model is needed.
- **Asking questions exists as text:** Desk AI ask / debrief / explain (`orchestrator/desk_ai_router.py`) sends evidence
  to AIAD (local Qwen first) and labels every answer with its provider.

## Recommended order (smallest first)
1. **Spoken alerts in the browser (first slice, about 1 day).** An opt-in "Speak alerts" switch next to the alert sound.
   It reads the existing template line of a new ACTION alert with the browser's `speechSynthesis` (Windows voices, offline,
   free). Rules: off by default, one tab speaks (the same tab that sounds), TEST / SIMULATED rows are spoken with "test" first or not at all, and there is no AI in this path. Test: a Vitest test
   of the "what to say" rule (template text, label, de-duplication) plus a Playwright test with a stubbed `speechSynthesis`
   on mocked alerts and a fixed clock.
2. **Push-to-talk questions (AIAD, later).** Local Whisper (small or base on the RTX 5070 Ti) turns speech into text and
   sends it to the existing Desk AI ask route. The answer is shown as text and optionally read aloud. New AI work goes
   to AIAD (`docs/AI_MIGRATION_PLAN.md`), and the answer keeps its provider label.
3. **Better voice (optional).** Piper in AIAD instead of the Windows voices, only if the owner finds them poor.

## Cost
- Slice 1: no running cost and no new service. It is one web setting plus one hook.
- Slices 2-3: GPU time is shared with Qwen (the local GPU runs one model request at a time, T-1790), adds about
  1-2 GB of VRAM for Whisper, and needs one new AIAD endpoint. AIAD also has to be reachable from the Desk.

## Risks
- **Alert fatigue or noise:** speak only ACTION-tier alerts, respect the daily alert cap (R-101) and flood mode (one
  grouped line).
- **Wrong words heard as advice:** speak only the template text, never model output, in slice 1.
- **Speech-to-text mistakes (slice 2):** show the recognised question before sending it. It is read-only, so it can
  never trigger an action.
- **Browser autoplay rules:** speaking needs one user gesture per tab. The switch click is that gesture.

## Decision for the owner
Approve slice 1 as a small ticket (web: one hook plus a setting; owner of the alert-sound files). Slices 2-3 wait until
the owner has used slice 1.
