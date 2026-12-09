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
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Mapping

import shared.session
from ideas import clock as clk
from ideas import tomorrow_watchlist_result as result
from ideas.clock import IST
from shared.contracts import evening_stream_list as stream_list_file
from shared.contracts.kite_names import INDEX_DAILY_KEYS, INDEX_EXCHANGE, INDEX_SPOT_NAMES, index_root, index_spot_name
from shared.contracts.money import rupees

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

LABEL = "RESEARCH"
ADVISORY = ("Picked from closing prices: shares to watch next session, and why. For research only. It is not an alert, "
            "an idea or an order.")
KEY_TO_ROOT = {key: root for root, key in INDEX_DAILY_KEYS.items()}   # an index's day-candle key -> its F&O root
# T-3216 (owner 7 Nov 2026: "we already have a list of 12 stocks from the evening, why not focus on these in session"). The
# lead's decision: the engine is not narrowed to the list. An idea on a name of its session's list carries this plain fact,
# stamped once at detection (the list as it stood when the idea was seen), and the ideas on listed names are scored as
# their own group against the rest (ideas/tomorrow_watchlist.fired ``groups``). A label only: no gate, routing or sound reads it.
ON_LIST_KEY = "on_tonights_list"
ON_LIST_WORDS = "On tonight's list"


def pick_names(pick: Mapping) -> set[str]:
    """Every name an idea on this pick can carry: the share, its day-candle key and, for an index, its F&O root and spot."""
    root = KEY_TO_ROOT.get(pick.get("daily_key") or "")
    out = {str(pick.get("symbol") or "").upper(), str(pick.get("daily_key") or "").upper()}
    if root:
        out |= {root.upper(), str(INDEX_SPOT_NAMES.get(root) or "").upper()}
    out.discard("")
    return out


def on_list_fact(body: Mapping | None, *names: str | None) -> dict | None:
    """The fact for an idea on ``names`` (its symbol, its underlying) when a pick of ``body`` (the list for the idea's
    session) is one of them, else None."""
    if not isinstance(body, Mapping):
        return None
    wanted = {str(n).upper() for n in names if n}
    picks = list(body.get("picks") or [])
    for pick in picks:
        if wanted & pick_names(pick):
            rank = pick.get("rank")
            where = f"#{rank} of {len(picks)}" if isinstance(rank, int) else f"one of {len(picks)}"
            return {"label": f"{ON_LIST_WORDS} ({where})", "words": ON_LIST_WORDS, "rank": rank, "count": len(picks),
                    "session": body.get("target_session"), "built_from": body.get("built_from")}
    return None


def annotate_on_list(item: dict) -> dict:
    """Read time: the fact stamped on the idea's entry event, on the row as ``on_list`` (None when not listed)."""
    item["on_list"] = next((dict(f) for f in ((e.get("detail") or {}).get(ON_LIST_KEY) for e in item.get("events") or [])
                            if isinstance(f, Mapping)), None)
    return item


# Owner 11 Nov 2026: the provisional list for the next session, built in session (ideas/tomorrow_watchlist_provisional.py,
# jobs writes) and shown until the after-close list for the same session exists, which then says what changed.
PROVISIONAL_TABLE = """
CREATE TABLE IF NOT EXISTS tomorrow_watchlist_provisional (
  target_session TEXT PRIMARY KEY, built_from TEXT NOT NULL, built_at TEXT NOT NULL, data_to TEXT NOT NULL,
  body_json TEXT NOT NULL);
"""
PROVISIONAL_LABEL = "Provisional"
# T-4041: a row of the same table whose body says the list could NOT be built yet (the reason in words, the tries); the
# build replaces it, and no reader shows it as a list
NOT_BUILT = "NOT_BUILT"


