"""The measurable parts of the market mood: small pure functions over data MarketMind already holds.

Every part answers the same shape (``part``): a reading on the ordered scale -2 .. +2 (strongly bearish .. strongly
bullish) or None, the reason in plain words, the facts behind it, its source and time, and a status:
  OK              the part read its data
  NOT_ENOUGH_DATA the data exists but is too short for this fact (said with how much there is)
  UNAVAILABLE     the data is not held for this underlying (said why)
INFORMATION ONLY: no part gates, sizes, approves or silences an idea. Thresholds come from config/mood.yaml (UNCALIBRATED).

Definitions (pinned by core/ideas/tests/test_mood_parts.py):
- PCR by OI = total put OI / total call OI over every strike of the nearest expiry in the served chain (ATM +/- 20
  strikes, market_data/snapshots.py STRIKES_EACH_SIDE). PCR by volume = the same ratio of contracts traded today.
  The PCR vote uses the one MarketMind PCR band (shared.contracts.pcr_band via ideas.market_context.pcr_band).
- Change in OI around the money = the sum of each leg's OI change since the previous session (``changeinOpenInterest``)
  over ATM +/- N strikes, per side; tilt = (put added - call added) / (|put added| + |call added|), percent. Put writing
  (put OI added) leans bullish, call writing bearish.
- Build-up class per side (ATM +/- N strikes summed; premium change = LTP - previous close, OI change since the
  previous session): premium up + OI up = long build-up, premium down + OI up = short build-up, premium up + OI down =
  short covering, premium down + OI down = long unwinding (ideas.market_context.classify_buildup; one rule). Its bias for
  the underlying: call long build-up / short covering and put short build-up / long unwinding lean bullish; the rest bearish.
- Walls = the strike with the highest call OI (resistance) and the highest put OI (support); their shift = the strike
  now minus the strike at the session's first stored read and at the previous session's last stored read.
- Max pain = ideas.market_context.max_pain (writers' least payout at expiry).
- ATM IV = the mean of the call and put implied volatility at the ATM strike (as market-data's atm_iv_history).
  IV rank = (now - min) / (max - min) x 100 and IV percentile = share of stored sessions below now x 100, over at most
  iv_rank_lookback_sessions stored session values; NOT_ENOUGH_DATA below iv_rank_min_sessions.
- Skew = put IV at ATM - k strikes minus call IV at ATM + k strikes (k = skew_strikes_from_atm), IV points.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

OK, NOT_ENOUGH_DATA, UNAVAILABLE = "OK", "NOT_ENOUGH_DATA", "UNAVAILABLE"
NAMES = {"positioning": "Option positioning", "breadth": "Breadth", "volatility": "Volatility",
         "cues": "Overnight cue", "news": "News flow", "price": "Price today", "sentiment": "News sentiment (provider)"}


def real(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def part(key: str, reading: int | None, reason: str, *, status: str = OK, facts: dict | None = None,
         source: str = "", as_of: str | None = None) -> dict:
    return {"key": key, "name": NAMES.get(key, key), "reading": reading if status == OK else None, "reason": reason,
            "status": status, "facts": facts or {}, "source": source, "as_of": as_of}


def missing(key: str, reason: str, status: str = UNAVAILABLE, **kw) -> dict:
    return part(key, None, reason, status=status, **kw)


def scaled(value: float, lean: float, strong: float) -> int:
    """-2 .. +2 by the size of ``value`` against the lean and strong cut-offs (inclusive)."""
    if not real(value):
        return 0
    size = abs(value)
    step = 2 if size >= strong else 1 if size >= lean else 0
    return step if value > 0 else -step


# ── option positioning ───────────────────────────────────────────────────────────────────────────────────────────────

def strike_rows(chain: Any) -> list[dict]:
    rows = [r for r in ((chain or {}).get("strikes") or []) if isinstance(r, dict) and real(r.get("strikePrice"))]
    return sorted(rows, key=lambda r: r["strikePrice"])


def leg(row: dict, side: str, field: str) -> float | None:
    value = (row.get(side) or {}).get(field) if isinstance(row.get(side), dict) else None
    return float(value) if real(value) else None


def ratio(num: float, den: float) -> float | None:
    return round(num / den, 3) if den and den > 0 else None


def pcr_oi(rows: list[dict]) -> float | None:
    ce = sum(leg(r, "CE", "openInterest") or 0 for r in rows)
    pe = sum(leg(r, "PE", "openInterest") or 0 for r in rows)
    return ratio(pe, ce)


def pcr_volume(rows: list[dict]) -> float | None:
    ce = sum(leg(r, "CE", "totalTradedVolume") or 0 for r in rows)
    pe = sum(leg(r, "PE", "totalTradedVolume") or 0 for r in rows)
    return ratio(pe, ce)


def centre_index(rows: list[dict], atm: Any) -> int | None:
    if not rows or not real(atm):
        return None
    from shared.contracts.strikes import atm_from_strikes   # the one ATM tie rule (equidistant -> higher strike)
    strike = atm_from_strikes(atm, [r["strikePrice"] for r in rows])
    return next((i for i, r in enumerate(rows) if float(r["strikePrice"]) == float(strike)), None)


def window(rows: list[dict], atm: Any, n: int) -> list[dict]:
    i = centre_index(rows, atm)
    return [] if i is None else rows[max(0, i - n): i + n + 1]


def oi_change_near_money(rows: list[dict], atm: Any, n: int) -> dict | None:
    near = window(rows, atm, n)
    ce = [leg(r, "CE", "changeinOpenInterest") for r in near]
    pe = [leg(r, "PE", "changeinOpenInterest") for r in near]
    if not near or all(v is None for v in ce + pe):
        return None
    ce_added, pe_added = sum(v or 0 for v in ce), sum(v or 0 for v in pe)
    size = abs(ce_added) + abs(pe_added)
    return {"call_oi_added": int(ce_added), "put_oi_added": int(pe_added), "strikes": len(near),
            "tilt_pct": round((pe_added - ce_added) / size * 100, 1) if size else 0.0}


def walls(rows: list[dict]) -> dict:
    def top(side: str):
        best = max(rows, key=lambda r: leg(r, side, "openInterest") or -1, default=None)
        return best["strikePrice"] if best is not None and (leg(best, side, "openInterest") or 0) > 0 else None
    return {"call_wall": top("CE"), "put_wall": top("PE")}


def wall_shift(now: dict, then: dict | None) -> dict | None:
    if not then:
        return None
    out = {}
    for k in ("call_wall", "put_wall"):
        a, b = now.get(k), then.get(k)
        out[k] = round(float(a) - float(b), 2) if real(a) and real(b) else None
    return out


def atm_iv(rows: list[dict], atm: Any) -> float | None:
    i = centre_index(rows, atm)
    if i is None:
        return None
    ce, pe = leg(rows[i], "CE", "impliedVolatility"), leg(rows[i], "PE", "impliedVolatility")
    vals = [v for v in (ce, pe) if v is not None and v > 0]
    return round(sum(vals) / len(vals), 2) if len(vals) == 2 else None


def skew(rows: list[dict], atm: Any, k: int) -> float | None:
    i = centre_index(rows, atm)
    if i is None or i - k < 0 or i + k >= len(rows):
        return None
    put, call = leg(rows[i - k], "PE", "impliedVolatility"), leg(rows[i + k], "CE", "impliedVolatility")
    return round(put - call, 2) if put is not None and call is not None and put > 0 and call > 0 else None


def iv_rank(current: Any, history: Iterable[Any], min_sessions: int, lookback: int) -> dict:
    """IV rank and percentile of ``current`` over the stored session values (newest last); NOT_ENOUGH_DATA below the floor."""
    hist = [float(v) for v in history if real(v) and v > 0][-int(lookback):]
    out = {"sessions": len(hist), "min_sessions": int(min_sessions), "rank": None, "percentile": None}
    if not real(current):
        return {**out, "status": UNAVAILABLE}
    if len(hist) < int(min_sessions):
        return {**out, "status": NOT_ENOUGH_DATA}
    lo, hi = min(hist), max(hist)
    out["rank"] = round((current - lo) / (hi - lo) * 100, 1) if hi > lo else 50.0
    out["percentile"] = round(sum(1 for v in hist if v < current) / len(hist) * 100, 1)
    return {**out, "status": OK}


def positioning(chain: Any, atm: Any, cfg: dict, *, pcr_bias: str | None, buildup: dict | None,
                max_pain: Any = None, opening_walls: dict | None = None, previous_walls: dict | None = None,
                iv_history: Iterable[Any] = (), atm_iv_open: Any = None, source: str = "", as_of: str | None = None,
                no_direction: dict | None = None) -> dict:
    """The option positioning part of one underlying from its served chain (nearest expiry).

    Votes (each -1, 0 or +1): the PCR band's bias, the call side's build-up bias, the put side's build-up bias and the
    OI tilt around the money (|tilt| >= oi_tilt_lean_pct). Summed votes >= votes_strong read +/-2, >= votes_lean +/-1."""
    c = cfg["positioning"]
    rows = strike_rows(chain)
    if not rows or not real(atm):
        return missing("positioning", "no option chain was served for this underlying", source=source, as_of=as_of)
    # T-4032 (live 17 and 19 Nov 2026: NIFTY Next 50 voted "put-call ratio 0.274 leans down" on a chain with no contract
    # traded and no change in open interest, SENSEX 50 read "balanced" with no open interest at all): a chain nobody
    # holds or nobody traded today is not today's positioning. It has no reading and says why (zero is the floor: no
    # liquidity cut-off is invented here).
    held = {side: sum(leg(r, side, "openInterest") or 0 for r in rows) for side in ("CE", "PE")}
    traded = {side: sum(leg(r, side, "totalTradedVolume") or 0 for r in rows) for side in ("CE", "PE")}
    quiet = {"call_oi": int(held["CE"]), "put_oi": int(held["PE"]), "calls_traded": int(traded["CE"]),
             "puts_traded": int(traded["PE"])}
    if min(held.values()) <= 0:
        return missing("positioning", "the served option chain holds no open positions on "
                       + ("either side" if max(held.values()) <= 0 else "the call side" if held["CE"] <= 0 else "the put side")
                       + ", so there is no option positioning to read", facts=quiet, source=source, as_of=as_of)
    if min(traded.values()) <= 0:
        return missing("positioning", "no " + ("call or put" if max(traded.values()) <= 0 else "call" if traded["CE"] <= 0 else "put")
                       + " of the served option chain has traded in the session it shows, so its open positions are not read"
                       " as positioning", facts=quiet, source=source, as_of=as_of)
    # T-4222 (live 19 Nov 2026: NIFTY Next 50 voted "put-call ratio 0.145 leans down" with an ATM IV of 99.4, marked OK, on a
    # chain whose strikes near the price had no trades, while the Option chain page said its near-price positions are not
    # read): the chain's own answer (market-data no_direction, the one rule of the Option chain page: not live, or no
    # trades near the price) is applied here too. A chain that may not be read for a direction has no positioning part.
    if isinstance(no_direction, dict) and no_direction.get("word"):
        return missing("positioning", f"{str(no_direction.get('reason') or 'the option chain may not be read for a direction')}"
                       ", so there is no option positioning to read", facts={**quiet, "no_direction": no_direction["word"]},
                       source=source, as_of=as_of)
    oi = oi_change_near_money(rows, atm, int(c["oi_change_strikes_each_side"]))
    wl = walls(rows)
    iv_now = atm_iv(rows, atm)
    facts = {"pcr_oi": pcr_oi(rows), "pcr_volume": pcr_volume(rows),
             "pcr_window": "all strikes of the nearest expiry served (ATM +/- 20)",
             "oi_change": oi, "walls": wl, "walls_shift_since_open": wall_shift(wl, opening_walls),
             "walls_shift_since_yesterday": wall_shift(wl, previous_walls),
             "max_pain": max_pain if real(max_pain) else None, "atm_iv": iv_now,
             "atm_iv_change_today": round(iv_now - float(atm_iv_open), 2) if real(iv_now) and real(atm_iv_open) else None,
             "iv_rank": iv_rank(iv_now, iv_history, c["iv_rank_min_sessions"], c["iv_rank_lookback_sessions"]),
             "skew": skew(rows, atm, int(c["skew_strikes_from_atm"])),
             "buildup": {side: (buildup or {}).get(side, {}).get("label") for side in ("ce", "pe")}}
    vote = {"BULLISH": 1, "BEARISH": -1}
    votes = {"pcr": vote.get(pcr_bias or "", 0),
             "call_buildup": vote.get(((buildup or {}).get("ce") or {}).get("bias") or "", 0),
             "put_buildup": vote.get(((buildup or {}).get("pe") or {}).get("bias") or "", 0),
             "oi_tilt": scaled(oi["tilt_pct"], float(c["oi_tilt_lean_pct"]), math.inf) if oi else 0}
    total = sum(votes.values())
    reading = scaled(total, float(c["votes_lean"]), float(c["votes_strong"]))
    facts["votes"] = votes
    said = []
    if votes["pcr"]:
        said.append(f"put-call ratio {facts['pcr_oi']} leans {'up' if votes['pcr'] > 0 else 'down'}")
    if oi and votes["oi_tilt"]:
        said.append(("put" if votes["oi_tilt"] > 0 else "call") + " writers added more open interest near the money")
    for side, word in (("ce", "calls"), ("pe", "puts")):
        if facts["buildup"][side]:
            said.append(f"{word}: {facts['buildup'][side].lower()}")
    reason = "; ".join(said) or "option positioning is balanced"
    return part("positioning", reading, reason, facts=facts, source=source, as_of=as_of)


# ── breadth ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def breadth(quotes: Iterable[dict], cfg: dict, *, basis: str, index_change_pct: Any = None, as_of: str | None = None,
            listed: int | None = None) -> dict:
    """Advancers / decliners against the previous close, share above the day's VWAP (the open when a quote has no VWAP),
    names at the day's high / low (within near_extreme_pct), and the thrust / divergence flags against the index move."""
    c = cfg["breadth"]
    rows = [q for q in quotes or [] if real(q.get("last_price")) and q["last_price"] > 0 and real(q.get("close")) and q["close"] > 0]
    if len(rows) < int(c["min_names"]):
        return missing("breadth", f"only {len(rows)} names quoted (needs {c['min_names']})", status=NOT_ENOUGH_DATA,
                       source=basis, as_of=as_of)
    up = sum(1 for q in rows if q["last_price"] > q["close"])
    down = sum(1 for q in rows if q["last_price"] < q["close"])
    vwap_n = sum(1 for q in rows if real(q.get("average_price")) and q["average_price"] > 0)
    ref = [(q["last_price"], q.get("average_price") if real(q.get("average_price")) and q["average_price"] > 0 else q.get("open"))
           for q in rows]
    ref = [(p, r) for p, r in ref if real(r) and r > 0]
    # the reference said as it was: the day's average price, the open where a quote had none, or the open alone
    against = ("the day's average price" if vwap_n == len(ref) else "the open" if vwap_n == 0
               else f"the day's average price ({len(ref) - vwap_n} by the open: no average price in their quote)")
    above = sum(1 for p, r in ref if p > r)
    near = float(c["near_extreme_pct"]) / 100
    highs = sum(1 for q in rows if real(q.get("high")) and q["high"] > 0 and q["last_price"] >= q["high"] * (1 - near))
    lows = sum(1 for q in rows if real(q.get("low")) and q["low"] > 0 and q["last_price"] <= q["low"] * (1 + near))
    n = len(rows)
    share_up = up / n
    share_above = above / len(ref) if ref else None
    combined = (share_up + share_above) / 2 if share_above is not None else share_up
    lean, strong = float(c["lean_share"]), float(c["strong_share"])
    reading = 2 if combined >= strong else 1 if combined >= lean else -2 if combined <= 1 - strong else -1 if combined <= 1 - lean else 0
    thrust = "UP" if share_up >= float(c["thrust_share"]) else "DOWN" if down / n >= float(c["thrust_share"]) else None
    divergence = None
    if real(index_change_pct) and abs(index_change_pct) >= float(c["divergence_index_pct"]):
        if index_change_pct > 0 and share_up < 0.5:
            divergence = "index up while most names fall"
        elif index_change_pct < 0 and share_up > 0.5:
            divergence = "index down while most names rise"
    facts = {"names": n, "advancers": up, "decliners": down, "unchanged": n - up - down,
             "share_above_vwap_pct": round(share_above * 100, 1) if share_above is not None else None,
             "reference": against, "at_day_high": highs, "at_day_low": lows, "thrust": thrust, "divergence": divergence, "basis": basis}
    reason = f"{up} up, {down} down of {n}"
    if real(listed) and listed > n:   # T-4222: the count never passes for the whole list when members had no quote
        facts["listed"] = int(listed)
        reason += f" quoted ({int(listed) - n} of the {int(listed)} listed had no quote yet)"
    if share_above is not None:
        reason += f"; {facts['share_above_vwap_pct']:g} % above {against}"
    if divergence:
        reason += f"; {divergence}"
    return part("breadth", reading, reason, facts=facts, source=basis, as_of=as_of)


