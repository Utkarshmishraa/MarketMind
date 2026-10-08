# Acceptance checklist — 8 Oct 2026

Written 8 Oct 2026 from `docs/BOARD.md` as it stood at `9a7f224` (read only; the board was not changed).
It covers the 110 tickets the board summary (14:13 IST) lists as IN REVIEW, plus the 40 TODO and 7 BLOCKED rows
for section 3.

How to use it:
- Tick a box only when you saw the result yourself on the live laptop. Then tell the lead the ticket id; the lead
  moves it to DONE on the board (R-086). Agent review alone never makes a ticket DONE.
- Everything here is look-only. Do not change settings or press Approve to test something.
- "Market hours" means the check needs live prices (09:15–15:30 IST). "After the close" means after 15:30.
- Some new pages sit behind a switch in the address. Example: `http://127.0.0.1:3000/dashboard?dash=v2`.
  Without the switch you see the old page.

Addresses on the live laptop:

| What | Address |
|---|---|
| Athena (main app) | `http://127.0.0.1:3000/<page>` |
| Orchestrator desk, current layout | `http://127.0.0.1:8001/` (also embedded at `:3000/orchestrator`) |
| Orchestrator desk, new layout | `http://127.0.0.1:8001/?desk=v2` |
| Phone (home Wi-Fi, after LAN access is on) | the address printed by `lan-on`, e.g. `http://192.168.x.x:3000` |

---

## 1. Tickets you can check yourself, grouped by where you look

Suggested walk: groups A to J in order during market hours (about 60 tickets), then K and L after 15:30,
then M the next morning. Group N is reading only. Group O needs no look from you (see section 2).

### A. App shell and Dashboard — `:3000/?shell=v2`, then `:3000/dashboard?dash=v2` (6)

- [ ] **T-394** New app shell (menu, status strip, phases). Open `:3000/?shell=v2`. Expect the menu grouped as Trade / Market / More, one status strip, the market phase (incl. EARLY and closing AUCTION) and an honest Kite age.
- [ ] **T-395** Dashboard v2, phase-aware with desk summary. Open `:3000/dashboard?dash=v2`. Expect the page to match the market phase, a desk summary, and short teaching notes.
- [ ] **T-277** Athena pages show consistent trade figures. Compare today's P&L on Dashboard, Personal trades and the desk. Expect the same figure; no closed position listed under Open; no STUB card.
- [ ] **T-256** Same as T-277 (umbrella row). Same check as T-277.
- [ ] **T-339** Athena pages denser and easier to read. Click through Dashboard, Personal trades, Settings, News, Chart, Research, Batches. Expect a one-line purpose on each page, times in 24 h IST, clear empty states.
- [ ] **T-385** Your 7 Oct UI list. Expect: page name shown once; Dashboard heatmap one band (about a quarter of the height); Settings long text as label/value rows; Session control shows real toggles only where safe; a manual trade journal on Personal trades.

### B. Orchestrator desk — `http://127.0.0.1:8001/?desk=v2` and `http://127.0.0.1:8001/` (27, market hours)

New layout first:
- [ ] **T-389** Desk v2: lanes and one case file. Open `:8001/?desk=v2`. Expect lanes; clicking an alert opens one case file with 7 steps (alert, idea, evidence, risk/size, decision, my trade, outcome); Review view and tour work. Give your verdict on `/ux-designs` (group I).

