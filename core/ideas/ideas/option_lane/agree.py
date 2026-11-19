"""T-4054 (owner 17 Nov 2026: "Buy SAGILITY NOV 45 CE- multiple such alerts"): one contract = one card and one alert.

A signal of ANY source on a contract that already has a lane alert running this session (sent or still confirming, and
not yet at its own exit: owner 16 Nov "Keep until exit") joins that alert like a same-side My strategy signal
(record.record: one lane log row naming its idea, no new idea, card or alert). After that alert's own exit (its track
CLOSED / EXPIRED, or the idea itself CLOSED in the store) a new setup on the contract is a new trade and alerts again.
The card names the rules that agree (``agreeing``) in plain words (``rule_name``). Read-only helpers of the lane log.
"""
from __future__ import annotations

import os
from pathlib import Path

from ideas.ideas.option_lane.fire import MY_STRATEGY

_ENDED_SQL = ("SELECT COUNT(*) > 0 FROM alert_lifecycle a WHERE a.session=l.session AND a.idea_id=l.idea_id AND"
              " a.state IN ('CLOSED','EXPIRED')")
_CLOSED_SQL = "SELECT COUNT(*) > 0 FROM ideas i WHERE i.idea_id=l.idea_id AND i.status='CLOSED'"


def not_offered_id(conn, t, session) -> tuple[str, bool]:
    """T-3892 (live 17 Nov: 81 NOT_OFFERED info rows in a session, often 2-3 per symbol at one close; they pushed the alert latency
    p90 to 1,043 s): (event id, said). ONE inbox row per underlying, side and candle close, whichever rules failed on it; a later
    trigger of that close gets its own id with no inbox row behind it (its reason stays in the lane log; the Desk lists it as a
    lane row) and ``said`` True."""
    from ideas.ideas.lifecycle import stable_id
    group = stable_id("option_lane", "not_alerted", session.isoformat(), t.root, t.side, t.bar_close_at.isoformat())
    said = conn.execute("SELECT 1 FROM notification_inbox WHERE event_id=?", (group,)).fetchone() is not None
    return (stable_id("option_lane", t.trigger_id, "not_alerted") if said else group), said


def alerted_contract(conn, mode: str, session: str, tradingsymbol: str | None) -> str | None:
    """The idea id of the session's first lane alert on this contract (a lane alert is always a buy) that was sent or is
    still confirming and has not reached its own exit, or None."""
    from ideas.ideas.option_lane.record import ALERTED, _unsent
    if not tradingsymbol:
        return None
    unsent = _unsent(conn)
    # its track ended, or the idea itself closed (the store's own record, also where no Desk pass runs: a replay)
    ended = f"({_ENDED_SQL}) OR ({_CLOSED_SQL})" if unsent != "0" else f"({_CLOSED_SQL})"
    row = conn.execute(f"SELECT idea_id FROM option_lane_log l WHERE mode=? AND session=? AND tradingsymbol=? AND state=?"
                       f" AND idea_id IS NOT NULL AND NOT {unsent} AND NOT ({ended}) ORDER BY fired_at LIMIT 1",
                       (mode, session, tradingsymbol, ALERTED)).fetchone()
    return None if row is None else row[0]


def rule_name(source: str | None, family: str | None, strategies=None) -> str:
    """A rule's plain name for the card's "Rules that agree": a My strategy setup by its own name, any other rule by its
    source's words and its family in lower-case words ("Index · staged breakout"). Never a code."""
    from ideas.ideas.option_lane.record import SOURCE_WORDS
    if source == MY_STRATEGY:
        found = strategies.by_family(family) if strategies is not None else None
        return found.name if found is not None else SOURCE_WORDS[MY_STRATEGY]
    words = SOURCE_WORDS.get(str(source or ""), "")
    fam = str(family or "").lower().replace("_", " ").strip()
    return " · ".join(x for x in (words, fam) if x) or "Rule"


_NAMES: dict = {}


def strategy_names():
    """The setups file as my_strategies.parse_file reads it, for the rules' names only (every Desk build asks: read again
    only when the file changed); None when it cannot be read (a My strategy is then named by its source)."""
    try:
        from ideas.ideas import my_strategies
        path = Path(os.environ.get(my_strategies.CONFIG_ENV) or my_strategies.DEFAULT_CONFIG)
        stamp = (str(path), path.stat().st_mtime_ns)
        if _NAMES.get("stamp") != stamp:
            _NAMES.update(stamp=stamp, settings=my_strategies.parse_file(path))
        return _NAMES["settings"]
    except Exception:  # noqa: BLE001 - names only
        return None


def agreeing(store, session: str) -> dict[str, list[str]]:
    """{idea id: the plain names of the rules that agree on its alert, first first}: the rule that alerted and every later
    signal that joined it (same contract, or a same-side My strategy). One name per rule (a rule firing again on a later
    close is the same rule)."""
    from ideas.ideas.option_lane.record import ALERTED, REFUSED, SAME_SIDE_CHECK
    strategies = strategy_names()
    with store.connect() as conn:
        rows = conn.execute("SELECT idea_id, source, family FROM option_lane_log WHERE mode=? AND session=? AND idea_id IS"
                            " NOT NULL AND (state=? OR (state=? AND failed_check=?)) ORDER BY fired_at, id",
                            (store.mode, session, ALERTED, REFUSED, SAME_SIDE_CHECK)).fetchall()
    out: dict[str, list[str]] = {}
    for idea_id, source, family in rows:
        names = out.setdefault(str(idea_id), [])
        if (name := rule_name(source, family, strategies)) not in names:
            names.append(name)
    return out


_SETUP_KEY = ("source", "family", "symbol", "side", "tradingsymbol", "bar_close_at", "state", "failed_check", "words")


def one_per_setup(rows: list[dict], alerted: str) -> list[dict]:
    """T-4016 (the root of T-3914; live 17 Nov 2026: 32 of 205 Info rows were exact pairs): the lane logs one row per
    trigger, and one rule can trigger twice on one candle (two levels of one underlying broken together), picking the
    same contract with the same outcome and words. Those are one setup: the first is kept and carries ``triggers`` (how
    many), so the Desk's rows and its "N setups today" count read one list. An alert is never folded (one alert per
    contract is this module's own rule)."""
    out, first = [], {}
    for row in rows:
        key = None if row.get("state") == alerted else tuple(row.get(k) for k in _SETUP_KEY)
        kept = first.get(key) if key is not None else None
        if kept is not None:
            kept["triggers"] = kept.get("triggers", 1) + 1
            continue
        if key is not None:
            first[key] = row
        out.append(row)
    return out
