"""T-2689 (2 Nov 2026 alerts-vs-trades review, local-data/reviews/2026-11-02-alerts-vs-trades.txt): which way the market
(NIFTY 50) is going NOW, for every new entry card. An alert-quality rule (fails closed), not the backtest gate.

Live 2 Nov: 99 of 104 activations were bullish and every card 09:46-12:40 read "with the trend, up": the staged loss
filter ``market_agrees`` (ideas/ideas/loss_filters.py, kept unchanged: it is the backtest-tested filter) compares NIFTY
with its OPEN, so it still said "+0.43% since the open agrees" while NIFTY broke down from its 12:15 high; 13 of 26 stops
then fell between 13:00 and 13:36.

``snapshot`` reads the session's closed NIFTY 50 1-minute bars up to an instant (bars closed by then only, so a replay
reads exactly what the live pass read) and says:

* ``slope_pct``: NIFTY's move over the last ``slope_window_minutes`` (config, UNCALIBRATED);
* ``vs_average``: the last close against the session's volume-weighted average price. The index itself trades no volume,
  so for NIFTY 50 spot the average is the equal-weight mean of each minute's typical price (high + low + close) / 3,
  labelled "session average"; with volume it is the VWAP;
* ``structure``: the 5-minute swing structure (``swing_bar_minutes``). A swing low is a completed 5-minute bar whose low
  is under both neighbours' lows (known once the next bar completes); a 1-minute close under the latest swing low turns
  the structure DOWN, a close over the latest swing high turns it UP, and it stays until the other side breaks.

``judge`` gives a card's direction (bullish / bearish) against that: AGAINST (the structure broke against the card:
NIFTY broke its 5-minute swing low for a bullish card, high for a bearish one; or the slope AND the side of the average
are both against it), WITH (slope and side of the average both agree, structure not against), MIXED (anything else, not
held) or UNKNOWN (no closed bar, or the last one older than ``max_bar_age_minutes``: fails closed, held like AGAINST).

AGAINST and UNKNOWN cards stay visible as Watch only with this reason (IdeaStore.save_ideas stores the entry card as
information only; desk_action names the reason).

T-2952 (owner decision 5 Nov 2026 16:10, no shadow mode): ``with_day`` is THE definition of "with the NIFTY day", the
T-2737 study's H4 filter (backtest/studies/t2737_owner_pattern_preregistration.json; backtest/tools/owner_pattern_study
calls this function): at the signal bar the index's move since the session open is in the trade's direction by at least
``with_day_since_open_pct`` % AND its move over the last ``WITH_DAY_LOOKBACK_MINUTES`` (from the session open when the
session is younger) is not against the trade by more than ``with_day_m60_against_max_pct`` %. ``snapshot`` gives the
inputs from bars closed by then only (real time, no look-ahead); ``judge`` stamps the verdict on every entry, and the
card readiness pass (card_readiness.annotate) holds an option card that is not with the day from Ready - verified.
Pure: no clock, no read, no config of its own (the caller passes ``settings``)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable

from ideas.ideas.series import IST, Bar
from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_root

KEY = "market_now"
SETTINGS_KEY = "market_now"
AGAINST, WITH, MIXED, UNKNOWN = "AGAINST", "WITH", "MIXED", "UNKNOWN"
UP, DOWN = "UP", "DOWN"
HELD_ALIGNMENTS = (AGAINST, UNKNOWN)
WORD = {1: "bullish", -1: "bearish"}
DEFAULT_INDEX = INDEX_SPOT_NAMES["NIFTY"]   # the spot name (T-905: kite_names is the home)
WITH_DAY_KEY = "with_day"
WITH_DAY_LOOKBACK_MINUTES = 60   # T-2737 H4 pre-registration: "its last-60-minute move" (12 five-minute bars)
WITH_DAY_SETTINGS = ("with_day_since_open_pct", "with_day_m60_against_max_pct")


def settings(params: dict | None) -> dict | None:
    """ideas.yaml ``market_now`` block, or None when it is absent / disabled (the rule then does nothing).
    A block with an unreadable number raises ValueError (the caller fails closed)."""
    block = (params or {}).get(SETTINGS_KEY)
    if not isinstance(block, dict) or not block.get("enabled"):
        return None
    out = {"index": str(block.get("index") or DEFAULT_INDEX)}
    for key in ("slope_window_minutes", "swing_bar_minutes", "max_bar_age_minutes"):
        value = float(block[key])
        if not value > 0:
            raise ValueError(f"config/ideas.yaml market_now.{key} must be > 0, got {block[key]!r}")
        out[key] = value
    for key in WITH_DAY_SETTINGS:   # T-2952: the H4 thresholds (>= 0; the pre-registration's values)
        value = float(block[key])
        if not value >= 0:
            raise ValueError(f"config/ideas.yaml market_now.{key} must be >= 0, got {block[key]!r}")
        out[key] = value
    return out


def with_day(direction: int, session_open: float, last_close: float, lookback_close: float | None,
             since_open_min_pct: float, m60_against_max_pct: float) -> dict:
    """THE "with the NIFTY day" rule (T-2737 H4, T-2952). ``direction`` +1 bullish / -1 bearish; ``session_open`` the
    index's first open of the session; ``last_close`` the close of the signal bar (the last bar closed by then);
    ``lookback_close`` the close of the last bar closed WITH_DAY_LOOKBACK_MINUTES before it, None when the session is
    younger (then the session open is the reference). -> {ok, since_open_pct, m60_pct} with both moves signed in the
    trade's direction (positive = with the trade), in %. Pure."""
    since = direction * (last_close / session_open - 1) * 100
    ref = lookback_close if lookback_close is not None else session_open
    m60 = direction * (last_close / ref - 1) * 100
    return {"ok": bool(since >= since_open_min_pct and m60 >= -m60_against_max_pct),
            "since_open_pct": round(since, 3), "m60_pct": round(m60, 3)}