Current layout (`:8001/`):
- [ ] **T-272** Old desk fixed for your complaints. Expect: mouse wheel over a chart scrolls the page (no zoom); large docked chart; newest on top; Live selected on open.
- [ ] **T-254** Same as T-272 (umbrella row). Expect the docked chart at least 640x380 and rows that do not jump between refreshes.
- [ ] **T-233** Approval charts readable, no scroll-zoom. Scroll the page over an approval chart. Expect the page to scroll; chart readable at 1366x768.
- [ ] **T-269** Index plan is a watch, not a trade. Expect the index plan card with no Approve/Reject buttons, and one queue row per idea.
- [ ] **T-234** Index plan names its CE/PE contracts. Expect the card to name the CE and PE contract, or say why not.
- [ ] **T-229** Active trades panel in one place. Expect only open trades with stop/exit watch; no personal events in the approval queue; no expired contracts.
- [ ] **T-227** Markets tab and charts for your positions. Expect 1-minute candles by default; your open position has its charts; a closed one drops off.
- [ ] **T-310** Scanner: top rising and falling stocks. Expect two ranked lists with tags. Pick one stock and compare its % change vs previous close with Kite.
- [ ] **T-311** Indicator view for one stock. Click a scanner row. Expect EMA, RSI, ATR, VWAP, previous day high/low beside the chart; unknown values show a dash.
- [ ] **T-314** Market context beside the chart. Select a NIFTY or BANKNIFTY position. Expect PCR, OI walls, max pain with source and age, and a hint (aligned / conflicting / neutral) with reasons.
- [ ] **T-337** Today's game plan panel. Expect real data: risk budget in rupees, ban flags, watch plan with levels, yesterday recap; unknown values say why.
- [ ] **T-324** Today's picks panel loads. Expect the panel to load; if the engine is down, a plain fallback message, not an error.
- [ ] **T-325** Picks capped and stable. Expect never more than 5 picks, a reason on each, and no reshuffling between re-rank times.
- [ ] **T-327** Picks panel layout. Expect 5 fixed slots that do not move across refreshes (check the phone in group J too).
- [ ] **T-328** Backtest evidence on each pick. Expect n, hit rate with a range, mean R after costs and the ack state; "no evidence" shown when missing, never invented.
- [ ] **T-333** Observed engine signals board. Expect no Approve button and an UNPROVEN / observe-only label. Note: the engine has not produced a signal yet (T-410), so the board may be empty.
- [ ] **T-278** Live quote check before approval. Open an option idea's approval card. Expect liquidity OK / THIN / NO_QUOTE; THIN or NO_QUOTE blocks Approve.
- [ ] **T-318** Same as T-278 (built together). Expect spread, volume and OI, or a clear "quote unavailable" block.
- [ ] **T-316** Option selection guide (information only). Open the guide on an idea. Expect ATM and one strike each side with delta, premium, spread, lots that fit; nothing preselected. Compare one premium with Kite.
- [ ] **T-320** IV percentile and events on idea cards. Expect an IV percentile field (blank until 20 sessions exist) and event flags (none yet; the event calendar is empty).
- [ ] **T-335** Stops shown correctly on option ideas. Expect an idea whose stop moved to cost to say "stop trailed" with the initial stop; bad levels show INVALID_LEVELS and cannot be approved.
- [ ] **T-331** Early-exit warning on open trades. With an open position, expect at most one "consider exiting before the stop" warning per cause, with the reason. Never an order.
- [ ] **T-283** Keyboard and alert acknowledge. Use the keys from the on-page help; acknowledge or snooze an alert, reload. Expect it to stay acknowledged.
- [ ] **T-340** Trade coach tips. Hover the i-marks; switch Learn mode on and off. Expect tips on cards and a before-you-take-it checklist; Learn off hides nothing important.
- [ ] **T-341** Flash and sound on your own trades. When your trade nears target or stop, expect a flash and sound; Mute silences it; queue items flash without sound.
- [ ] **T-338** Desk fits more on screen. At 1366x768 expect the decision blocks above the fold. (Phone sideways scroll: group J.)

### C. Personal trades — `:3000/personal-trades?pt=v2` (8, market hours)

- [ ] **T-391** Personal trades v2, one place per trade. Expect each trade in one place; open legs show "N Kite fills"; exit source says UNKNOWN (expected until T-406). Give your verdict on `/ux-designs`.
- [ ] **T-315** Dense trades table. At 1366x768 expect 8+ positions without scrolling, a one-line day KPI, closed positions in a collapsed table.
- [ ] **T-270** P&L from your Kite fills. Pick one closed leg and compare its P&L with Kite / Console. Expect a match and one P&L per position with its basis.
- [ ] **T-253** Same P&L everywhere, no TIGHTEN. Expect the same P&L and trade count as Dashboard and desk; the word TIGHTEN nowhere.
- [ ] **T-271** Only the rule stop or its trail. Expect no other stop suggested; an over-budget trade shows "N lots fit" or "skip".
- [ ] **T-237** Same as T-271 (built together). Same check.
- [ ] **T-226** Verdict on the position card. Expect HOLD / BOOK / EXIT on each card. If you see TIGHTEN, tell the lead (see section 3).
- [ ] **T-210** Your Kite positions tracked automatically. Expect your open positions labelled "Personal trade" with MIA levels; closed trades with net P&L after costs.

