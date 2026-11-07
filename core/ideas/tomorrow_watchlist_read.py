"""T-2771: Tomorrow's watchlist, the READ side (the premarket plan's source and view: Morning brief, Desk line before
the open, Dashboard). Kept apart from the job (ideas/tomorrow_watchlist.py: ranking, evidence, fired record, CLI) so the
ideas service's request path loads only these reads, never the backtest or outcome-record builders. Read only: a GET
never writes; RESEARCH, advisory only.

T-3098 (owner 6 Nov 2026: "make those long text user understandable language"): this view is the ONE place a pick's words
are made for the screen: short sentences from the stored numbers (level, side, backtest and paper figures), never the
long stage reasons. How a list did on its day is ideas/tomorrow_watchlist_result.py, attached here."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from typing import Mapping

import shared.session
from ideas import tomorrow_watchlist_result as result
from ideas.clock import IST
from shared.contracts import evening_stream_list as stream_list_file
from shared.contracts.money import rupees

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

LABEL = "RESEARCH"
ADVISORY = ("Picked from closing prices: shares to watch next session, and why. For research only. It is not an alert, "
            "an idea or an order.")


def _row(r) -> dict:
    r = dict(r)
    return {"body": json.loads(r["body_json"]), "fired": json.loads(r["fired_json"]) if r.get("fired_json") else None,
            "tracked_at": r.get("tracked_at")}


def _has_table(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tomorrow_watchlist'").fetchone())


def read(ledger, target: str | None = None, *, before: str | None = None) -> dict | None:
    """The list for ``target`` (default: the newest; ``before``: the newest whose session is earlier). Read only."""
    if not ledger.exists():
        return None
    with ledger.read() as conn:
        if not _has_table(conn):
            return None
        if target:
            row = conn.execute("SELECT * FROM tomorrow_watchlist WHERE target_session=?", (target,)).fetchone()
        elif before:
            row = conn.execute("SELECT * FROM tomorrow_watchlist WHERE target_session<? ORDER BY target_session DESC "
                               "LIMIT 1", (before,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM tomorrow_watchlist ORDER BY target_session DESC LIMIT 1").fetchone()
    return _row(row) if row else None


def read_recent(ledger, limit: int) -> list[dict]:
    """The newest ``limit`` lists, newest first. Read only."""
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        if not _has_table(conn):
            return []
        rows = conn.execute("SELECT * FROM tomorrow_watchlist ORDER BY target_session DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


# ── a pick in plain words (from what the list stored, so an older list reads the same) ───────────────────────────────
_REASONS = (
    (re.compile(r"^volume ([\d.]+)x its usual today$"), r"Traded \1 times its usual volume"),
    (re.compile(r"^opened ([\d.]+)% (higher|lower) today$"), r"Opened \1% \2"),
    (re.compile(r"^closed above the previous day's high$"), "Closed above the high of the day before"),
    (re.compile(r"^closed below the previous day's low$"), "Closed below the low of the day before"),
    (re.compile(r"^([\d.]+)% stronger than NIFTY today$"), r"Did \1% better than NIFTY"),
    (re.compile(r"^([\d.]+)% weaker than NIFTY today$"), r"Did \1% worse than NIFTY"),
    (re.compile(r"^closed near the day's (high|low) ([\d,.]+) \(tomorrow's previous-day level\)$"),
     r"Closed near its day \1 of \2"),
    (re.compile(r"^narrowest day range in (\d+) sessions \(a squeeze\)$"), r"Smallest high-to-low range in \1 sessions"),
    (re.compile(r"^trend breakout setup \(up\)$"), "Broke above its recent high in an uptrend"),
    (re.compile(r"^trend breakout setup \(down\)$"), "Broke below its recent low in a downtrend"),
    (re.compile(r"^trend pullback setup \(up\)$"), "Dipped inside an uptrend"),
    (re.compile(r"^trend pullback setup \(down\)$"), "Bounced inside a downtrend"),
)
REASONS_SHOWN = 3
_STAGE_WORDS = {"RESEARCH": "Not tested yet.", "BACKTESTED": "Tested on past data, not yet on paper.",
                "PAPER TESTING": "Still being tried on paper.", "WATCH": "Its record is not good enough yet.",
                "PROVEN": "Passed the paper test. The past-data test is not certified yet.",
                "READY FOR USER REVIEW": "Passed its tests. Ready for your review."}


def plain_reason(reason: str) -> str:
    """One stored reason as a short sentence."""
    text = str(reason)
    for rx, words in _REASONS:
        if rx.match(text):
            return rx.sub(words, text)
    return text[:1].upper() + text[1:]


def plain_trigger(pick_type: Mapping) -> str:
    """'Call option buy if it goes above 784.60.' from the type's stored kind, side, family and level."""
    level = result.price(float(pick_type["level"]))
    way = "above" if result.direction(pick_type) == "up" else "below"
    if str(pick_type.get("kind")) == "EQUITY":
        what = "Stock buy" if str(pick_type.get("side")) == "BUY" else "Stock sell"
        why = "after a pullback" if str(pick_type.get("family")) == "PULLBACK" \
            else "on a breakout" if way == "above" else "on a breakdown"
        return f"{what} {why} if it goes {way} {level}."
    return f"{'Call' if way == 'above' else 'Put'} option buy if it goes {way} {level}."