# ── volatility ───────────────────────────────────────────────────────────────────────────────────────────────────────

def volatility(vix: dict | None, cfg: dict, *, vix_history: dict | None = None, realised: dict | None = None,
               implied: Any = None, as_of: str | None = None, closed_on: str | None = None) -> dict:
    """India VIX level and change today (rising fear leans bearish), with its 1-year percentile, and the index's realised
    volatility against its ATM implied volatility (shown, not voted)."""
    c = cfg["volatility"]
    level = (vix or {}).get("current")
    change = (vix or {}).get("percent_change")
    if not real(level) or not real(change):
        return missing("volatility", "India VIX was not read", source="market-data index list (Kite)", as_of=as_of)
    reading = -scaled(float(change), float(c["vix_lean_pct"]), float(c["vix_strong_pct"]))
    facts = {"vix": round(float(level), 2), "vix_change_pct": round(float(change), 2),
             "vix_percentile_1y": (vix_history or {}).get("percentile_1y"),
             "realised_vol_pct": (realised or {}).get("annualised_pct"), "realised_state": (realised or {}).get("state"),
             "implied_vol_pct": implied if real(implied) else None}
    if real(facts["realised_vol_pct"]) and real(implied):
        facts["implied_minus_realised"] = round(float(implied) - float(facts["realised_vol_pct"]), 2)
    # T-4308 item 3 (live 20 Nov, market closed: 'rising 3.47 % today'): off-market the change is the last session's, named
    verb = ("rose" if change > 0 else "fell" if change < 0 else "was flat") if closed_on else \
        ("rising" if change > 0 else "falling" if change < 0 else "flat")
    reason = f"India VIX {facts['vix']:g}, {verb} {abs(facts['vix_change_pct']):g} % {('on ' + closed_on) if closed_on else 'today'}"
    return part("volatility", reading, reason, facts=facts, source="market-data index list (Kite)", as_of=as_of)


