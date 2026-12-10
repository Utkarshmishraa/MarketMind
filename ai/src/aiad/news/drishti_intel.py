"""T-4119: the News page's Drishti view, every Drishti measure in one place, from stored data only (0 credits a view).

Over the stored news items a Drishti read brought (``provenance.feed_ids`` holds aiad.news.drishti.SOURCE_ID) published
in the last ``days`` days:
- the count and share of the provider's positive / negative / neutral labels, overall and per company;
- for each item linked to a traded company, the company's next-session and next-3-session return minus the
  equal-weight return of the traded universe (abnormal return) over the same sessions;
- by label: n, mean, median, hit rate (share of abnormal returns in the label's direction), and a seeded placebo (the
  same companies on random other sessions of the window, so a "positive" mean is compared with chance);
- an OLS of the abnormal return on the label score (+1 positive, 0 neutral, -1 negative): slope, t, R-squared, n;
- a per-company table, the newest 100 items with every company each names, and freshness (newest item, last check).

Session alignment (the session owner, ``shared.session``): an item counts on the session it first trades into: the
same day when it was published on a trading day before the equity close (CM_CAS continuous end), else the next
session (an item after the close, on a weekend or a holiday). The return base is the close of the session before it;
the next-session return ends at that session's close, the next-3-session return two sessions later. A day the schedule
cannot verify fails closed: the row says the session is not verified, never a guessed day.

Prices: market-data's recorded day closes (GET /api/market/recorded?interval=day, T-3109: held day pieces only, NO Kite
call), read with AI_MARKET_DATA_URL, the one name of the traded universe (aiad.news.universe). A row whose prices are not
recorded yet, or whose sessions have not closed yet, says so. The provider label is context, not a signal.
"""
from __future__ import annotations

import json
import logging
import os
import random
import sqlite3
import statistics
import threading
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone

from aiad.news import drishti, universe

log = logging.getLogger(__name__)   # routed through shared logging by the service setup

SCHEMA = "aiad.news.drishti_intel.v1"
LABEL = "Provider label, context not a signal"
SCORE = {"positive": 1, "neutral": 0, "negative": -1}
SENTIMENTS = ("positive", "negative", "neutral")
HORIZONS = (1, 3)               # next session, next 3 sessions
MIN_SAMPLE = 30                 # fewer scored items than this: the view says the sample is too small to judge
MIN_SESSIONS = 20               # UNCALIBRATED house rule: fewer distinct sessions than this: an "early read", never a
                                # measured edge (the stories of one session share one market move)
Z95 = 1.96                      # the normal 95 % interval
NOT_RECORDED = "Not recorded"   # a stored story that carries no provider category (stored before the category was kept)
MIN_UNIVERSE = 5                # fewer universe names with both closes: no universe return for that span
NEWEST = 100
PLACEBO_SEED = 4119
SEGMENT = "CM_CAS"              # equity cash with derivatives: the traded universe's close
_IST = timezone(timedelta(hours=5, minutes=30), "IST")
URL_ENV = universe.URL_ENV    # the one name of market-data's address (compose sets it)


# ---- the session owner ----------------------------------------------------------------------------------------------

class CalendarUnavailable(RuntimeError):
    """shared.session is not on this process's path (the ai image without core's session owner)."""


