"""What the options alert lane should have fired on a recorded day, worked out from the recorded minute tape alone
(owner 8 Nov 2026: the replay's EXPECTED column), independently of the lane's own code and bar reads:

* the evening list's option rows (a CE above its level, a PE below, the sides the pick names) and the index roots of
  ``option_lane.index_roots`` on the previous session's recorded high and low (both sides; a pick on the same root and
  side keeps the list's level): the FIRST ``option_lane.pick_candle_minutes`` candle, counted from the session's real open
  (shared.session: a Muhurat 14:20 open gives 14:20, 14:25, ...), whose close is beyond the level, kept when that candle
  closed inside the entry window (the first candle's close .. ``min_minutes_left`` before the F&O close);
* the live My strategies: their research evaluator (my_strategies.scan over shared.contracts.setup_evaluator) at every minute close
  of the recorded day, each signal kept when its candle closed inside its own entry window.

The candles here are bucketed by this module itself (not the lane's resampler); the levels come from the recorded day
bars (else the previous session's recorded minutes). SIMULATED / replay input only; no Kite, no order.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import shared.session
from shared.session import IST

ONE_MINUTE = timedelta(minutes=1)
WATCHLIST, INDEX, MY_STRATEGY = "watchlist", "index", "my_strategy"
INDEX_FAMILY = {"CE": "STAGED_BREAKOUT", "PE": "STAGED_BREAKDOWN"}


@dataclass(frozen=True)
class Window:
    opened: datetime
    first_close: datetime
    last_close: datetime
    fo_close: datetime


def lane_settings(params: dict) -> dict:
    """The three numbers this module reads from config/ideas.yaml ``option_lane`` (KeyError: not configured)."""
    block = params["option_lane"]
    return {"minutes": int(block["pick_candle_minutes"]), "min_minutes_left": float(block["min_minutes_left"]),
            "index_roots": tuple(str(r).upper() for r in block["index_roots"])}


def window(day: date, minutes: int, min_left: float, schedule=None) -> Window | None:
    """The lane's entry window on ``day`` from the session owner; None when the day is not a verified session."""
    sched = schedule or shared.session.load()
    opened = shared.session.session_open_at(day, "CM_CAS", sched)
    close_t = sched.close_time(day, "FO")
    if opened is None or close_t is None:
        return None
    fo_close = sched.at(day, close_t)
    first, last = opened + timedelta(minutes=minutes), fo_close - timedelta(minutes=min_left)
    return Window(opened, first, last, fo_close) if first <= last else None


