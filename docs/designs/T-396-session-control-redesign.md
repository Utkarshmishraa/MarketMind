# T-396: Session and checks (today's /session "Session control")

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/session-control/` (`Main`, `Phone`, `States`, `Teaching`). DEMO data.

## 0. Summary

1. **Pre-open routine first.** Seven checks, each read from the system:
   - Kite login;
   - services;
   - SHADOW with forwarding OFF;
   - recorder;
   - **F&O ban list for today**;
   - exchange calendar and expiries with holiday shifts;
   - **start-of-day cash read (T-400 1R)**.

   Each check shows PASS/FAIL with the time it was read, a "why?" and one action. "Mark done" only records that you
   looked. While any check FAILs, the shell strip links here from every page (T-394).
2. **The ban-list loader moves here**, next to its check. Today it sits on Batch jobs and in the journal.
3. **Controls are honest about who can change them.** One control can be changed here: the alerts-per-day display
   cap. Every other row says why it is read-only ("safe default, changed only on the machine" or "no safe write
   endpoint") and what it affects.
4. **Your risk settings today**, read-only from T-400: start-of-day cash, 1R, the daily budget and the capital cap.
   A link goes to Settings → Rules and limits.
5. **Notes for the evening review** stay, and Liquide screenshots move to a drawer. Every block loads independently,
   so an Athena HTTP 500 blanks only the notes.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | "Session control is read-only rows, not real toggles" (user, 7 Oct) | `CURRENT_STATE.md:42`; T-385 |
| P2 | Fourteen control rows with ON/OFF/? chips look like switches but are not | `lib/session-controls.js`; inventory 8 Oct |
| P3 | The ban list (a pre-open job) is loaded on Batch jobs; the pre-open checklist does not include it | `BanListPanel.jsx` in `BatchWorkspace.jsx` |
| P4 | Refreshes every 60 s with no hidden-tab check | inventory 8 Oct |
| P5 | Athena `/session/notes` and `/session/today` return HTTP 500 | `BOARD.md:147` |
| P6 | Health and SHADOW are shown on 3-5 pages | `04-ui-ux.md:112-113` |
| P7 | The recorder shows "Last write 7835 s ago" (seconds, not a time) | `04-ui-ux.md` A-14 |

## 2. Layout

```
┌ strip: phase · N/7 checks pass · Learn ─────────────────────────────────────────────────────────────┐
├ Before you trade (7/12) ─────────────────────────────┬ Your risk settings today (5/12) ──────────────┤
│ PASS Kite login · 08:52            [why] [Settings]  │ start-of-day cash ₹3,00,000 · 09:02          │
│ PASS Services 5/5 · 09:04          [why] [Re-check]  │ 1R ₹6,000 = your 2% (rec. 0.5-1%)            │
│ PASS SHADOW · forwarding OFF       [why] [Desk]      │ daily budget 3 R = ₹18,000 · info only       │
│ PASS Recorder · last write 09:04:10                  ├ Notes for the evening review ────────────────┤
│ FAIL F&O ban list not loaded       [Load ban list]   │ category · text · Save · today's notes       │
│ PASS Calendar · NIFTY Tue 13 Oct · next Mon 19 Oct   │ Add screenshot (drawer)                      │
│ PASS Start-of-day cash read                          │                                              │
├ Controls: Setting | Now | What it affects · how it changes ──────────────────────────────────────────┤
│ Alerts shown per day (display cap) [select]: the only control here                                  │
│ Signal engine · Forwarding · Trading mode · Replay · Personal alerts · Batch · LAN · Learn · AI     │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

Phone: the checklist states and details, read-only. Loading the ban list, notes and the cap are done on the PC.

## 3. Data and polling

Checks come from the shell status (`/api/orchestrator/session/mode`, health, Kite status), `/api/orchestrator/settings-overview`,
`/api/orchestrator/batch-health`, the ban-list state, and the T-400 margins read (`GET /broker/kite/margins`, new).
Polling every 60 s is kept but **paused while hidden**, and the shell status is shared rather than re-polled. Writes:
POST alert-cap (display only), POST ban list, Athena POST confirm / notes / screenshots. All of them are refused over
the LAN, and no write control is rendered there.

## 4. States

Ban list missing (FAIL; stock ideas UNAVAILABLE, indices exempt), an Athena 500 (only the notes block is
UNAVAILABLE), Kite expired, after close (checks reopen at 09:00), holiday, phone read-only. See `States.dc.html`.

## 5. Teaching

Each check has a one-line "why", for example: "Without today's ban list the ban check fails closed for stock ideas;
indices are exempt." Learn lines explain what breaks when a check fails. A 4-step tour.

## 6. Honest wording

ON/OFF switch-like chips for read-only rows become plain values with "read-only on purpose" or "no safe write
endpoint". "Mark done" says "records the time you looked; it changes nothing". There are no retired limit amounts;
the risk settings come from T-400.

## 7. Performance

Shared shell status; hidden-tab pause; blocks load independently with their own error states; no charts.

## 8. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Title, "N/M checks pass", purpose | shell page name; strip pill; tour |
| Read-failure alert, status messages | per-block UNAVAILABLE; status line |
| Controls panel intro + 14 rows (state tag, name, value, Affects, Change, read-only note) | Controls table (Setting / Now / What it affects · how it changes); alerts/day as the only control |
| Pre-open checklist (Kite, Health, SHADOW, Recorder) with action + Mark done | Before you trade (adds ban list, calendar/expiries, start-of-day cash) |
| Notes fold (category, text, Save, last 20) | Notes for the evening review |
| Liquide screenshots fold | "Add screenshot" drawer |
| BanListPanel (on Batch jobs) | inside the ban-list check |

## 9. Trader's checklist

- In 10 seconds at 09:10, can the trader see whether he is ready? Yes: "6/7 checks pass" and the FAIL named.
- Ages: every check shows when it was read.
- Advice or certainty: none.
- 09:16: the page reads "checks done", and the desk takes over.
- 15:20 on expiry Tuesday: not a session-page moment; the calendar check named the expiry in the morning.
- Kite stale: the Kite check turns FAIL with the time.

## 10. Open questions (5)

1. Should the ban list be loaded automatically from the NSE file (T-?) instead of pasted?
2. Should "Mark done" exist at all, given every check reads the system?
3. Move the Liquide screenshot upload to Research lab or keep it here?
4. Should the alerts-per-day cap move to Settings with the other preferences?
5. Should the checklist block the desk view until it is read (proposed: no; only the strip link)?

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-396.1 | Checklist with seven checks from the system | `components/SessionControl.jsx`, `lib/session-controls.js` | each check shows its read time | vitest |
| T-396.2 | Ban-list loader moved into the check | `BanListPanel.jsx`, `BatchWorkspace.jsx` | loaded state visible on the desk evidence | vitest |
| T-396.3 | Controls table honesty *Codex* | `lib/session-controls.js` | no switch-like chips on read-only rows | vitest |
| T-396.4 | Risk settings block from T-400 | new block; reads the T-400 sizing endpoint | no typed capital shown | vitest |
| T-396.5 | Independent block loading + hidden pause | `SessionControl.jsx` | a 500 on notes leaves the rest intact | vitest |
| T-396.6 | Recorder age as a time *Codex* | session today mapping | "last write 09:04:10" | vitest |
