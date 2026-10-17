# T-879 attribution sweep (17 Oct 2026)

Why: the industry-standard audit of 16 Oct (`industry-standard-audit-2026-10-16.md`, Attribution row) found trading
rules credited to the owner that were really our recommendations. The owner asked on 16 Oct: "make sure none of my
knowledge is applied as rule or strategy". The rule is D-004: the owner decides WHAT is built; the lead decides
technical correctness.

Format used: "recommended by <lead / panel / review, doc, date>; accepted by the owner <date>". Where the owner made
a product or risk-preference choice, it stays the owner's. Where the origin is not in git or docs, this file says
"origin not recorded". No value was changed. Only comments, notes and `decided_by` fields were edited.

Not edited, so the backtest-gate cache stays valid: `ideas.yaml`, `validation.yaml`, `strategies.yaml` and `costs.yaml`.
Their raw bytes, comments included, go into `gate_config_version` (`replay_lab/backtest/gate_store.py`). The only
exception is the `monitoring` block of `ideas.yaml`. The changes those files need are listed in section B. Code
comments are also only listed, because other agents are working in the code.

## A. Items fixed

| # | Item | Old text (where) | True origin (evidence) | New text |
|---|---|---|---|---|
| 1 | Holdout split, T-052 (most recent 25 % untouched) | registry `ops.validation_split`: decided_by USER, "User decision T-052, 5 Oct 2026."; DECISIONS.md 5 Oct row with no origin | The lead recommended it in `docs/LIQUIDE_PLAN.md`: "T-052 ... (recommended: the most recent 25 % of sessions)". Commit fccc746d, 5 Oct 02:31. Board archive T-052: owner accepted 5 Oct | decided_by ARCHITECT; "recommended by the lead (LIQUIDE_PLAN.md T-052, fccc746d, 5 Oct); accepted by the owner 5 Oct". Same in the DECISIONS.md 5 Oct row |
| 2 | Ambiguous bar = stop, T-053 | registry `rules.ambiguous_bar_rule`: USER, "User decision T-053, 5 Oct 2026."; `ops.validation_labelling`: USER, "your decision T-053" | The lead recommended it in LIQUIDE_PLAN.md (fccc746d). Research: `docs/research/T-053-ambiguous-bars.md` (f179b667, 5 Oct; AmiBroker loss-first, LEAN worst-case). The research doc says "user decision confirmed" | Both entries ARCHITECT; "recommended by the lead ...; accepted by the owner 5 Oct" |
| 3 | Accuracy = T1 before stop with net rupees | DECISIONS.md 5 Oct row (no origin); validation.yaml "Accuracy (user decision 5 Oct)" | LIQUIDE_PLAN.md (fccc746d): "What accuracy means: recommended: T1 hit before the stop, reported together with net rupees". The owner's goal ("beat Liquide on accuracy and timing") is the WHAT | DECISIONS.md 5 Oct row and `ops.validation_labelling` note: recommended by the lead, accepted 5 Oct |
| 4 | Trailing mechanics | registry `rules.trailing`: USER, "On from 5 Oct 2026 at your request" | The owner asked for notices: "notify trailing stop loss and target values when the trade goes our way" (5 Oct; product). The lead chose the mechanics: apply mode, step 0.5 R, lock 0.75 R, 3 notices, 0.05 tick. They came from a 2-session replay (`replay_lab/tools/exit_experiments.py`, commit 4e299fcf, 5 Oct 03:00). No owner acceptance of the values is recorded | decided_by ARCHITECT; note separates the owner's request from the lead's mechanics |
| 5 | convert_on_flash_stop false | DECISIONS.md D-001: "Flash ideas that hit the stop close at the stop (... 9 Oct)", no origin | Recommended by the market expert panel (`market-expert-panel-2026-10-08.md` Q3 / U-Q3: "APPROVE the change; switch off meanwhile"). The owner first had "no preference" (ledger 17:45), then accepted at ~22:00 (DECISION-LEDGER NOTE). Built 9 Oct | D-001: "recommended by the panel (Q3 / U-Q3, 8 Oct); accepted by the owner 8 Oct ~22:00". Carry stays the owner's decision, made against the panel's advice |
| 6 | Index ideas always top-ranked | registry `alerts.new_idea_sound`: "Index ideas always count as top-ranked (user decision 8 Oct 2026)" | The owner chose "new-idea sound for top-ranked ideas only" (ledger NOTE 8 Oct 17:45; panel U-Q4a proposed top 3 per session). "Every index idea counts as top-ranked" and the top-N scan cut first appear in the lead's commit 06862fd2 (8 Oct 18:59). The ledger has no owner statement on them: **origin of the owner part not recorded; the implementation is the lead's** | Note: the owner's preference was on the panel's recommendation; the index rule and top-N cut were implementation choices of the lead, with no owner statement recorded. Same in the alerts.yaml header comment |
| 7 | new_idea_sound_until | registry: "User decision 8 Oct 2026 (market expert panel Q4); equals ... (14:45)" | The owner's notification preference, on panel U-Q4b. The time followed the last-entry time: 14:45 (an owner rule, per the audit) until T-874, now INDEX.close | Note rewritten. Stays USER, because it is a product preference |
| 8 | daily_summary_from 15:45 | registry: USER, "User decision 8 Oct 2026 (market expert panel Q4)." | The panel listed the 15:45 summary under "Lead decides" item 4, time included. The owner picked it as a safeguard (ledger 17:45) | Note: recommended by the panel (lead-decides item 4, with the time); the owner chose it as a safeguard 8 Oct. Stays USER, because the summary is a product choice |
| 9 | trades_per_day 10 | guardrails.yaml: "removed (was the owner's 10)" | `risk-second-opinion-2026-10-08.md` section 4 and D3a: "set the trade-count chip at 10". The owner accepted D3a 8 Oct ~23:15 (DECISION-LEDGER; commit 6ef5b330) | "was 10: recommended by the risk second opinion D3a; accepted by the owner 8 Oct ~23:15" |
| 10 | Max capital 15 % | DECISIONS.md R-100: "capital cap 15% per trade (user, 8 Oct; was 4%)" | The risk second opinion D2a proposed "raise to about 12-15 %". The owner picked 15 % 8 Oct ~23:15 (ledger: "experts' range 12-15 %") | R-100: recommended range 12-15 % (D2a); the owner chose 15 %; removed 16 Oct (T-882). Risk 2 % stays the owner's own choice, made against both reviews' 1 % |
| 11 | D-24 alert budget | alerts.yaml: 'D-24 "exits always sound"' with no origin | `04-ui-ux.md` 6.2-6.3 (5 Oct, 05ee6dec): dedupe "proposed 300" and "<= 6" interrupting alerts an hour (EEMUA 191 / ISA-18.2). Panel Q4: "Silence is never safe for an exit or a stop event". The owner accepted 9 Oct ~08:00 (board D-24) | alerts.yaml comment and a DECISIONS.md attribution row: recommended by 04-ui-ux / panel; accepted 9 Oct |
| 12 | D-16 certification | DECISIONS.md: absent (board row only) | `05-trading-domain.md` change 8 (5 Oct, 05ee6dec): ">= 200 trades, >= 40 sessions, ... t >= 3; trial ledger; 1-session embargo". Also the T-225 design. Accepted 8 Oct ~22:05 (ledger) | New DECISIONS.md row "Who recommended, who accepted" |
| 13 | D-19, D-22 | DECISIONS.md: absent | `postsession-2026-10-09/expert-D19-D22.md` (Claude agent panel, 9 Oct, 826c1893). Accepted 9 Oct ~18:00 (board D-19 / D-22 already say "on the expert panel's recommendation") | New DECISIONS.md rows |
| 14 | D-35 ban-list options | DECISIONS.md: absent | The options and the fail-closed fix ("must never PASS a name") came from trading re-review `rereview-2026-10-09/trading-claude.md` C-02 (9 Oct). The owner chose "stock F&O ideas BLOCK until today's list loads" 9 Oct ~09:20 | New DECISIONS.md row |
| 15 | FT-53 15:00 | DECISIONS.md: absent; commit 43b3f1d8 "user decision 9 Oct" | The lead raised the question (board T-292, c3f78914: "may a positional stock idea trigger on the 15:15-15:30 closing bar? -> user"). "No new idea on the last bar" came from `18-market-expert-guidance.md`. The **15:00 value: origin not recorded**: the board says only "decided by the user 9 Oct ~08:00" (a18dafaf), with no verbatim statement. 15:00 matches the lead's equity approval cut-off (CM_CAS close minus 15 min). Now superseded by CM_CAS.close (T-873) | New DECISIONS.md row stating this |
| 16 | Risk gate mode enforce (T-198) | registry `rules.risk_gate_mode`: USER, "User decision 5 Oct 2026 (T-198)." | The design is the lead's (T-181 phase 2). The owner gave a go-ahead: "wrap up T-198" (commit de282757 body, 5 Oct) | ARCHITECT; "gate design recommended by the lead; built on the owner's go-ahead of 5 Oct" |
| 17 | min_override_chars 10 | registry: USER, no note | Chosen by the lead in de282757. No owner statement on the number | ARCHITECT; note says so |
| 18 | Insight build-up materiality (T-538 D-B) | insight_signals.yaml: "T-538 user decision 9 Oct 2026 (D-B)"; registry `data.insight_buildup_materiality` meaning: "User decision 9 Oct 2026 (T-538)" | `t538-fno-diagnosis.md` D-B: "1. Recommended: sign-only quadrant" (lead, e61dad55, 9 Oct). The owner accepted 9 Oct | "recommended by the lead (t538 D-B option 1); accepted by the owner 9 Oct" |

