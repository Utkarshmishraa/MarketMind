"""T-3750 slice 1: the pre-market and after-close briefs, built ONLY from reads the ideas service already holds (the
pre-market plan's own read model: the previous session's levels, the option walls, India VIX, today's events, the F&O ban
list, the session's idea outcomes). Pure: the plan dict and the time come in, lines come out. No Kite call, no new engine,
no trading rule: every level is one the plan already states; nothing here suggests a trade.

A line is {id, key, text, facts, source, as_of, claim}. ``claim`` is set on the lines the close can judge ("holds above
24,800" = the day's high reached it, or not); ``score_levels`` judges them from the day's high and low once the day candle is
in. Until a brief has been scored its lines carry no record, and the brief says so (EXPERIMENTAL). Plain words only: no
internal code, no ticket number, no Buy / Sell.
"""
from __future__ import annotations

from datetime import date

LABEL = "EXPERIMENTAL"
PREMARKET, AFTERMARKET = "premarket", "aftermarket"
KINDS = (PREMARKET, AFTERMARKET)
TITLES = {PREMARKET: "Before the open", AFTERMARKET: "After the close"}
UNSCORED = "Not scored yet: each level is judged against the day's high and low once the day has closed."


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def _fmt(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:,.0f}"


def _line(session: str, kind: str, key: str, text: str, *, facts: dict | None = None, source: str, as_of: str | None,
          claim: dict | None = None) -> dict:
    return {"id": f"{kind}:{session}:{key}", "key": key, "text": text, "facts": facts or {}, "source": source,
            "as_of": as_of, "claim": claim}


def _wall(row: dict | None, side: str) -> float | None:
    wall = (row or {}).get(f"{side}_wall")
    return _num(wall.get("strike")) if isinstance(wall, dict) else None


def level_lines(plan: dict, session: str, names: dict[str, str]) -> list[dict]:
    """One level plan per index from the plan's own levels: the first test up is the previous session's high (then the
    option call wall, the strike with the most open interest above), the first test down its low (then the put wall). A
    level the plan does not hold is left out (never filled in). Each side is a claim the close can judge: was it reached."""
    out = []
    for symbol, row in ((plan.get("backdrop") or {}).get("indices") or {}).items():
        name = names.get(symbol, symbol)
        above, below = _num(row.get("pdh")), _num(row.get("pdl"))
        as_of = row.get("pdh_as_of") or row.get("as_of")
        if above is not None:
            wall = _wall(row, "resistance")
            tail = f", then the call wall {_fmt(wall)}" if wall is not None and wall > above else ""
            out.append(_line(session, PREMARKET, f"{symbol}:above",
                             f"{name}: the first test up is yesterday's high {_fmt(above)}{tail}",
                             facts={"level": above, "wall": wall}, source=row.get("pdh_source") or "the pre-market plan",
                             as_of=as_of, claim={"symbol": symbol, "level": above, "side": "above"}))
        if below is not None:
            wall = _wall(row, "support")
            tail = f", then the put wall {_fmt(wall)}" if wall is not None and wall < below else ""
            out.append(_line(session, PREMARKET, f"{symbol}:below",
                             f"{name}: the first test down is yesterday's low {_fmt(below)}{tail}",
                             facts={"level": below, "wall": wall}, source=row.get("pdl_source") or "the pre-market plan",
                             as_of=row.get("pdl_as_of") or as_of, claim={"symbol": symbol, "level": below, "side": "below"}))
        if above is None and below is None:
            out.append(_line(session, PREMARKET, f"{symbol}:none", f"{name}: yesterday's high and low are not held, so no level plan",
                             source="the pre-market plan", as_of=None))
    return out


def premarket_lines(plan: dict, names: dict[str, str]) -> list[dict]:
    """The pre-market brief's lines from the plan: the level plan per index, India VIX, today's events, the F&O ban list and
    yesterday's result of the ideas."""
    session = str(plan.get("session") or "")
    lines = level_lines(plan, session, names)
    vix = (plan.get("backdrop") or {}).get("india_vix") or {}
    value = _num(vix.get("value"))
    if value is not None:
        lines.append(_line(session, PREMARKET, "vix", f"India VIX is {_fmt(value)}" + (" (an older reading)" if vix.get("stale") else ""),
                           facts={"value": value}, source=vix.get("source") or "the index snapshot", as_of=vix.get("as_of")))
    calendar = plan.get("calendar") or {}
    events = calendar.get("events_today") or []
    if events:
        labels = [str(e.get("label")) for e in events if e.get("label")]
        lines.append(_line(session, PREMARKET, "events", "Today: " + "; ".join(labels[:4]) + (f" (and {len(labels) - 4} more)" if len(labels) > 4 else ""),
                           facts={"count": len(labels)}, source=calendar.get("events_sources") or "the event calendar", as_of=plan.get("as_of")))
    else:
        lines.append(_line(session, PREMARKET, "events", "No scheduled event today", source=calendar.get("events_sources") or "the event calendar",
                           as_of=plan.get("as_of")))
    ban = calendar.get("fno_ban")
    if isinstance(ban, list):
        named = ", ".join(sorted({str(n).strip() for n in ban if isinstance(n, str) and n.strip()}))
        # T-4307 (3): "1 name is in the F&O ban list: SAIL" (the grammar of the count, and the names)
        words = f"{len(ban)} name{' is' if len(ban) == 1 else 's are'} in the F&O ban list" + (f": {named}" if named else "")
        lines.append(_line(session, PREMARKET, "ban", words if ban else "No name is in the F&O ban list",
                           facts={"count": len(ban)}, source=calendar.get("fno_ban_label") or "the F&O ban list", as_of=plan.get("as_of")))
    yesterday = plan.get("yesterday") or {}
    counts = yesterday.get("counts") or {}
    if counts.get("triggered"):
        lines.append(_line(session, PREMARKET, "yesterday", _ideas_sentence("Last session", counts), facts=dict(counts),
                           source="the ideas service's session outcomes", as_of=yesterday.get("as_of")))
    return lines