@dataclass
class SessionCalendar:
    """The few questions this view asks, answered by shared.session (one schedule per view)."""
    module: object
    schedule: object

    @classmethod
    def load(cls) -> "SessionCalendar":
        try:
            from shared import session
        except ImportError as exc:
            raise CalendarUnavailable("the trading calendar (shared.session) is not available to the AI service") from exc
        return cls(session, session.load())

    def event_session(self, at: datetime) -> date | None:
        """The session an item published at ``at`` first trades into; None when a day on the way is not verified."""
        s, sched = self.module, self.schedule
        ist = at.astimezone(_IST) if at.tzinfo else at.replace(tzinfo=_IST)
        day, t = ist.date(), ist.time().replace(tzinfo=None)
        state = sched.day_state(day)
        if state == s.OPEN:
            close = sched.close_time(day, SEGMENT)
            if close is None:
                return None
            if t < close:
                return day
        elif state not in (s.WEEKEND, s.HOLIDAY):
            return None
        nxt = s.next_session(day, schedule=sched)
        return nxt if sched.is_trading_day(nxt) else None

    def previous(self, day: date) -> date:
        return self.module.previous_session(day, schedule=self.schedule)

    def later(self, day: date, sessions: int) -> date:
        for _ in range(sessions):
            day = self.module.next_session(day, schedule=self.schedule)
        return day

    def open_session(self, now: datetime) -> date | None:
        """The session whose close is not final yet at ``now`` (today before the close, else the next one)."""
        return self.event_session(now)


# ---- statistics on fixed numbers ------------------------------------------------------------------------------------

def summary(values: list[float], direction: int | None) -> dict:
    """n, mean, median and the hit rate: the share of values in ``direction`` (+1 up, -1 down; None: no direction)."""
    n = len(values)
    if not n:
        return {"n": 0, "mean": None, "median": None, "hit_rate": None, "up_share": None}
    hits = None if not direction else sum(1 for v in values if v * direction > 0) / n
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if n > 1 else None
    half = Z95 * sd / n ** 0.5 if sd is not None else None
    return {"n": n, "mean": mean, "median": statistics.median(values), "hit_rate": hits,
            "up_share": sum(1 for v in values if v > 0) / n, "sd": sd,
            "ci95": [mean - half, mean + half] if half is not None else None,
            "hit_ci95": wilson(round(hits * n), n) if hits is not None else None}


def wilson(hits: int, n: int) -> list[float] | None:
    """The Wilson 95 % interval of a share (hits of n); None for n = 0."""
    if n <= 0:
        return None
    p = hits / n
    centre = (p + Z95 ** 2 / (2 * n)) / (1 + Z95 ** 2 / n)
    half = Z95 * ((p * (1 - p) / n + Z95 ** 2 / (4 * n ** 2)) ** 0.5) / (1 + Z95 ** 2 / n)
    return [max(0.0, centre - half), min(1.0, centre + half)]


EDGE, NO_EDGE, EARLY, TOO_FEW = "EDGE", "NO_EDGE", "EARLY", "TOO_FEW"
VERDICT_WORDS = {EDGE: "measured edge", NO_EDGE: "no measured edge", EARLY: "too early to judge",
                 TOO_FEW: "too few to judge"}


def verdict(row: dict | None, direction: int, sessions: int) -> dict:
    """The honest word for one measured row ({n, mean, ci95, hit_rate, hit_ci95, placebo}) of a label that points
    ``direction`` (+1 up, -1 down): TOO_FEW (under MIN_SAMPLE scored), EARLY (under MIN_SESSIONS distinct sessions: one
    session's stories share one market move, so n overstates the evidence), EDGE (the mean's 95 % interval lies on the
    label's side of zero AND the hit rate's lower bound is above the placebo's hit rate), else NO_EDGE. Never a signal:
    the word says what the record shows so far."""
    n = int((row or {}).get("n") or 0)
    out = {"state": TOO_FEW, "n": n, "sessions": sessions, "mean": (row or {}).get("mean"),
           "hit_rate": (row or {}).get("hit_rate"), "ci95": (row or {}).get("ci95"),
           "hit_ci95": (row or {}).get("hit_ci95"),
           "placebo_hit_rate": ((row or {}).get("placebo") or {}).get("hit_rate")}
    if n >= MIN_SAMPLE and sessions < MIN_SESSIONS:
        out["state"] = EARLY
    elif n >= MIN_SAMPLE:
        ci, hit_lo = out["ci95"], (out["hit_ci95"] or [None])[0]
        placebo = out["placebo_hit_rate"]
        on_side = ci is not None and (ci[0] > 0 if direction > 0 else ci[1] < 0)
        beats = hit_lo is not None and (placebo is None or hit_lo > placebo)
        out["state"] = EDGE if on_side and beats else NO_EDGE
    out["word"] = VERDICT_WORDS[out["state"]]
    return out