def annualised_realised(closes: list[float], cfg: dict) -> dict:
    """Realised volatility of the daily log returns, EWMA (the one quant model, backtest.quant.volatility), annualised."""
    from ideas.mood import quant_read
    return quant_read.realised(closes, cfg["volatility"])


# ── global and overnight cue ─────────────────────────────────────────────────────────────────────────────────────────

def cues(gift: dict | None, cfg: dict, *, today: str, in_window: bool, macro_counts: dict | None = None,
         as_of: str | None = None) -> dict:
    """The GIFT NIFTY basis-adjusted implied gap of today's session (market-data's gift_nifty estimate), counted only
    while ``in_window`` (the session's first hour); the day's market-wide news classes are listed with it, not voted."""
    c = cfg["cues"]
    facts = {"macro_news": macro_counts or {}}
    g = gift or {}
    target = str(g.get("target_session") or "")
    if target and target != today:
        # T-3879: from today's open market-data's one estimate is of the NEXT session's open (shared.contracts.gift_nifty
        # target_session), while the header keeps showing the live GIFT price; today's pre-open estimate is not served
        # after the open, so the cue cannot count inside its window. Said so, not "nothing was read".
        return missing("cues", f"the GIFT NIFTY estimate is now of the next open ({target}); today's pre-open estimate "
                       "is no longer served, so the overnight gap is not counted", facts=facts,
                       source="GIFT NIFTY (market-data)", as_of=as_of)
    if g.get("status") != "OK" or not real(g.get("implied_gap_pct")):
        why = str(g.get("reason") or "").strip()[:160]
        return missing("cues", "no GIFT NIFTY estimate for today's open" + (f": {why}" if why else ""), facts=facts,
                       source="GIFT NIFTY (market-data)", as_of=as_of)
    if target != today:
        return missing("cues", "the GIFT NIFTY estimate does not say which open it is of", facts=facts,
                       source="GIFT NIFTY (market-data)", as_of=as_of)
    gap = float(g["implied_gap_pct"])
    facts.update({"implied_gap_pct": round(gap, 2), "implied_open": g.get("implied_open")})
    if not in_window:
        return missing("cues", f"the overnight gap ({gap:+.2f} %) counts only in the first hour of the session",
                       facts=facts, source="GIFT NIFTY (market-data)", as_of=as_of)
    reading = scaled(gap, float(c["gap_lean_pct"]), float(c["gap_strong_pct"]))
    return part("cues", reading, f"GIFT NIFTY pointed to a {gap:+.2f} % open (basis-adjusted)", facts=facts,
                source="GIFT NIFTY (market-data)", as_of=as_of)