def _ways(pick: Mapping) -> list[str]:
    """The sides the pick names: its first level's side, both on a mixed day that names both."""
    types = [t for t in pick.get("types") or [] if t.get("level") is not None]
    if not types:
        return []
    ways = {result.direction(t) for t in types}
    return ["up", "down"] if pick.get("direction_note") and len(ways) > 1 else [result.direction(types[0])]


def plain_direction(pick: Mapping) -> str:
    """'PE, bearish', 'CE, bullish', or both on a mixed day: the side at a glance. '' with no level."""
    ways = _ways(pick)
    if len(ways) > 1:
        return "CE or PE, could go either way"
    return "" if not ways else "CE, bullish" if ways[0] == "up" else "PE, bearish"


def _from_year(pct, word: str) -> str:
    if pct is None:
        return f"Its 1-year {word} is not known."
    if abs(pct) < 0.05:
        return f"At its 1-year {word}."
    return f"{abs(pct):.1f}% {'above' if pct > 0 else 'below'} its 1-year {word}."


def plain_stretch(pick: Mapping) -> str:
    """How stretched the close was, in one line, from what the list stored; '' for a list made before it was stored."""
    s = pick.get("stretch")
    if not s:
        return ""
    ema = s.get("pct_from_ema20")
    ema_words = "EMA 20 is not known." if ema is None else f"{abs(ema):.1f}% {'over' if ema >= 0 else 'under'} EMA 20."
    day, week = s.get("rsi_day"), s.get("rsi_week")
    rsi_words = (f"RSI {'not known' if day is None else f'{day:.0f}'} on the day, "
                 f"{'not known' if week is None else f'{week:.0f}'} on the last closed week.")
    ways = _ways(pick)
    years = []
    if "up" in ways:
        years.append(_from_year(s.get("pct_from_year_high"), "high"))
    if "down" in ways or not ways:
        years.append(_from_year(s.get("pct_from_year_low"), "low"))
    return " ".join(["How stretched:", ema_words, rsi_words, *years])


def _left_out(body: Mapping) -> dict:
    """The picks the stretch rule took off the list, said on the card: never a silent removal."""
    rows = [{"symbol": p.get("symbol"), "direction": plain_direction(p), "stretch": plain_stretch(p)}
            for p in body.get("left_out") or []]
    settings = body.get("settings") or {}
    pct = settings.get("stretch_leave_out_ema20_pct")
    return {"left_out": rows, "stretch_rule": "" if pct is None else
            f"A pick {float(pct):.0f}% or more from EMA 20 the way it points is left out. {settings.get('stretch_evidence') or ''}".strip()}


def _per(n: int, unit: str, value, tail: str = "") -> str:
    each = "made" if value >= 0 else "lost"
    return f"{n:,} {unit}{'' if n == 1 else 's'} {each} {rupees(abs(float(value)))} each{tail}"


def plain_record(evidence: Mapping | None) -> str:
    """This trade type's record in short sentences, from the stored figures (never the long stage reasons)."""
    if not evidence:
        return ""
    out = []
    bt, paper = evidence.get("backtest"), evidence.get("paper")
    if bt and bt.get("trades") and bt.get("expectancy_rs") is not None:
        out.append(f"Past-data test: {_per(int(bt['trades']), 'trade', bt['expectancy_rs'], ' after costs')}.")
    elif bt and bt.get("trades"):
        out.append(f"Past-data test: {int(bt['trades']):,} trades.")
    elif "could not be read" in str(evidence.get("backtest_text")):
        out.append("Past-data test: could not be read.")
    else:
        out.append("Past-data test: no trades yet.")
    if paper and paper.get("n") and paper.get("mean_net_rupees") is not None:
        out.append(f"On paper: {_per(int(paper['n']), 'idea', paper['mean_net_rupees'])}.")
    elif paper and paper.get("n"):
        out.append(f"On paper: {int(paper['n']):,} ideas.")
    elif paper:
        out.append("On paper: no idea yet.")
    else:
        out.append("On paper: could not be read.")
    out.append(_STAGE_WORDS.get(evidence.get("stage"), "Its stage is not known."))
    if "upper bound" in str(evidence.get("stage_text")):   # the honest caveat of modelled option prices stays, shorter
        out.append("Test prices are estimates, so real results may be lower.")
    return " ".join(out)


