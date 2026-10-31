# T-053 — Bars that touch both the stop and the target (intrabar ambiguity)

Date: 5 Oct 2026 · Ticket: T-053 (decision), used by T-182 (`core/replay_lab/outcomes.py`) · Status: research
complete, rule implemented, user decision **confirmed** (no disagreement).

## The problem

An OHLC bar only says the premium traded between its low and high. When the low is at or below the stop *and*
the high is at or above T1, the bar alone cannot say which traded first. With 5-minute option bars this happens
on fast moves (open interest unwinds, news); with 1-minute bars it is rare but not impossible. Picking the
favourable order silently inflates accuracy, which is exactly the number we compare with Liquide.

## How engines and practitioners handle it

| Source | Convention | Notes |
|---|---|---|
| TradingView Pine broker emulator (default) | Assumes a path from the OHLC: if the open is closer to the high, open → high → low → close; otherwise open → low → high → close | A heuristic, not data. Documented in the Pine strategies guide. |
| TradingView **Bar Magnifier** (`use_bar_magnifier = true`) | Replaces the heuristic with lower-timeframe bars inside each chart bar to decide fills | The "resolve with finer data" approach; the same idea as MultiCharts' Bar Magnifier. |
| MultiCharts Bar Magnifier | Same: uses intrabar (tick / minute) data to order fills inside a bar | Practitioner forums treat it as necessary for stop+target strategies on higher timeframes. |
| AmiBroker default backtester | Fixed priority when several stops trigger on the same bar: ruin stop, **max-loss stop, then profit target**, trailing, N-bar; changeable with `SetStopPrecedence` | Loss-first by default — the conservative convention. |
| QuantConnect LEAN fill models | Stop/limit fills judged against the bar's high/low; documented as a **worst-case** style approach for limit/stop fills; no fill on stale data or the order's own timestamp bar | Conservative fill prices; resolution of bracket order sequence depends on the data resolution used (tick/second/minute). |
| Backtrader bracket orders | One leg executing cancels the other (OCO); both legs are checked against the same bar, so the order inside a bar depends on broker internals, not on data | Practitioners add a lower-timeframe data feed (`cheat-on-open`/replay) or assume the worst. |
| Zipline | Stop/limit triggers are checked against the bar price, not the full intrabar path | Ambiguity is not modelled; practitioners use minute data. |

Common thread: (1) the only real fix is finer data (TradingView/MultiCharts bar magnifier); (2) when finer data
is missing, robust practice assumes the worse outcome (AmiBroker's loss-first default, LEAN's worst-case fills);
(3) heuristics such as "nearer extreme first" are better than random but are still assumptions, and should not
be used for a headline accuracy number.

## Recommended rule for MIA (implemented)

1. Label with the finest bars available (1-minute premium bars from the replay caches / recorder).
2. If a coarser bar (e.g. 5-minute) touches both levels and 1-minute bars exist for it, walk those 1-minute bars
   in order: the first to touch a level decides (`rules["fine_bars"]`).
3. A bar that opens beyond a level after the entry is not ambiguous: the open decides (a gap through the stop
   fills at the open, the worse price).
4. If it is still ambiguous (both touched inside one 1-minute bar, or no finer data), **count it as a stop**
   (`config/validation.yaml` → `labelling.ambiguous_bar_rule: stop_first`). `target_first` and `ohlc_path`
   (TradingView heuristic) exist only for sensitivity checks.
5. Report how many outcomes were ambiguous (`ambiguous` per trade, counts per system/session on the scoreboard),
   so a reader can see how much of the accuracy depends on the rule.

The same rule applies to MIA ideas and to Liquide references, so the comparison stays fair.

## Decision check

The user decided on 5 Oct 2026 that a bar touching both counts as a stop. The evidence supports it: it matches
AmiBroker's default precedence and LEAN's worst-case philosophy, it can only understate accuracy, and with
1-minute resolution first the bias is small. **No disagreement.** First run (replay 29 Sep – 1 Oct, 338 MIA
trades + 6 reference trades): 0 ambiguous outcomes — 1-minute data resolved everything that needed it, and the
5-minute-only intraday families had no bar touching both levels. Watch the count once live 5-minute-only data
is labelled.

## Sources

- TradingView, Pine Script strategies — broker emulator intrabar assumptions and Bar Magnifier:
  https://www.tradingview.com/pine-script-docs/concepts/strategies/
- TradingView support, "What's Bar Magnifier backtesting mode":
  https://www.tradingview.com/support/solutions/43000669285-what-s-bar-magnifier-backtesting-mode/
- TradingView blog, "Backtest more accurately with the Bar Magnifier":
  https://www.tradingview.com/blog/en/accurate-backtesting-with-bar-magnifier-31746
- MultiCharts, Bar Magnifier: https://www.multicharts.com/trading-software/index.php/Bar_Magnifier
- AmiBroker KB, "Stops priority in the default backtest procedure":
  https://amibroker.com/kb/2006/09/29/stops-priority-in-the-default-backtest-procedure-in-amibroker
- AmiBroker, `SetStopPrecedence`: https://amibroker.com/guide/afl/setstopprecedence.html
- QuantConnect, trade fill models (equity): https://www.quantconnect.com/docs/v2/writing-algorithms/reality-modeling/trade-fills/supported-models/equity-model
- Backtrader, bracket orders: https://backtrader.com/blog/posts/2017-04-01-bracket/bracket/
- Zipline order trigger logic (stop/limit checked against the bar price): https://github.com/quantopian/zipline/blob/master/zipline/finance/order.py

Limitations: the Zipline and Backtrader rows describe engine mechanics from their documentation/source, not a
published "policy"; no engine documents a universal standard — conventions differ, which is why MIA states its
rule explicitly and counts ambiguous outcomes.