def candles(minute_bars: list, opened: datetime, minutes: int) -> list[tuple[datetime, float]]:
    """(close time, close) of every ``minutes`` candle of the session's 1-minute bars (``open_time``, ``close``), on the
    grid from ``opened``; the recorded day is final, so every candle with a minute in it is closed. A bucket's close is
    its last held minute's close."""
    step = timedelta(minutes=minutes)
    buckets: dict[int, tuple[datetime, float]] = {}
    for bar in sorted((b for b in minute_bars if b.open_time >= opened), key=lambda b: b.open_time):
        n = int((bar.open_time - opened) // step)
        buckets[n] = (opened + (n + 1) * step, float(bar.close))
    return [buckets[n] for n in sorted(buckets)]


def first_crossing(minute_bars: list, level: float, side: str, win: Window, minutes: int) -> tuple | None:
    """(candle close time, close) of the first candle closed beyond ``level`` (CE above, PE below) when it closed inside
    the window; None when none did, or the first one closed outside it (the lane never fires a later one)."""
    sign = 1 if side == "CE" else -1
    for close_at, close in candles(minute_bars, win.opened, minutes):
        if sign * (close - level) > 0:
            return (close_at, close) if win.first_close <= close_at <= win.last_close else None
    return None


def previous_high_low(recorded, name: str, session: date, stored: list | None = None) -> tuple[float, float] | None:
    """The previous session's (high, low): its stored day candle (what live read), else its recorded day bar, else its
    recorded 1-minute bars."""
    from ideas.candles import parse_zerodha_candles
    prev = shared.session.previous_session(session)
    held = next(((h, low) for d, h, low, _ in stored or [] if d == prev), None)
    if held is not None:
        return held
    far = datetime.max.replace(tzinfo=IST)
    for c in parse_zerodha_candles(recorded.day(name), "day", 1440, now=far):
        if c.open_time.astimezone(IST).date() == prev:
            return float(c.high), float(c.low)
    minute = [c for c in recorded.minute(name) if c.open_time.astimezone(IST).date() == prev]
    return (max(float(c.high) for c in minute), min(float(c.low) for c in minute)) if minute else None


class Spots:
    """An option root -> the recorded name of its underlying: an index root its spot (config/instruments.yaml via
    ideas.ideas.index_targets, named by the day's catalogue), any other root itself."""

    def __init__(self, names_by_token: dict[int, str]) -> None:
        self.names, self._memo = names_by_token, {}

    def __call__(self, root: str) -> str:
        if root not in self._memo:
            from ideas.ideas.index_targets import index_targets
            targets, _ = index_targets({"index_targets": [root]})
            self._memo[root] = next((self.names.get(t.token) for t in targets if t.root == root and
                                     self.names.get(t.token)), root)
        return self._memo[root]


class StoredDays:
    """The day candles of closed sessions the run's store holds (idea_daily_bars of the sandbox copy, which the rewind cut
    to the sessions before the day): the same day candles the live lane and My strategies read at the open (the
    morning's daily refresh), keyed by an index root's day-candle key (ideas.ideas.index_targets)."""

    def __init__(self, db=None) -> None:
        self.db, self._memo = db, {}

    def of(self, root: str, session: date) -> list[tuple[date, float, float, float]]:
        """[(session, high, low, close)] of the closed sessions before ``session``, oldest first; [] when none."""
        if self.db is None:
            return []
        if root not in self._memo:
            from backtest.sandbox.run_day import _repository
            from ideas.ideas.index_targets import index_targets
            keys = [t.daily_key for t in index_targets({"index_targets": [root]})[0] if t.root == root]
            rows = []
            if keys:
                with _repository(self.db).connect() as conn:
                    rows = [(date.fromisoformat(r["session"]), float(r["high"]), float(r["low"]), float(r["close"]))
                            for r in conn.execute("SELECT session, high, low, close FROM idea_daily_bars WHERE symbol=?"
                                                  " ORDER BY session", (keys[0],))]
            self._memo[root] = rows
        return [r for r in self._memo[root] if r[0] < session]


def list_rows(body: dict | None, session: date) -> list[dict]:
    """The option rows of the evening list built for ``session`` (another session's list gives none)."""
    from ideas import tomorrow_watchlist_result as result
    from ideas.tomorrow_watchlist_read import KEY_TO_ROOT
    if not isinstance(body, dict) or body.get("target_session") != session.isoformat():
        return []
    out = []
    for pick in body.get("picks") or []:
        if not isinstance(pick, dict):
            continue
        root = KEY_TO_ROOT.get(str(pick.get("daily_key") or "")) or str(pick.get("symbol") or "").upper()
        types = [t for t in pick.get("types") or [] if isinstance(t, dict) and t.get("level") is not None
                 and str(t.get("kind")) == "OPTION"]
        for way in result.ways(pick):
            chosen = next((t for t in types if result.direction(t) == way), None)
            if chosen is not None and root:
                out.append({"source": WATCHLIST, "root": root, "side": "CE" if way == "up" else "PE",
                            "family": str(chosen.get("family")), "level": float(chosen["level"])})
    return out


def level_rows(recorded, session: date, body: dict | None, roots: tuple[str, ...], spot,
               stored: StoredDays | None = None) -> tuple[list[dict], list[str]]:
    """The list's rows, then each index root's two rows the list does not already hold; and the notes."""
    rows, notes = list_rows(body, session), []
    have = {(r["root"], r["side"]) for r in rows}
    for root in roots:
        levels = previous_high_low(recorded, spot(root), session, (stored or StoredDays()).of(root, session))
        if levels is None:
            notes.append(f"{root}: no recorded bars of the previous session")
            continue
        for side, level in (("CE", levels[0]), ("PE", levels[1])):
            if (root, side) not in have:
                rows.append({"source": INDEX, "root": root, "side": side, "family": INDEX_FAMILY[side], "level": level})
    return rows, notes


def level_triggers(recorded, session: date, rows: list[dict], win: Window, minutes: int, spot) -> list[dict]:
    """Every level row with its first crossing (``bar_close_at`` None and ``why`` when none or no bars)."""
    out = []
    for row in rows:
        name = spot(row["root"])
        today = [c for c in recorded.minute(name) if c.open_time.astimezone(IST).date() == session]
        if not today:
            out.append({**row, "bar_close_at": None, "why": f"no recorded 1-minute bars of {name}"})
            continue
        hit = first_crossing(today, row["level"], row["side"], win, minutes)
        out.append({**row, "bar_close_at": hit[0] if hit else None, "spot": hit[1] if hit else None,
                    "why": None if hit else "no candle closed beyond the level inside the window"})
    return out


def _bars(candles_1m: list):
    from shared.contracts.bar import Bar
    return [Bar(c.open_time, float(c.open), float(c.high), float(c.low), float(c.close), float(c.volume or 0))
            for c in candles_1m]


def _fifteen(bars: list, session: date) -> list:
    """Earlier sessions' 15-minute bars from their recorded minutes (each session on its own grid from its open)."""
    from shared.contracts.bar import Bar
    out, by_day = [], {}
    for b in bars:
        if b.session < session:
            by_day.setdefault(b.session, []).append(b)
    for day, rows in sorted(by_day.items()):
        opened = shared.session.fetch_start(day)
        buckets: dict[int, list] = {}
        for b in rows:
            if b.ts >= opened:
                buckets.setdefault(int((b.ts - opened) // timedelta(minutes=15)), []).append(b)
        for n in sorted(buckets):
            part = buckets[n]
            out.append(Bar(opened + n * timedelta(minutes=15), part[0].open, max(x.high for x in part),
                           min(x.low for x in part), part[-1].close, sum(x.volume for x in part)))
    return out


def mine_triggers(recorded, catalogue_rows: list[dict], session: date, win: Window, params: dict, spot,
                  settings=None, stored: StoredDays | None = None) -> tuple[list[dict], list[str]]:
    """The live My strategies' signals on the recorded tape, each kept inside its own entry window."""
    from ideas.ideas import my_strategies
    settings = settings if settings is not None else my_strategies.load()
    live = settings.live()
    if not live:
        return [], ["no live My strategy"]
    roots = [r for r in settings.index_roots]
    symbols = [(root, spot(root), True) for root in roots]
    underlyings = sorted({str(r.get("name") or "").upper() for r in catalogue_rows} - {""} - set(roots))
    if any(s.universe not in ("index", "other_index", "NIFTY", "BANKNIFTY") for s in live):
        listed = None if any(s.watchlist is None for s in live) else frozenset().union(*(s.watchlist for s in live))
        symbols += [(s, s, False) for s in underlyings if listed is None or s in listed]
    expiries: dict[str, list[str]] = {}
    for r in catalogue_rows:
        if r.get("expiry") and str(r["expiry"])[:10] >= session.isoformat():
            expiries.setdefault(str(r.get("name") or "").upper(), []).append(str(r["expiry"])[:10])
    series, notes = {}, []
    warm_from = shared.session.fetch_start(session - timedelta(days=settings.warm_days))   # as live warms them
    for root, name, is_index in symbols:
        bars = [b for b in _bars(recorded.minute(name)) if b.ts >= warm_from]
        if not any(b.session == session for b in bars):
            if is_index:
                notes.append(f"{root}: no recorded 1-minute bars today")
            continue
        full = my_strategies.series_of(_fifteen(bars, session), [b for b in bars if b.session == session], session)
        # the stored day candles of closed sessions (live: the indexes only, the morning's daily refresh); else the
        # recorded day bars
        days = [(d, close) for d, _, _, close in (stored or StoredDays()).of(root, session)] or \
            [(c.open_time.astimezone(IST).date(), float(c.close)) for c in _day_candles(recorded, name)
             if c.open_time.astimezone(IST).date() < session] if is_index else []
        listed = sorted(expiries.get(root) or [])
        series[root] = (is_index, full, [b.ts for b in full], listed[0] if listed else None, days or None)
    windows = {s.family: my_strategies.entry_window(settings, params, session, s) for s in live}
    seen: dict = {}
    said: set[str] = set()
    out = []
    at = win.opened + ONE_MINUTE
    while at <= win.fo_close:
        if my_strategies.due(settings, at):
            rows = [my_strategies.Row(root, is_index, full[:bisect.bisect_right(ts, at - ONE_MINUTE)], expiry, None, days)
                    for root, (is_index, full, ts, expiry, days) in series.items()]
            nifty_row = series.get("NIFTY")
            nifty = [b for b in nifty_row[1] if b.session == session and b.ts + ONE_MINUTE <= at] if nifty_row else None
            signals, _ = my_strategies.scan(settings, rows, nifty or None, at, seen)
            for s in signals:
                if s["signal_id"] in said:
                    continue   # one signal per cross and session (a running trend says it once a day)
                said.add(s["signal_id"])
                bar = s["trigger_bar"]
                close_at = datetime.fromisoformat(bar["ts_open"]) + timedelta(minutes=int(str(bar["tf"]).rstrip("m")))
                span = windows.get(s["family"])
                if span is not None and span[0] < close_at <= span[1]:
                    out.append({"source": MY_STRATEGY, "root": s["symbol"], "side": s["side"], "family": s["family"],
                                "level": None, "bar_close_at": close_at, "spot": s["trigger_close"], "why": None})
        at += ONE_MINUTE
    return out, notes


def _day_candles(recorded, name: str) -> list:
    from ideas.candles import parse_zerodha_candles
    far = datetime.max.replace(tzinfo=IST)
    return list(parse_zerodha_candles(recorded.day(name), "day", 1440, now=far))
