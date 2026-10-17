# Friday 16 Oct 2026: why the IEX option exit waited (T-973)

Read-only analysis, 17 Oct 2026. Decision support only: nothing here places, changes or cancels an order, no Kite call
was made, and this is an explanation of market mechanics, not advice. Links: T-973 (this ticket), T-496 (calibrate
option liquidity, slippage and near-ban warnings).

## In plain words

- **The slow exit was IEX OCT 107 PE (`IEX26OCT107PE`, 27 Oct expiry, lot 4,350).** It is one of the thinnest option
  contracts in the market. The whole day only 13 lots changed hands in it, and something traded in only 11 of the 363
  minutes it was open. Your buy and your sell were 2 of those 13 lots.
- **"Market price" on the screen was the last trade, not a price anyone was offering.** When the exit sell was placed
  (about 12:06:58) the last traded price was ₹2.05, but that trade had happened 11 minutes earlier. The best buyer in
  the book (best bid) was only ₹1.99, and another seller was already asking ₹2.05.
- **A sell limit above the best bid cannot fill until a buyer comes to that price.** The exchange matches the best
  (highest) buy with the best (lowest) sell. Among orders at the same price, the earliest goes first (price-time
  priority). Your ₹2.05 sell was a resting offer. It waited until a buyer paid ₹2.05 at 12:07:56. That one buyer
  took exactly 4,350 units (your lot), the first trade in the contract since 11:56.
- **The entry waited too.** The buy was placed at about 11:18:57 at ₹2.31. That was the last traded price, but the
  trade was 28 minutes old, while sellers were asking ₹2.45. The buy filled at 11:22:34 when a holder sold down to it,
  about 3.6 minutes after it was placed. The card's planned entry (a trigger at ₹2.80) never traded that day, so the
  idea expired untriggered at 15:00.
- **Zerodha blocks market orders on stock options** because of this kind of thinness, so only limit orders are
  possible. A limit fills at once only if it is priced at or through the other side of the book: at or below the best
  bid for a sell, at or above the best ask for a buy.
- **Our own liquidity check would have called this contract THIN** (spread about 3.1–3.5 % against the 2 % limit,
  2 lots of volume against 100, 48 lots of open interest against 500). That check only blocks the APPROVE button. The
  IDEA alert still went out without any spread, volume or exit-liquidity warning on it.
- **Compare a liquid contract the same day.** At 12:01 the NIFTY 19 Oct 23100 CE had a spread of ₹0.25 (0.24 % of
  premium), about 5.7 million lots of volume and about 265,000 lots of open interest.
- **For comparison, the other wait (HINDALCO OCT 910 CE, about 74 s) was a different cause.** That contract was liquid
  (about 1 % spread, 3,341 lots traded). The ₹16.00 sell was placed slightly above where it was trading (₹15.85–15.95)
  and filled when the price rose.
- **What we cannot see.** The Tracker stores fills only, not the order book, so any earlier exit order that was
  placed and then cancelled leaves no trace. Each order's placement time below is inferred from its order id (method
  and uncertainty below). The ~58 s wait applies to the order that filled. A longer wait that includes earlier,
  cancelled attempts is possible but cannot be proven from our data.

## What the app should change (proposals; thresholds only via replay, never invented)

1. **Alert card: show exit liquidity on every option IDEA / ACTIVATED alert, not only in the desk detail panel.**
   Wording to review (Codex lane for the client, Claude for the message text):
   - `Quote: bid ₹1.99 / ask ₹2.05 · spread ₹0.06 (3.0 % of premium, limit ≤ 2 %) · as of 12:06`
   - `Traded today: 5 lots in 5 trades · last trade 11:56 (11 min ago) · OI 47 lots`
   - When the liquidity verdict is THIN: `THIN CONTRACT — exits may not fill at the last price. Stock options accept
     limit orders only (Zerodha); a sell fills at once only at or below the best bid.`
2. **Never call the last traded price "market price" for an option card.** Show bid / ask first, and the LTP with its
   age (`LTP ₹2.05 · 11 min old`). This applies to the open-position view as well: the exit reference price for a
   personal option position should be the bid, with the LTP and its age beside it.
