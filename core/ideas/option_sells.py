"""Single-leg option SELL ideas on Ideas (owner 16 Nov 2026): kinds Index options and Stock options, side Sell. NEW
families (INDEX_OPTION_SELL, STOCK_OPTION_SELL): EXPERIMENTAL, Not certified, paper-tracked from their real quotes to
exit, never takeable (ideas/experimental_ideas.py). Stock SELL (short shares) ideas stay off by rule (equity.allow_sell).

How a careful desk would do it, every number from config/experimental_ideas.yaml ``sells`` (UNCALIBRATED):
* underlyings: the index roots of config/ideas.yaml option_lane.index_roots (the one index list) and the F&O stocks on
  today's evening watch list (at most ``max_stocks``); a stock must pass the lane's own liquidity check
  (liquidity.build_quote on risk.yaml option_quality: spread, volume, OI; THIN or NO_QUOTE: no sell) and must not be in
  the F&O ban period (today's list not loaded: no stock sell, fails closed);
* side: the trend from the stored day bars (ideas.holding_review.trend: the 20 / 50 / 200-day averages): MIXED (range
  bound) allows a put or a call; UP allows only a put (the sell away from the trend), DOWN only a call; UNKNOWN (short
  history) sells nothing;
* expiry: the nearest listed one at least ``min_days_to_expiry`` calendar days away; time exit
  ``exit_sessions_before_expiry`` sessions before the expiry session at the F&O close (a stock: before the exchange's
  delivery-margin window too, fo_settlement), and never held into the expiry session's last ``expiry_last_hour_minutes``
  unless ``hold_into_expiry_last_hour``;
* strike: the out-of-the-money strike whose modelled |delta| (strategy_math.bsm_greeks at the strike's own implied
  volatility, solved from its live mid) lies in ``delta_band``, nearest the band's middle;
* only when premium is rich: the implied variance over the hold against the forecast realised variance over the hold
  (backtest.quant.volatility: HAR-RV, else EWMA, on the daily squared close-to-close log returns of the stored day bars;
  ``implied_vs_forecast`` with the Greeks): the implied volatility over the hold at least ``min_iv_premium`` above the
  forecast one; a scheduled event before the time exit skips the sell (``skip_event_in_hold``);
* exits: buy back at ``profit_target_share`` of the credit earned, or when the option costs ``stop_multiple`` x the
  credit, or at the time exit;
* money: the credit at the live bid; Kite's basket margin CALCULATION of the short and the return on that margin; the
  risk said honestly ("loss is not limited" for a naked short) with the defined-risk spread next to it (the option
  ``spread_wing_strikes`` listed strikes further out bought at its ask: what capping the risk costs, its max loss and
  its margin).
Decision support only: nothing here places, modifies or cancels an order, approves or sizes a trade.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

import shared.session
from backtest.quant import volatility as vol
from ideas import experimental_ideas as ex
from ideas.holding_review import trend
from shared.contracts import fo_settlement as fo
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index
from shared.contracts.numeric import finite_number as _num
from shared.contracts.strike_rules import years_to_expiry
from shared.contracts.strikes import atm_from_strikes
from shared.session import IST

INDEX_OPTIONS, STOCK_OPTIONS, SELL = "index_options", "stock_options", "sell"
ALLOWED = {"MIXED": ("PE", "CE"), "UP": ("PE",), "DOWN": ("CE",)}
TREND_WORDS = {"MIXED": "range-bound (mixed averages)", "UP": "uptrend", "DOWN": "downtrend"}


def sides_allowed(state: str) -> tuple[str, ...]:
    """The option types that may be sold in this trend: both when range-bound, only the side away from the trend."""
    return ALLOWED.get(state, ())


def realised(bars: list, sessions: int) -> list[float]:
    """Daily squared close-to-close log returns (the realised-variance proxy) of the last ``sessions`` bars."""
    closes = [float(b.close) for b in bars[-(sessions + 1):] if _num(b.close)]
    return [math.log(b / a) ** 2 for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]


def time_exit(expiry: date, underlying: str, day: date, exits: dict, *, facts: dict | None = None,
              schedule=None) -> tuple[datetime | None, str]:
    """(the time exit instant, why) or (None, why not): ``exit_sessions_before_expiry`` sessions before the expiry
    session at the F&O close; a stock option also before the delivery-margin window; with 0 sessions, the expiry
    session's close less ``expiry_last_hour_minutes`` unless the owner allows holding into that last hour."""
    sched = schedule or shared.session.load()
    n = int(exits["exit_sessions_before_expiry"])
    why = f"{n} session{'s' if n != 1 else ''} before expiry"
    if not is_index(underlying):
        row = fo.row_on((facts if facts is not None else fo.load_facts()).get("physical_settlement"), day)
        if row is None or row.get("stock_derivatives") != "PHYSICAL":
            return None, "UNVERIFIED: no settlement rule known for stock options on this day (fails closed)"
        window = int(row.get("window_sessions") or 0)
        if n <= window:
            n, why = window + 1, f"before the {window}-session delivery-margin window (stock options settle by delivery)"
    exit_day = expiry
    for _ in range(n):
        exit_day = shared.session.previous_session(exit_day, schedule=sched)
    close = sched.close_time(exit_day, "FO", any_day=True)
    if close is None:
        return None, "UNVERIFIED: the F&O close of the exit day is not known"
    at = datetime.combine(exit_day, close, IST)
    if n == 0 and not exits.get("hold_into_expiry_last_hour"):
        at -= timedelta(minutes=int(exits["expiry_last_hour_minutes"]))
        why = f"expiry day, {int(exits['expiry_last_hour_minutes'])} minutes before the close"
    if exit_day < day:
        return None, f"the time exit ({exit_day:%d %b}) has passed for this expiry"
    return at, why


