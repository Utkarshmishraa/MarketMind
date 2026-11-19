"""Stage 4: the lane's one quality check, four tests and nothing else (owner 8 Nov 2026, limits in config/ideas.yaml
``option_lane``):

(a) price: a readable live price: a live feed, bid and ask both there (ask >= bid > 0), quote age <= quote_max_age_s;
(b) spread: half the bid-ask spread, as % of the middle, <= max_half_spread_pct;
(c) open interest in lots >= min_oi_lots, then (T-3558) the day's traded volume in lots >= min_volume_lots;
(d) time: minutes left in the session (the F&O close) >= min_minutes_left.

T-3514 (review 13 Nov 2026): after (c), depth: the best bid AND best ask quantity each hold the order size
(``order_lots`` x the contract's lot size from the instrument master), since the alert is priced as bought at the ask
and sold at the bid (execution.py). A quote with no best-level quantity is a failed (a), retried, never a pass; too
little is final (DEPTH). (b) and (c) are never looser than the approval's risk.yaml option_quality limits (the FULL spread
max_bid_ask_spread_percent >= 2 x max_half_spread_pct; T-3558: min_option_oi, min_option_volume, lots), because the Desk
shows a lane row Ready to take only on the approval's OK quote (desk_action._lane_live): a looser limit sent alerts that
could never be taken.
A failed (d) is final. A failed (a) (review A F-2: also a quote with no OI or volume) is retried on the next close
while the candle is at most ``max_retry_closes`` closes old (``retry_over``), then a later candle tries again
(fire.RETRIED_AFTER); (b) and (c) are final. Pure: no I/O, no clock; plain words. MM-MVP-017 (owner 11 Nov 2026): every
evaluated contract stores its quote age, bid, ask, spread in rupees and %, OI, volume and depth. The spread formulas:

    mid = (ask + bid) / 2
    spread_rs = ask - bid                 spread_pct = spread_rs / mid x 100
    half_spread_rs = (ask - bid) / 2      half_spread_pct = half_spread_rs / mid x 100   (test (b))

half_spread is what one side of the trade pays against the middle: buying at the ask costs half_spread_rs over the
middle, selling at the bid the same again. A scenario (option_lane.scenarios) adds limits beyond the four tests
(``EXTRA_LIMITS``: spread in rupees, traded volume, best-level depth; 0 = not judged): for a scenario OI alone is not
enough. Volume is judged only where the quote supplies it (recorded "not supplied" otherwise); a scenario's depth limit
is judged after the lane's own depth check (T-3514), so the quantities are always there.

Quality filters (owner 12 Nov 2026: "keep tuning and fixing the alert lane so the user is not overwhelmed";
config/ideas.yaml ``option_lane.quality``, ``enabled: false`` by default): after the four tests, an alert can also need
a minimum premium, a tick no larger than a share of the premium (one tick on a cheap stock option is a large part of
its premium), a narrower half-spread and more open interest than the four tests ask. Each limit is optional (absent or
null = not judged); a refusal is QUALITY, final, and written to the lane log only (no Desk row: record.LOG_ONLY_CHECKS),
so it never adds to what the trader reads. Evidence: local-data/reviews/2026-11-12-tuning.md (backtest.research.tuning).
UNCALIBRATED.

Test-a-day replay only (review C F-1, 17 Nov 2026): a quote carrying ``REPLAY_BARS`` = {fact: where its estimate came
from} (set by the replay's quote read, backtest.sandbox.lane_pass.BarEstimates, for a contract the day's quote tape did
not hold; no live quote read ever sets it) is priced from a 1-minute bar with its bid, ask, open interest, volume and
depth ESTIMATED from measured or recorded sources. Every test runs on it exactly as on a live quote; only the live-feed
label of (a) is not asked of it. Its facts carry ``judged_on`` = BARS_ESTIMATED and ``estimated``, and its words say so.
Any other value of the key (the old ``True``, which skipped (b) and (c)) is ignored: the quote is judged as a live one.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import datetime

from shared.contracts.money import rupee_price
from shared.session import IST

PRICE, SPREAD, OI, TIME = "price", "spread", "oi", "time"
TESTS = (PRICE, SPREAD, OI, TIME)
VOLUME, DEPTH = "volume", "depth"     # MM-MVP-017: a scenario's extra liquidity tests (failed_check)
QUALITY = "quality"                   # owner 12 Nov 2026: the optional quality filters (option_lane.quality)
DATA = "data"   # review A F-2 (P0): OUR OWN bars read failed: its own reason, retried later (fire.RETRIED_AFTER)
READ_ENDED = "Not alerted yet: could not read the quote for {} min; tried again on a later close"   # review A F-2
THIN_CONTRACT = "too thin a contract"   # T-4006: the words of a quote that stayed old; the Ideas page reads them back
OPEN_CAP = "open_cap"                 # owner 12 Nov 2026: a qualified alert refused while max_open_alerts are open
OPEN_CAP_RANGE = (1, 50)              # the allowed range of option_lane.max_open_alerts (a config check)
EXIT_PLAN, EXIT_CLOSE = "plan", "close"   # option_lane.exit_plan: the default plan exit, or hold to the F&O close
EXIT_PLANS = (EXIT_PLAN, EXIT_CLOSE)
QUALITY_LIMITS = {"min_premium": (0, 10000), "max_tick_pct": (0.01, 100), "max_half_spread_pct": (0.05, 10),
                  "min_oi_lots": (0, 1000000)}
EXTRA_LIMITS = ("max_spread_rs", "min_volume", "min_depth_qty")   # a scenario's own; absent or 0 = not judged
NOT_SUPPLIED = "not supplied"
LIVE_SOURCES = frozenset({"KITE_LIVE", "NSE_LIVE", "FYERS_LIVE", "KITE_WS_LIVE"})   # = liquidity._LIVE (the live feeds)
REPLAY_BARS = "replay_bars"   # the replay's bar-priced quote (see the module docstring); never on a live quote
BARS_ESTIMATED = "bar-priced, checks estimated"   # an estimated replay quote's facts["judged_on"] and its words
NOT_RECORDED = "not recorded"
_NUMBERS = {"quote_max_age_s": (1, 120), "max_half_spread_pct": (0.05, 10), "min_oi_lots": (0, 100000),
            "min_volume_lots": (0, 100000), "min_minutes_left": (0, 120), "max_retry_closes": (1, 10),
            "pick_candle_minutes": (1, 60), "target_delay_s": (1, 60), "hard_delay_s": (1, 120)}
ORDER_LOTS_RANGE = (1, 100)   # T-3514: the allowed range of option_lane.order_lots (a config check)


class LaneConfigError(ValueError):
    """config/ideas.yaml ``option_lane`` is missing or invalid: the lane does nothing and says why (fails closed)."""


def settings(params: dict) -> dict:
    """The lane's settings from ideas.yaml ``option_lane``; every number required and in range (no code defaults)."""
    block = (params or {}).get("option_lane")
    if not isinstance(block, dict):
        raise LaneConfigError("option_lane settings could not be read")
    out: dict = {}
    for key, (low, high) in _NUMBERS.items():
        value = block.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise LaneConfigError(f"option_lane {key}: a number from {low} to {high}")
        out[key] = value
    roots = block.get("index_roots")
    if not isinstance(roots, list) or not all(isinstance(r, str) and r.strip() for r in roots):
        raise LaneConfigError("option_lane index_roots: a list of option roots")
    out["index_roots"] = tuple(dict.fromkeys(r.strip().upper() for r in roots))
    lots_wanted = block.get("order_lots")
    low, high = ORDER_LOTS_RANGE
    if isinstance(lots_wanted, bool) or not isinstance(lots_wanted, int) or not low <= lots_wanted <= high:
        raise LaneConfigError(f"option_lane order_lots: a whole number from {low} to {high}")
    out["order_lots"] = lots_wanted
    # owner 12 Nov 2026 (experimental): the scanner's Next up shortlist rows join the watched rows; absent = off
    feed = block.get("scanner_feed", False)
    if not isinstance(feed, bool):
        raise LaneConfigError("option_lane scanner_feed: true or false")
    out["scanner_feed"] = feed
    out["quality"] = quality_settings(block.get("quality"))
    out["max_open_alerts"], out["exit_plan"] = hold_settings(block)
    return out