3. **Decide whether THIN should only block approval or also hold back the IDEA notification.** This is an owner
   decision. Today the alert went out while approval was blocked (idea_notify_log shown = 1, IEX idea
   330b0fe9699cd413).
4. **Calibrate the limits from replay, not from this one day (T-496).** Today's `option_quality` limits (2 % spread,
   100 lots volume, 500 lots OI) are marked UNVALIDATED in `mia/config/risk.yaml`. The recorded quote tapes
   (`live_sessions/<date>/*.ndjson`) and the 1-minute option candles (`universe/options_minute/`) are enough for a
   replay study. For each carded contract, measure the time to a fill at the bid / LTP and the slippage versus the
   LTP, broken down by spread %, volume in lots, OI in lots and minutes since the last trade. Add a "minutes since
   last trade" fact to the quote. It separated IEX from every other contract that day and is not in the gate today.
5. **Keep the evidence the next time this happens.** The Tracker drops the order timestamps that Kite's trade rows
   carry, and it never reads the order history. Store the order and exchange timestamps of each fill, and read the
   order book / order history read-only (`get_orders` and `get_order_history` are already on the read-only
   allowlist). Then placed, modified, cancelled and filled times are facts, not inferences. Never call
   `place_order`, `modify_order` or `cancel_order`.

## Evidence

Sources (copied read-only into WSL `/dev/shm`, deleted after): Tracker `personal_positions` / `personal_events`
(tracker container), orchestrator `ideas`, `idea_events`, `idea_notify_log`, `notification_inbox`, `alert_history`,
orchestrator-evidence `decision_evidence` (NIFTY ATM book), quote tape `ORCH_QUOTE_TAPE_DIR` =
`/opt/mia/replay_lab/data/live_sessions/2026-10-16/{option_quotes,desk_quotes}.ndjson` (Kite REST + WebSocket
quotes: bid, ask, LTP, volume, OI; **no depth quantities are recorded**), and 1-minute candles
`/opt/mia/replay_lab/data/universe/options_minute/<symbol>.json` (KITE_HISTORICAL, weaker evidence: OHLC + volume
only). Times are IST.

### Placement time from the order id (inference, labelled)

Kite fills carry the fill time to the second. The Tracker keeps only that. Kite order ids look like 64-bit time-ordered
ids: `order_id >> 22` grows in milliseconds. Calibrated on all 24 fills of the day, the shift lines up with the
2010-11-04 epoch of the common Snowflake id layout, and 13 of 24 fills land within 1.1 s of their order id time. So
"placed ≈ id time" is a good working estimate, within about 1 s. The id format is not documented by Zerodha, so treat
every "placed" time below as an inference. A modified order keeps its id, so the wait shown includes any
modifications.

### The two IEX fills

| | Placed (inferred) | Filled | Wait | Fill price | Best bid / ask at placement | LTP at placement (age) |
|---|---|---|---|---|---|---|
| BUY 4,350 (1 lot) | ~11:18:57 | 11:22:34 | ~3 min 37 s | ₹2.31 | ₹2.39 / ₹2.45 (11:19:39 tape) | ₹2.31 (trade at 10:54, ~25 min old) |
| SELL 4,350 (1 lot) | ~12:06:58 | 12:07:56 | ~58 s | ₹2.05 | ₹1.99 / ₹2.05 (12:06:30 and 12:07:02 tape) | ₹2.05 (trade at 11:56, ~11 min old) |

Exit fill versus the book: ₹0.06 above the best bid at placement, equal to the LTP and to the best ask. Spread at
placement ₹0.06 = 2.97 % of mid. Selling at the bid (₹1.99) would have filled at once against whatever size that
bid had. The tape records no depth, so that size is unknown.

### IEX exit window, quote tape (changes only; tape rows every ~30 s)