def _provisional_rows(ledger, target: str | None) -> list[dict]:
    """The provisional table's bodies for ``target`` (default: the two newest), newest first; [] when none."""
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tomorrow_watchlist_provisional'"
                            ).fetchone():
            return []
        if target:
            rows = conn.execute("SELECT body_json FROM tomorrow_watchlist_provisional WHERE target_session=?",
                                (target,)).fetchall()
        else:   # a not-built row is only ever the newest target's, so the newest list is within the two newest rows
            rows = conn.execute("SELECT body_json FROM tomorrow_watchlist_provisional ORDER BY target_session DESC LIMIT 2"
                                ).fetchall()
    return [json.loads(r[0]) for r in rows]


def read_provisional(ledger, target: str | None = None) -> dict | None:
    """The provisional list for ``target`` (default: the newest) as {"body"}; None when none. Read only. A not-built
    record (T-4041) is not a list."""
    body = next((b for b in _provisional_rows(ledger, target) if b.get("state") != NOT_BUILT), None)
    return {"body": body} if body is not None else None


def read_provisional_try(ledger, target: str | None = None) -> dict | None:
    """T-4041: the newest record of a failed build (``target``'s, default the newest), {why, tries, built_from, ...};
    None when the newest row is a list or there is none. Read only."""
    rows = _provisional_rows(ledger, target)
    return rows[0] if rows and rows[0].get("state") == NOT_BUILT else None


def provisional_title(body: Mapping, now: datetime) -> str:
    """'Provisional · for tomorrow · built 15:10': the session it is for and the time of the last closed candle it read."""
    target = date.fromisoformat(body["target_session"])
    when = "for tomorrow" if target == now.astimezone(IST).date() + timedelta(days=1) else f"for {result.day_words(body['target_session'])}"
    built = datetime.fromisoformat(str(body.get("data_to") or body.get("built_at"))).astimezone(IST)
    return f"{PROVISIONAL_LABEL} · {when} · built {built:%H:%M}"


def changes(provisional: Mapping | None, final: Mapping | None) -> dict | None:
    """What the after-close list changed against the provisional one for the same session: added and dropped names, in
    list order, with one sentence; None when there is no provisional list for that session."""
    if not provisional or not final or provisional.get("target_session") != final.get("target_session"):
        return None
    before = [str(p.get("symbol")) for p in provisional.get("picks") or []]
    after = [str(p.get("symbol")) for p in final.get("picks") or []]
    added, dropped = [s for s in after if s not in before], [s for s in before if s not in after]
    at = datetime.fromisoformat(str(provisional.get("data_to") or provisional.get("built_at"))).astimezone(IST)
    if not added and not dropped:
        text = f"Same names as the {at:%H:%M} list."
    else:
        text = " ".join(t for t in (f"Since the {at:%H:%M} list:",
                                    f"added {', '.join(added)}." if added else "",
                                    f"dropped {', '.join(dropped)}." if dropped else "") if t)
    kept = len([s for s in after if s in before])
    return {"added": added, "dropped": dropped, "kept": kept, "provisional_at": at.strftime("%H:%M"), "text": text}


def day_move(pick: Mapping, provisional: bool) -> str:
    """'Up 2.1 % today, to 15:10' (provisional) / 'Up 2.1 % on the day': the day's move the list ranked."""
    pct = pick.get("change_pct")
    if not isinstance(pct, (int, float)):
        return ""
    word = "Flat" if pct == 0 else "Up" if pct > 0 else "Down"
    return f"{word} {abs(pct):.1f} % {'today so far' if provisional else 'on the day'}"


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
# owner 10 Nov 2026: the stage as one short grade word beside a pick on the Desk's next-session Watch band
_GRADE_WORDS = {"RESEARCH": "Not tested", "BACKTESTED": "Past-data tested", "PAPER TESTING": "On paper",
                "WATCH": "Weak record", "PROVEN": "Paper proven", "READY FOR USER REVIEW": "Passed tests"}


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
    ways = result.ways(pick)
    years = []
    if "up" in ways:
        years.append(_from_year(s.get("pct_from_year_high"), "high"))
    if "down" in ways or not ways:
        years.append(_from_year(s.get("pct_from_year_low"), "low"))
    return " ".join(["How stretched:", ema_words, rsi_words, *years])