def hold_settings(block: dict) -> tuple[int | None, str]:
    """Owner 12 Nov 2026 ("router + premium >= Rs 20, tick <= 0.25 % of premium, hold to close, at most 3 open"):
    (``option_lane.max_open_alerts``: None when absent = no cap, else a whole number in OPEN_CAP_RANGE;
    ``option_lane.exit_plan``: EXIT_CLOSE = hold to the session's F&O close, EXIT_PLAN = the default plan exit, absent =
    EXIT_PLAN, the behaviour before). Anything else fails closed (LaneConfigError). UNCALIBRATED: registry rows
    rules.option_lane_max_open_alerts and rules.option_lane_exit_plan."""
    cap = block.get("max_open_alerts")
    low, high = OPEN_CAP_RANGE
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or not low <= cap <= high):
        raise LaneConfigError(f"option_lane max_open_alerts: a whole number from {low} to {high}, or absent")
    plan = block.get("exit_plan", EXIT_PLAN)
    if plan not in EXIT_PLANS:
        raise LaneConfigError(f"option_lane exit_plan: one of {', '.join(EXIT_PLANS)}")
    return cap, plan


def exit_plan(params: dict) -> str:
    """The lane's exit plan from ideas.yaml (EXIT_PLAN or EXIT_CLOSE): the one reading the lane, the replay judge
    (backtest.sandbox.lane_outcome) and the scorecard share."""
    block = (params or {}).get("option_lane")
    return hold_settings(block if isinstance(block, dict) else {})[1]