def candidates(chain: list, expiry: date, option_type: str, spot: float, atm_iv: float, at: datetime, rate: float,
               band: tuple[float, float]) -> list:
    """Out-of-the-money listed contracts whose |delta| at the at-the-money IV lies in ``band`` (the ones to quote)."""
    out = []
    years = years_to_expiry(at, expiry, chain[0].underlying) if chain else 0.0
    for c in chain:
        k = float(c.strike)
        if c.expiry != expiry or c.option_type != option_type or (k >= spot if option_type == "PE" else k <= spot):
            continue
        d = abs(sm.bsm_greeks(spot, k, years, atm_iv, rate, 0.0, option_type)["delta"])
        if band[0] <= d <= band[1]:
            out.append(c)
    return out


def wing_of(chain: list, short, n: int):
    """The listed contract ``n`` strikes further out of the money than ``short`` (None: not listed)."""
    same = sorted((c for c in chain if c.expiry == short.expiry and c.option_type == short.option_type),
                  key=lambda c: float(c.strike))
    i = same.index(short)
    j = i - n if short.option_type == "PE" else i + n
    return same[j] if 0 <= j < len(same) else None


def pick(cands: list, books: dict, spot: float, at: datetime, rate: float, band: tuple[float, float],
         stale: float | None, schedule) -> tuple[Any, dict | None, str | None]:
    """(contract, {bid, ask, iv, delta, quality}, None) for the quoted candidate whose own-IV |delta| is in the band,
    nearest the band's middle; (None, None, why) when none is."""
    mid_band, best, why = (band[0] + band[1]) / 2, None, "no strike in the delta band"
    for c in cands:
        price, quality, bad = ex.leg_price(books.get(c.tradingsymbol), "SELL", at, stale, schedule)
        if price is None:
            why = f"{c.tradingsymbol}: {bad}"
            continue
        book = books[c.tradingsymbol]
        years = years_to_expiry(at, c.expiry, c.underlying)
        solved = sm.solve_iv((book.bid + book.ask) / 2, spot, float(c.strike), years, rate, 0.0, c.option_type)
        if solved["iv"] is None:
            why = f"{c.tradingsymbol}: {solved['reason']}"
            continue
        delta = abs(sm.bsm_greeks(spot, float(c.strike), years, solved["iv"], rate, 0.0, c.option_type)["delta"])
        if band[0] <= delta <= band[1] and (best is None or abs(delta - mid_band) < abs(best[1]["delta"] - mid_band)):
            best = (c, {"bid": book.bid, "ask": book.ask, "iv": solved["iv"], "delta": delta, "quality": quality})
    return (best[0], best[1], None) if best else (None, None, why)


def rich(ivf: dict, min_premium: float) -> tuple[bool, str]:
    """(rich enough, words): the implied volatility over the hold at least ``min_premium`` above the forecast one."""
    if ivf.get("state") != "OK":
        return False, f"volatility forecast {str(ivf.get('state')).lower()}: {ivf.get('reason') or ''}".strip(": ")
    implied, forecast = float(ivf["implied_vol_hold"]), float(ivf["forecast_vol_hold"])
    premium = implied / forecast - 1 if forecast > 0 else math.inf
    words = (f"implied {100 * implied:.2f}% vs forecast {100 * forecast:.2f}% over the hold "
             f"({100 * premium:+.0f}%; needs {100 * min_premium:+.0f}%)")
    return premium >= min_premium, words