### D. Live chart — `:3000/chart?chart=v2` (2, market hours)

- [ ] **T-398** Live chart v2 with your trade lines. Select your open option. Expect Premium view with 1-minute candles and entry/stop lines; indices show no VWAP or volume; the Ideas rail names contracts (the "[object Object]" fix is `742ab7c`, check once deployed).
- [ ] **T-284** Chart wheel scrolls, Ctrl+wheel zooms. On `/chart` and any Athena candle chart, expect plain wheel to scroll the page and Ctrl+wheel to zoom.

### E. Market insight — `:3000/market-insight?mi=v2` and `:3000/insight` (4, market hours)

- [ ] **T-392** Market insight v2 grouped by question. Open `?mi=v2`. Expect the market summary first and the 12 tabs grouped by trader question.
- [ ] **T-387** Native Market Insight keeps every field. Compare `:3000/market-insight` with the original (under More, `:4174`). Expect no missing field and no "certainty %".
- [ ] **T-313** Insight panels are no longer empty. Expect Option confluence, Signal radar and Smart money panels filled for NIFTY and BANKNIFTY.
- [ ] **T-279** One regime word everywhere. Expect TREND_UP / TREND_DOWN / RANGE on ideas and pages. Known gap: Athena's regime may still say UNMAPPED.

### F. Session and checks — `:3000/session?session=v2` (4)

- [ ] **T-396** Session v2: 8 ordered checks. Expect 8/8 checks; the ban-list check PASS with source, trade date and names. After the 17:30 run, expect the automatic NSE fetch to work (fix deploys after 15:45).
- [ ] **T-216** Failed batches visible; ban list daily. Expect a failed batch to show as an incident on Batches/Operations, and the ban list to arrive daily on its own.
- [ ] **T-334** Morning Check shows the right commit. In the Morning Check after 09:00, expect "Deployed commit" PASS and Orchestrator mode LIVE.
- [ ] **T-285** Disk space guard. In Status / Morning Check, expect the Windows drive free GB and each store's size.

### G. Settings — `:3000/settings?settings=v2` (6)

- [ ] **T-397** Settings v2 and Kite login safety. Expect Kite in 3 steps, each setting marked ENFORCED or ADVISORY, a risk-% effect panel. From the phone, Kite connect / margins must be refused.
- [ ] **T-321** Rules and limits page. Expect every setting listed with a plain explanation.
- [ ] **T-400** Risk and sizing from real Kite cash. Expect 1R from Kite start-of-day cash, a daily budget that computes, no closed leg with unknown P&L. Equity idea cards say UNAVAILABLE for risk (by design).
- [ ] **T-323** 1R and daily limit shown. Expect the calculated 1R and daily limit (now from T-400; see section 3).
- [ ] **T-147** Kite key not sent to the browser. After your normal Kite login, expect login to work; the lead confirms the status shows only a key hint.
- [ ] **T-083** Kite secret not kept in the browser. After your normal Kite login, expect login to work; the lead confirms no secret in browser storage. Then T-113 (rotate the secret) can start.

### H. Windows desktop (2)

- [ ] **T-343** One launcher. Expect four desktop icons plus a Tools menu, and no other icon to click to register anything.
- [ ] **T-384** One owner per PC. From the vasun account, click the icon. Expect the owner's dashboards open and no second copy starts; your trade history is present.

### I. UX designs page — `:3000/ux-designs` (1)

- [ ] **T-390** Design review page. Approve or comment on one design. Expect the lead to see it in the review log. Use it for T-389, T-391, T-392.

### J. Phone over home Wi-Fi (3, plus layout checks)