def _ideas_sentence(when: str, counts: dict) -> str:
    n, hit, stop = int(counts.get("triggered") or 0), int(counts.get("t1_before_stop") or 0), int(counts.get("stop_first") or 0)
    return (f"{when}: {n} {'idea' if n == 1 else 'ideas'} triggered; {hit} reached the first target before the stop, "
            f"{stop} hit the stop first")


def aftermarket_lines(plan: dict, premarket: dict | None, day_ranges: dict[str, dict], names: dict[str, str]) -> list[dict]:
    """The after-close brief: today's ideas and how they ended (the plan's evening recap), then each level of the morning's
    plan judged against the day's range (``day_ranges`` = {symbol: {"high", "low", "settled"}}; the same-evening day candle
    is provisional until the next morning, said so)."""
    recap = plan.get("evening_recap") or {}
    session = str(recap.get("session") or plan.get("session") or "")
    lines = []
    if recap.get("ideas") is not None:
        lines.append(_line(session, AFTERMARKET, "ideas",
                           _ideas_sentence("Today", {"triggered": recap.get("ideas"), "t1_before_stop": recap.get("hits"),
                                                     "stop_first": recap.get("stops")}),
                           facts={"ideas": recap.get("ideas"), "hits": recap.get("hits"), "stops": recap.get("stops")},
                           source=recap.get("source") or "the ideas service's session outcomes", as_of=recap.get("as_of")))
    mover = recap.get("biggest_mover") or {}
    if mover.get("symbol") and _num(mover.get("r")) is not None:
        lines.append(_line(session, AFTERMARKET, "mover", f"The biggest result was {mover['symbol']}", facts={"symbol": mover["symbol"]},
                           source=mover.get("source") or "the ideas service's session outcomes", as_of=mover.get("as_of")))
    if premarket:
        verdicts = score_levels(premarket.get("lines") or [], day_ranges)
        for line in premarket.get("lines") or []:
            claim = line.get("claim")
            if not claim:
                continue
            rng = day_ranges.get(claim["symbol"]) or {}
            verdict = verdicts.get(line["id"])
            name = names.get(claim["symbol"], claim["symbol"])
            word = "above" if claim["side"] == "above" else "below"
            if verdict is None:
                text = f"{name}: the morning's level {_fmt(claim['level'])} ({word} yesterday's {'high' if word == 'above' else 'low'}) cannot be judged yet, the day's range is not in"
            else:
                reached = "was reached" if verdict else "was not reached"
                text = (f"{name}: the morning's level {_fmt(claim['level'])} {reached} today"
                        + ("" if rng.get("settled") else " (provisional: the day's candle is not final until the next morning)"))
            lines.append(_line(session, AFTERMARKET, f"plan:{line['key']}", text, facts={"verdict": verdict, "level": claim["level"]},
                               source="the morning brief against the stored day candle", as_of=rng.get("as_of")))
    return lines


def score_levels(lines: list[dict], day_ranges: dict[str, dict]) -> dict[str, bool | None]:
    """{line id: was the level reached}. ``above``: the day's high came to the level; ``below``: the day's low did. None
    when the day's range is not held (never a guess). Lines without a claim are not judged."""
    out: dict[str, bool | None] = {}
    for line in lines:
        claim = line.get("claim")
        if not claim:
            continue
        rng = day_ranges.get(claim["symbol"]) or {}
        high, low = _num(rng.get("high")), _num(rng.get("low"))
        if claim["side"] == "above":
            out[line["id"]] = None if high is None else high >= claim["level"]
        else:
            out[line["id"]] = None if low is None else low <= claim["level"]
    return out


def record_of(scores: dict[str, bool | None]) -> dict:
    """The plan's measured record for one brief: levels judged, levels reached."""
    judged = [v for v in scores.values() if v is not None]
    reached = sum(1 for v in judged if v)
    label = (f"{reached} of {len(judged)} plan levels were reached" if judged else UNSCORED)
    return {"judged": len(judged), "reached": reached, "label": label}


def day_range(bars, session: date) -> dict | None:
    """The day's high and low of ``session`` from stored daily candles (objects with ts, high, low)."""
    for b in bars or []:
        ts = getattr(b, "ts", None)
        if ts is not None and ts.date() == session and _num(b.high) is not None and _num(b.low) is not None:
            return {"high": float(b.high), "low": float(b.low), "as_of": ts.isoformat()}
    return None