Kept as the owner's (product or risk preference, evidence agrees): carry allowed (D-001); risk 2 % (owner, against
the reviews); cooldown 30 min (the owner's earlier personal limit, guardrails.yaml since bc562e91); removal of all
personal rules (T-882); no count caps (equity / F&O); approve lane 15 rows; desk watch (live demo request); early-exit
warnings (R-096); T-775 shadow and engine-on.

## B. Changes still needed in files not edited here (for the lead)

**Gate-hashed config. Editing these invalidates the backtest-gate cache, so do it together with the next gate run:**
- `mia/config/ideas.yaml:68` `convert_on_flash_stop` comment. Old: "user 8 Oct 2026 (market expert panel Q3)". New:
  "recommended by the market expert panel (Q3 / U-Q3, 8 Oct 2026); accepted by the owner 8 Oct ~22:00".
- `mia/config/ideas.yaml:130`. Old: "T-597 (decision D-22, user 9 Oct 2026)". New: "T-597 (D-22: recommended by the
  expert panel postsession-2026-10-09/expert-D19-D22.md; accepted by the owner 9 Oct 2026 ~18:00)".
- `mia/config/ideas.yaml:164`. Old: "stop_first (user decision T-053, 5 Oct 2026)". New: "stop_first (recommended by the
  lead, docs/LIQUIDE_PLAN.md + docs/research/T-053-ambiguous-bars.md; accepted by the owner 5 Oct 2026)".
