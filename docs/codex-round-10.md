# Codex round 10: board triage (31 Oct 2026, lead)

Read `docs/CODEX_PROMPT.md` first. This round changes **no code**: it writes ticket notes only, through
`python scripts/tasks.py update T-xxxx --note "..."`. Never change a ticket's status or owner in this round. The lead
decides those from your notes.

**Why.** On 31 Oct the app was reorganised:
- one job per page (T-2507)
- services and folders renamed (T-2508: `core/`, `ai/`, `/api/<service>`)
- the Desk backend (T-2509)
- Health checks moved to the server (T-2514)

There are 461 tickets IN REVIEW, many from 9 to 29 Oct. A good share now describe screens, cards, files or addresses
that no longer exist. A DONE needs a live check, and the lead can only check what still exists.

**For each IN REVIEW ticket** (`python scripts/tasks.py list | grep "IN REVIEW"`), oldest first, work in batches of 50.
Add one note that starts with exactly one of these words:
- `SUPERSEDED:` the behaviour, card, page or file it changed was deleted or replaced on 31 Oct. Name the replacing
  ticket, file or commit (`git log --oneline -S "<name>"`, `rg -w <name> core ai`).
- `STILL-VALID:` the change is still in the code. Give where to see it live (page, card, drawer, or API address with
  the new `/api/<service>` form) and what to look for, in one line. The lead uses this line for the live check.
- `NEEDS-SESSION:` same as STILL-VALID, but it can only be seen in market hours (09:15-15:30 IST on a trading day).
- `UNCLEAR:` you could not tell. Say what you checked.

**Rules.**
- Read-only on code.
- Notes in plain words: one or two lines, no ticket-speak.
- Never weaken or delete tests. Never touch `docs/board.json` by hand.
- Commit `docs/board.json` and `docs/BOARD.md` after each batch of 50, by explicit path, with the message
  `board: Codex round 10 triage batch N`.
- Do not push.

**Hand back** after each batch, in two lines: counts per word and the commit SHA.