def ols(xs: list[float], ys: list[float]) -> dict:
    """y = a + b x by least squares: slope b, its t (b / standard error), R-squared and n. None where undefined (fewer
    than 3 points, or every x the same)."""
    n = len(xs)
    out = {"n": n, "slope": None, "intercept": None, "t": None, "r2": None}
    if n < 3:
        return out
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return out
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    syy = sum((y - my) ** 2 for y in ys)
    b = sxy / sxx
    a = my - b * mx
    sse = sum((y - a - b * x) ** 2 for x, y in zip(xs, ys))
    out.update(slope=b, intercept=a, r2=(1 - sse / syy) if syy else None)
    se = (sse / (n - 2) / sxx) ** 0.5
    out["t"] = b / se if se else None
    return out


# ---- the stored Drishti items ---------------------------------------------------------------------------------------

def _parse(value) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def items(conn: sqlite3.Connection, since: datetime) -> list[dict]:
    """The stored stories a Drishti read brought, published since ``since`` (newest first): the provider's label, the
    companies it linked (``companies``, the traded ones) and every other company it named (``mentions``)."""
    out = []
    rows = conn.execute("SELECT dedup_key, published_at, ingested_at, payload_json FROM news_items "
                        "WHERE payload_json LIKE ?", (f"%{drishti.SOURCE_ID}%",)).fetchall()
    for key, published, ingested, payload in rows:
        try:
            story = json.loads(payload)
        except ValueError:
            continue
        if drishti.SOURCE_ID not in ((story.get("provenance") or {}).get("feed_ids") or []):
            continue
        at = _parse(published or story.get("published_at")) or _parse(ingested)
        if at is None or at < since:
            continue
        linked = [e["symbol"] for e in story.get("symbol_evidence") or []
                  if isinstance(e, dict) and e.get("where") == "provider" and e.get("symbol")]
        label = str(story.get("provider_sentiment") or "").lower()
        out.append({"key": key, "title": story.get("title") or "", "url": story.get("url"),
                    "publisher": story.get("publisher") or "", "published_at": at.isoformat(),
                    "first_seen_at": ingested, "sentiment": label if label in SCORE else None,
                    "category": story.get("provider_category") or None,
                    "companies": list(dict.fromkeys(linked)),
                    "mentions": [m for m in dict.fromkeys(story.get("mentions") or []) if m not in linked]})
    out.sort(key=lambda i: i["published_at"], reverse=True)
    return out


def freshness(conn: sqlite3.Connection, found: list[dict]) -> dict:
    """The newest item, when it was first seen, and the last Drishti news check (its run time and group results)."""
    drishti.ensure(conn)
    last = conn.execute("SELECT MAX(run_at) FROM news_drishti_checks").fetchone()[0]
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM news_drishti_checks WHERE run_at = ? GROUP BY status",
                               (last,)).fetchall()) if last else {}
    seen = max((i["first_seen_at"] for i in found if i["first_seen_at"]), default=None)
    return {"newest_item_at": found[0]["published_at"] if found else None, "newest_first_seen_at": seen,
            "last_checked_at": last, "last_check": counts, "live_switch_on": drishti.enabled()}


# ---- recorded prices ------------------------------------------------------------------------------------------------

Closes = dict[str, dict[date, float]]
PriceRead = Callable[[list[str], date, date], tuple[Closes, str | None]]
_CACHE: dict[tuple[str, date, date], tuple[float, dict[date, float]]] = {}
_LOCK = threading.Lock()
CACHE_SECONDS = 600.0


def _day_closes(body: dict) -> dict[date, float]:
    out = {}
    for bar in ((body.get("bars") or {}).get("day") or []):
        try:
            out[date.fromisoformat(str(bar[0])[:10])] = float(bar[4])
        except (TypeError, ValueError, IndexError):
            continue
    return out


