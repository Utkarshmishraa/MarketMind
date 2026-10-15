# Dashboard review — 15 Oct 2026 (evening, market closed)

Owner request (15 Oct ~21:45): "review the dashboard and clean it up". Reviewed by Claude in a real browser on the
live Docker build (`http://127.0.0.1:3300/dashboard`, develop = main `5299813b`) at the owner's sizes: 1366×768,
1536×864 (125 % scaling) and a 375×812 phone. Market closed, so the live-session states (ticking prices, stale
amber) were not exercised; they need a check during the session. Data shown: Kite close values of 15 Oct.

**What already works:** the page fits one screen at 1366×768 and 1536×864 with no horizontal scroll; no console
errors; 797 DOM nodes; the slowest request was the NIFTY quote at 1.5 s; every number carries its source and age;
the decision-support footer is present. The findings below are clean-up, not data errors.

| # | Finding | Where (size) | Ticket |
|---|---|---|---|
| 1 | Sector names break mid-word ("Telecomm / unication", "Informatio / n") and the count column is clipped under the scrollbar | Sectors panel (1366) | T-815 |
| 2 | Mover symbols truncated ("ICICI…", "RELI…", "BHA…", "NEST…") although the row has room; the bar takes the width | Movers panel (1366, 1536) | T-815 |
| 3 | "By sector" heatmap is inconsistent: at 1536 sector names are grid tiles, clipped and interleaved with stocks ("Telecommunication tion", "Fast Moving Consumer"); at 1366 no sector labels show at all, so the grouping is invisible | Heatmap (1366, 1536) | T-816 |
| 4 | The session state is said five times: phase pill, "closed · 15:30" pill, "CLOSED · session of Thu 15 Oct · index close 15:35 · F&O 15:40", "Kite indices · closed · index close…", the heatmap header and the breadth card repeat the closes | Header strip, heatmap, breadth | T-817 |
| 5 | Internal IDs shown to the trader: "(D-005)", "ADVISORY (D-006)", "(T-400)" in subtitles and why? texts | VIX card, Daily budget, why? texts | T-817 |
| 6 | A permanent toolbar row (Learn OFF · Glossary · Tour · v1 layout) on every visit | Header strip | T-817 |
| 7 | Phone: header pills clipped ("SHADOW · forwarding O"); the status lines fill the first screen and the index cards start below it; card high/low clipped ("H 23,056."); an unlabelled "· 4 h 17 min" age | 375×812 | T-818 |
| 8 | Footer "Heatmap and research stay on the PC." is unclear (left over from the cloud plan) | Footer | T-817 |
| 9 | The legacy v1 dashboard is still reachable (`?dash=v1`) and maintained alongside v2 | `parts.jsx` link, v1 page | T-819 |

Acceptance for every ticket follows the UI rules in CLAUDE.md: a Playwright test on mocked data with a fixed clock
that fails on the old behaviour, visual baselines updated with a stated reason, and both checks: FUNCTIONAL (same
data, nothing lost) and UX (a trader finds the signal faster and can still tell fresh from stale).