def _buckets(closed: list[Bar], minutes: int) -> list[dict]:
    """Completed ``minutes`` buckets aligned on the session's first bar: {start, end, high, low}. The last bucket is
    kept only when it is complete (its end at or before the last closed bar's close)."""
    if not closed:
        return []
    first = closed[0].ts
    width = timedelta(minutes=minutes)
    out: dict[int, dict] = {}
    for bar in closed:
        index = int((bar.ts - first) / width)
        b = out.setdefault(index, {"start": first + index * width, "end": first + (index + 1) * width,
                                   "high": bar.high, "low": bar.low})
        b["high"], b["low"] = max(b["high"], bar.high), min(b["low"], bar.low)
    last_close = closed[-1].ts + timedelta(minutes=1)
    return [out[i] for i in sorted(out) if out[i]["end"] <= last_close]


def _structure(closed: list[Bar], minutes: int) -> dict:
    """The swing structure at the last closed bar: {state UP | DOWN | None, swing_low, swing_high, broke_at, level}."""
    buckets = _buckets(closed, minutes)
    # a swing is known once the bucket after it completes
    swings = []   # (known_at, kind, level, bucket start)
    for i in range(1, len(buckets) - 1):
        prev, mid, nxt = buckets[i - 1], buckets[i], buckets[i + 1]
        if mid["low"] < prev["low"] and mid["low"] < nxt["low"]:
            swings.append((nxt["end"], "LOW", mid["low"], mid["start"]))
        if mid["high"] > prev["high"] and mid["high"] > nxt["high"]:
            swings.append((nxt["end"], "HIGH", mid["high"], mid["start"]))
    swings.sort(key=lambda s: s[0])
    state, low, high, broke_at, level, k = None, None, None, None, None, 0
    for bar in closed:
        closes_at = bar.ts + timedelta(minutes=1)
        while k < len(swings) and swings[k][0] <= closes_at:
            if swings[k][1] == "LOW":
                low = swings[k]
            else:
                high = swings[k]
            k += 1
        if low is not None and bar.close < low[2] and state != DOWN:
            state, broke_at, level = DOWN, closes_at, low[2]
        elif high is not None and bar.close > high[2] and state != UP:
            state, broke_at, level = UP, closes_at, high[2]
    return {"state": state, "swing_low": low[2] if low else None, "swing_high": high[2] if high else None,
            "broke_at": broke_at.isoformat() if broke_at else None, "level": level}


