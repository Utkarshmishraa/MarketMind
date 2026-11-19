---
name: mm-live-check
description: Verify a MarketMind change on the live app (http://127.0.0.1:4000) and record the evidence that lets a ticket move to DONE. Use after every deploy, before closing any ticket, and when the owner reports something on screen.
---

# Live check with evidence

DONE needs a recorded live check on the live machine (CLAUDE.md). Tests or code review alone mean IN REVIEW.

## Steps
1. Read the ticket's acceptance (`python -X utf8 scripts/tasks.py show T-xxxx`): the FUNCTIONAL check (works, right
   data) and, for UI, the UX check (a trader finds the signal fast and can tell fresh from stale).
2. UI: Claude in Chrome (the owner's Chrome), a new tab, at the owner's sizes 1366x768 and 1673x908 (phone 390 when
   the ticket says so). Real clicks and keys, not a code read. Close the tab afterwards.
3. API and data: read-only GETs (`curl.exe -s http://127.0.0.1:...`), `docker logs --since`, `docker ps`. Live
   databases are read only through a copy (sqlite3 backup API) in `/dev/shm` or the scratchpad; never write a live file.
4. Strictly read-only: no trade buttons, no settings changes, no acknowledging alerts, never a Kite login on this PC.
5. Record the evidence in the board row itself (what was checked, where, the observed value, time IST):
   `python scripts/tasks.py update T-xxxx --status "DONE; live <date> <what>"`. No checklist file: a new markdown
   file fails the docs guard (`tests/ops/test_t2529_md_homes.py`). Commit `docs/board.json` and `docs/BOARD.md`.
6. Needs a market session (live ticks, alerts firing): say so in the board row and leave the ticket
   IN REVIEW.
7. FAIL: the ticket stays open with the observation in its row. A defect seen before gets RECURRING and a separate
   investigation (CLAUDE.md), never a second local patch.

Report to the owner in plain words (what now works, what does not), not ticket IDs.