def plain_stretched(pick: Mapping) -> str:
    """T-3183: the plain flag of a pick stretched the way it points; '' otherwise, and for a list made before the flag."""
    ema = (pick.get("stretch") or {}).get("pct_from_ema20")
    if not pick.get("stretched") or ema is None:
        return ""
    return f"Stretched: already {abs(ema):.1f}% {'above' if ema >= 0 else 'below'} EMA 20"


def plain_runner(pick: Mapping) -> str:
    """T-3780: the plain flag of a strong runner kept on the list ('' otherwise, and for a list made before the flag)."""
    r = pick.get("strong_runner")
    if not isinstance(r, Mapping) or r.get("move_pct") is None:
        return ""
    move = float(r["move_pct"])
    head = f"Strong runner: {'up' if move > 0 else 'down'} {abs(move):.1f}% today, top {float(r.get('top_pct') or 0):g}% of the day's moves"
    return head + (f"; kept although {r['filtered_by']}" if r.get("filtered_by") else "")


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


def plain_pick(pick: Mapping, provisional: bool = False) -> dict:
    """What the screen shows for one pick. Owner 11 Nov 2026: also the day's move and, on a provisional (in-session)
    list, the owner's hold rule stored with the pick."""
    types = [t for t in pick.get("types") or [] if t.get("level") is not None]
    reasons = [plain_reason(r) for r in pick.get("reasons") or []]
    shown, rest = reasons[:REASONS_SHOWN], len(reasons) - REASONS_SHOWN
    note = f"{pick['direction_note']}. " if pick.get("direction_note") else ""   # T-3104: a mixed day says so
    return {"direction": result.call_words(pick), "stretched": plain_stretched(pick), "runner": plain_runner(pick), "stretch": plain_stretch(pick), "why": ". ".join(shown) + ("." if shown else "") + (f" And {rest} more." if rest > 0 else ""),
            "why_all": ". ".join(reasons) + ("." if reasons else ""),
            "trigger": note + plain_trigger(types[0]) if types else "", "also": [plain_trigger(t) for t in types[1:]],
            "record": plain_record(types[0].get("evidence")) if types else "",
            "day_move": day_move(pick, provisional), "hold": str(pick.get("hold") or "")}


# ── the move since the list (owner 7 Nov 2026: "how much rose or fall ... going in or again our prediction") ──────────
# One answer per pick from what the service already holds: the stored day candles and, only while the list's session is
# trading, one batch of the shared quote path (market_client.fetch_zerodha_quotes: stream first, no Kite call per card).
# Time of day only through shared.session. Display only: no gate, sizing or order path reads it. RESEARCH, advisory only.
WAITING, LIVE, CLOSED, UNVERIFIED = "WAITING", "LIVE", "CLOSED", "UNVERIFIED"


def live_phase(target: str, now: datetime) -> str:
    """Where the list's session stands (shared.session). A day the calendar cannot confirm fails closed: no figure."""
    day = date.fromisoformat(target)
    try:
        current, opens, quiet = shared.session.session_of(now), shared.session.session_open_at(day), shared.session.quiet_since(now)
    except Exception:  # noqa: BLE001 - an unreadable calendar is said, never guessed
        return UNVERIFIED
    if opens is None or current is None:
        return UNVERIFIED
    if now < opens:
        return WAITING
    return LIVE if current == day and quiet is None else CLOSED


def _session_in_hand(target: str, now: datetime) -> bool:
    """The list's session is the one ``now`` belongs to (shared.session): a later session's price is not its result."""
    try:
        return shared.session.session_of(now) == date.fromisoformat(target)
    except Exception:  # noqa: BLE001 - an unreadable calendar: live_phase has said so
        return False


