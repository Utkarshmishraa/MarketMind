# T-402: News redesign

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/news/` (`Main`, `Phone`, `States`, `Teaching`). DEMO data.

## 0. Summary

1. **List plus reader.** Dense rows (publication time, headline, source, region, the symbols it touches) sit on the
   left; the selected story is on the right. This replaces the grid of 113-134 px cards (11 visible,
   `17-ui-audit-athena.md:14`).
2. **"Your trades and ideas" filter and tag.** A story naming a symbol you hold or have as an idea is tagged "YOUR
   SYMBOLS". The reader shows "On the desk: idea I-0436". A results date inside an idea's horizon is the event flag
   the desk card shows (T-320).
3. **Time honesty kept.** Rows are ordered by publication time, not fetch time. Older context is labelled "not a live
   update". The feed line shows the update time and the number of sources that responded.
4. **"Possible India effect"** becomes "India context (editorial, not a trade call)".
5. The dead `NewsCard.jsx` (BUY/SELL signals, "Conf.") is deleted. No charts.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | Tall cards, few stories on screen | `17-ui-audit-athena.md:14` |
| P2 | No link between a story and your trades or ideas | inventory 8 Oct |
| P3 | Dead component with BUY/SELL/"Conf." wording | `components/NewsCard.jsx` (never imported) |
| P4 | "Possible India effect" can read as a forecast | `app/news/page.jsx` |

## 2. Layout

```
┌ strip: window Recent|3 days|7 days · filters All|Your trades and ideas|India|Global · feed 11:40 · 9 sources ┐
├ Stories (7/12): time · headline · source · region · symbols · [YOUR SYMBOLS] ┬ Story (5/12) ─────────────┤
│                                                                              │ source · time (publication)│
│                                                                              │ headline · summary         │
│                                                                              │ India context (editorial)  │
│                                                                              │ Touches · On the desk      │
│                                                                              │ Read the original source   │
└──────────────────────────────────────────────────────────────────────────────┴────────────────────────────┘
```

Phone: the headline list; tap opens the story.

## 3. Data and performance

`GET /api/news` (React Query): the silent poll every 90 s (15 s while refreshing) and the hidden-tab skip are kept.
The "your symbols" tag uses the symbol list already loaded by the shell (desk open trades and ideas); no extra request.

## 4. States

Checking sources, updated, partial (source errors listed), no source responded (UNAVAILABLE with the hint), older
context, no match, phone. See `States.dc.html`.

## 5. Teaching

"why?" on the YOUR SYMBOLS tag and on the India context. The glossary covers publication time, event flag and
editorial context. A 3-step tour.

## 6. Honest wording

"Possible India effect" becomes "India context (editorial, not a trade call)". `NewsCard` signals are deleted.

## 7. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Header title, purpose, meta, refresh | shell; strip |
| Publication window, search, region, count | strip filters (search via Ctrl K and a search box over the list) |
| Feed meta line, error, loading, empty states, source errors | strip pill; States |
| Pinned India context | a "Pinned" lane at the top of the list |
| Story cards (source, region, headline, time tooltip, summary, India effect, original link) | rows + reader |
| Load more | infinite list with "End of available source records" |
| `NewsCard.jsx` (dead) | deleted |

## 8. Trader's checklist

The page is context; it carries no decision. The time and source come first, and older stories are labelled. No
signals and no confidence figures.

## 9. Open questions (5)

1. Should stories touching your open trades raise an INFO line on the desk row (never a sound)?
2. Keep "Pinned · India context", or fold it into the normal list?
3. Which sources should be on by default?
4. Should the event calendar (results, RBI, Budget) be shown here as a strip of dates?
5. Delete `NewsCard.jsx` now?

## 10. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-402.1 | List + reader layout | `app/news/page.jsx`, `MarketDeskLayout.module.css` | 25+ stories visible at 1366x768 | e2e |
| T-402.2 | Your-symbols filter and tag | news page; shell symbol list | tag on stories naming held or idea symbols | vitest |
| T-402.3 | Wording "India context (editorial)" *Codex* | news page, AI news service text | T-363 grep clean | vitest |
| T-402.4 | Delete dead NewsCard *Codex* | `components/NewsCard.jsx` | no import broken | vitest |
