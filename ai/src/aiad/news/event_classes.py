"""T-3749 (slice): what each KIND of official filing did to its company's price afterwards, measured from stored data.

A filing's kind is its topic (aiad.news.taxonomy: a fixed rule table over the subject line, no model): results, order
win, board outcome, insider trading, buyback, ... For every stored exchange filing of the public feeds that resolves to
one traded company (aiad.news.entities, RESOLVED), the company's next-session and next-3-session return minus the
equal-weight return of the traded universe (abnormal return) over the same sessions is read from market-data's recorded
day closes (no Kite call, 0 credits), exactly as the Drishti view does (aiad.news.drishti_intel: the same session
alignment from shared.session, the same abnormal return, the same seeded placebo: the same companies on random other
sessions of the window). Per kind: n filings, n scored, mean, median, up-share, the placebo's, and a verdict word.

What it is and is not: MEASURED past effect of a kind of filing on a window of recorded sessions, with its sample size.
A kind with fewer than MIN_SAMPLE scored filings says the sample is too small to judge. It is context for a trader, never
a forecast, a signal or a gate. A filing of a source the owner alone may see (BSE's feed, aiad.news.official.owner_only)
is never counted, so the figures are the same for every reader. Routine kinds (NAV, newspaper copies, compliance
routine) are left out: they are not market news. The extraction figures (order value against revenue) are NOT used here.
"""
from __future__ import annotations

import json
import random
import sqlite3
from datetime import UTC, datetime, timedelta

from aiad.news import drishti_intel as di
from aiad.news import official, taxonomy

SCHEMA = "aiad.news.event_classes.v1"
LABEL = "Measured past effect of each kind of filing, not a forecast"
MIN_SAMPLE = di.MIN_SAMPLE
HORIZONS = di.HORIZONS
READ_LIMIT = 40000          # stored reports read for a window (store.MAX_SCAN_WINDOW's size)
NOISE = 0.002               # a gap to the placebo under 0.2 % of price is noise at these sizes (UNCALIBRATED, not a rule)
# plain words for each kind (the topic code never reaches a screen)
KIND_WORDS = {
    "RESULTS": "Results", "BOARD_MEETING": "Board meeting outcome", "ORDER_WIN": "Order win",
    "BUYBACK": "Buyback", "CORPORATE_ACTION": "Dividend, bonus, split or rights", "INSIDER_TRADING": "Insider trading",
    "ACQUISITION_MERGER": "Acquisition or merger", "AUDITOR_CHANGE": "Auditor change",
    "MANAGEMENT_CHANGE": "Management change", "CREDIT_RATING": "Credit rating", "FUND_RAISING": "Fund raising",
    "INVESTOR_MEET": "Investor or analyst meet", "SHAREHOLDING": "Shareholding or shareholder meeting",
    "LITIGATION": "Litigation or penalty", "PRESS_RELEASE": "Press release", "INSOLVENCY": "Insolvency",
    "GENERAL_UPDATE": "General update", "OTHER": "Other filing", "REGULATOR_ORDER": "Regulator order",
}


def kind_of(title: str) -> str:
    """The kind of a filing from its subject (the title is ``Company: subject``): the taxonomy's topic."""
    subject = title.split(":", 1)[1] if ":" in title else title
    return taxonomy.classify(subject)["topic"]


def public_filing_ids() -> list[str]:
    return [s["id"] for s in official.OFFICIAL_SOURCES if s.get("kind") == "EXCHANGE_FILING" and not s.get("owner_only")]


def filings(conn: sqlite3.Connection, since: datetime) -> list[dict]:
    """The stored public exchange filings published since ``since`` that resolve to one company: {key, symbol, kind,
    published_at, title}, newest first. Routine kinds are left out."""
    from aiad.news import store

    ids = public_filing_ids()
    rows = store.newest_rows(conn, READ_LIMIT, since=since.astimezone(UTC).isoformat(),
                             where=" OR ".join("payload_json LIKE ?" for _ in ids), args=tuple(f'%"{i}"%' for i in ids))
    stories = []
    for (payload,) in rows:
        try:
            story = json.loads(payload)
        except ValueError:
            continue
        if story.get("source_id") in ids:
            stories.append(story)
    out = []
    for story in store.verified_tags(stories):
        entity = story.get("entity") or {}
        kind = kind_of(story.get("title") or "")
        at = di._parse(story.get("published_at") or story.get("ingested_at"))
        if entity.get("status") != "RESOLVED" or not entity.get("symbol") or kind in taxonomy.ROUTINE or at is None:
            continue
        out.append({"key": story.get("dedup_key"), "symbol": entity["symbol"], "kind": kind,
                    "published_at": at.isoformat(), "title": story.get("title") or ""})
    out.sort(key=lambda f: f["published_at"], reverse=True)
    return out


def verdict(own: dict, placebo: dict) -> str:
    """One word the screen can show: too few to judge, or how the mean sits against the placebo's."""
    if own["n"] < MIN_SAMPLE:
        return "TOO_FEW"
    if own["mean"] is None or placebo["mean"] is None:
        return "NO_PLACEBO"
    gap = own["mean"] - placebo["mean"]
    return "NOT_DIFFERENT" if abs(gap) <= abs(placebo["mean"]) + NOISE else ("ABOVE_PLACEBO" if gap > 0 else "BELOW_PLACEBO")