- [ ] **T-231** Phone access with a login. Turn on LAN access, open the printed address on the phone. Expect the passcode screen, then MIA; nothing from outside the home.
- [ ] **T-290** Phone is read-only. On the phone, try any button that changes something (e.g. acknowledge). Expect "read-only until HTTPS is set up".
- [ ] **T-386** Copy a Kite symbol over plain HTTP. On the phone or other PC, copy a symbol and paste it into Kite. Expect the exact symbol, no extra characters.
- Also look on the phone: desk cards (T-272), picks slots (T-327), no sideways scroll (T-338), bottom bar (T-394).

### K. After the close — 15:30 to 16:00 (3)

- [ ] **T-282** Labels say CLOSED after the close. Open the desk after 15:30. Expect breadth, regime and signals marked CLOSED or STALE, not LIVE.
- [ ] **T-236** Session outcomes panel. At 15:35 open the Outcomes panel on the desk. Expect every idea of the day with its outcome; failures have a reason.
- [ ] **T-266** Ideas closed at the session end. After 15:30 expect no intraday idea still open. The lead also counts it in the database.

### L. Batches page the next morning — `:3000/batches` (2)

- [ ] **T-268** Night batches complete and honest. Expect 8/8 batches for the same session and no false ban-list incident.
- [ ] **T-342** Night batch no longer crashes. Expect the night batch completed and the ban list loaded (or the paste-in panel used).

### M. Read and decide (3)

- [ ] **T-232** Product review sign-off. Read `docs/reviews/PRODUCT-REVIEW-2026-10.md` and say go or no-go.
- [ ] **T-235** Your 5 Oct trade analysis. Read `docs/reviews/2026-10/06-trade-analysis.md`.
- [ ] **T-217** Reward:risk minimum decision. Decide: align the levels or the 1.5 minimum. See section 3 (T-347, T-362 overlap).

### N. Nothing to see — backend or agent-verified only (39)

These are listed in section 2. You do not need to look; the lead verifies them and tells you the result.

---

## 2. Agent-verifiable tickets (the lead checks with logs, replays or tests)

All marked **agent-verifiable**. Where a ticket also has something you can look at, it says so.

- [ ] **T-260** Decisions every 30 s without a browser. Count decision gaps in the database; gap-as-fault was added in `897e789` (check after deploy). Evidence in section 4.
- [ ] **T-261** Health endpoints and supervised loops. `curl` `/health/live` and `/health/ready` on :8001 and :8002 after `897e789`/`9a7f224` are deployed; run the injected-error drill.
- [ ] **T-262** Fast /health under load. Time `/health` with 10 concurrent `/monitor` calls (must stay under 1 s); measure idle dashboard traffic (under 2 MB/min).
- [ ] **T-267** Entry alerts within 90 s. Measure p50 from bar close to alert. Fix held in `docs/backlog/T-267-wip.patch` (T-412).
- [ ] **T-250** WS-A umbrella. Closes when T-260..T-263 close.
- [ ] **T-252** WS-C umbrella. Closes when T-266..T-269 close.
- [ ] **T-322** Alert budget flood mode. Fire a test burst of 60 alerts; expect calm flood mode, critical alerts intact.
- [ ] **T-244** Engine signal becomes an idea. Cannot be seen live: the engine has never written a signal (T-410). See section 3.
- [ ] **T-164** Option-chain recorder every minute. Count recorder rows 09:15–15:30 today.
- [ ] **T-183** Daily archive of snapshots and bars. Check the 15:50 archive exists with checksums.
- [ ] **T-191** Stock contract facts load. `curl :8004/api/instruments/RELIANCE` answers FRESH.
- [ ] **T-300** Outcomes for observed engine signals. Check the evening report section; empty until the engine fires (T-410).
- [ ] **T-206** Machine readiness in `marketmind verify`. Run `marketmind verify` on the laptop (row still names the RTX; section 3).
- [ ] **T-225** Backtest gate in shadow. Confirm enforce is still OFF and shadow verdicts are logged.
- [ ] **T-240** Signal engine design doc. Doc review only.
- [ ] **T-241** Tick collector reconnects. Find one live Kite reconnect in the logs with no duplicate bars.
- [ ] **T-242** CPU-only indicators. Compare with the reference; confirm no GPU use.
- [ ] **T-243** Signal state machine. Tests; state survives a restart.
- [ ] **T-245** Optional engine packages. Engine reports READY on the laptop.
- [ ] **T-246** Engine replay report. Report exists (superseded by T-301; section 3).
- [ ] **T-280** Engine family in strategies.yaml. Family listed UNPROVEN; gate cache rebuilt once.
- [ ] **T-281** Engine restart and reconcile. Restart test keeps the signal; reconcile report.
- [ ] **T-289** Config snapshot and boundary test. Boundary test in the gate; migrations (ADR-16) not done yet.
- [ ] **T-291** AIAD does not crash-loop. No unplanned AIAD restarts in today's journal.
- [ ] **T-293** Baseline beside every accuracy figure. Report shows baseline and n.
- [ ] **T-301** Cost-aware engine validation. Report done: result negative, engine stays observe-only.
- [ ] **T-302** Engine Parquet back-fill. Run once on the laptop; DuckDB view returns history and live.
- [ ] **T-303** Optional engine filters. Comparison report per filter (not run yet).
- [ ] **T-306** Liquidity-ranked scanner universe. Ranking documented and versioned.
- [ ] **T-307** Library and licence table. Table in `docs/OPERATIONS.md`, dated.
- [ ] **T-312** Price-action pre-filter replay. Report with and without the filter.
- [ ] **T-319** Expiry in trading days. Code built; replay table by days-to-expiry not built.
- [ ] **T-326** Pick lifecycle tracking. Tests cover every transition; survives a restart.
- [ ] **T-329** Candidate features walk-forward. Report done: no variant qualifies.
- [ ] **T-330** Startup and schedule audit. Matrix doc; cold start with no browser runs every check.
- [ ] **T-332** Battle test drill. Drill report passes; gate green.
- [ ] **T-336** Committee round 2 findings. Each finding closed with a test or re-filed.
- [ ] **T-375** Test strategy fixes. Mutation survivors killed.
- [ ] **T-377** Market rules verified. `RULES-VERIFICATION.md` has no WRONG or OUTDATED row.