| Time | Bid | Ask | LTP | Day volume (units) | Note |
|---|---|---|---|---|---|
| 11:56:12 | 2.01 | 2.07 | 2.05 | 21,750 | last trade before the exit (one lot) |
| 11:57:15 | 1.95 | 2.00 | 2.05 | 21,750 | bid falls below the LTP |
| 12:00:49 | 2.00 | 2.05 | 2.05 | 21,750 | |
| 12:04:25 | 2.00 | 2.07 | 2.05 | 21,750 | |
| 12:05:26 | 1.99 | 2.05 | 2.05 | 21,750 | an offer at 2.05 appears (unknown whose) |
| ~12:06:58 | 1.99 | 2.05 | 2.05 | 21,750 | **exit sell placed at 2.05 (inferred)** |
| 12:07:32 | 2.00 | 2.05 | 2.05 | 21,750 | |
| 12:07:56 | 2.00 | 2.05 | 2.05 | 21,750 → 26,100 | **fill 4,350 @ 2.05** (volume +4,350 = exactly this lot) |
| 12:08:04 | 2.05 | 2.10 | 2.05 | 26,100 | bid moves up after the buyer arrives |
| 12:08:38 | 2.11 | 2.16 | 2.05 | 26,100 | |

There was no trade at all from 11:56:12 to 12:07:56 (11 min 44 s). The 1-minute candles agree: volume 4,350 at
11:56, nothing until 4,350 at 12:08.

### IEX26OCT107PE liquidity that day

| Measure | Value | Source |
|---|---|---|
| Day volume | 56,550 units = **13 lots** (to 15:30) | 1-min candles |
| Minutes with any trade | **11 of 363** | 1-min candles |
| Open interest | 208,800 → 200,100 units = **48 → 46 lots** | tape |
| Spread % of mid | median **3.31 %**, 90th percentile **4.06 %** (520 tape rows, 09:55–14:59) | tape |
| At the IDEA card (10:54) | bid 2.25 / ask 2.33 (3.49 %), volume 2 lots, OI 48 lots | tape 10:54:41 |
| Gate verdict that `build_quote` would give at 10:54 | **THIN** on all three limits (spread > 2 %, volume < 100 lots, OI < 500 lots) | `mia/orchestrator/ideas/liquidity.py`, `risk.yaml option_quality` |

The trades were all single lots: before 09:55, 10:54, 11:22 (your buy), 11:53, 11:56, 12:08 (your sell), 13:02, 13:04,
14:38 (2 lots) and after 15:00.

### Comparison: NIFTY ATM the same day, and the other stock options traded

| Contract | Spread % (median) | Day volume (lots) | OI (lots) | Source |
|---|---|---|---|---|
| NIFTY 19 Oct 23100 CE at 12:01 | 0.24 % (₹105.85 / ₹106.10); session median 0.24 %, p90 0.28 % (46 samples) | ~5,716,817 (so far) | ~264,777 | decision_evidence `insight_option_evidence` |
| IEX OCT 107 PE | 3.31 % | 13 | 46 | tape + candles |
| HINDALCO OCT 910 CE | 1.07 % | 3,341 (tape) | 928 | tape |
| CGPOWER OCT 850 CE | 0.92 % | 4,932 | 585 | tape |
| JSWSTEEL OCT 1220 CE | 1.65 % (tape window only) | 904 at 10:40 | 1,529 | tape |
| ATHERENERG OCT 1500 CE | 1.55 % (tape window only) | 1,341 at 11:06 | 2,154 | tape |
| CONCOR OCT 455 CE | 2.50 % (tape window only) | 162 at 11:06 | 263 | tape |

The tape records a contract only while its card is being quoted, so some rows cover a short window (labelled).

### Second case for contrast: HINDALCO OCT 910 CE exit (liquid contract)

| | Placed (inferred) | Filled | Wait | Fill |
|---|---|---|---|---|
| SELL 700 (1 lot) | ~13:46:27 | 13:47:41 | ~74 s | ₹16.00 |

The quote tape has **no HINDALCO rows from 13:36:09 to 13:59:42**: the card was not being quoted. So this uses
1-minute candles (weaker evidence: no bid / ask):

| Minute | Open | High | Low | Close | Volume (units) |
|---|---|---|---|---|---|
| 13:45 | 15.95 | 15.95 | 15.90 | 15.90 | 2,100 |
| 13:46 | 15.90 | 15.90 | 15.85 | 15.85 | 700 |
| 13:47 | 15.85 | 16.20 | 15.85 | 16.15 | 17,500 |

The ₹16.00 sell was placed about ₹0.10 above where the contract was trading. It filled when the price rose through it
in the 13:47 minute. The spread was about 1 % (tape 13:36 and 13:59). That is a limit priced above the market, not a
thin contract.

