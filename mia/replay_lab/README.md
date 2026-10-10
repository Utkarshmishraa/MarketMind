# replay_lab — TEST / HISTORICAL REPLAY

Everything used to test signals with recorded market data lives in this folder: the central
switch, replay data, the replay engine driver, reference alerts and research tools. Nothing here
runs during live trading, and nothing here can reach Telegram.

## Central switch — turn it off before live-market operation

`settings.yaml` → `test_mode.enabled: false`

- `MIA_TEST_MODE=0` in the environment also forces it off (the variable can never force it on).
- Even when enabled, replay is refused while NSE is in session (pre-open through close, or an
  unverified calendar day), so test events cannot interleave with live ones.
- Check the effective state at `GET /api/orchestrator/test-mode` or the amber banner on the
  Orchestrator's *Triggered* tab.

## Isolation guarantees

| Concern | How it is kept apart |
|---|---|
| Storage | Replay ideas, events and inbox items go to `data/replay.sqlite3`, never the live Orchestrator database |
| Labelling | Every replay message starts with `🧪 TEST / HISTORICAL REPLAY — not a live recommendation` |
| Delivery | Approving a TEST item records `TEST_NEVER_FORWARDED`; the forwarding worker only reads the live inbox |
| Lookahead | Each decision uses the previous close's daily context plus bars up to the deciding bar's close |

## Run a replay

From the repository root (Athena's venv has the dependencies):

```bash
athena/app/ai/.venv/Scripts/python.exe -m replay_lab.tools.fetch_universe --intraday-from 2026-09-15 --end-date 2026-10-01
```

```bash
athena/app/ai/.venv/Scripts/python.exe -m replay_lab.replay_ideas --sessions 2026-09-29 2026-09-30 2026-10-01
```

Staged option alerts at 1-minute resolution (fetch `--minute-from` first), compared with the external
references and pushed to the TEST inbox; `--calibrate` refits the staged parameters:

```bash
athena/app/ai/.venv/Scripts/python.exe -m replay_lab.tools.fetch_universe --minute-from 2026-09-29 --end-date 2026-10-01
```

```bash
athena/app/ai/.venv/Scripts/python.exe -m replay_lab.staged_replay --sessions 2026-09-30 2026-10-01
```

Each replay clears only its own idea families, so the stock-idea and staged replays coexist.

Or press **Run replay** on the Orchestrator *Triggered* tab (TEST mode). The replay simulates five
warm-up sessions first so ideas already open at the window start are carried in, then writes
`reports/replay_<first>_<last>.json` with:

- point-in-time / ordering checks (entry inside its trigger bar, events time-ordered, nothing after a close)
- duplicate idea and duplicate event-id checks
- missed triggers — levels that traded without an idea, with the reason (volume pace, gap/extension guard, book occupied, missing option history)
- comparison with `reference_alerts.json` (external alerts transcribed for comparison only)
- top-ranked setups at each close, outcomes and notification-budget counts

## Contents

| Path | Purpose |
|---|---|
| `settings.yaml` | Central TEST-mode switch and replay defaults |
| `replay_ideas.py` | Universe replay + validation report (also used by `POST /api/orchestrator/replay/ideas`) |
| `reference_alerts.json` | External production-app alerts used only as comparison targets |
| `tools/fetch_universe.py` | Resumable read-only Kite download for the NIFTY Total Market universe |
| `tools/fetch_history.py` | Read-only Kite download for named stocks, indices or one NFO option |
| `tools/catalogue.py` | Cached NFO option catalogue for contract selection |
| `tools/reverse_engineer.py` | Replays AZAD / MARKSANS / APLAPOLLO and prints our events and messages |
| `tools/inspect_history.py` | Indicator tables over cached history (research) |
| `tools/locate_alerts.py` | Finds the exact minute each external alert's price traded (1-minute history) |
| `staged_replay.py` | Staged alerts (watchlist → idea → activation) replay, comparison and `--calibrate` |
| `data/` | Cached candles, catalogue and `replay.sqlite3` — git-ignored, rebuildable |
| `reports/` | Generated replay reports — git-ignored |

Credentials are read by `orchestrator.config.load_settings()` from the environment / Athena env
file and are never printed or written here.

## Known replay limits

- Catalogue downloads retain immutable timestamped NFO and NIFTY Total Market snapshots under `data/catalogue/snapshots/`.
  Historical runners select the newest snapshot fetched by the session open and fail closed when none exists; they never
  silently use today's instrument list for an older session. Existing historical data has no backfilled daily snapshots,
  so sessions before the first captured snapshot remain unavailable for an exact catalogue replay.
- Kite keeps no candles for expired contracts, so REAL_OPTION coverage still ends where the cached option history ends.
- Option entries use 5-minute bar closes — no bid/ask, slippage or costs. A bar touching both stop and target is resolved stop-first.
- Equity replay also uses the point-in-time NIFTY Total Market snapshot; older dates without a snapshot fail closed.