---

## 3. Probably stale or superseded — for you to decide

The lead does not close these on its own. Each line says why it looks stale and which ticket likely replaces it.

**Board summary mismatch**
- **T-189** The 13:37 summary listed it as IN REVIEW while its row says DONE (5 Oct). The 14:13 summary no longer
  lists it. Nothing to do unless it comes back.

**IN REVIEW**
- **T-206** Names the RTX 5070 Ti. The live machine is the laptop since 7 Oct. Likely replaced by T-384, or re-run on the laptop.
- **T-210** Waits for "today's session" of 5 Oct and a 22400 CE position. Replaced by T-270, T-391 and T-400.
- **T-226** Card verdict includes TIGHTEN and limit-stop alerts. R-083 removed both. Replaced by T-237 / T-271.
- **T-227** 1-minute charts on the Markets tab (5 Oct). Charts now live on the Live chart v2 and "charts on demand". Replaced by T-398.
- **T-229** Monitoring redesign; its Athena part never started. Replaced by T-389 (desk v2) and T-395 (dashboard v2).
- **T-233** Built inside T-272 / T-254. Duplicate of T-272.
- **T-234** Same acceptance as T-269. Duplicate of T-269.
- **T-237** Same acceptance as T-271. Duplicate of T-271.
- **T-250, T-252, T-253, T-254, T-256** Umbrella rows that repeat T-260..T-277. Close with their children.
- **T-244** Says engine signals become approvable ideas. Later work keeps engine signals observe-only and non-approvable. Replaced by T-333 / T-301; also T-410 (engine never fired).
- **T-246** Replay without costs. Replaced by T-301 (cost-aware, result negative).
- **T-164** Waits for "Monday's session" (5 Oct). The recorder has run since. The lead can close it from today's rows.
- **T-183** Waits for "today 15:50" (5 Oct). Overlaps the nightly bundle T-265.
- **T-191** Waits for an "after-close deploy" of 5 Oct. Many deploys since. The lead can check with one `curl`.
- **T-147, T-083** Wait for "the next real Kite login". You log in daily, so they can be checked now. T-113 then unblocks.
- **T-334** About the 6 Oct Morning Check on the 5070 Ti. The laptop's morning check reported GO. Likely already met.
- **T-323** Still mentions the Rs 1,500 / 2,500 ceilings. T-400 removed them. Replaced by T-400.
- **T-318** Built with T-278, same check. Duplicate of T-278.
- **T-216** Its open User-Agent decision was answered by `0ad0325` (browser UA for the NSE download). Replaced by T-396 / T-411; visibility part absorbed by T-268.
- **T-338, T-339, T-340, T-341** 6 Oct rework of the old pages. The v2 pages replace those pages. Replaced by T-389, T-391, T-394, T-395, T-398 once you accept v2.
- **T-336** Its open item is a UI committee re-run "with a browser". The v2 design reviews (`ux-T-<n>-review.md`) cover it.
- **T-232** Product review sign-off. The 6 Oct audit (`docs/audit/2026-10/FINAL-VERDICT.md`, T-360..T-377) came later.
- **T-217** Reward:risk minimum as a gate. Overlaps T-362 (personal limits stop gating) and T-347.