def sell_idea(*, cfg: dict, underlying: str, short, quote: dict, spot: float, spot_basis: str, now: datetime,
              exit_at: datetime, exit_why: str, ivf: dict, rich_words: str, trend_state: dict, wing, wing_price: float | None,
              margin: dict | None, spread_margin: dict | None, events: dict | None, facts: dict | None = None) -> dict:
    """One SELL idea with its exits, money, risk words and paper position (pure)."""
    scfg = cfg.get("sells") or {}
    exits = scfg["exits"]
    index = is_index(underlying)
    family = scfg.get("family_index" if index else "family_stock") or ("INDEX_OPTION_SELL" if index else "STOCK_OPTION_SELL")
    idea = ex.base(cfg, producer=ex.SELLS, family=family, key=f"{underlying}:{short.tradingsymbol}",
                   idea_kind=INDEX_OPTIONS if index else STOCK_OPTIONS, side=SELL, underlying=underlying, now=now)
    lot = int(short.lot_size)
    bid = float(quote["bid"])
    credit = bid * lot
    target = bid * (1 - float(exits["profit_target_share"]))
    stop = bid * float(exits["stop_multiple"])
    leg = sm.Leg(short.option_type, "SELL", bid, lot, 1, float(short.strike), short.expiry,
                 exchange=short.kite_exchange, tradingsymbol=short.tradingsymbol)
    final = _num((margin or {}).get("final")) if (margin or {}).get("state") == "ok" else None
    idea["label"] = f"Sell {short.tradingsymbol} · {underlying}"
    idea["numbers"] = ex.facts(("Credit", ex.money(credit)), ("Margin", ex.money(final)),
                               ("On margin", f"{100 * credit / final:.1f}%" if final else None),
                               ("Delta", f"{quote['delta']:.2f}"))
    spread_words = None
    if wing is not None and wing_price is not None:
        pay = sm.payoff([leg, sm.Leg(wing.option_type, "BUY", wing_price, lot, 1, float(wing.strike), wing.expiry,
                                     exchange=wing.kite_exchange, tradingsymbol=wing.tradingsymbol)])
        sfinal = _num((spread_margin or {}).get("final")) if (spread_margin or {}).get("state") == "ok" else None
        spread_words = (f"Defined risk instead: also buy {wing.tradingsymbol} at {wing_price:,.2f} "
                        f"(caps the risk for {ex.money(wing_price * lot)}): max loss {ex.money(pay.get('max_loss'))}, "
                        f"credit {ex.money(-float(pay.get('net_premium') or 0))}, margin "
                        f"{ex.money(sfinal) if sfinal else 'not read'}")
    elif wing is None:
        spread_words = "Defined risk instead: no listed option further out to buy"
    else:
        spread_words = f"Defined risk instead: {wing.tradingsymbol} has no live ask"
    ev_lines = [f"{e.get('kind', '').title()} on {e.get('date')}" for e in (events or {}).get("events") or []
                if isinstance(e, dict) and e.get("date")]
    idea["facts"] = ex.facts(
        ("Contract", f"Sell {short.tradingsymbol} ({short.expiry:%d %b %Y})"),
        ("Sell at", f"{bid:,.2f} (the live bid)" if quote["quality"] == "LIVE" else f"{bid:,.2f} (last bid, market closed)"),
        ("Credit", f"{ex.money(credit)} for 1 lot of {lot}"),
        ("Price", f"{spot:,.2f} ({spot_basis})"),
        ("Take profit", f"buy back at {target:,.2f} ({100 * float(exits['profit_target_share']):.0f}% of the credit)"),
        ("Stop", f"buy back at {stop:,.2f} ({float(exits['stop_multiple']):g} x the credit)"),
        ("Time exit", f"{exit_at.astimezone(IST):%d %b %H:%M} ({exit_why})"),
        ("Delta", f"{quote['delta']:.2f} at its own implied volatility {100 * quote['iv']:.1f}%"),
        ("Premium", rich_words), ("Trend", f"{TREND_WORDS.get(trend_state['state'], trend_state['state'])}: "
                                           f"{trend_state.get('text')}"),
        ("Margin", f"{ex.money(final)} (Kite margin calculation)" if final
         else f"not read: {(margin or {}).get('reason') or 'no answer'}"),
        ("Return on margin", f"{100 * credit / final:.1f}% if the whole credit is kept" if final else None),
        ("Risk", "Loss is not limited: a naked short option"),
        ("Defined risk", spread_words))
    greeks = ivf.get("greeks") or {}
    idea["lines"] = [rich_words[0].upper() + rich_words[1:],
                     f"Theta {greeks.get('theta_per_day', 0) * lot:,.0f} per day for the lot, vega "
                     f"{greeks.get('vega', 0) * lot / 100:,.0f} per volatility point (modelled)",
                     *[f"Caveat: {c}" for c in ivf.get("caveats") or []], *ev_lines]
    if not index:
        idea["lines"].append("Stock options settle by delivery: assigned at expiry you "
                             + ("buy the shares at the strike" if short.option_type == "PE" else
                                "deliver shares at the strike"))
    idea["risks"] = ["Loss is not limited: a sharp move against the strike can cost many times the credit",
                     spread_words]
    idea["legs"] = [f"Sell 1 lot {short.tradingsymbol} at {bid:,.2f}"]
    idea["quote_basis"] = ex.quote_basis([quote["quality"]])
    idea["volatility"] = {k: ivf.get(k) for k in ("read", "implied_vol_hold", "forecast_vol_hold", "forecast_method",
                                                  "implied_variance", "forecast_variance", "label")}
    from ideas.hedge_ideas import paper_leg
    idea["paper"] = {"legs": [paper_leg(short, "SELL", bid, 1, "SOLD")],
                     "exits": {"target_price": round(target, 2), "stop_price": round(stop, 2),
                               "time_exit_at": exit_at.isoformat(), "rule": "target, stop or time exit, first hit"}}
    return idea


