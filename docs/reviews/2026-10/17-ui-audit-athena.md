# T-339 UI density audit: Athena client (:3000), 6 Oct 2026

Method: headless Chromium (Playwright) at 1366x768 and 390x844 against the deployed build (before) and a temp
`next build` + `next start -p 3999` of the edited sources (after). Screenshots: `evidence/private/ui-review/density/athena/{before,after}-{d,m}-<route>.png` (gitignored).
All Athena pages use one fixed viewport shell (`html,body{overflow:hidden}`); the data panels scroll inside it.

## Problems found (before)
| Page | Problem |
|---|---|
| All | 250 px nav rail with 9 px link padding: 13 links + 4 group labels take 640 px; content width 1116 px at 1366 |
| Dashboard | Data-sources strip 58 px (the "Change" link wrapped to a second line); index tiles 66 px (value on its own row, change on another); heat tiles 46 px; research rows truncate the caveat ("OLD / UNTIMED . DO NO...") |
| Dashboard | Header stats (breadth, sectors, research, my trades) overflow under the status pills; later stats clipped |
| Settings | 7 tab buttons wrapped to 2 rows (70 px); table rows 39 px so the last rows of System Status fell below the fold |
| News | Cards 113-134 px (10-12 px padding, 20 px headings spacing): 11 cards visible |
| Batch jobs | Each incident row 33 px, each job ticket 83 px (status badge on its own row): 15 rows visible |
| System links | Cards 66-82 px with 16 px page padding |
| Personal trades | Already compact (kept, tests/personal-blotter.test.jsx untouched) |
| Chat (m-chat) | `/chat` is the AIAD workspace: white theme, 682 px wide on a 390 px phone (horizontal overflow). Outside the Athena client; handed to the AIAD owner |
| Portfolio empty state | Tall dashed empty box and a broken emoji glyph (tofu) in the icon; text-heavy hint (not changed: portfolio/page.jsx logic) |
| Colour | Lime accent (#c6f277) is used for nav, PASS, positive P&L, chips and links: colour does not signal urgency alone (A-15, left for the nav redesign) |

## Rework (CSS only, overrides appended; no JSX/logic)
Files: `app/globals.css`, `components/dashboard/Dashboard.module.css`, `DataSourceSelector.module.css`,
`WorkspaceOperations.module.css`, `MarketDeskLayout.module.css`, `ui/ui.module.css`, `SystemLinks.module.css`.
- Rail 250 -> 204 px (184 px under 1100 px); links 9 -> 5 px padding; group gaps 10 -> 4 px.
- Slim sticky page header (34 px min), pill and stat padding reduced; tabular numerals on all tables.
- Tab bars (`compact-view-tabs`) one row; `data-table` cells 10 -> 6 px.
- Dashboard: index tile 66 -> 53 px (value and change share a row), heat tile 46 -> 40 px, data strip 58 -> 30 px.
- News cards ~100 px; Batch tickets ~52 px and incident rows ~26 px; System link cards ~54 px.

## Measured (items fully above the fold, 1366x768)
| Page | Before | After |
|---|---|---|
| News stories | 11 | 14 |
| Batch jobs (incidents + tickets) | 15 | 25 |
| Settings (tabs + rows) | 7 tabs on 2 rows, 11.5 rows | 7 tabs on 1 row, all 12 rows |
| Dashboard heat-map panel height | 511 px | ~572 px (+12 %) |
| Content width | 1116 px | 1162 px |
| Personal trades, System links, Session, Portfolio, Chart | unchanged | unchanged |

Open (not done, out of CSS scope): breadth shown twice with different universes (A-8), 24 h time everywhere (A-12), colour used for urgency only (needs JSX tone classes), portfolio empty-state glyph.
