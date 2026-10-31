# T-1343 Nightly alert review loop (phase 1)

Owner decision, 22 Oct 2026: "Yes, build the nightly alert review loop: flaw tags, weekly scoreboard, replay-tested
candidates; I approve each change before it goes live."

**Phase 1 (this change):**
- A deterministic flaw tagger.
- A nightly job.
- A read-only flaw board GET.
- A Desk Review section.

**Phase 2 (T-1346, not built):**
- A holdout-once ledger.
- `staged_params` replay candidates.
- Append-only owner decisions.
- Candidate cards.

## Placement (decisions domain, no second engine)
- `core/orchestrator/alert_review.py`: the tagger, its storage, the board view and the CLI.
  - Inputs: paper-ledger LIVE rows, idea_events / idea_notify_log / idea_alert_snapshots, the successor chain
    (`store.successor_id`), and the archived 1-minute bars (`series.bars_from_kite` -> `bar_source.resample`, ATR from
    `market_contracts.indicators.atr`).
  - Also read: the quote tape (`session_outcomes.session_tape`) and the Tracker's closed trades
    (`personal_summary_router.fetch_past_day` + `personal_match`).
  - No market-data client and no broker client; a session without archived bars is DEFERRED.
- Storage: tables `alert_review_tags` (no UPDATE trigger; a rerun replaces only the current version's rows of its
  session) and `alert_review_runs`, in the paper-ledger side file. No new database file.
- Job: `config/batches.yaml` `alert_review`, listed after `paper_ledger` (16:45 IST, catch_up each, require_output,
  not kite_heavy, timeout 300). It reports through `paper_ledger.report_job`, the one existing batch_scheduler import
  of that file, so the import boundaries gain no new exception.
- `GET /api/orchestrator/alert-review/board?weeks=1` (`alert_review_router.py`; one api.py line) returns, per tag:
  - chains tagged / clear / unavailable, plus the unavailable reasons;
  - the paper outcome of tagged vs clear chains (`paper_scores.score_cell`, counts only below min_n 30);
  - labels PAPER / SIMULATED and the "m tags, intervals not adjusted, association not cause" note.
- Desk: Review > "Alert flaws & tuning" (`desk-review.js` section `flaws`, after `dayreview`). It reads the board when
  opened, shows one card per tag in vertical columns, and says candidates are "phase 2: not built yet".

## Rules
- The tags are review labels. No gate, policy or risk module imports the tagger (guard test), and nothing writes
  `core/config` from it.
- Definitions and cuts are pre-registered in `docs/reviews/2026-10/t1343-flaw-tags-v1-prereg.md`.
  - Every cut is UNCALIBRATED (settings registry `alerts.alert_review_cuts`).
  - A changed cut is a new tag version.
- A missing input is UNAVAILABLE with its reason and ticket, never CLEAR.
- Tests: `pytest orchestrator/tests -k alert_review` (`test_t1343_alert_review.py`) and
  `node tests/e2e/desk-alert-review-ui.cjs`.