def recorded_closes(symbols: list[str], start: date, end: date) -> tuple[Closes, str | None]:
    """Day closes of ``symbols`` in [start, end] as market-data has already recorded them (no Kite call); (closes,
    problem): problem is a plain line when market-data could not be asked at all. Cached for 10 minutes per name."""
    base = os.environ.get(URL_ENV, "").strip().rstrip("/")
    if not base:
        return {}, "market-data's address is not set for the AI service, so no recorded prices were read"
    span = {"from": f"{start.isoformat()} 00:00:00", "to": f"{end.isoformat()} 23:59:59", "interval": "day"}
    now = _time.monotonic()

    def one(symbol: str) -> tuple[str, dict[date, float] | None]:
        key = (symbol, start, end)
        with _LOCK:
            hit = _CACHE.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return symbol, hit[1]
        url = f"{base}/api/market/recorded?{urllib.parse.urlencode({'symbol': symbol, **span})}"
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 - the configured private market-data URL
                closes = _day_closes(json.loads(resp.read()))
        except (urllib.error.URLError, OSError, ValueError):
            return symbol, None
        with _LOCK:
            _CACHE[key] = (now, closes)
        return symbol, closes

    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="drishti-intel-prices") as pool:
        got = list(pool.map(one, symbols))
    failed = [s for s, c in got if c is None]
    out = {s: c for s, c in got if c}
    problem = None
    if failed and len(failed) == len(symbols):
        problem = "market-data did not answer the recorded price reads"
    if failed:
        log.info("drishti_intel_prices names=%s failed=%s", len(symbols), len(failed))
    return out, problem


# ---- returns --------------------------------------------------------------------------------------------------------

def _ret(closes: dict[date, float], base: date, end: date) -> float | None:
    a, b = closes.get(base), closes.get(end)
    return b / a - 1 if a and b else None


def universe_return(prices: Closes, universe: Iterable[str], base: date, end: date) -> float | None:
    """The equal-weight return of the universe names with both closes (None under MIN_UNIVERSE names)."""
    rets = [r for r in (_ret(prices.get(s) or {}, base, end) for s in universe) if r is not None]
    return statistics.fmean(rets) if len(rets) >= MIN_UNIVERSE else None


def abnormal(symbol: str, session: date, horizon: int, prices: Closes, universe: list[str], cal: SessionCalendar,
             open_session: date | None) -> dict:
    """One company's abnormal return from the close before ``session`` to the close ``horizon`` sessions on:
    {value, state, reason}; state OK, PENDING (that close is not final yet) or NO_PRICE (not recorded)."""
    base, end = cal.previous(session), cal.later(session, horizon - 1)
    if open_session is None or end >= open_session:
        return {"value": None, "state": "PENDING", "reason": f"prices not available yet: the session of "
                f"{end.isoformat()} has not closed"}
    own = _ret(prices.get(symbol) or {}, base, end)
    if own is None:
        return {"value": None, "state": "NO_PRICE", "reason": f"no recorded close for {symbol} on "
                f"{base.isoformat()} or {end.isoformat()} yet"}
    market = universe_return(prices, universe, base, end)
    if market is None:
        return {"value": None, "state": "NO_PRICE", "reason": "too few universe prices recorded for "
                f"{base.isoformat()} to {end.isoformat()}"}
    return {"value": own - market, "state": "OK", "reason": None}


def placebo(observations: list[dict], sessions: list[date], horizon: int, prices: Closes, universe: list[str],
            cal: SessionCalendar, open_session: date | None, seed: int = PLACEBO_SEED) -> dict[str, list[float]]:
    """The same companies on random other sessions of the window (seeded: the same inputs give the same draw), per
    label. Each observation draws once from the sessions other than its own; a draw without prices is left out."""
    rng = random.Random(seed)
    out: dict[str, list[float]] = {s: [] for s in SENTIMENTS}
    for obs in sorted(observations, key=lambda o: (o["session"], o["symbol"], o["key"])):
        others = [d for d in sessions if d != obs["session"]]
        if not others:
            continue
        draw = others[rng.randrange(len(others))]
        got = abnormal(obs["symbol"], draw, horizon, prices, universe, cal, open_session)
        if got["value"] is not None:
            out[obs["sentiment"]].append(got["value"])
    return out