def snapshot(bars: Iterable[Bar] | None, at: datetime, cfg: dict) -> dict:
    """NIFTY now at ``at`` from the session's bars closed by then. {known, as_of, last, slope_pct, window_minutes,
    average, average_basis, vs_average (+1 above / -1 below / 0), structure {...}, why (when not known)}."""
    day = at.astimezone(IST).date()
    session = sorted((b for b in bars or [] if b.session == day), key=lambda b: b.ts)
    closed = [b for b in session if b.ts + timedelta(minutes=1) <= at]
    index = cfg.get("index", DEFAULT_INDEX)
    if not closed:
        return {"known": False, "index": index, "why": f"no closed {index} bar of today by {at.astimezone(IST):%H:%M}"}
    last = closed[-1]
    age = (at - (last.ts + timedelta(minutes=1))).total_seconds() / 60
    if age > float(cfg["max_bar_age_minutes"]):
        return {"known": False, "index": index,
                "why": f"the last {index} bar closed {age:.0f} min before {at.astimezone(IST):%H:%M} "
                       f"(limit {cfg['max_bar_age_minutes']:g} min)"}
    window = float(cfg["slope_window_minutes"])
    start = last.ts + timedelta(minutes=1) - timedelta(minutes=window)
    # the close at the window's start (the last bar closed by then); a session shorter than the window: its first open
    base = next((b.close for b in reversed(closed) if b.ts + timedelta(minutes=1) <= start), closed[0].open)
    slope = (last.close / base - 1) * 100 if base > 0 else 0.0
    volume = sum(max(b.volume, 0) for b in closed)
    typical = [((b.high + b.low + b.close) / 3, max(b.volume, 0)) for b in closed]
    if volume > 0:
        average, basis = sum(p * v for p, v in typical) / volume, "VWAP"
    else:
        average, basis = sum(p for p, _ in typical) / len(typical), "session average"
    vs = 1 if last.close > average else -1 if last.close < average else 0
    span = min(window, (last.ts + timedelta(minutes=1) - closed[0].ts).total_seconds() / 60)
    # T-2952 (H4): the session open and the close WITH_DAY_LOOKBACK_MINUTES before the last close (None: younger session)
    day_start = last.ts + timedelta(minutes=1) - timedelta(minutes=WITH_DAY_LOOKBACK_MINUTES)
    lookback = next((b.close for b in reversed(closed) if b.ts + timedelta(minutes=1) <= day_start), None)
    return {"known": True, "index": index, "as_of": (last.ts + timedelta(minutes=1)).isoformat(),
            "last": round(last.close, 2), "slope_pct": round(slope, 3), "window_minutes": round(span),
            "average": round(average, 2), "average_basis": basis, "vs_average": vs,
            "session_open": round(closed[0].open, 2), "lookback_close": None if lookback is None else round(lookback, 2),
            "structure": _structure(closed, int(cfg["swing_bar_minutes"]))}


def _hhmm(iso: str | None) -> str:
    from ideas.clock import ist_hhmm   # the one HH:MM IST formatter (T-1530)
    try:
        return ist_hhmm(datetime.fromisoformat(str(iso))) or "?"
    except (TypeError, ValueError):
        return "?"


def judge(snap: dict, direction: int | None, cfg: dict | None = None) -> dict:
    """{alignment, held, label, snapshot, with_day} for a card of ``direction`` (+1 bullish / -1 bearish; None =
    unknown). ``with_day`` (T-2952): day_verdict with ``cfg``'s H4 thresholds (no cfg: unknown)."""
    return {**_alignment(snap, direction), WITH_DAY_KEY: day_verdict(snap, direction, cfg)}


WITH_DAY_LABEL = "With the NIFTY day"


def day_fact(ok: bool | None, detail: str, **figures) -> dict:
    """{ok, answer yes | no | unknown, detail, text "With the NIFTY day: no (detail)", **figures}: the one wording."""
    answer = "yes" if ok is True else "no" if ok is False else "unknown"
    return {**figures, "ok": ok, "answer": answer, "detail": detail, "text": f"{WITH_DAY_LABEL}: {answer} ({detail})"}


def day_verdict(snap: dict, direction: int | None, cfg: dict | None) -> dict:
    """T-2952: day_fact of the card's "With the NIFTY day" check, by ``with_day`` on the snapshot's bars closed by then
    (ok None = unknown: fails closed; since_open_pct / m60_pct signed with the card)."""
    if cfg is None or any(k not in cfg for k in WITH_DAY_SETTINGS):
        return day_fact(None, "the rule's settings could not be read")
    if direction not in WORD:
        return day_fact(None, "this card's direction could not be read")
    if not snap.get("known") or not snap.get("session_open") or snap.get("last") is None:
        return day_fact(None, str(snap.get("why") or "no NIFTY bar closed by this card's bar"))
    lo, hi = cfg["with_day_since_open_pct"], cfg["with_day_m60_against_max_pct"]
    v = with_day(direction, float(snap["session_open"]), float(snap["last"]), snap.get("lookback_close"), lo, hi)
    idx = index_root(snap.get("index")) or snap.get("index") or "NIFTY"
    raw_since, raw_m60 = direction * v["since_open_pct"], direction * v["m60_pct"]
    span = (f"the last {WITH_DAY_LOOKBACK_MINUTES} min" if snap.get("lookback_close") is not None
            else "the open (session under an hour old)")
    moves = f"{idx} {raw_since:+.2f}% since the open, {raw_m60:+.2f}% over {span}"
    figures = {"since_open_pct": v["since_open_pct"], "m60_pct": v["m60_pct"]}
    if v["ok"]:
        return day_fact(True, moves, **figures)
    way, back = ("up", "down") if direction > 0 else ("down", "up")
    return day_fact(False, f"{moves}; a {WORD[direction]} card needs it {way} at least {lo:g}% since the open and not "
                           f"{back} more than {hi:g}% over the last {WITH_DAY_LOOKBACK_MINUTES} min", **figures)