def quote_name(pick: Mapping) -> str | None:
    """The pick's name on the NSE quote batch: an index card reads the index; an index off NSE has no quote here."""
    symbol = str(pick.get("symbol") or "")
    root = index_root(symbol) if pick.get("segment") == "INDEX" else None
    if root:
        return f"NSE:{index_spot_name(root)}" if INDEX_EXCHANGE.get(root, "NSE") == "NSE" else None
    return f"NSE:{symbol}" if symbol else None


def _made_from(body: Mapping) -> str:
    return body.get("built_from") or shared.session.previous_session(date.fromisoformat(body["target_session"])).isoformat()


def _bar_of(bars: list, session: str):
    day = date.fromisoformat(session)
    return next((b for b in bars if b.session == day), None)


def _triggers(pick: Mapping, phase: str, high, low, crossings: Mapping, adjusted: bool) -> list[dict]:
    """Each side's first level: not reached yet, or crossed (at the minute the stream recorded, else said it is not known)."""
    out = []
    types = [t for t in pick.get("types") or [] if t.get("level") is not None]
    for way in result.ways(pick):
        level = float(next(t for t in types if result.direction(t) == way)["level"])
        extreme = high if way == "up" else low
        if adjusted:
            state = "cannot be compared: prices were adjusted after the list"
        elif phase == WAITING:
            state = "not reached yet"
        elif extreme is None:
            state = "not known: no day high or low to compare"
        elif (extreme >= level) if way == "up" else (extreme <= level):
            at = crossings.get((pick.get("symbol"), level))
            state = f"crossed at {at}" if at else "crossed, the time was not recorded"
        else:
            state = "not reached yet"
        out.append({"level": level, "state": state, "side": "CE" if way == "up" else "PE"})
    return out


def _quote_at(quote: Mapping) -> str:
    """The price's own time in words."""
    if quote.get("price_label"):
        return str(quote["price_label"])
    stamp = quote.get("timestamp")
    return f"at {clk.ist_hhmm(datetime.fromisoformat(stamp))}" if stamp else "time not known"


def live_pick(pick: Mapping, body: Mapping, phase: str, bars: list, quote: Mapping | None, crossings: Mapping) -> dict:
    """{call, word, pct, since, price, at, note, triggers}: a figure only from a price the service can stand behind; the
    note says why there is none. The reference is the stored close the list was made from (the close Kite corrected, and a
    split's adjusted price), else the list's own."""
    target, made = body["target_session"], _made_from(body)
    listed = _bar_of(bars, made)
    reference = listed.close if listed is not None else pick.get("close")
    adjusted = result.readjusted(pick, listed)
    out = {"state": phase, "call": result.call_words(pick), "since": f"since {date.fromisoformat(made):%a} close",
           "reference": reference, "pct": None, "price": None, "at": "", "note": "", "word": ""}
    high = low = None
    if phase == UNVERIFIED:
        return {**out, "note": "The market calendar cannot confirm this session, so no figure here.", "triggers": []}
    if phase == WAITING:
        out.update(note=f"Waits for {result.day_words(target)} to open", price=reference, at=f"{result.day_words(made)} close")
    elif phase == CLOSED and (bar := _bar_of(bars, target)) is not None:
        out.update(price=bar.close, at=f"{result.day_words(target)} close")
        high, low = bar.high, bar.low
    elif quote is None or quote.get("status") not in ("VALID", "STALE") or quote.get("last_price") is None:
        out["note"] = (f"The close of {result.day_words(target)} is not recorded yet, so no figure here." if phase == CLOSED
                       else "No quote for this share right now, so no figure here.")
    elif quote["status"] == "STALE" and phase == LIVE:
        out["note"] = f"Only a delayed quote ({_quote_at(quote)}), so no figure here."
    else:
        out.update(price=quote["last_price"], at=f"{result.day_words(target)} close" if phase == CLOSED else _quote_at(quote))
        high, low = quote.get("high"), quote.get("low")
    if phase != WAITING and out["price"] is not None and reference:
        out["pct"] = round((float(out["price"]) - float(reference)) / float(reference) * 100.0, 2)
    if out["pct"] is not None or not result.ways(pick):
        out["word"] = result.call_word(pick, out["pct"])
    types = [t for t in pick.get("types") or [] if t.get("level") is not None]
    stage = (types[0].get("evidence") or {}).get("stage") if types else None
    return {**out, "grade": _GRADE_WORDS.get(stage, "Grade not known") if types else "",
            "triggers": _triggers(pick, phase, high, low, crossings, adjusted)}