- `mia/config/ideas.yaml:179-180` trailing. Keep the owner's quoted request, then add: "mechanics (apply, step 0.5 R,
  lock 0.75 R, 3 notices) chosen by the lead from the 2-session replay; no owner acceptance of the values recorded".
- `mia/config/validation.yaml:6`. Old: "User decision T-052 (5 Oct 2026)". New: "Recommended by the lead
  (docs/LIQUIDE_PLAN.md T-052, 5 Oct 2026); accepted by the owner 5 Oct 2026".
- `mia/config/validation.yaml:37`. Old: "User decision T-053". New: as for ideas.yaml:164.
- `mia/config/validation.yaml:40`. Old: "Accuracy (user decision 5 Oct)". New: "Accuracy (recommended by the lead,
  LIQUIDE_PLAN.md; accepted by the owner 5 Oct)".
- `strategies.yaml` and `staged.py`: no T-879 wording is needed in strategies.yaml. `orchestrator/ideas/staged.py:197`
  docstring "T-597 (decision D-22, user 9 Oct 2026)" needs the same D-22 wording. staged.py is in IMPLEMENTATION_FILES,
  so it is gate-hashed too.

**Code comments and served strings (not edited; other agents are working in the code):**
- `mia/orchestrator/desk_day.py:121` docstring and `:140` served `basis` string: "an index idea is always top-ranked
  (user decision 8 Oct 2026)". New: "an index idea is always top-ranked (lead's implementation of the owner's
  top-ranked sound preference, 06862fd2; no owner statement recorded)". The `basis` string is shown on the Desk, so
  check the tests that assert it.