def quality_settings(block) -> dict | None:
    """``option_lane.quality``: None when absent or ``enabled: false`` (nothing judged); else each set limit, in range."""
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise LaneConfigError("option_lane quality: a block with enabled true or false")
    if not block["enabled"]:
        return None
    out = {}
    for key, (low, high) in QUALITY_LIMITS.items():
        value = block.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise LaneConfigError(f"option_lane quality {key}: a number from {low} to {high}, or null")
        out[key] = float(value)
    return out


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _stamp(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except (TypeError, ValueError):
        return None
    return at if at is not None and at.tzinfo is not None else None


def lots(value: float | None) -> str:
    """4200 -> '4.2k', 950 -> '950'."""
    if value is None:
        return "?"
    return f"{value / 1000:.1f}k" if value >= 1000 else f"{value:.0f}"


@dataclass(frozen=True)
class Verdict:
    passed: bool
    failed: str | None          # one of TESTS, None when passed
    final: bool                 # False only for a failed price read (retried on the next close)
    words: str                  # the status the trader sees: "Alert sent" / "Not alerted: spread 2.1% (max 1.5%)"
    facts: dict = field(default_factory=dict)   # bid, ask, mid, half_spread_pct, oi_lots, quote_age_s, minutes_left, source


def judge(answer, contract: dict, now: datetime, close_at: datetime | None, cfg: dict) -> Verdict:
    """The four tests on one contract's live quote. ``answer`` = (quote, why) as the quote read gives it; ``close_at`` =
    the session's F&O close (None: the day cannot say, the time test fails closed). ``cfg`` may carry a scenario's
    ``EXTRA_LIMITS`` (judged after the four, only when above 0). A replay's estimated quote (``REPLAY_BARS``) runs the
    same tests and is labelled BARS_ESTIMATED."""
    quote = answer[0] if isinstance(answer, tuple) and len(answer) == 2 else None
    estimated = quote.get(REPLAY_BARS) if isinstance(quote, dict) and isinstance(quote.get(REPLAY_BARS), dict) else None
    verdict = _judge(answer, contract, now, close_at, cfg, estimated is not None)
    if estimated is None:
        return verdict
    return replace(verdict, words=f"{verdict.words} (replay: {BARS_ESTIMATED})",
                   facts={**verdict.facts, "judged_on": BARS_ESTIMATED, "estimated": dict(estimated)})


def _judge(answer, contract: dict, now: datetime, close_at: datetime | None, cfg: dict, estimated: bool) -> Verdict:
    quote, why = answer if isinstance(answer, tuple) and len(answer) == 2 else (None, "no quote came back")
    facts: dict = dict.fromkeys(("bid", "ask", "mid", "half_spread_pct", "oi_lots", "quote_age_s", "minutes_left", "source",
                                 "quote_at", "spread_rs", "spread_pct", "half_spread_rs", "volume", "bid_qty", "ask_qty",
                                 "volume_lots"), None) | {"lot_size": _num(contract.get("lot_size"))}
    # whole minutes left, floored: the number compared is the number shown ("14 min left (min 15)", never "15 ... (min 15)")
    left = None if close_at is None else max(0, math.floor((close_at - now).total_seconds() / 60))
    facts["minutes_left"] = left
    if left is None:
        return Verdict(False, TIME, True, "Not alerted: session close could not be read", facts)
    if left < cfg["min_minutes_left"]:
        return Verdict(False, TIME, True, f"Not alerted: {left} min left (min {cfg['min_minutes_left']:g})", facts)
    if not isinstance(quote, dict) or not isinstance(quote.get("leg"), dict):
        reason = str(why or "no quote came back")
        return Verdict(False, PRICE, False, f"Price could not be read: {reason}", facts)
    leg = quote["leg"]
    bid, ask = _num(leg.get("bidprice")), _num(leg.get("askPrice"))
    oi_units = _num(leg.get("openInterest"))
    lot = _num(contract.get("lot_size")) or _num(quote.get("lot_size"))
    stamp = _stamp(quote.get("timestamp"))
    facts.update(bid=bid, ask=ask, source=quote.get("source"), quote_at=stamp.isoformat() if stamp else None)
    age = (now - stamp).total_seconds() if stamp is not None else None
    if age is not None:
        facts["quote_age_s"] = round(max(0.0, age), 1)
    # T-4006: market-data labels a Kite quote over 120 s old KITE_CLOSED, in session too: said by its age instead
    old = facts["quote_age_s"] is not None and facts["quote_age_s"] > cfg["quote_max_age_s"]
    if quote.get("source") not in LIVE_SOURCES and not estimated and not old:
        return Verdict(False, PRICE, False, f"Price could not be read: not a live feed ({quote.get('source')})", facts)
    if stamp is None:
        return Verdict(False, PRICE, False, "Price could not be read: the quote has no time", facts)
    if age < -5:   # T-3492: the gate's one rule (risk_gate._quote, I-008): a quote stamped in the future is not fresh
        facts["quote_age_s"] = round(age, 1)
        return Verdict(False, PRICE, False, f"Price could not be read: quote stamped {-age:.0f} s in the future", facts)
    if facts["quote_age_s"] > cfg["quote_max_age_s"]:
        return Verdict(False, PRICE, False, f"Price could not be read: quote {facts['quote_age_s']:.0f} s old "
                                            f"(max {cfg['quote_max_age_s']:g} s)", facts)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return Verdict(False, PRICE, False, "Price could not be read: no bid and ask", facts)
    mid = (bid + ask) / 2
    half = round((ask - bid) / 2 / mid * 100, 2)
    facts.update(mid=round(mid, 2), half_spread_pct=half, spread_rs=round(ask - bid, 2),
                 spread_pct=round((ask - bid) / mid * 100, 2), half_spread_rs=round((ask - bid) / 2, 3),
                 volume=_num(leg.get("totalTradedVolume")))
    facts["bid_qty"], facts["ask_qty"] = best_quantities(quote)
    oi = oi_units / lot if lot and oi_units is not None else None
    facts["oi_lots"] = None if oi is None else round(oi, 1)
    if half > cfg["max_half_spread_pct"]:
        return Verdict(False, SPREAD, True, f"Not alerted: spread {half:g}% (max {cfg['max_half_spread_pct']:g}%)", facts)
    if oi is None:   # review A F-2: a quote with no open interest is a read that failed, retried, never a refusal
        return Verdict(False, PRICE, False, "Could not read the quote: it had no open interest", facts)
    if oi < cfg["min_oi_lots"]:
        return Verdict(False, OI, True, f"Not alerted: OI {lots(facts['oi_lots'])} lots (min {lots(cfg['min_oi_lots'])})",
                       facts)
    volume = facts["volume"] / lot if facts["volume"] is not None else None   # T-3558: in lots, as the approval
    facts["volume_lots"] = None if volume is None else round(volume, 1)
    if volume is None or volume < cfg["min_volume_lots"]:   # review A F-2: no volume = a read that failed, retried
        return Verdict(False, PRICE, False, "Could not read the quote: it had no traded volume", facts) if volume is None \
            else Verdict(False, VOLUME, True, f"Not alerted: volume {lots(facts['volume_lots'])} lots (min {lots(cfg['min_volume_lots'])})", facts)
    thin = _depth(facts, lot, cfg["order_lots"])
    if thin is not None:
        return thin
    extra = _extra_limits(facts, cfg)
    if extra is not None:
        return extra
    poor = quality(facts, ask, _num(contract.get("tick_size")), cfg.get("quality"))
    if poor is not None:
        return poor
    return Verdict(True, None, True, "Alert sent", facts)


def quality(facts: dict, premium: float | None, tick: float | None, limits: dict | None) -> Verdict | None:
    """The optional quality filters (module docstring); None when off or every set limit passes. ``premium``: the ask
    the alert is priced from; ``tick``: the contract's own (instrument master), else options.OPTION_TICK_FALLBACK. A
    fact the quote did not supply (a replay priced from a bar: no spread, no open interest) is not judged, recorded so."""
    if not limits:
        return None
    judged: dict = {}
    if premium is None or premium <= 0:
        return Verdict(False, QUALITY, True, "Not alerted: no premium to judge", facts)
    if limits.get("min_premium") is not None:
        judged["min_premium"] = limits["min_premium"]
        if premium < limits["min_premium"]:
            return Verdict(False, QUALITY, True, f"Not alerted: premium {rupee_price(premium)} (min "
                                                  f"{rupee_price(limits['min_premium'])})", {**facts, "quality": judged})
    if limits.get("max_tick_pct") is not None:
        from ideas.ideas.options import OPTION_TICK_FALLBACK
        step = tick if tick and tick > 0 else OPTION_TICK_FALLBACK
        share = round(step / premium * 100, 3)
        judged["tick_pct"] = share
        if share > limits["max_tick_pct"]:
            return Verdict(False, QUALITY, True, f"Not alerted: one tick is {share:g}% of the premium (max "
                                                  f"{limits['max_tick_pct']:g}%)", {**facts, "quality": judged})
    for key, fact, word, unit in (("max_half_spread_pct", "half_spread_pct", "spread", "%"),
                                  ("min_oi_lots", "oi_lots", "OI", " lots")):
        limit = limits.get(key)
        if limit is None:
            continue
        value = facts.get(fact)
        if value is None:
            judged[fact] = NOT_RECORDED
            continue
        judged[fact] = limit
        if (value > limit) if key.startswith("max") else (value < limit):
            bound = "max" if key.startswith("max") else "min"
            return Verdict(False, QUALITY, True, f"Not alerted: {word} {value:g}{unit} (quality {bound} {limit:g}{unit})",
                           {**facts, "quality": judged})
    facts["quality"] = judged
    return None


def best_quantities(quote: dict) -> tuple[float | None, float | None]:
    """T-3514: (best bid quantity, best ask quantity) of a live quote: the leg's ``bidQty`` / ``askQty`` (the engine
    stream's full-mode top of book, ws_quotes) else the body's own market depth (Kite REST five-level ``depth``
    {"buy": [{"price", "quantity"}, ...]}, or the quote tape's compact [[price, quantity, orders], ...]). The first level
    with a positive price and quantity counts; None when the quote supplies none (never guessed)."""
    leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
    bid, ask = _num(leg.get("bidQty")), _num(leg.get("askQty"))
    depth = quote.get("depth") if isinstance(quote.get("depth"), dict) else {}

    def top(levels) -> float | None:
        for level in levels if isinstance(levels, list) else []:
            price, qty = ((_num(level.get("price")), _num(level.get("quantity"))) if isinstance(level, dict) else
                          (_num(level[0]), _num(level[1])) if isinstance(level, (list, tuple)) and len(level) >= 2
                          else (None, None))
            if price is not None and qty is not None and price > 0 and qty > 0:
                return qty
        return None
    bid = bid if bid is not None and bid > 0 else top(depth.get("buy"))
    ask = ask if ask is not None and ask > 0 else top(depth.get("sell"))
    return bid, ask


def _depth(facts: dict, lot: float | None, order_lots: int) -> Verdict | None:
    """T-3514: the best levels must hold the order size (``option_lane.order_lots`` x the contract's lot size): the
    entry is bought at the ask (best ask quantity) and the exit priced at the bid (best bid quantity), so both sides
    are judged. No depth in the quote is a price read that failed (retried, never a pass); too little is final."""
    need = order_lots * lot if lot else None
    facts["order_qty"] = need
    if need is None:
        return Verdict(False, PRICE, False, "Price could not be read: no lot size for the order size", facts)
    if facts["bid_qty"] is None or facts["ask_qty"] is None:
        return Verdict(False, PRICE, False, "Price could not be read: no best bid and ask quantity", facts)
    have = min(facts["bid_qty"], facts["ask_qty"])
    if have < need:
        side = "bid" if facts["bid_qty"] < facts["ask_qty"] else "ask"
        return Verdict(False, DEPTH, True, f"Not alerted: best {side} holds {have:g} (needs {need:g}: "
                                           f"{order_lots} lot{'s' if order_lots > 1 else ''} of {lot:g})", facts)
    return None


def _extra_limits(facts: dict, cfg: dict) -> Verdict | None:
    """A scenario's liquidity limits beyond the four tests (EXTRA_LIMITS); None when every one set passes. Volume is
    judged where the quote supplies it (a limit on a volume the quote does not supply is recorded so); depth always is
    (the lane's depth check refused a quote without it)."""
    judged: dict = {}
    limit = cfg.get("max_spread_rs") or 0
    if limit > 0:
        judged["spread_rs"] = limit
        if facts["spread_rs"] > limit:
            return Verdict(False, SPREAD, True, f"Not alerted: spread {rupee_price(facts['spread_rs'])} "
                                                f"(max {rupee_price(limit)})", facts)
    limit = cfg.get("min_volume") or 0
    if limit > 0:
        if facts["volume"] is None:
            judged["volume"] = NOT_SUPPLIED
        elif facts["volume"] < limit:
            return Verdict(False, VOLUME, True, f"Not alerted: volume {facts['volume']:g} (min {limit:g})", facts)
        else:
            judged["volume"] = limit
    limit = cfg.get("min_depth_qty") or 0
    if limit > 0:   # both quantities are there: the lane's depth check (_depth) ran first
        if min(facts["ask_qty"], facts["bid_qty"]) < limit:
            return Verdict(False, DEPTH, True, f"Not alerted: best-level depth "
                                               f"{min(facts['ask_qty'], facts['bid_qty']):g} (min {limit:g})", facts)
        else:
            judged["depth"] = limit
    if judged:
        facts["extra_limits"] = judged
    return None


def retry_over(verdict: Verdict, bar_close_at: datetime, now: datetime, cfg: dict) -> Verdict:
    """A failed price read is retried only while its trigger candle is at most ``max_retry_closes`` one-minute closes
    old; the read that fails at that age ends it (final: recorded and shown, no sound)."""
    if verdict.failed != PRICE or verdict.final:
        return verdict
    closes_old, limit = math.floor((now - bar_close_at).total_seconds() / 60), int(cfg["max_retry_closes"])
    return verdict if closes_old < limit else ended(verdict, READ_ENDED.format(limit), cfg)


def ended(verdict: Verdict, said: str, cfg: dict) -> Verdict:
    """A price read that ends for good (final PRICE): ``said`` and why (T-4006: an old quote = a thin contract)."""
    at, age = _stamp(verdict.facts.get("quote_at")), verdict.facts.get("quote_age_s")
    why = (f"its quote did not change since {at.astimezone(IST):%H:%M:%S} ({age:.0f} s, max {cfg['quote_max_age_s']:g} s):"
           f" {THIN_CONTRACT}" if at is not None and age is not None and age > cfg["quote_max_age_s"]
           else verdict.words.split(": ", 1)[-1])
    return Verdict(False, PRICE, True, f"{said} ({why})", verdict.facts)