def plain_pick(pick: Mapping) -> dict:
    """What the screen shows for one pick."""
    types = [t for t in pick.get("types") or [] if t.get("level") is not None]
    reasons = [plain_reason(r) for r in pick.get("reasons") or []]
    shown, rest = reasons[:REASONS_SHOWN], len(reasons) - REASONS_SHOWN
    note = f"{pick['direction_note']}. " if pick.get("direction_note") else ""   # T-3104: a mixed day says so
    return {"direction": plain_direction(pick), "stretch": plain_stretch(pick), "why": ". ".join(shown) + ("." if shown else "") + (f" And {rest} more." if rest > 0 else ""),
            "why_all": ". ".join(reasons) + ("." if reasons else ""),
            "trigger": note + plain_trigger(types[0]) if types else "", "also": [plain_trigger(t) for t in types[1:]],
            "record": plain_record(types[0].get("evidence")) if types else ""}


# ── read view (the premarket plan: Morning brief, Desk card, Dashboard) ──────────────────────────────────────────────
def _results(rows, bars, bars_error, now: datetime) -> dict:
    """``result.block``; a stored list it cannot measure is said on the card and never takes the plan down."""
    try:
        return result.block(rows, bars, bars_error, now)
    except Exception as exc:  # noqa: BLE001 - display input: said on the card
        _log.warning("tomorrow_watchlist_results_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "note": "Results could not be worked out from the stored list."}


def view(row: dict | None, previous: dict | None, gift: Mapping | None, now: datetime, *, recent: list | None = None,
         bars: Mapping | None = None, bars_error: str | None = None) -> dict:
    """The read shape. ``desk_visible`` only before the list's session opens (shared.session: 09:15 on a regular
    day); in and after that session it is the day's list, said so. ``gift``: market-data's estimate (attached only
    when it is for the list's session). ``recent`` / ``bars``: the stored lists and their recorded day candles, for how
    the last closed list did (``results``)."""
    now = now.astimezone(IST)
    prev = None
    if previous and previous.get("fired"):
        f = previous["fired"]
        prev = {"session": previous["body"].get("target_session"),
                "text": result.fired_words(previous["body"]["target_session"], f), **{k: f.get(k) for k in (
                    "count", "fired", "won", "lost", "net_rupees_1_lot")}}
    base = {"label": LABEL, "advisory": ADVISORY, "previous": prev, "decision_support_only": True,
            "results": _results(recent if recent is not None else [r for r in (row,) if r], bars, bars_error, now)}
    if not row:
        return {**base, "state": "NONE", "desk_visible": False, "picks": [], "count": 0, "target_session": None,
                "title": "Tomorrow's watchlist", "text": "Tomorrow's watchlist: not built yet (it is made after the close)"}
    body = row["body"]
    target = date.fromisoformat(body["target_session"])
    try:
        opens = shared.session.session_open_at(target)
    except Exception:  # noqa: BLE001 - an unreadable calendar: never shown as upcoming (fail closed)
        opens = None
    picks = [{**p, "plain": plain_pick(p)} for p in body.get("picks") or []]
    n = len(picks)
    upcoming = opens is not None and now < opens
    title = "Tomorrow's watchlist" if upcoming \
        else "Today's watchlist (picked at the last close)" if target == now.date() else "Last watchlist"
    tail = " for today" if upcoming and target == now.date() else ""
    # owner, 7 Nov 2026 ("i only see previous data here"): the card says which session the list is for and which close made it
    built = body.get("built_from")
    count_words = f"{n} pick{'' if n == 1 else 's'}"
    source = f", from {result.day_words(built)}'s close" if built else ""
    heading = f"For {result.day_words(body['target_session'])}{source}: {count_words}"
    out = {**base, "state": "UPCOMING" if upcoming else "PAST", "desk_visible": upcoming, "title": title,
           "text": f"{title}: {count_words}{tail}", "heading": heading, "count": n, "picks": picks,
           "target_session": body["target_session"], "built_from": body.get("built_from"), "built_at": body.get("built_at"),
           "notes": body.get("notes") or [], "fired": row.get("fired"), "gap": None, **_left_out(body)}
    if gift and gift.get("status") == "OK" and gift.get("target_session") == body["target_session"] \
            and isinstance(gift.get("implied_gap_pct"), (int, float)):
        gap = float(gift["implied_gap_pct"])
        out["gap"] = {"implied_gap_pct": gap, "as_of": gift.get("gift_at"), "label": gift.get("label") or "RESEARCH",
                      "line": f"GIFT NIFTY points to an open about {result.signed(gap, 1)} from the last close. "
                              "This is a rough guess."}
        for p in picks:
            first = (p.get("types") or [{}])[0]
            if gap and first.get("level") is not None and (gap > 0) == (result.direction(first) == "up"):
                p["gap_note"] = (f"GIFT NIFTY points to a {'higher' if gap > 0 else 'lower'} open "
                                 f"({result.signed(gap, 1)}). The price may already be past this level at the open.")
    return out


def read_rows(trading_db, daily_bars=None) -> dict:
    """GET-path read (the premarket plan's source): {row, previous} = the newest list and the record of the last list
    that ran (the newest itself once tracked, else the one before), {recent, bars} = the newest lists and their recorded
    day candles (``daily_bars``: IdeaStore.daily_bars_since, stored data, no Kite call); {error} when unreadable. Never
    raises."""
    from ideas.paper_ledger import PaperLedger, ledger_path
    try:
        ledger = PaperLedger(ledger_path(trading_db))
        row = read(ledger)
        previous = row if row and row.get("fired") else read(ledger, before=row["body"]["target_session"]) if row else None
        out = {"row": row, "previous": previous}
    except Exception as exc:  # noqa: BLE001 - display input: unreadable is said, never an empty list
        _log.warning("tomorrow_watchlist_unreadable error=%s", type(exc).__name__)
        return {"error": type(exc).__name__}
    try:   # the results are their own input: unreadable candles say so and the list still shows
        out["recent"] = read_recent(ledger, result.HISTORY_LISTS + 1)
        wanted = result.bars_wanted(out["recent"])
        out["bars"] = {} if not wanted else daily_bars(*wanted) if daily_bars else None
    except Exception as exc:  # noqa: BLE001 - display input: said on the card
        _log.warning("tomorrow_watchlist_bars_unreadable error=%s", type(exc).__name__)
        out["bars_error"] = type(exc).__name__
    out["stream_list"] = read_stream_list()
    return out


def read_stream_list() -> Mapping | None:
    """The evening stream list as stored, {error} when unreadable, None when none was written. Never raises."""
    try:
        return stream_list_file.read(stream_list_file.data_dir())
    except (OSError, ValueError) as exc:
        _log.warning("evening_stream_list_unreadable error=%s", type(exc).__name__)
        return {"error": type(exc).__name__}


def stream_view(body: Mapping | None, target: str | None, upcoming: bool) -> dict:
    """The evening stream list in words. The names travel only before the list's session opens, when the card shows them;
    a list for another session is not called tomorrow's."""
    if not isinstance(body, Mapping) or body.get("error") or body.get("target_session") != target:
        return {"state": "NONE", "count": 0, "names": [],
                "text": "Stocks on the live stream: this evening's list is not written yet, so the most traded stocks are used"}
    names = list(body.get("names") or [])
    return {"state": "READY", "count": len(names), "target_session": body.get("target_session"),
            "built_from": body.get("built_from"),
            "text": f"Stocks on the live stream: {len(names)} chosen this evening, what ideas will watch next session",
            "names": [{"symbol": n.get("symbol"), "why": n.get("why")} for n in names] if upcoming else []}


def view_of(rows: Mapping | None, gift: Mapping | None, now: datetime) -> dict:
    """``view`` of a ``read_rows`` answer; a failed or missing read is said, never an empty list."""
    if not isinstance(rows, Mapping) or rows.get("error"):
        why = (rows or {}).get("error") if isinstance(rows, Mapping) else "no answer"
        return {"label": LABEL, "state": "UNAVAILABLE", "desk_visible": False, "picks": [], "count": 0,
                "previous": None, "results": None, "title": "Tomorrow's watchlist",
                "text": f"Tomorrow's watchlist: could not be read ({why})"}
    out = view(rows.get("row"), rows.get("previous"), gift, now, recent=rows.get("recent"), bars=rows.get("bars"),
               bars_error=rows.get("bars_error"))
    return {**out, "stream_list": stream_view(rows.get("stream_list"), out.get("target_session"), out["desk_visible"])}