def first_crossing(minute_bars: list, level: float, way: str) -> str | None:
    """The IST minute of the first closed bar whose high or low reached the level; None when none did yet."""
    for bar in minute_bars:
        if (bar.high >= level) if way == "up" else (bar.low <= level):
            return clk.ist_hhmm(bar.open_time)
    return None


def live_inputs(trading_db, daily_bars) -> dict:
    """The live read's stored inputs: the newest list and its day candles (no Kite call). {error} when unreadable."""
    from ideas.paper_ledger import PaperLedger, ledger_path
    try:
        ledger = PaperLedger(ledger_path(trading_db))
        row, provisional = read(ledger), read_provisional(ledger)   # owner 11 Nov 2026: the in-session list too
        if not row:
            return {"row": None, "bars": {}, "provisional": provisional}
        keys = sorted({str(p["daily_key"]) for p in row["body"].get("picks") or [] if p.get("daily_key")})
        return {"row": row, "bars": daily_bars(keys, date.fromisoformat(_made_from(row["body"]))) if keys else {},
                "provisional": provisional}
    except Exception as exc:  # noqa: BLE001 - display input: said in the answer
        _log.warning("tomorrow_watchlist_live_unreadable error=%s", type(exc).__name__)
        return {"error": type(exc).__name__}


def quotes_wanted(inputs: Mapping, now: datetime) -> list[str]:
    """The batch the live read asks for: nothing before the open, nothing once the day's candle is stored, so off-market
    never waits on a source that cannot change."""
    row = inputs.get("row")
    if not row:
        return []
    body, bars = row["body"], inputs.get("bars") or {}
    target = body["target_session"]
    phase = live_phase(target, now)
    if phase not in (LIVE, CLOSED) or not _session_in_hand(target, now):
        return []
    names = [quote_name(p) for p in body.get("picks") or []
             if phase == LIVE or _bar_of(bars.get(p.get("daily_key")) or [], target) is None]
    return list(dict.fromkeys(n for n in names if n))


def crossings_due(inputs: Mapping, answer: Mapping, now: datetime) -> list[dict]:
    """The levels this session has crossed whose minute is not known yet: {symbol, level, way}. Only the session in hand:
    an earlier session's minutes are not on the stream."""
    row = inputs.get("row")
    if not row or answer.get("session_today") is not True:
        return []
    due = []
    for pick in row["body"].get("picks") or []:
        live = (answer.get("picks") or {}).get(pick.get("symbol")) or {}
        for way, trigger in zip(result.ways(pick), live.get("triggers") or []):
            if trigger["state"].startswith("crossed,"):
                due.append({"symbol": pick.get("symbol"), "level": trigger["level"], "way": way})
    return due


