# Next session plan (written 6 Oct 2026, after the night build 2156f26/332f7ae)

State: main, develop and branch product-review-2026-10 are at the same commit. The 5070 Ti installs from the branch with Update MarketMind.
Nothing from this build has run in a live session yet. The first live session decides what to tune.

## 0. First thing (needs the user or the live machine)
1. 5070 Ti: Update MarketMind (before 08:30), log in to Kite, Morning Check. After 09:00 the Orchestrator mode must read LIVE.
2. In session, watch and note: picks stability between 09:30, 09:45 and 10:15; alert load (alert-load section of the 19:45 study report); the quote check on the first option idea; sound (Enable sound chip); the phone view over the home Wi-Fi (read-only until HTTPS).
3. Evening: Study MarketMind Session on the live machine, commit nothing from there; send the report path.

## 1. Fix first when the live evidence arrives (highest value)
- Calibrate nothing from one day. Collect 5+ sessions: observed-signals outcomes (T-300), picks T1-T3 outcomes, early-exit warnings (T-331), alert load.
- Any rule change goes through the market-advisor review (docs/reviews/2026-10/18-market-expert-guidance.md) and the replay framework (T-301 validation, 16-variant-replay): results first, rules after, never the reverse.
- Costs: refresh costs.yaml after the close (equity NSE charge 0.00307 percent, futures block): changes the backtest cache version, so rebuild stats the same evening (T-295).

## 2. Open build items (ordered)
1. Engine has no entry edge (13-engine-validation, 16-variant-replay): next hypotheses need a DIFFERENT entry idea (not new exits): e.g. daily-scan breakouts with relative volume (the picks board source), tested with the same framework; VIX series is missing (add a recorder for India VIX so it becomes testable).
2. T-336 leftovers: UI committee round 2 must be re-run with a real browser (the first reviewer looked at the frozen copy); engine/idea lifecycle items; Athena ticker scanner runs 24x7 (R-095 P1); compare/aiad holiday timers.
3. T-323 follow-ups: the live equity from Kite funds (read-only route in Athena) so 1R is computed, not manual.
4. T-319: replay table by days-to-expiry and moneyness once 20+ sessions of chains exist; T-320: fill event_calendar.yaml with real dates (RBI, Budget, results) from official sources.
5. T-301/T-302: run `python -m signal_engine.backfill` on the live machine (pass --data-dir if the default lookup misses the nightly files).
6. T-306: liquidity-ranked universe needs more nightly history stored; T-303 filters stay OFF.
7. UI: research-rail caveat truncation (A-11), Details disclosures on dense pages, light theme verification, Desk rebuild in Next.js only with the user's wireframe sign-off (T-288).
8. Security: Host guard on (MIA_HOST_GUARD=on) after a phone-gateway check; TLS for phone writes (T-290); T-304 Tailscale only if the user says yes.
9. Ops: add `marketmind-disk-guard` to the cold-start drill's failed-unit list; make session export carry engine.sqlite3 so the study report shows shadow outcomes everywhere.
10. Board: acceptance pass: the user accepts IN REVIEW tickets on the live machine (R-086); only then DONE. Archive tier-B rows on 8 Oct (docs/board-archive/2026-10.md has them).

## 3. Rules that do not change
No order execution; Telegram stays off; Insight untouched; nothing tightened without evidence (R-083); limits stay Rs 1,500 / Rs 2,500 / 5 trades; the signal engine stays observe-only until a validated edge exists; every release goes through the gate, deploy-here, browser check, then main and the branch together.