- `mia/orchestrator/tests/test_t597_dte_sessions.py:1` and `mia/replay_lab/tools/target_exit_study.py:27`: "user
  decision D-19 / D-22". New: "D-19 / D-22 (expert panel recommendation, accepted by the owner 9 Oct)".

**Board rows to re-word (lead, via `scripts/tasks.py`):**
- D-16: "DECIDED (user 8 Oct ~22:05 ...)" becomes "DECIDED: recommended by 05-trading-domain.md change 8 + T-225 design;
  accepted by the owner 8 Oct ~22:05 ...".
- D-24: "DECIDED (user 9 Oct ~08:00: accept the alert budget ...)" becomes "recommended by 04-ui-ux 6.2-6.3 (EEMUA 191 /
  ISA-18.2); accepted by the owner 9 Oct ~08:00".
- D-35: add "options and fail-closed fix from re-review trading-claude.md C-02; the owner chose option 2".
- D-14: already says "lead applied the recommendation". OK.
- D-19 / D-22: already credit the panel. OK. The owner column "User" could read "User (accepts)".
- D-32: "keep 3R daily budget, guardrails on": add that 3R was the panel's / risk review's recommendation (U-Q2b, D3a).
- T-292 (FT-53 part): "FT-53 decided by the user" becomes "the 15:00 value: origin not recorded; question raised by the
  lead; 18-market-expert-guidance recommended no idea on the last bar".
- Archive rows T-052 / T-053 (`docs/board-archive/2026-10.md`): "user: keep the most recent 25 %" / "user: a bar touching
  ..." become "recommended by the lead in LIQUIDE_PLAN.md; accepted by the owner 5 Oct".

## C. Origins not recorded

1. FT-53: whether the 15:00 value came from the owner or from us (only "decided by the user 9 Oct ~08:00", a18dafaf).
2. "Every index idea counts as top-ranked" and the top-N cut: no owner statement. They appear first in the lead's
   commit 06862fd2.
3. Trailing mechanics values: no owner acceptance recorded. The values are the lead's.
4. min_override_chars 10: no owner statement. It is the lead's value.
5. Not resolved here: the registry notes for T-229 (`alerts.approval_lapse` etc.) say "User decisions D1-D5, 5 Oct".
   Board D-05 says those values were "built without a decision" and the owner "DECIDED differently" on 9 Oct. The two
   records conflict. The entries are already decided_by ARCHITECT, so the lead should reconcile the note text.

## D. Files changed
- `docs/DECISIONS.md`: D-001, R-100 and the 5 Oct row; new table "Who recommended, who accepted (T-879)".
- `mia/config/settings_registry.yaml`: rules.risk_gate_mode, rules.min_override_chars, rules.trailing,
  rules.ambiguous_bar_rule, ops.validation_split, ops.validation_labelling, alerts.new_idea_sound,
  alerts.new_idea_sound_until, alerts.daily_summary_from, data.insight_buildup_materiality (meaning).
- `mia/config/alerts.yaml`, `mia/config/guardrails.yaml`, `mia/config/insight_signals.yaml`: comment lines only.

Tests run in WSL (TMPDIR=/dev/shm, /opt/marketmind/mia/.venv): test_settings_registry, test_settings_enforcement,
test_desk_day_policy, test_settings_overview and test_picks. 91 passed. All four edited YAML files parse.