**TODO**
- **T-247** Release train for "tonight" (5 Oct). Releases have shipped since (develop = main). Replaced by the release process (T-332, `docs/PROCESS.md`).
- **T-224** Fault drills deferred from 5 Oct. Folded into T-275 (its row cites T-224).
- **T-203** Waits for recorder rows "after today's session" (5 Oct). Rows exist now. Overlaps T-368 (replay integrity).
- **T-199** Wording "Enter the trade now". Covered by T-363 (honest wording removes it).
- **T-304 and T-388** Both are Tailscale remote access. Duplicates; keep T-388 (newer topology).
- **T-346** Re-run the variants study with a clean split. T-368 covers a clean split with an embargo.
- **T-347** Partly stale: the Rs 2,500 / 1,500 ceilings are gone (T-400). The 1.0R vs 1.5R target and IPFT questions remain.
- **T-345** Liquidity gate units mismatch. Overlaps T-362 (gates fail closed). Possibly one fix.
- **T-295** (BLOCKED) Equity NSE charge 0.00307. Overlaps T-377 (delivery NSE charge 0.00307).
- **T-286, T-287, T-292, T-299** Labelled "next release". This is now the release; they need a new date, not closing. T-289 also points at T-286 (secrets move).

**BLOCKED**
- **T-016** Medium-term stock family from the pre-4 Oct backlog, no named decision. Engine and variant studies came out negative (T-301, T-329). T-294 is the current route.
- **T-113** Blocked only on T-083, which can be checked now (group G).

---

## 4. Live evidence already recorded today (8 Oct) — needs your look

The lead measured these on the live laptop today. Each is marked **evidence recorded 8 Oct, needs your look**.

- [ ] **T-260** Decision scheduler. PASS: 455 of 457 gaps within 30 ± 5 s (two short ones were an early run and a deploy). Gap-as-fault added later in `897e789`.
- [ ] **T-261** Health endpoints. FAIL at measurement (404 on :8001 and :8002). Built afterwards in `897e789` and `9a7f224`; needs a fresh measurement after deploy.
- [ ] **T-262** /health under load. FAIL, intermittent: 2 of 15 calls over 1 s under 5 concurrent `/monitor`.
- [ ] **T-266** One lifecycle per idea. PASS so far at 13:04: 195 ideas, 0 voided, 0 expiries after activation. Session-end close still to check (group K).
- [ ] **T-267** Entry alert speed. FAIL: p50 155 s, p90 341 s. Fix held until proven (T-412).
- [ ] **T-391** Personal trades v2. Seen at 13:07: open legs show their Kite fills. Exit source UNKNOWN until T-406.
- [ ] **T-396** Session v2. Seen at 13:06: ban check PASS, 8/8 checks. Automatic NSE fetch fix deploys after 15:45; confirm at 17:30.
- [ ] **T-398** Live chart v2. Seen at 13:05: premium candles with trade lines for the open NIFTY 22350 PE. "[object Object]" fix is `742ab7c`.
- [ ] **T-400** Risk and sizing. After hotfixes at 12:44 and 12:58: no closed leg with unknown P&L, daily budget computes. Collateral check (M8) still open.

(T-273 alert tiers was closed as DONE today on your instruction; nothing to check.)