def view(conn: sqlite3.Connection, now: datetime, *, days: int = 90, universe: list[str] | None = None,
         calendar: di.SessionCalendar | None = None, read_prices: di.PriceRead | None = None,
         seed: int = di.PLACEBO_SEED) -> dict:
    """The measured effect of each kind of filing over the last ``days`` days (schema SCHEMA). Never raises for a
    missing calendar or price source: it says so, with the counts it could still make."""
    from aiad.news import universe as names

    days = max(1, min(180, int(days)))
    found = filings(conn, now - timedelta(days=days))
    traded = sorted(set(names.stock_symbols() if universe is None else universe))
    body: dict = {"schema": SCHEMA, "as_of": now.astimezone(UTC).isoformat(), "window_days": days, "label": LABEL,
                  "credits": 0, "min_sample": MIN_SAMPLE, "uncalibrated": True, "status": "OK", "reasons": [],
                  "filings": len(found)}
    try:
        cal = calendar or di.SessionCalendar.load()
    except di.CalendarUnavailable as exc:
        cal = None
        body["reasons"].append(str(exc))
    trade_set = set(traded)
    in_universe = [f for f in found if f["symbol"] in trade_set]
    observations: list[dict] = []
    prices: di.Closes = {}
    open_session = None
    if cal is not None and in_universe:
        for f in in_universe:
            f["session"] = cal.event_session(datetime.fromisoformat(f["published_at"]))
        dated = [f["session"] for f in in_universe if f["session"]]
        open_session = cal.open_session(now)
        if dated:
            wanted = sorted(trade_set | {f["symbol"] for f in in_universe})
            prices, problem = (read_prices or di.recorded_closes)(wanted, cal.previous(min(dated)),
                                                                  now.astimezone(di._IST).date())
            if problem:
                body["reasons"].append(problem)
        for f in in_universe:
            if f["session"] is not None:
                values = {h: di.abnormal(f["symbol"], f["session"], h, prices, traded, cal, open_session)["value"]
                          for h in HORIZONS}
                observations.append({"key": f["key"], "symbol": f["symbol"], "session": f["session"], "kind": f["kind"],
                                     "values": values})
    kinds = sorted({f["kind"] for f in found})
    sessions = sorted({o["session"] for o in observations})
    draws: dict[int, dict[str, list[float]]] = {}
    for h in HORIZONS:
        rng = random.Random(seed + h)
        mine: dict[str, list[float]] = {k: [] for k in kinds}
        for o in sorted(observations, key=lambda o: (o["session"], o["symbol"], str(o["key"]))):
            others = [d for d in sessions if d != o["session"]]
            if not others:
                continue
            got = di.abnormal(o["symbol"], others[rng.randrange(len(others))], h, prices, traded, cal, open_session)
            if got["value"] is not None:
                mine[o["kind"]].append(got["value"])
        draws[h] = mine
    rows = []
    for kind in kinds:
        row = {"kind": kind, "words": KIND_WORDS.get(kind, "Other filing"),
               "filings": sum(1 for f in found if f["kind"] == kind),
               "newest_at": next((f["published_at"] for f in found if f["kind"] == kind), None)}
        for h in HORIZONS:
            own = di.summary([o["values"][h] for o in observations if o["kind"] == kind and o["values"][h] is not None], None)
            plc = di.summary(draws[h][kind], None)
            row[f"next_{h}"] = {**own, "placebo": plc, "verdict": verdict(own, plc)}
        rows.append(row)
    rows.sort(key=lambda r: (-r["next_1"]["n"], -r["filings"], r["kind"]))
    body["by_kind"] = rows
    if not found:
        body["status"] = "EMPTY"
        body["reasons"].append("no public exchange filing resolved to one company is stored for this window")
    elif cal is None:
        body["status"] = "PARTIAL"
    return body


_MEMO: dict[int, tuple[float, dict]] = {}
MEMO_SECONDS = di.CACHE_SECONDS     # the recorded closes it reads are kept that long too


def cached_view(conn: sqlite3.Connection, now: datetime, *, days: int = 90) -> dict:
    """``view`` kept for MEMO_SECONDS per window: one read per window costs a scan of the stored filings and market-data's
    recorded closes of the traded universe, and a News page asks for it with every name it shows."""
    import time

    key = max(1, min(180, int(days)))
    held = _MEMO.get(key)
    if held and time.monotonic() - held[0] < MEMO_SECONDS:
        return held[1]
    body = view(conn, now, days=key)
    _MEMO[key] = (time.monotonic(), body)
    return body


def today_for(conn: sqlite3.Connection, symbol: str, now: datetime, effects: dict | None = None) -> dict:
    """"News on this name today": the symbol's RESOLVED public filings of the last 24 hours, newest first, each with its
    kind in words and, when ``effects`` (a ``view`` body) holds one, that kind's measured next-session effect with its n.
    Labels only: no direction is read from a filing."""
    symbol = str(symbol or "").strip().upper()
    by_kind = {r["kind"]: r for r in (effects or {}).get("by_kind", [])}
    out = []
    for f in filings(conn, now - timedelta(hours=24)):
        if f["symbol"] != symbol:
            continue
        stat = (by_kind.get(f["kind"]) or {}).get("next_1")
        out.append({"key": f["key"], "title": f["title"], "published_at": f["published_at"], "kind": f["kind"],
                    "words": KIND_WORDS.get(f["kind"], "Other filing"),
                    "measured": ({"n": stat["n"], "mean": stat["mean"], "placebo_mean": stat["placebo"]["mean"],
                                  "verdict": stat["verdict"]} if stat else None)})
    return {"schema": SCHEMA, "symbol": symbol, "as_of": now.astimezone(UTC).isoformat(), "label": LABEL, "items": out}