### All exits that day (wait = fill time − inferred placement)

| Contract | Exit wait | Entry wait |
|---|---|---|
| IEX OCT 107 PE | ~58 s | ~217 s |
| HINDALCO OCT 910 CE | ~74 s | ~0.3 s |
| ATHERENERG OCT 1500 CE | ~17 s | ~42 s |
| CGPOWER OCT 850 CE | ~5 s | ~87 s |
| CONCOR OCT 455 CE | ~1 s | ~128 s |
| JSWSTEEL OCT 1220 CE | ~1 s | ~30 s |
| BAJAJ-AUTO OCT 10400 CE | ~0 s | ~45 s |
| NIFTY weeklies (4 trades) | ≤ 1.1 s | ≤ 25 s |

All seven stock-option trades match a live option idea of the same contract that was notified that day
(`idea_notify_log` shown = 1). For IEX that was idea `330b0fe9699cd413`, STAGED_BREAKDOWN, IDEA at 10:54: entry
trigger ₹2.80, stop ₹2.35, targets ₹3.10 / ₹3.40 / ₹3.70, backtest gate UNPROVEN_FAMILY. The card text and inbox
payload carry no spread, volume or OI. It expired untriggered at 15:00.

### What the app shows today

- `mia/orchestrator/ideas/liquidity.py` computes spread %, volume and OI in lots against `risk.yaml option_quality`
  (`max_bid_ask_spread_percent: 2.0`, `min_option_volume: 100`, `min_option_oi: 500`, all UNVALIDATED). It runs only
  when an inbox row is annotated for approval. THIN or NO_QUOTE adds `LIQUIDITY_THIN` and blocks APPROVE
  (`mia/orchestrator/ideas/router.py`). It does not stop the notification, and the verdict is not stored on the
  notified event.
- The desk v2 card detail (`mia/orchestrator/dashboard/desk-model.js`, `Quote` / `Spread` / `Volume / OI` lines) shows
  these facts while the card is pending approval.
- The Next.js dashboard (`mia/athena/app/client/components/dashboard-v2/model.js`, `premiumFacts`) uses the quote
  only for the premium-chase line (ask vs entry). It has no spread or THIN warning. The alert message text
  (`idea_events.message`) has none either.
- No exit-liquidity warning exists for an open personal position. The open-position price is the WebSocket LTP
  (`price_source KITE_WS_TICK`).

## Primary sources (accessed 17 Oct 2026)

- Zerodha Support, "Why can't market orders be placed for certain index and stock option contracts at Zerodha?",
  https://support.zerodha.com/category/trading-and-markets/trading-faqs/articles/market-orders-monthly-options .
  Market orders are blocked for stock options and for illiquid index options. The article suggests market protection
  or a limit order at or beyond the best bid / ask instead. The current page wording is "You cannot place market
  orders for all stock options"; no last-updated date is shown. Zerodha's 2016 bulletin gives the reason as the
  illiquidity of stock option contracts: https://zerodha.com/marketintel/bulletin/52972/market-orders-not-allowed-on-stock-options
  (search-confirmed, not fetched).
- Zerodha Support, "What is Market Price Protection (MPP) on the order window?",
  https://support.zerodha.com/category/trading-and-markets/charts-and-orders/order/articles/market-price-protection-on-the-order-window .
  Market protection converts a market order into a limit order a set percentage away from the LTP. For options that
  is 5 % below ₹10 premium, 3 % for ₹10–100, 2 % for ₹100–500 and 1 % above ₹500. Unfilled quantity stays open as a
  limit order.
- NSE, Equity Derivatives trading system,
  https://www.nseindia.com/products-services/equity-derivatives-trading-system . Unmatched orders rest in books sorted
  by price, then by time. The best buy order matches the best sell order, and orders may fill partially. **Search-
  confirmed only**: the page timed out for our fetcher on 17 Oct 2026, so re-read it before quoting it in the
  product. The NSE equity-market page describes the same price-time rule, with trades at the passive (resting)
  order's price.

Why a sell limit at the LTP waits: the LTP is the price of the last trade, possibly minutes old. A new sell at that
price becomes a resting offer whenever the best bid is lower. It trades only when a buyer bids or pays that price.
At that price, any earlier offers fill first.