def _alignment(snap: dict, direction: int | None) -> dict:
    """{alignment, held, label, snapshot} for a card of ``direction`` (+1 bullish / -1 bearish; None = unknown)."""
    if direction not in WORD:
        return {"alignment": UNKNOWN, "held": True, "snapshot": snap,
                "label": "Market direction now unknown: this card's direction could not be read."}
    word = WORD[direction]
    if not snap.get("known"):
        return {"alignment": UNKNOWN, "held": True, "snapshot": snap,
                "label": f"Market direction now unknown ({snap.get('why')}); a {word} card is not ready."}
    idx, st = index_root(snap["index"]) or snap["index"], snap["structure"]
    slope, vs = snap["slope_pct"], snap["vs_average"]
    slope_dir = 1 if slope > 0 else -1 if slope < 0 else 0
    side_text = f"{'above' if vs > 0 else 'below' if vs < 0 else 'at'} its {snap['average_basis']} {snap['average']:,.2f}"
    trend_text = f"{idx} {slope:+.2f}% over the last {snap['window_minutes']} min, {side_text}"
    against_break = (st["state"] == DOWN and direction > 0) or (st["state"] == UP and direction < 0)
    if against_break:
        swing = "low" if st["state"] == DOWN else "high"
        label = (f"Against the market now: {idx} broke its 5-min swing {swing} {st['level']:,.2f} at "
                 f"{_hhmm(st['broke_at'])} (now {snap['last']:,.2f}); {trend_text}; this card is {word}.")
        return {"alignment": AGAINST, "held": True, "snapshot": snap, "label": label}
    if slope_dir == -direction and vs == -direction:
        return {"alignment": AGAINST, "held": True, "snapshot": snap,
                "label": f"Against the market now: {trend_text}; this card is {word}."}
    if slope_dir == direction and vs == direction:
        return {"alignment": WITH, "held": False, "snapshot": snap,
                "label": f"With the market now: {trend_text}."}
    return {"alignment": MIXED, "held": False, "snapshot": snap,
            "label": f"Market mixed now: {trend_text}."}


def stamp(ideas: Iterable, known: set[str], bars: list[Bar] | None, cfg: dict | None,
          unreadable: str | None = None) -> int:
    """Put the market-now fact on every NEW entry event (IDEA / ACTIVATED / NEW_IDEA not in ``known``) of ``ideas``:
    ``event.detail[KEY]`` = judge(snapshot at the event's bar close). ``cfg`` None (rule off): nothing is stamped.
    ``unreadable`` (the config could not be read): every new entry is UNKNOWN (fails closed). Returns events stamped."""
    from ideas.ideas.direction_arbiter import direction
    from ideas.ideas.entries import IDEA_ENTRY_EVENTS
    if cfg is None and unreadable is None:
        return 0
    n = 0
    for idea in ideas:
        for event in idea.events:
            if event.type not in IDEA_ENTRY_EVENTS or event.event_id in known:
                continue
            snap = ({"known": False, "index": DEFAULT_INDEX, "why": unreadable} if unreadable is not None
                    else snapshot(bars, event.at, cfg))
            event.detail[KEY] = judge(snap, direction(idea.kind, idea.side, idea.contract), cfg)
            n += 1
    return n


def book_count(rows: Iterable[tuple]) -> dict:
    """T-2689: today's book by direction from (kind, side, contract[, with_day]) of each triggered idea: {bullish,
    bearish, text} ("today: 99 bullish / 5 bearish"). Ideas whose direction cannot be read are counted apart ("1
    unknown"). T-2952: ``with_day`` is the stamped "With the NIFTY day" check of the idea's entry (True / False / None
    unknown, the same fact the card reads); the option ideas are counted by it ("options with the NIFTY day: 2 of 7")."""
    from ideas.ideas.direction_arbiter import direction
    up = down = unknown = options = with_it = 0
    for row in rows:
        kind, side, contract = row[:3]
        d = direction(kind, side, contract)
        if d == 1:
            up += 1
        elif d == -1:
            down += 1
        else:
            unknown += 1
        if str(kind or "").upper() == "OPTION":
            options += 1
            with_it += 1 if len(row) > 3 and row[3] is True else 0
    text = f"today: {up} bullish / {down} bearish" + (f" / {unknown} unknown" if unknown else "")
    if options:
        text += f" · options with the NIFTY day: {with_it} of {options}"
    return {"bullish": up, "bearish": down, "unknown": unknown, "options": options, "options_with_day": with_it,
            "text": text}
