# The server dashboard and news layout

Implemented compact, scoped card layouts without editing the shared dashboard component or global CSS being changed by another agent.

- Dashboard: existing buy/sell opportunity cards remain at the top, bounded scrollable lists preserve every opportunity, and a responsive compact heatmap uses the remaining width. Existing polling and signal ownership are unchanged.
- News: three automatically pinned recent context cards, prioritizing stories with India transmission context; region filtering and headline/summary search; expandable summaries and source links; memoized story rendering and derived lists. These are informational stories, not trading recommendations. Pinned selection is an explicit heuristic, not a claim of verified market importance.
- Existing source timestamps, ingestion/error status, pagination, cache and refresh behavior are retained. No mock prices or news were added.

Verification: production build including lint/type checks passed; 56 frontend tests passed. Installed Edge verified both routes at desktop and 390px mobile width without horizontal overflow or JavaScript errors. Only Server frontend was restarted.

Files: app/page.jsx, app/dashboard/page.jsx, app/news/page.jsx, components/MarketDeskLayout.module.css.

Future optional enhancements: user-controlled pin preferences and source/topic preferences. Current pins update automatically with the existing feed refresh.