def _share(counts: dict[str, int]) -> dict:
    total = sum(counts.values())
    return {"total": total, "counts": counts,
            "share": {s: (counts[s] / total if total else None) for s in SENTIMENTS}}


def by_category(found: list[dict], observations: list[dict]) -> list[dict]:
    """T-4119 Research table: for each provider category, the stories (and their label counts) and, over the labelled
    stories linked to a traded company, the SIGNED abnormal return (the return times the label's direction: above zero
    = the label was right) next session and over 3 sessions, with the same verdict word as the label table. Neutral
    stories have no direction: they are counted, not measured."""
    cats: dict[str, dict] = {}
    for item in found:
        row = cats.setdefault(item.get("category") or NOT_RECORDED,
                              {"items": 0, "counts": {s: 0 for s in SENTIMENTS}, "signed": {h: [] for h in HORIZONS},
                               "days": {h: set() for h in HORIZONS}})
        row["items"] += 1
        if item["sentiment"]:
            row["counts"][item["sentiment"]] += 1
    for o in observations:
        if not SCORE[o["sentiment"]]:
            continue
        row = cats[o["category"]]
        for h in HORIZONS:
            if o["values"][h] is not None:
                row["signed"][h].append(o["values"][h] * SCORE[o["sentiment"]])
                row["days"][h].add(o["session"])
    out = []
    for name, row in cats.items():
        entry = {"category": name, "items": row["items"], **_share(row["counts"])}
        for h in HORIZONS:
            sm = summary(row["signed"][h], 1)
            judged = verdict(sm, 1, len(row["days"][h]))
            entry[f"next_{h}"] = {**sm, "sessions": len(row["days"][h]), "state": judged["state"], "word": judged["word"]}
        out.append(entry)
    return sorted(out, key=lambda r: (-r["items"], r["category"]))


# ---- the view -------------------------------------------------------------------------------------------------------

