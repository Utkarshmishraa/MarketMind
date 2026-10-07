# T-402 News redesign: trader and UX review

Date: 8 Oct 2026. Read-only reviewer (F&O desk lead + UX). Read: T-402 spec, all four news canvases, `app/news/page.jsx`, `market-display.js`, `market_feed.py`, `news_context.py`, `event_calendar.yaml`, T-342, T-316, T-395. Canvas figures are DEMO.

## 1. Verdict: SHIP WITH CHANGES

List plus reader is right. It shows about 3x more headlines than the cards, and dropping `NewsCard.jsx` removes the last BUY/SELL wording. But the spec says time order and "editorial" context are "kept". The code does neither. News also starts to own event flags, which belong to the event calendar. And the teaching canvas is copied from Market Insight.

## 2. Must-fix

1. **The list is not in publication-time order.**
   Why: the server sorts by `rankScore`: source count x 6 (capped at 24) plus freshness (`market_feed.py:470,862`, `:590-600`). `mergeStories` keeps that order (`market-display.js:45-49`). So an old story with four outlets sits above a fresh one with one outlet. Undated items are kept (`market_feed.py:977-978`).
   Change: sort by `publishedAt`, newest first. Put undated items last under "Publication time unknown". Add a vitest that fails on today's order.
2. **"India context (editorial)" is not editorial.**
   Why: it is a MarketMind keyword rule (`news_context.py:2-17`, `evidence_type: POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION`). No rule produces the canvas texts (`Main.dc.html:144`). "Bank stocks are about a third of NIFTY by weight" and "IT is the second-largest NIFTY sector" are facts with no source.
   Change: label it "MarketMind keyword rule · possible channel, not proven cause · not from the publisher", and name the channel. Show only rule output. Any NIFTY-weight claim cites the NSE index factsheet with its date, or goes.
3. **News must not create event flags.**
   Why: the canvas says the results date in a headline "is an event flag on the card" (`Main.dc.html:144`; Teaching `why` text, line 102). Flags come only from `event_calendar.yaml` with a primary source (`event_calendar.yaml:1-3`, `T-316:20`). Events are owned by the dashboard pre-open card (`T-395:19`).
   Change: the reader may say "In the event calendar: RELIANCE results Fri 16 Oct (source, updated date)". Otherwise it says "Not in the event calendar". Open question 4: no events strip here, and no ban list.
4. **"YOUR SYMBOLS" is a name match. It needs an UNAVAILABLE state.**
   Why: tickers come from keyword matching (`market_feed.py:521-525`), so false matches happen. If the shell symbol list fails, the missing tags look like "nothing of yours".
   Change: the tag reads "name match". If the desk list is missing, the filter shows "Your symbols: UNAVAILABLE".
5. **The source and feed counts must be honest.**
   Why: `source` joins the feed name and the publisher (`market_feed.py:747`), for example "Google India Feed 042 | Reuters". "9 sources responded" counts feeds out of a rotating batch of up to 24 (`:117-123`), not outlets. Duplicates are clustered (`:572-588`), but the reader hides `verification.sourceCount`.
   Change: the row shows the publisher, plus "via Google News" where it applies. The strip reads "9 of 24 feeds responded · 11:40 IST 8 Oct". The reader says "Reported by N outlets (not fact verification)".
6. **The teaching canvas belongs to Market Insight.**
   Why: the glossary at `Teaching.dc.html:102` covers Trade R, PCR, OI, max pain and Model POP, and the comparison panel is "Who is building positions?". None of publication time, event flag or context (spec section 5) appears. The tour has 3 steps, but the page's own rule says 4-6 (line 64).
   Change: write news terms: publication vs fetch time, feed vs publisher, deduplication, keyword context, name match.
7. **The phone design is a dead list.**
   Why: the cards are `<div>`s (`Phone.dc.html:126`), so a tap opens nothing and the keyboard cannot reach them. There is no source link, filter, tag, feed state or read-only pill.
   Change: rows are buttons of at least 44 px that open the reader with a "Read at <publisher>" link.

## 3. Should-fix

- Times show no date or IST ("11:31", "Feed updated 11:40"). Add a STALE state when the feed is older than 2x the ingest interval (15 min default, `market_feed.py:106`). States has tiles for neither STALE nor PARTIAL nor CHECKING.
- Today's 30-day window is dropped (`page.jsx:125` vs `Main.dc.html:148`), and "Recent" changes from 3 days to 1. The canvas has no search box. The backend also emits a `US` region (`market_feed.py:506`).
- The link is `href="#source"` (`Main.dc.html:137`). Keep `safeExternalUrl` and `target="_blank" rel="noopener noreferrer"` (`page.jsx:23-30,205`) in the T-402.1 acceptance. Keep the headline as a link.
- Copyright: show the headline, the publisher's RSS snippet (500 characters max, `market_feed.py:626`) labelled "Summary from <publisher>", and the link. Never fetch the article body.
- Use the T-389.1 shared poller. Virtualise the list (30 days can run to hundreds of rows). Drop the full-list `JSON.stringify` compare (`page.jsx:72`).
- Hide Refresh on LAN: it starts outbound fetches.
- No AI summary or VADER sentiment (`wealth_routes.py:259`) here. If one is added later, name the provider and add "model output, not advice". `aiPreview.model` is `NOT_RUN` today (`market_feed.py:767`).
- Separate ticket: `_connect_db` calls `sqlite3.connect` directly (`market_feed.py:237-238`), against the shared `connect_db()` rule.

## 4. Domain and accessibility errors

- Order claim false: `market_feed.py:470,862`. "Editorial" is false: `news_context.py:17`. Event-flag ownership: `event_calendar.yaml:1-3`.
- Fri 16 Oct 2026 is a Friday: correct.
- The selected-row ring `--decL #2d4f70` on `--s3 #232a35` is 1.69:1. In light theme, `#9cc3e6` on `#e6e9ee` is 1.52:1. Both fail the 3:1 rule for UI elements. Use a 3 px `--dec` left bar (`#86c5ff` on `#232a35` passes).
- Row and chip borders `--line #2b3340` on `--s1 #151a21` are 1.37:1, so the pressed chip relies on fill and weight. Add a check glyph.
- Chips are about 24 px and segments 30 px. Make them 44 px on phone.

## 5. Keep

- List plus reader, with `aria-current` on the selected row.
- "Headlines are context, never a signal". `signal: INFORMATION`, `confidence: None` (`market_feed.py:735`).
- Delete `NewsCard.jsx`. No charts.
- Feed states with listed source errors. UNAVAILABLE when no source responds.
- The 90 s / 15 s poll and hidden-tab skip. News has no Kite dependency, so the page still works when the token has expired.