# ── the run (reads injected) ─────────────────────────────────────────────────────────────────────────────────────────
def _payload(c) -> dict:
    from ideas.hedge_ideas import payload
    return payload(c)


async def run(reads, cfg: dict, now: datetime, schedule=None) -> tuple[list[dict], list[dict]]:
    """(ideas, skipped) of one sell run over ``reads`` (experimental_reads.LiveReads or a test's fake)."""
    scfg = cfg.get("sells") or {}
    day = now.astimezone(IST).date()
    model = reads.model()
    rate, stale = float(model["risk_free_rate"]), model.get("quote_stale_seconds")
    band = (float(scfg["delta_band"][0]), float(scfg["delta_band"][1]))
    facts = fo.load_facts()
    names: list[str] = []
    if scfg.get("index"):
        names += [str(r) for r in ((reads.params().get("option_lane") or {}).get("index_roots") or [])]
    skipped: list[dict] = []
    if scfg.get("stocks"):
        ban = reads.ban(day)
        stocks = reads.watchlist(day)[:int(scfg["max_stocks"])]
        if ban is None or not ban.get("loaded"):
            skipped += [{"underlying": s, "reason": "today's F&O ban list is not loaded (fails closed)"} for s in stocks]
        else:
            for s in stocks:
                if s in (ban.get("symbols") or ()):
                    skipped.append({"underlying": s, "reason": "in the F&O ban period"})
                else:
                    names.append(s)
    contracts = await reads.contracts()
    ideas = []
    for name in names:
        try:
            idea, why = await _one(reads, name, contracts.get(name) or [], cfg, now, day, rate, stale, band, facts,
                                   schedule)
        except (KeyError, ValueError, TypeError, ZeroDivisionError) as exc:
            idea, why = None, f"not built ({type(exc).__name__}: {exc})"
        if idea is None:
            skipped.append({"underlying": name, "reason": why})
        else:
            ideas += idea
    return ideas, skipped