def live_view(inputs: Mapping, quotes: list | None, crossings: Mapping, now: datetime) -> dict:
    """GET /api/ideas/premarket-plan/watchlist-live: the move of each pick of the newest list, by symbol."""
    base = {"label": LABEL, "decision_support_only": True, "as_of": now.isoformat(), "picks": {}}
    if inputs.get("error"):
        return {**base, "state": "UNAVAILABLE", "note": f"The list could not be read ({inputs['error']})."}
    row = inputs.get("row")
    extra = provisional_parts(row, inputs.get("provisional"), now)
    if not row:
        return {**base, "state": "NONE", "target_session": None, **extra}
    body, bars = row["body"], inputs.get("bars") or {}
    target = body["target_session"]
    phase = live_phase(target, now)
    by_name = {str(q.get("instrument")): q for q in quotes or [] if isinstance(q, Mapping)}
    return {**base, "state": phase, "target_session": target, "session_today": _session_in_hand(target, now), "picks": {
        p.get("symbol"): live_pick(p, body, phase, bars.get(p.get("daily_key")) or [], by_name.get(quote_name(p) or ""), crossings)
        for p in body.get("picks") or []}, **extra}


def provisional_parts(row: dict | None, provisional: dict | None, now: datetime) -> dict:
    """Owner 11 Nov 2026, the Desk's Watch band: ``next`` = the provisional list for the next session while no after-close
    list exists for it (each pick: CE / PE and its level, the grade, the day's move, the hold rule; the overnight note);
    ``changes`` = what the after-close list changed against it."""
    shown, is_provisional, changed = shown_list(row, provisional)
    if not is_provisional:
        return {"changes": changed} if changed else {}
    body = shown["body"]
    picks = {}
    for p in body.get("picks") or []:
        live = live_pick(p, body, WAITING, [], None, {})
        picks[p.get("symbol")] = {**live, "day_move": day_move(p, True), "hold": str(p.get("hold") or "")}
    return {"next": {"state": "PROVISIONAL", "title": provisional_title(body, now), "target_session": body["target_session"],
                     "data_to": body.get("data_to"), "overnight": str(body.get("overnight") or ""), "picks": picks}}