# ── news flow ────────────────────────────────────────────────────────────────────────────────────────────────────────

def story_marks(item: dict) -> dict:
    return item.get("marks") if isinstance(item.get("marks"), dict) else {}


def news_counts(items: Iterable[dict], symbol: str | None = None) -> dict:
    """Counts by event class and tone of the stories whose MAIN subject is ``symbol`` (``symbols``; a mention-only story
    is left out and counted apart); every story when ``symbol`` is None."""
    by_class: dict[str, int] = {}
    tone = {"POSITIVE": 0, "NEGATIVE": 0, "MIXED": 0, "NEUTRAL": 0, "UNKNOWN": 0}
    stories, mentions = 0, 0
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if symbol is not None:
            main = [str(s).upper() for s in item.get("symbols") or []]
            if symbol.upper() not in main:
                if symbol.upper() in [str(s).upper() for s in item.get("mentions") or []]:
                    mentions += 1
                continue
        marks = story_marks(item)
        stories += 1
        kind = str(marks.get("event_type") or "UNKNOWN")
        by_class[kind] = by_class.get(kind, 0) + 1
        mood = str(marks.get("sentiment") or "UNKNOWN").upper()
        tone[mood if mood in tone else "UNKNOWN"] += 1
    return {"stories": stories, "mentions_only": mentions, "by_class": dict(sorted(by_class.items())), "tone": tone}


