## What and why

<!-- Plain words: what changes for the trader, and the board ticket(s): T-xxxx -->

## Rules (tick each, or say why it does not apply)

- [ ] **One owner:** every fact this change touches (Kite call, SQLite store, route, schedule, indicator / risk /
      calendar maths, /monitor poll) stays in its owner per `docs/architecture/owners.yaml`; any new exception there has
      a reason and a ticket, and no `allowed` list or pattern was widened.
- [ ] **No new copy:** nothing re-implements a domain another module owns (one engine, one rule); the
      `tests/ops/architecture` guards were not weakened, skipped or edited to pass.
- [ ] **Citations:** every market rule or trading value marked VALIDATED cites a primary source (SEBI, NSE, BSE,
      Kite / Zerodha docs, RBI, DOI) with URL and retrieval date; otherwise it is UNVALIDATED / UNCALIBRATED.
- [ ] **No order path, no auto-promotion:** no `place_order` / `modify_order` / `cancel_order`, no automatic merge,
      deploy or promotion; approval checks alert quality before an alert is shown as takeable.
- [ ] **Tests:** a test that fails on the old behaviour; UI changes carry a Playwright test on mocked data.

## Gate result

<!-- Paste the last lines of the gate run on this commit (PRECHECK PASSED / RELEASE GATE PASSED with the SHA). -->

```
```