# ── read view (the premarket plan: Morning brief, Desk card, Dashboard) ──────────────────────────────────────────────
def _results(rows, bars, bars_error, now: datetime) -> dict:
    """``result.block``; a stored list it cannot measure is said on the card and never takes the plan down."""
    try:
        return result.block(rows, bars, bars_error, now)
    except Exception as exc:  # noqa: BLE001 - display input: said on the card
        _log.warning("tomorrow_watchlist_results_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "note": "Results could not be worked out from the stored list."}


def shown_list(row: dict | None, provisional: dict | None) -> tuple[dict | None, bool, dict | None]:
    """Owner 11 Nov 2026: (the list to show, is it the provisional one, what the after-close list changed). The
    provisional list shows while no after-close list exists for its session; once one does, that one shows with the
    changes."""
    pbody = (provisional or {}).get("body")
    if pbody and (not row or pbody["target_session"] > row["body"]["target_session"]):
        return {"body": pbody, "fired": None}, True, None
    return row, False, changes(pbody, row["body"]) if row and pbody else None


def closes_check(body: Mapping, opens: datetime | None, now: datetime, provisional: bool = False) -> dict | None:
    """T-3190: did the morning rebuild (ideas.tomorrow_watchlist morning) put the list on the settled closes? SETTLED once
    it did; WAITING before the list's session opens (the rebuild runs in shared.session's re-read spell, which ends at that
    pre-open); MISSED once the session has opened without it (the picks rest on the first, possibly pre-auction, closes);
    UNVERIFIED when the calendar cannot say when it opens. None for the in-session provisional list."""
    if provisional:
        return None
    if body.get("closes_settled"):
        return {"state": "SETTLED", "text": "Rebuilt from the settled closing prices"}
    if opens is None:
        return {"state": "UNVERIFIED", "text": "The market calendar cannot confirm the session, so the rebuild is not judged"}
    if now < opens:
        return {"state": "WAITING", "text": "Will be rebuilt from the settled closing prices before the open"}
    return {"state": "MISSED", "text": "Not rebuilt from the settled closing prices: the picks rest on the first closes"}


BATCHES_FILE = Path(__file__).resolve().parents[1] / "config" / "batches.yaml"
_BUILD_SPEC: dict[str, tuple[float, object]] = {}   # path -> (mtime, build_ist): read once per file change


def _build_spec(path: Path) -> object:
    """config/batches.yaml loop.provisional_watchlist.build_ist (the jobs loop's own trigger, jobs/jobs.py), or None."""
    mtime = path.stat().st_mtime
    hit = _BUILD_SPEC.get(str(path))
    if hit is None or hit[0] != mtime:
        import yaml
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        spec = ((doc.get("loop") or {}).get("provisional_watchlist") or {}).get("build_ist")
        hit = (mtime, spec)
        _BUILD_SPEC[str(path)] = hit
    return hit[1]


def provisional_build(now: datetime, path: Path | None = None, failed: Mapping | None = None) -> dict:
    """T-4026 (owner 17 Nov 14:10: "No list yet today. Built shortly before the close" for most of the session): when the
    in-session list is built today, from the jobs loop's own trigger (batches.yaml loop.provisional_watchlist.build_ist,
    a schedule anchor) resolved for today by the session owner (shared.session); only on an OPEN day (a holiday, a
    weekend or an unverified day: not built today). {"at": "HH:MM" | None, "state", "text"}; "built before the close"
    when the time cannot be known. T-4041: ``failed`` = today's record of a failed build (read_provisional_try): once
    the build time has passed the line says why it is not built (state FAILED)."""
    day = now.astimezone(IST).date()
    unknown = {"at": None, "state": "UNKNOWN", "text": "Built before the close"}
    try:
        sched = shared.session.load()
        if sched.day_state(day) != shared.session.OPEN:
            return {"at": None, "state": "NOT_TODAY", "text": "Not built today: no session"}
        at = shared.session.resolve_time(_build_spec(path or BATCHES_FILE), day, sched)
    except Exception:  # noqa: BLE001 - an unreadable config or calendar: the time is not claimed
        return unknown
    if at is None:
        return unknown
    hhmm = at.strftime("%H:%M")
    due = now.astimezone(IST).time().replace(tzinfo=None) < at
    if not due and failed and failed.get("built_from") == day.isoformat() and failed.get("why"):
        tries = int(failed.get("tries") or 1)
        return {"at": hhmm, "state": "FAILED", "tries": tries,
                "text": f"Due at {hhmm} today, not built: {failed['why']}"
                        + (f" (tried {tries} times)" if tries > 1 else "")}
    return {"at": hhmm, "state": "DUE" if due else "LATE",
            "text": f"Built at {hhmm} today" if due else f"Due at {hhmm} today, not built yet"}


def view(row: dict | None, previous: dict | None, gift: Mapping | None, now: datetime, *, recent: list | None = None,
         bars: Mapping | None = None, bars_error: str | None = None, provisional: dict | None = None,
         provisional_try: Mapping | None = None) -> dict:
    """The read shape. ``desk_visible`` only before the list's session opens (shared.session: 09:15 on a regular
    day); in and after that session it is the day's list, said so. ``gift``: market-data's estimate (attached only
    when it is for the list's session). ``recent`` / ``bars``: the stored lists and their recorded day candles, for how
    the last closed list did (``results``). ``provisional``: the newest in-session list (owner 11 Nov 2026,
    ``shown_list``); ``provisional_try``: the record of a failed in-session build (T-4041, read_provisional_try)."""
    now = now.astimezone(IST)
    row, is_provisional, changed = shown_list(row, provisional)
    prev = None
    if previous and previous.get("fired"):
        f = previous["fired"]
        groups = result.groups_words(f.get("groups"))   # T-3216: listed names against the rest, '' on an older record
        prev = {"session": previous["body"].get("target_session"),
                "text": " ".join(t for t in (result.fired_words(previous["body"]["target_session"], f), groups) if t),
                "groups_text": groups, **{k: f.get(k) for k in ("count", "fired", "won", "lost", "net_rupees_1_lot", "groups")}}
    base = {"label": LABEL, "advisory": ADVISORY, "previous": prev, "decision_support_only": True,
            "results": _results(recent if recent is not None else [r for r in (row,) if r], bars, bars_error, now),
            # T-4026: when today's in-session list is built (Home's empty "next session's list" line)
            "provisional_build": None if is_provisional else provisional_build(now, failed=provisional_try)}
    if not row:
        return {**base, "state": "NONE", "desk_visible": False, "picks": [], "count": 0, "target_session": None,
                "title": "Tomorrow's watchlist", "text": "Tomorrow's watchlist: not built yet (it is made after the close)"}
    body = row["body"]
    target = date.fromisoformat(body["target_session"])
    try:
        opens = shared.session.session_open_at(target)
    except Exception:  # noqa: BLE001 - an unreadable calendar: never shown as upcoming (fail closed)
        opens = None
    # the plan's first answer for the move: before the open and after the close it is the answer; in the session the
    # page's live read replaces it
    phase = live_phase(body["target_session"], now)
    picks = [{**p, "plain": plain_pick(p, is_provisional),
              "live": {"state": LIVE, "note": "Reading the live price", "triggers": []} if phase == LIVE
              else live_pick(p, body, phase, (bars or {}).get(p.get("daily_key")) or [], None, {})}
             for p in body.get("picks") or []]
    n = len(picks)
    upcoming = opens is not None and now < opens
    title = provisional_title(body, now) if is_provisional else "Tomorrow's watchlist" if upcoming \
        else "Today's watchlist (picked at the last close)" if target == now.date() else "Last watchlist"
    tail = " for today" if upcoming and target == now.date() else ""
    # owner, 7 Nov 2026 ("i only see previous data here"): the card says which session the list is for and which close made it
    built = body.get("built_from")
    count_words = f"{n} pick{'' if n == 1 else 's'}"
    source = f", from {result.day_words(built)}'s close" if built else ""
    heading = f"{title}: {count_words}" if is_provisional else f"For {result.day_words(body['target_session'])}{source}: {count_words}"
    out = {**base, "state": "UPCOMING" if upcoming else "PAST", "desk_visible": upcoming, "title": title,
           "text": f"{title}: {count_words}{tail}", "heading": heading, "count": n, "picks": picks,
           "target_session": body["target_session"], "built_from": body.get("built_from"), "built_at": body.get("built_at"),
           "notes": body.get("notes") or [], "fired": row.get("fired"), "gap": None,
           # owner 11 Nov 2026: the in-session list, its overnight note, and what the after-close list changed
           "provisional": is_provisional, "data_to": body.get("data_to") if is_provisional else None,
           "overnight": str(body.get("overnight") or "") if is_provisional else "", "changes": changed,
           "closes": closes_check(body, opens, now, is_provisional)}
    if gift and gift.get("status") == "OK" and gift.get("target_session") == body["target_session"] \
            and isinstance(gift.get("implied_gap_pct"), (int, float)):
        gap = float(gift["implied_gap_pct"])
        out["gap"] = {"implied_gap_pct": gap, "as_of": gift.get("gift_at"), "label": gift.get("label") or "RESEARCH",
                      "line": f"GIFT NIFTY points to an open about {result.signed(gap, 1)} from the last close. "
                              "This is a rough guess."}
        for p in picks:
            first = (p.get("types") or [{}])[0]
            # a gap that shows as 0.0% points neither way: no "higher open (+0.0%)" note
            if round(gap, 1) and first.get("level") is not None and (gap > 0) == (result.direction(first) == "up"):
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
        out = {"row": row, "previous": previous, "provisional": read_provisional(ledger),
               "provisional_try": read_provisional_try(ledger)}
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
               bars_error=rows.get("bars_error"), provisional=rows.get("provisional"),
               provisional_try=rows.get("provisional_try"))
    return {**out, "stream_list": stream_view(rows.get("stream_list"), out.get("target_session"), out["desk_visible"])}