def news(counts: dict | None, cfg: dict, *, window_hours: int, scope: str, effects: dict | None = None,
         as_of: str | None = None) -> dict:
    """The tone of the main-subject stories over the window: positive minus negative, scaled by lean_net / strong_net.
    Each event class seen carries its measured past effect (``effects``) or NOT ENOUGH DATA."""
    c = cfg["news"]
    if counts is None:
        return missing("news", "the AI news store did not answer", source="AI news store", as_of=as_of)
    facts = {**counts, "window_hours": window_hours, "scope": scope, "class_effects": effects or {}}
    if not counts.get("stories"):
        return part("news", 0, f"no main-subject story in the last {window_hours} hours", facts=facts,
                    source="AI news store", as_of=as_of)
    net = counts["tone"]["POSITIVE"] - counts["tone"]["NEGATIVE"]
    reading = scaled(net, float(c["lean_net"]), float(c["strong_net"]))
    # T-4055 (live 19 Nov 2026: "1 stories in 24 h")
    reason = (f"{counts['stories']} {'story' if counts['stories'] == 1 else 'stories'} in {window_hours} h: {counts['tone']['POSITIVE']} positive, "
              f"{counts['tone']['NEGATIVE']} negative")
    return part("news", reading, reason, facts=facts, source="AI news store", as_of=as_of)