def view(conn: sqlite3.Connection, now: datetime, *, days: int = 30, universe: list[str] | None = None,
         calendar: SessionCalendar | None = None, read_prices: PriceRead | None = None,
         seed: int = PLACEBO_SEED) -> dict:
    """The whole Drishti view (schema SCHEMA). Never raises for a missing calendar or price source: it says so."""
    from aiad.news import universe as names

    days = max(1, min(180, int(days)))
    found = items(conn, now - timedelta(days=days))
    traded = sorted(set(names.stock_symbols() if universe is None else universe))
    body: dict = {"schema": SCHEMA, "as_of": now.astimezone(UTC).isoformat(), "window_days": days, "label": LABEL,
                  "credits": 0, "min_sample": MIN_SAMPLE,
                  "min_sessions": MIN_SESSIONS,"freshness": freshness(conn, found), "status": "OK",
                  "reasons": []}
    counts = {s: 0 for s in SENTIMENTS}
    per_name: dict[str, dict] = {}
    for item in found:
        if item["sentiment"]:
            counts[item["sentiment"]] += 1
        for sym in item["companies"]:
            row = per_name.setdefault(sym, {"symbol": sym, "items": 0, "counts": {s: 0 for s in SENTIMENTS},
                                            "returns": {h: [] for h in HORIZONS}, "last_at": item["published_at"]})
            row["items"] += 1
            if item["sentiment"]:
                row["counts"][item["sentiment"]] += 1
    body["sentiment"] = _share(counts)

    try:
        cal = calendar or SessionCalendar.load()
    except CalendarUnavailable as exc:
        cal = None
        body["reasons"].append(str(exc))
    observations: list[dict] = []
    prices: Closes = {}
    open_session = None
    if cal is not None and found:
        for item in found:
            item["session"] = cal.event_session(datetime.fromisoformat(item["published_at"]))
        dated = [i["session"] for i in found if i["session"]]
        open_session = cal.open_session(now)
        if dated:
            start = cal.previous(min(dated))
            wanted = sorted(set(traded) | {s for i in found for s in i["companies"]})
            prices, problem = (read_prices or recorded_closes)(wanted, start, now.astimezone(_IST).date())
            if problem:
                body["reasons"].append(problem)
    trade_set = set(traded)
    for item in found:
        session = item.get("session")
        item["event_session"] = session.isoformat() if session else None
        item["returns"] = []
        for sym in item["companies"]:
            if sym not in trade_set:
                continue
            row = {"symbol": sym}
            for h in HORIZONS:
                if cal is None:
                    got = {"value": None, "state": "NO_CALENDAR", "reason": body["reasons"][0]}
                elif session is None:
                    got = {"value": None, "state": "UNVERIFIED",
                           "reason": "the trading calendar cannot verify the session this item trades into"}
                else:
                    got = abnormal(sym, session, h, prices, traded, cal, open_session)
                row[f"next_{h}"] = got
                if got["value"] is not None:
                    per_name[sym]["returns"][h].append(got["value"])
            item["returns"].append(row)
            if item["sentiment"] and session is not None:
                observations.append({"key": item["key"], "symbol": sym, "session": session,
                                     "sentiment": item["sentiment"], "category": item.get("category") or NOT_RECORDED,
                                     "values": {h: row[f"next_{h}"]["value"] for h in HORIZONS}})

    sessions = sorted({o["session"] for o in observations})
    by_label: dict[str, dict] = {}
    regression: dict[str, dict] = {}
    for h in HORIZONS:
        draws = placebo(observations, sessions, h, prices, traded, cal, open_session, seed) if cal else {}
        for s in SENTIMENTS:
            vals = [o["values"][h] for o in observations if o["sentiment"] == s and o["values"][h] is not None]
            by_label.setdefault(s, {})[f"next_{h}"] = {**summary(vals, SCORE[s] or None),
                                                       "placebo": summary(draws.get(s, []), SCORE[s] or None)}
        scored = [o for o in observations if o["values"][h] is not None]
        regression[f"next_{h}"] = ols([float(SCORE[o["sentiment"]]) for o in scored], [o["values"][h] for o in scored])
    body["by_sentiment"] = by_label
    body["regression"] = regression
    scored_n = regression["next_1"]["n"]

    def days_of(h: int) -> int:
        return len({o["session"] for o in observations if o["values"][h] is not None})
    body["record"] = {s: {f"next_{h}": verdict(by_label[s][f"next_{h}"], SCORE[s], days_of(h)) for h in HORIZONS}
                      for s in ("positive", "negative")}
    body["by_category"] = by_category(found, observations)
    body["sample"] = {"items": len(found), "linked": len(observations), "scored_next_1": scored_n,
                      "sessions": days_of(1),
                      "small": scored_n < MIN_SAMPLE,
                      "warning": (f"Only {scored_n} scored item{'s' if scored_n != 1 else ''}: too few to judge; at "
                                  f"least {MIN_SAMPLE} are needed") if scored_n < MIN_SAMPLE else None}
    body["per_name"] = sorted(({"symbol": r["symbol"], "items": r["items"], **_share(r["counts"]),
                                "last_at": r["last_at"],
                                **{f"next_{h}": summary(r["returns"][h], None) for h in HORIZONS}}
                               for r in per_name.values()), key=lambda r: (-r["items"], r["symbol"]))
    body["items"] = [{k: v for k, v in i.items() if k != "session"} for i in found[:NEWEST]]
    body["pending"] = sum(1 for i in found for r in i["returns"] if r["next_1"]["state"] == "PENDING")
    if not found:
        body["status"] = "EMPTY"
        body["reasons"].append("no Drishti news is stored for this window (the live switch is off, or nothing was "
                               "loaded yet)")
    elif cal is None:
        body["status"] = "PARTIAL"
    return body