async def _one(reads, name: str, chain: list, cfg: dict, now: datetime, day: date, rate: float, stale, band, facts,
               schedule) -> tuple[list[dict] | None, str | None]:
    scfg = cfg["sells"]
    live = [c for c in chain if c.expiry >= day and c.option_type in ("CE", "PE")]
    expiries = sorted({c.expiry for c in live if (c.expiry - day).days >= int(scfg["min_days_to_expiry"])})
    if not expiries:
        return None, "no listed expiry far enough away"
    expiry = expiries[0]
    bars = reads.daily(name)
    spot, spot_basis = await reads.spot(name)
    if not spot or not bars:
        return None, "no price or no stored day bars"
    tr = trend([float(b.close) for b in bars], spot)
    allowed = sides_allowed(tr["state"])
    if not allowed:
        return None, f"trend not judged ({tr['text']}): no sell (fails closed)"
    exit_at, exit_why = time_exit(expiry, name, day, scfg["exits"], facts=facts, schedule=schedule)
    if exit_at is None or exit_at <= now:
        return None, exit_why if exit_at is None else "the time exit for the nearest expiry has passed"
    events = await reads.events(name, expiry)
    in_hold = [e for e in (events or {}).get("events") or [] if isinstance(e, dict)
               and str(e.get("date") or "") <= exit_at.date().isoformat()]
    if in_hold and scfg.get("skip_event_in_hold"):
        return None, f"{in_hold[0].get('kind')} on {in_hold[0].get('date')} before the time exit"
    strikes = sorted({float(c.strike) for c in live if c.expiry == expiry})
    atm_k = atm_from_strikes(spot, strikes)
    atm = [c for c in live if c.expiry == expiry and float(c.strike) == atm_k]
    books = await reads.books([_payload(c) for c in atm])
    ivs = []
    for c in atm:
        b = books.get(c.tradingsymbol)
        if b and b.bid and b.ask and b.ask >= b.bid:
            s = sm.solve_iv((b.bid + b.ask) / 2, spot, float(c.strike), years_to_expiry(now, expiry, name), rate, 0.0,
                            c.option_type)
            if s["iv"]:
                ivs.append(s["iv"])
    if not ivs:
        return None, "no at-the-money implied volatility (no two-sided quote)"
    atm_iv = sum(ivs) / len(ivs)
    hold_years = years_to_expiry(now, expiry, name) - years_to_expiry(exit_at, expiry, name)   # one calendar clock
    hold_sessions = shared.session.trading_sessions_to_expiry(day, exit_at.date(), schedule) + 1
    forecast = vol.hold_forecast(realised(bars, int(scfg["history_sessions"])), hold_share=1.0,
                                 horizon_days=hold_sessions, min_obs=int(scfg["forecast_min_obs"]),
                                 ewma_lambda=float(scfg["ewma_lambda"]))
    out, why = [], None
    for option_type in allowed:
        cands = candidates(live, expiry, option_type, spot, atm_iv, now, rate, band)
        books.update(await reads.books([_payload(c) for c in cands]))
        short, quote, why_pick = pick(cands, books, spot, now, rate, band, stale, schedule)
        if short is None:
            why = why_pick
            continue
        if not is_index(name):
            verdict = reads.liquidity(_payload(short), reads.limits())
            if verdict.get("verdict") != "OK":
                why = f"{short.tradingsymbol} not liquid: {'; '.join(verdict.get('reasons') or []) or verdict.get('verdict')}"
                continue
        ivf = vol.implied_vs_forecast(iv=quote["iv"], hold_years=hold_years, forecast=forecast, spot=spot,
                                      strike=float(short.strike), years_to_expiry=years_to_expiry(now, expiry, name),
                                      rate=rate, side=option_type, bid=quote["bid"], ask=quote["ask"], atm_iv=atm_iv,
                                      event_in_hold=bool(in_hold))
        ok, words = rich(ivf, float(scfg["min_iv_premium"]))
        if not ok:
            why = f"{short.tradingsymbol}: premium not rich ({words})"
            continue
        wing = wing_of(live, short, int(scfg["spread_wing_strikes"]))
        wing_price = None
        if wing is not None:
            wb = (await reads.books([_payload(wing)])).get(wing.tradingsymbol)
            wing_price = ex.leg_price(wb, "BUY", now, stale, schedule)[0]
        lot = int(short.lot_size)
        short_leg = sm.Leg(short.option_type, "SELL", float(quote["bid"]), lot, 1, float(short.strike), short.expiry,
                           exchange=short.kite_exchange, tradingsymbol=short.tradingsymbol)
        margin = await reads.margin([short_leg])
        spread_margin = None
        if wing is not None and wing_price is not None:
            spread_margin = await reads.margin([short_leg, sm.Leg(wing.option_type, "BUY", wing_price, lot, 1,
                                                                  float(wing.strike), wing.expiry,
                                                                  exchange=wing.kite_exchange,
                                                                  tradingsymbol=wing.tradingsymbol)])
        out.append(sell_idea(cfg=cfg, underlying=name, short=short, quote=quote, spot=spot, spot_basis=spot_basis,
                             now=now, exit_at=exit_at, exit_why=exit_why, ivf=ivf, rich_words=words, trend_state=tr,
                             wing=wing, wing_price=wing_price, margin=margin, spread_margin=spread_margin,
                             events=events, facts=facts))
    return (out, None) if out else (None, why)