# ── the provider's sentiment labels (T-4119) ────────────────────────────────────────────────────────────────────────────

def sentiment(body: dict | None, cfg: dict, *, symbol: str, index: bool, as_of: str | None = None) -> dict:
    """The provider's (Drishti) positive / negative labels of the stored stories linked to the stock, or to the index's own
    members together (the AI service's GET /v1/news/drishti/reads: counts, newest, a recency-weighted score from -1 to +1).
    A PART, never the verdict: it is SHOWN always and COUNTED only when the News > Drishti record says the lean label has a
    measured edge (EDGE: enough sessions, an interval off zero, a hit rate above the placebo's); an unmeasured label is
    shown with its measured state and left out of the vote (NOT ENOUGH DATA), so no sentiment is voted on a guess."""
    from ideas.news_sentiment import measured_words

    c, src = cfg["sentiment"], "Drishti labels (stored by the AI service)"
    if not isinstance(body, dict):
        return missing("sentiment", "the provider's sentiment read did not answer", source=src, as_of=as_of)
    read = body.get("aggregate") if index else (body.get("names") or {}).get(symbol)
    days = int(c["window_days"])
    if not isinstance(read, dict) or not read.get("stories"):
        return missing("sentiment", f"no Drishti story linked in the last {days} days", status=NOT_ENOUGH_DATA, source=src,
                       as_of=as_of)
    lean, weighted = read.get("lean"), read.get("weighted_score")
    sentence, state = measured_words(body.get("record"), lean)
    scope = "the index's own members" if index else symbol
    facts = {"stories": read["stories"], "counts": read["counts"], "weighted_score": weighted, "lean": lean,
             "newest_at": read.get("newest_at"), "window_days": days, "scope": scope, "measured_state": state,
             "measured": sentence, "names_with_news": read.get("names_with_news"), "names_asked": read.get("names_asked")}
    words = f"{read['text']} ({scope})"
    if read["stories"] < int(c["min_stories"]) or lean not in ("positive", "negative") or not real(weighted):
        return part("sentiment", None, f"{words}: no clear lean, not counted", status=NOT_ENOUGH_DATA, facts=facts,
                    source=src, as_of=as_of)
    if state != "EDGE":
        return part("sentiment", None, f"{words}: {sentence}; shown, not counted", status=NOT_ENOUGH_DATA, facts=facts,
                    source=src, as_of=as_of)
    return part("sentiment", scaled(weighted, float(c["lean_score"]), float(c["strong_score"])), f"{words}: {sentence}",
                facts=facts, source=src, as_of=as_of)


# ── a stock's own price today ────────────────────────────────────────────────────────────────────────────────────────

def price(quote: dict | None, cfg: dict, as_of: str | None = None) -> dict:
    """The stock's move from its open; a reading only when the price is on the same side of the day's VWAP."""
    c = cfg["price"]
    q = quote or {}
    last, opened, vwap = q.get("last_price"), q.get("open"), q.get("average_price")
    if not (real(last) and real(opened) and opened > 0):
        return missing("price", "no quote for this stock", source="market-data quotes (Kite)", as_of=as_of)
    move = (last - opened) / opened * 100
    facts = {"last": last, "open": opened, "vwap": vwap if real(vwap) and vwap > 0 else None, "move_from_open_pct": round(move, 2)}
    reading = scaled(move, float(c["lean_pct"]), float(c["strong_pct"]))
    if facts["vwap"] is not None and reading and (last > vwap) != (reading > 0):
        reading = 0
    side = "" if facts["vwap"] is None else (" above" if last > vwap else " below") + " the day's average price"
    return part("price", reading, f"{move:+.2f} % from the open,{side}".rstrip(","), facts=facts,
                source="market-data quotes (Kite)", as_of=as_of)
