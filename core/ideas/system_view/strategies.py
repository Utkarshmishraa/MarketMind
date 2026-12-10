"""System > Strategies (owner MVP 028, 11 Nov 2026): the options lane's strategies on one prepared part, read-only.

One body answers "is the lane fine, and why is it quiet?":

* collector     health and coverage: the collector's GET /health ``raw_capture`` block (subscribed against intended F&O
                contracts, the largest gaps by underlying and expiry, its own verdict) and the WebSocket state;
* freshness     the newest update's age, the market data state, the session minutes with no update at all, the symbols
                with an open gap;
                T-4244: also the plan (planned, left-out contracts and why, the rotation), each index's own state and
                stored ticks, and the stocks' stored 1-minute bars of the last session;
* lane          T-4244: the session's candidates split into alerted, retried and refused, every refusal reason with its
                count and share, the lane's own limits (ideas.yaml option_lane) and the usual alert count of the
                earlier sessions;
* regime        NIFTY's regime as the lane read it at its newest decision (the lane log's audit: the state, the label,
                the previous one and the reason) and when it last changed today;
* scenarios     every entry of the scenario registry (option_lane.scenarios of config/ideas.yaml, the live config with
                the owner's switches, exactly as the lane reads it): enabled, maturity, version, config hash; with the
                session's alerts and refusals by scenario and the top refusal reasons (the lane log);
* maturity      experimental / shadow-validated / approved, with which are switched on;
* capacity      the lane's alerts still open against its open-alert cap (ideas.yaml option_lane.max_open_alerts, the
                number the lane itself enforces: stock alerts only, one slot per minute and side), the slots held now,
                the alerts the cap refused, and each scenario's session alert budget;
* performance   the research registry's strategies and experiments (the write-once JSON files that
                core/backtest/research/registry.py writes, read as files: no research code imported), each experiment
                with the label it was recorded with; every result there was judged on the days it was tuned on, so the
                block says
                "post-initial-tuning comparison — not independent validation".
* registration  (MM-MVP-026) whether each scenario config hash resolves to a research-registry record (the nightly
                scenario_records job writes one per hash): the session's alerts whose scenario hash has no record and
                the configured scenarios with none are flagged "unregistered"; a registry that could not be read says
                so (never "registered").

The verdict tells "no opportunity" (data flowing, nothing qualified) apart from "data failure" (capture failing, the
regime unknown, prices that could not be read): it never says a quiet market when a source could not be read. Each
block is built alone; one that fails says "could not be read" with the reason and the others still show.

Time: shared.session (data_collection.phase_of, the one session owner) and ideas.clock. Read-only: nothing here writes,
fetches from Kite or places, modifies or cancels an order.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ideas import family_standing

SCHEMA = "mm.strategy_status.v1"
POST_TUNING_WORDS = "post-initial-tuning comparison — not independent validation"
TOP_REASONS = 3
GAP_ROWS = 5
EXPERIMENTS_SHOWN = 5

# the lane log's failed_check (record.LOG_ONLY_CHECKS, check.TESTS, qualify) and final states, in plain words
CHECK_WORDS = {
    "qualification": "setup did not qualify", "regime": "NIFTY's regime vetoed it",
    "daily_list_full": "today's short list was full", "scenario": "scenario conditions not met",
    "scenario_data": "data could not be used", "scenario_budget": "the scenario's alerts for today were used",
    "scenario_priority": "a higher-priority scenario took it", "scenario_off": "scenario switched off",
    "same_side": "joined an earlier alert", "price": "could not read the quote", "spread": "spread too wide",
    "data": "could not read the bars",
    "oi": "open interest too low", "time": "too close to the close", "volume": "volume too low",
    "depth": "too little depth at the best price", "open_cap": "the open-alert cap was full",
}
STATE_WORDS = {"NO_CONTRACT": "no contract for the rule", "NO_LEVELS": "levels could not be set",
               "MISSED": "decided too late"}
# refusals that say the DATA failed, not the market (a price not read, a regime that could not be classified)
DATA_CHECKS = frozenset({"scenario_data", "price"})
DATA_STATES = frozenset({"MISSED"})
FINAL = ("ALERTED", "REFUSED", "MISSED", "NO_CONTRACT", "NO_LEVELS")

MARKET_WORDS = {"MARKET_DATA_LIVE": "Live", "PARTIAL_DATA": "Partly live", "DATA_STALE": "Stale",
                "RECONNECTING": "Reconnecting", "SESSION_CLOSED": "Market closed", "SESSION_INVALID": "Kite login needed",
                "UNAVAILABLE": "No data", "RECOVERING_GAP": "Refilling a gap"}
ENGINE_WORDS = {"baseline": "Live rule", "rule": "Rule", "policy": "Transition policy"}
MATURITY_WORDS = {"experimental": "Experimental", "shadow-validated": "Shadow-validated", "approved": "Approved"}
STATE_NAMES = {"uptrend": "Uptrend", "downtrend": "Downtrend", "sideways": "Sideways",
               "bullish_transition": "Bullish transition", "bearish_transition": "Bearish transition",
               "uncertain": "Uncertain", "unknown": "Unknown"}
OTHER = "other"   # lane decisions with no scenario (a vetoed or unknown regime)


class Failed:
    """A source that could not be read, with the reason (each block says so; never an empty answer)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason


def _attempt(read: Callable[[], Any]) -> Any:
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - one source failing is that block's "could not be read", never the page
        return Failed(f"{type(exc).__name__}: {exc}"[:200])


def _unread(what: str, why: str) -> dict:
    return {"status": "unavailable", "reason": f"{what} could not be read: {why}"}


# ------------------------------------------------------------------------------------------------ reads kept between builds
# Live 20 Nov 2026 (lead finding, no ticket yet: this part's build went from 154 ms to 1.5-4.3 s after the plain-words System cards joined): every
# build, every 30 s, re-read what a finished session never changes again (ten sessions of lane counts, the whole session's
# lane log with seven JSON paths a row, the write-once research files, the stock bar folders). Now each is read once and only
# what can have changed is read again. One lock: the part is built one build at a time, tests may build from threads.
_KEPT = threading.Lock()
_HISTORY_KEPT: dict[tuple, list[dict]] = {}     # (database, mode, session) -> the earlier sessions' counts: final once read
_ROWS_KEPT: dict[tuple, dict] = {}              # (database, mode, session) -> {"last": newest log id read, "rows": [(id, row)]}
_ALERTS_KEPT: dict[tuple, tuple[float, list[dict]]] = {}   # (database, mode, session) -> (read time, the alerts) of a FINISHED session
_REGISTRY_KEPT: dict[str, tuple] = {}           # file -> ((mtime_ns, size), its parsed body): the files are write-once
_BARS_KEPT: dict[tuple, tuple[float, dict]] = {}   # (root, day, previous) -> (monotonic read time, the counts)
SESSIONS_KEPT = 3
BARS_KEPT_S = 600.0     # UNCALIBRATED technical bound: a closed day's stored bar folders change only when a repair or backfill adds one;
#                         a finished session's alert chain gains a "first shown" time only when a tab is opened on it later


def _kept_key(store, session: str) -> tuple:
    return (str(store.database_path), store.mode, session)


def _trim(kept: dict) -> None:
    """Keep the newest SESSIONS_KEPT sessions of one cache (the key's last part is the session)."""
    for key in sorted(kept, key=lambda k: k[-1])[:-SESSIONS_KEPT]:
        del kept[key]


# ------------------------------------------------------------------------------------------------ collector + freshness
def market_state(engine: dict) -> str:
    """The collector's ``market_data_state`` is the stocks' own session: SESSION_CLOSED once stocks stop, while futures
    and options still trade (T-4046, live 10 Dec 2026 15:31: "market data is market closed in session"). Then its
    per-segment ``readiness`` (``in_session``: any stream segment trading) says how the feed is."""
    state = str(engine.get("market_data_state") or "")
    ready = engine.get("readiness") if isinstance(engine.get("readiness"), dict) else {}
    if state != "SESSION_CLOSED" or not ready.get("in_session"):
        return state
    return {"READY": "MARKET_DATA_LIVE", "NOT_READY": "DATA_STALE"}.get(str(ready.get("state")), state)


def late_ticks(block: Any) -> dict | None:
    """T-3596: the collector's /health ``late_ticks`` (T-3375: ticks dropped because their minute's bar had already
    closed, this run): the total and up to 10 symbols with most. None when the collector does not report it."""
    if not isinstance(block, dict) or block.get("total") is None:
        return None
    top = [{"symbol": str(r.get("symbol")), "count": int(r.get("count") or 0)}
           for r in (block.get("top") or [])[:10] if isinstance(r, dict) and r.get("symbol")]
    return {"total": int(block.get("total") or 0), "top": top}


KIND_WORDS = {"OPT": "options", "FUT": "futures"}
SIDE_WORDS = {"CE": "calls", "PE": "puts"}


def _expiry_words(expiry: Any) -> str:
    """'2026-12-31' -> '31 Dec' (a gap is a listed, unexpired contract group: the day and month name it)."""
    try:
        return datetime.strptime(str(expiry), "%Y-%m-%d").strftime("%d %b").lstrip("0")
    except ValueError:
        return str(expiry or "")


def gap_row(g: dict, rotating: bool) -> dict:
    """T-3710: one coverage gap in plain words, naming its contract group ("SENSEX 31 Dec options"), how many of it the
    collector does not watch now, and whether they take turns in the rotating window (the plan cannot hold them all)."""
    count = int(g.get("not_subscribed") or 0)
    kind = str(g.get("kind") or "")
    from shared.contracts.kite_names import INDEX_LABELS
    underlying = str(g.get("underlying") or "")   # T-4055 (live 19 Nov 2026: "NIFTYNXT50 23 Nov options"): an index by its plain name
    group = " ".join(x for x in (INDEX_LABELS.get(underlying.upper(), underlying), _expiry_words(g.get("expiry")),
                                  KIND_WORDS.get(kind, kind.lower())) if x)
    text = f"{group}: {count:,} not watched" + (" (rotating)" if rotating else "")
    return {"label": group, "text": text, "count": count}


def indexes_block(engine: dict | None, held: dict | None) -> dict:
    """T-4244 (owner 19 Nov 2026: "I don't see any useful information in here"): the nine recorded indexes, each with
    the collector's own verdict (``index_feed`` of its /health: ticking / silent / series behind / not judged off-market,
    with the time of its newest tick and since when it is silent) and the newest session its ticks are stored for (the
    data volume's folder names: they survive a collector restart, the in-memory tick time does not)."""
    from shared.contracts.kite_names import INDEX_LABELS, INDEX_SPOT_NAMES
    feed = (engine or {}).get("index_feed")
    fed = {str(r.get("symbol")): r for r in (feed or {}).get("indices") or [] if isinstance(r, dict)}
    rows = []
    for root, spot in INDEX_SPOT_NAMES.items():
        r = fed.get(spot) or {}
        days = sorted((held or {}).get(root) or {})
        rows.append({"label": INDEX_LABELS[root], "state": r.get("state"), "last_tick": r.get("last_tick"),
                     "last_bar": r.get("last_bar"), "since": r.get("since"), "newest_day": days[-1] if days else None})
    return {"total": len(rows), "judged": isinstance(feed, dict), "stored_read": held is not None, "rows": rows}


def stock_bars(root: Path | None, day: str | None, previous: str | None) -> dict | None:
    """The stocks with 1-minute bars stored for ``day`` against the ones that had the day before (``previous``): the
    ``symbol=X/date=D`` folders of the engine's bar store, by name only (an index spot is not a stock). None when the
    store or a day is not known."""
    if root is None or not day:
        return None
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    base = Path(root) / "market_minds" / "bars_1m"
    if not base.is_dir():
        return None
    with _KEPT:
        held = _BARS_KEPT.get((str(root), day, previous))
    if held is not None and time.monotonic() - held[0] < BARS_KEPT_S:
        return dict(held[1])
    spots = {f"symbol={spot.replace(' ', '_')}" for spot in INDEX_SPOT_NAMES.values()} | \
        {f"symbol={spot}" for spot in INDEX_SPOT_NAMES.values()}
    have = usual = 0
    with os.scandir(base) as entries:
        for entry in entries:
            if not entry.is_dir() or not entry.name.startswith("symbol=") or entry.name in spots:
                continue
            have += os.path.isdir(os.path.join(entry.path, f"date={day}"))
            usual += bool(previous) and os.path.isdir(os.path.join(entry.path, f"date={previous}"))
    counts = {"day": day, "have": have, "usual": usual, "previous": previous}
    with _KEPT:
        _BARS_KEPT[(str(root), day, previous)] = (time.monotonic(), counts)
        for old in sorted(_BARS_KEPT, key=lambda k: k[1])[:-SESSIONS_KEPT]:
            del _BARS_KEPT[old]
    return dict(counts)


def _by_kind(block: Any) -> dict:
    """{options, futures: contracts listed}: the collector's coverage ``by_kind`` (OPT / FUT)."""
    block = block if isinstance(block, dict) else {}
    return {name: int((block.get(kind) or {}).get("intended") or 0) for kind, name in (("OPT", "options"), ("FUT", "futures"))}


# the capture classes the plan leaves out (collector.instruments.CLASSES 4 and 5), as the coverage ``tiers`` name them
NOT_PLANNED_TIERS = ("wings", "futures", "other_options")


def _not_planned(tiers: Any) -> dict:
    """{tier: contracts the day's plan leaves out}: the wings (far strikes of the near expiries), the futures beyond the
    near months and every other option (later expiries, strikes far from the price)."""
    tiers = tiers if isinstance(tiers, dict) else {}
    return {name: int((tiers.get(name) or {}).get("not_planned") or 0) for name in NOT_PLANNED_TIERS}


def collector_block(engine: dict | None, engine_error: str | None, phase: str, resting: str | None,
                    indices: dict | None = None) -> dict:
    """The collector's health and coverage (raw capture's own verdict, the coverage record's gaps). ``indices``: the
    stored ticks per index (data_collection.index_sessions), for the indexes line."""
    if engine is None:
        if resting:
            # T-4260: the first off-session build has not asked the collector yet (it is never waited for): not "resting"
            return {"status": "ok", "word": "Being read" if engine_error == NOT_ASKED else "Resting", "tone": "info",
                    "text": resting, "coverage": None, "gaps": [], "indexes": indexes_block(None, indices)}
        return _unread("The collector", f"it did not answer ({engine_error or 'no reply'})")
    ws = engine.get("ws") or {}
    raw = engine.get("raw_capture")
    out = {"status": "ok", "ws": ws.get("state"), "reconnects_today": ws.get("reconnects_today"),
           "market_data": MARKET_WORDS.get(market_state(engine), engine.get("market_data_state")),
           "late_ticks": late_ticks(engine.get("late_ticks")), "indexes": indexes_block(engine, indices),
           "symbols": {k: int(v or 0) for k, v in (engine.get("symbols") or {}).items()
                       if k in ("subscribed", "ticking", "seen", "gap_open")}}
    if not isinstance(raw, dict) or not raw.get("word"):
        return {**out, "word": "Not reporting", "tone": "watch", "coverage": None, "gaps": [],
                "text": "the collector reports no raw capture (switched off, or an older collector)"}
    cov = raw.get("coverage") or {}
    tone = {"act": "act", "check": "watch"}.get(str(raw.get("level")), "info")
    rotating = isinstance(cov.get("rotation"), dict) and bool(cov["rotation"].get("today"))
    gaps = [gap_row(g, rotating) for g in (cov.get("gaps") or [])[:GAP_ROWS]]
    coverage = None
    if cov.get("intended"):
        coverage = {"intended": int(cov["intended"]), "subscribed": int(cov.get("subscribed") or 0),
                    "received": int(cov.get("received") or 0), "not_subscribed": int(cov.get("not_subscribed") or 0),
                    "pct": cov.get("subscribed_pct"), "gap_groups": int(cov.get("gap_groups") or 0),
                    "planned": int(cov.get("planned") or 0), "by_kind": _by_kind(cov.get("by_kind")),
                    "not_planned": _not_planned(cov.get("tiers"))}
        rot = cov.get("rotation") if isinstance(cov.get("rotation"), dict) else {}
        if rot.get("today"):   # T-3579: the contracts the plan cannot hold, a window of them each session day
            coverage["rotation"] = {k: int(rot.get(k) or 0) for k in ("today", "pool", "subscribed", "seen",
                                                                       "never_rotated")}
            coverage["rotation"]["cycle_sessions"] = rot.get("cycle_sessions")
            coverage["rotation"]["oldest_day"] = rot.get("oldest_day")
    return {**out, "word": str(raw["word"]), "tone": tone, "text": str(raw.get("text") or ""),
            "checks": list(raw.get("checks") or []), "coverage": coverage, "gaps": gaps}


def freshness_block(engine: dict | None, engine_error: str | None, phase: str, resting: str | None) -> dict:
    """How fresh the data is and which session minutes had no update at all."""
    if engine is None:
        if resting:
            return {"status": "ok", "word": "Market closed", "tone": "info", "text": resting, "missing": None}
        return _unread("Data freshness", f"the collector did not answer ({engine_error or 'no reply'})")
    raw = engine.get("raw_capture") if isinstance(engine.get("raw_capture"), dict) else {}
    updates = raw.get("updates") or {}
    age = updates.get("last_update_age_s", engine.get("last_tick_age_s"))
    missing = raw.get("missing_minutes") or {}
    syms = engine.get("symbols") or {}
    state = market_state(engine)
    word = MARKET_WORDS.get(state, state or "Unknown")
    gap_open = int(syms.get("gap_open") or 0)
    count = int(missing.get("count") or 0)
    if phase != "session":
        tone, text = "info", "market closed: the last good data"
    elif state != "MARKET_DATA_LIVE" or engine.get("status") == "DISABLED":
        tone, text = "act", f"market data is {word.lower()} in session"
    elif count or gap_open:
        tone, text = "watch", "data is live; some minutes or symbols have a gap"
    else:
        tone, text = "info", "data is live"
    if phase != "session":
        # T-4164 (live 19 Nov, market closed 17 h: 'Last update 0 s ago, Minutes missing 0'): nothing updates and no
        # session minute is due off-session, so neither an age nor a minute count is said
        return {"status": "ok", "word": word, "tone": tone, "text": text, "missing": None, "gap_open": 0, "gap_sample": []}
    return {"status": "ok", "word": word, "tone": tone, "text": text,
            "last_update_age_s": age, "missing": {"count": count, "sample": list(missing.get("sample") or [])[:10]},
            "gap_open": gap_open, "gap_sample": list(syms.get("gap_sample") or [])[:10]}


# ---------------------------------------------------------------------------------------------------------- lane log
def lane_rows(store, session: str) -> list[dict]:
    """The session's lane log, one dict a row, with the audit's scenario and regime (json_extract: no row parsed).
    20 Nov 2026: the log is append-only, so a build reads only the rows written since the last one (``id`` past the newest read)
    and keeps the earlier ones; a finished session is read once. Same rows, same order (fired_at, then id) as one read."""
    key = _kept_key(store, session)
    with _KEPT:
        held = _ROWS_KEPT.get(key) or {"last": 0, "rows": []}
    with store.connect() as conn:
        cur = conn.execute(
            "SELECT id, trigger_id, state, failed_check, source, family, words, bar_close_at, fired_at, symbol, side,"
            " json_extract(quote_json, '$.audit.scenario.id'), json_extract(quote_json, '$.audit.regime.state'),"
            " json_extract(quote_json, '$.audit.regime.current'), json_extract(quote_json, '$.audit.regime.previous'),"
            " json_extract(quote_json, '$.audit.regime.change_reason'), json_extract(quote_json,"
            " '$.audit.scenario.config_hash') FROM option_lane_log WHERE mode=? AND session=? AND id>?"
            " ORDER BY id", (store.mode, session, held["last"]))
        keys = ("trigger_id", "state", "failed_check", "source", "family", "words", "bar_close_at", "fired_at",
                "symbol", "side", "scenario", "regime_state", "regime_current", "regime_previous", "regime_reason",
                "scenario_hash")
        new = [(row[0], dict(zip(keys, row[1:]))) for row in cur.fetchall()]
    if new:
        rows = sorted([*held["rows"], *new], key=lambda r: (r[1]["fired_at"], r[0]))
        held = {"last": max(r[0] for r in new), "rows": rows}
        with _KEPT:
            _ROWS_KEPT[key] = held
            _trim(_ROWS_KEPT)
    return [row for _id, row in held["rows"]]


def lane_session(store, today: str) -> str | None:
    """Today when the lane decided anything today, else the newest session with a decision (labelled as such)."""
    with store.connect() as conn:
        row = conn.execute("SELECT MAX(session) FROM option_lane_log WHERE mode=? AND session<=?",
                           (store.mode, today)).fetchone()
    return row[0] if row and row[0] else None


def scenario_of(row: dict) -> str:
    family = str(row.get("family") or "")
    if row.get("source") == "scenario" and family.startswith("SCENARIO_"):
        return family.removeprefix("SCENARIO_")
    return str(row.get("scenario") or OTHER)


def reason_of(row: dict) -> str:
    if row["state"] in STATE_WORDS:
        return STATE_WORDS[row["state"]]
    check = row.get("failed_check")
    if check == "regime" and _regime_unknown(row):
        return "NIFTY's regime could not be read"
    return CHECK_WORDS.get(str(check), str(check or "not alerted"))


def _regime_unknown(row: dict) -> bool:
    label = row.get("regime_current") or row.get("regime_state")
    return label in (None, "unknown") or "unknown" in str(row.get("words") or "").lower()


def is_data_refusal(row: dict) -> bool:
    """A refusal caused by data (a price not read, data unusable, the regime not classified), not by the market."""
    return (row.get("failed_check") in DATA_CHECKS or row["state"] in DATA_STATES
            or (row.get("failed_check") == "regime" and _regime_unknown(row)))


def decisions(rows: list[dict]) -> list[dict]:
    """One row a trigger: its final decision, else its newest retry (still being tried)."""
    by: dict[str, dict] = {}
    for row in rows:
        held = by.get(row["trigger_id"])
        if held is None or row["state"] in FINAL or held["state"] not in FINAL:
            by[row["trigger_id"]] = row
    return list(by.values())


def tally(rows: list[dict]) -> dict[str, dict]:
    """{scenario: {alerts, refusals, data_refusals, retrying, reasons Counter, alerted_by Counter}} of the session's
    decisions; ``alerted_by`` counts the alerts per (underlying, side), the scenario budget's unit (T-3693)."""
    out: dict[str, dict] = defaultdict(lambda: {"alerts": 0, "refusals": 0, "data_refusals": 0, "retrying": 0,
                                                "reasons": Counter(), "alerted_by": Counter()})
    for row in decisions(rows):
        t = out[scenario_of(row)]
        if row["state"] == "ALERTED":
            t["alerts"] += 1
            t["alerted_by"][(str(row.get("symbol") or ""), str(row.get("side") or ""))] += 1
        elif row["state"] not in FINAL:
            t["retrying"] += 1
        else:
            t["refusals"] += 1
            t["data_refusals"] += is_data_refusal(row)
            t["reasons"][reason_of(row)] += 1
    return out


def _reasons(counter: Counter, n: int = TOP_REASONS) -> list[dict]:
    return [{"text": text, "count": count} for text, count in counter.most_common(n)]


HISTORY_SESSIONS = 10   # the earlier sessions the "usual" count is the middle of
HISTORY_DAYS = 21       # calendar days back that hold them (ten sessions plus weekends and holidays)


def reason_key(row: dict) -> str:
    """The stable name of a refusal's reason (the lane log's failed_check, or the final state, or the regime read as
    unknown): the web words each one with the limit the lane was set to."""
    if row["state"] in STATE_WORDS:
        return str(row["state"])
    check = row.get("failed_check")
    if check == "regime" and _regime_unknown(row):
        return "regime_unknown"
    return str(check or "other")


def lane_history(store, session: str, n: int = HISTORY_SESSIONS) -> list[dict]:
    """T-4244: the lane's alerts and candidates in each of the ``n`` sessions before ``session`` that had a decision, newest
    first (one decision a trigger, as ``decisions`` counts)."""
    from datetime import date, timedelta
    key = (*_kept_key(store, session), n)
    with _KEPT:
        held = _HISTORY_KEPT.get(key)
    if held is not None:   # 20 Nov 2026: the sessions BEFORE ``session`` are finished: their counts never change
        return [dict(h) for h in held]
    since = (date.fromisoformat(session) - timedelta(days=HISTORY_DAYS)).isoformat()   # bounds the scan: ten sessions fit
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT session, COUNT(DISTINCT trigger_id), COUNT(DISTINCT CASE WHEN state='ALERTED' THEN trigger_id END)"
            " FROM option_lane_log WHERE mode=? AND session<? AND session>=? GROUP BY session ORDER BY session DESC"
            " LIMIT ?", (store.mode, session, since, n)).fetchall()
    out = [{"session": r[0], "candidates": int(r[1]), "alerts": int(r[2])} for r in rows]
    with _KEPT:
        _HISTORY_KEPT[key] = out
        for old in sorted(_HISTORY_KEPT, key=lambda k: k[2])[:-SESSIONS_KEPT]:
            del _HISTORY_KEPT[old]
    return [dict(h) for h in out]


def _middle(values: list[int]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return float(ordered[mid]) if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def lane_block(rows: list[dict] | Failed, session: str | None, history: list[dict] | Failed | None,
               lane: dict | Failed | None) -> dict:
    """T-4244 (owner 19 Nov 2026, the Lane now card: "setup did not qualify 149; spread too wide 115 ..." with no total, no
    share and no limit): ALL the session's candidates (one decision a trigger) split into alerted, still being retried and
    refused, the refusals by reason with their count and share of every candidate, the limits the lane was set to (read
    from its own settings, never invented) and the usual alert count of the earlier sessions."""
    if isinstance(rows, Failed):
        return _unread("The lane's decisions", rows.reason)
    decided = decisions(rows)
    counts: Counter = Counter()
    words: dict[str, str] = {}
    alerts = retrying = 0
    for row in decided:
        if row["state"] == "ALERTED":
            alerts += 1
        elif row["state"] not in FINAL:
            retrying += 1
        else:
            key = reason_key(row)
            counts[key] += 1
            words.setdefault(key, reason_of(row))
    total = len(decided)
    reasons = [{"key": key, "text": words[key], "count": count, "pct": round(100.0 * count / total)}
               for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    usual = None
    if isinstance(history, list) and history:
        usual = {"sessions": len(history), "alerts": _middle([h["alerts"] for h in history]),
                 "low": min(h["alerts"] for h in history), "high": max(h["alerts"] for h in history),
                 "candidates": _middle([h["candidates"] for h in history])}
    return {"status": "ok", "session": session, "candidates": total, "alerts": alerts, "retrying": retrying,
            "refused": sum(counts.values()), "reasons": reasons, "usual": usual,
            "limits": lane.get("limits") if isinstance(lane, dict) else None}


def regime_block(rows: list[dict] | Failed, session: str | None, today: str) -> dict:
    """NIFTY's regime at the lane's newest decision and its last change today (the lane log's audit)."""
    if isinstance(rows, Failed):
        return _unread("NIFTY's regime", rows.reason)
    read = [r for r in rows if r.get("regime_state") or r.get("regime_current")]
    if not read:
        return {"status": "ok", "word": "Not read yet", "tone": "info", "state": None, "last_change": None,
                "text": "the lane reads NIFTY's regime at each trigger; no trigger yet" + ("" if session == today
                                                                                          else " today")}
    read.sort(key=lambda r: (str(r["bar_close_at"]), str(r["fired_at"])))
    last = read[-1]
    label = lambda r: r.get("regime_current") or r.get("regime_state")   # noqa: E731 - the classifier's label
    change = None
    for before, after in zip(read, read[1:]):
        if label(before) != label(after):
            change = {"at": after["bar_close_at"], "from": STATE_NAMES.get(label(before), label(before)),
                      "to": STATE_NAMES.get(label(after), label(after))}
    state = last.get("regime_state") or label(last)
    unknown = label(last) in (None, "unknown")
    return {"status": "ok", "word": STATE_NAMES.get(state, state), "tone": "act" if unknown else "info",
            "state": state, "current": label(last), "previous": last.get("regime_previous"),
            "reason": last.get("regime_reason"), "read_at": last["bar_close_at"], "last_change": change,
            "text": ("NIFTY's regime could not be read: no lane alert" if unknown
                     else f"NIFTY {STATE_NAMES.get(state, state).lower()} at the lane's last decision")}


# ---------------------------------------------------------------------------------------------------------- scenarios
def scenarios_block(book: Any, counts: dict[str, dict] | Failed, recorded: set | None = None) -> dict:
    """Every registry entry with its switch, maturity, version and config hash, and the session's decisions by scenario.
    ``recorded``: the research registry's config hashes (None = not read: ``registered`` is then None, never False)."""
    if isinstance(book, Failed):
        return _unread("The scenario settings", book.reason)
    if book is None:
        return {"status": "ok", "rows": [], "baseline": None, "other": None,
                "text": "no scenario block in the settings: the baseline lane runs alone"}
    rows = []
    for s in sorted(book.scenarios.values(), key=lambda x: (x.engine != "baseline", x.settings.get("priority", 0)
                                                             if x.engine == "rule" else 0, x.scenario_id)):
        risk = s.settings.get("risk") if isinstance(s.settings.get("risk"), dict) else {}
        row = {"id": s.scenario_id, "name": s.name, "engine": ENGINE_WORDS.get(s.engine, s.engine),
               "enabled": bool(s.enabled), "maturity": MATURITY_WORDS.get(s.maturity, s.maturity),
               "version": s.version, "config_hash": s.config_hash, "problem": s.problem,
               "regimes": list(s.settings.get("regimes") or ([s.settings["regime"]] if s.settings.get("regime") else [])),
               "budget": risk.get("max_alerts_per_session"),
               "registered": None if recorded is None else s.config_hash in recorded}
        if isinstance(counts, Failed):
            row.update(decisions_read=False)
        else:
            t = counts.get(s.scenario_id) or {"alerts": 0, "refusals": 0, "data_refusals": 0, "retrying": 0,
                                               "reasons": Counter()}
            row.update(decisions_read=True, alerts=t["alerts"], refusals=t["refusals"],
                       data_refusals=t["data_refusals"], retrying=t["retrying"], top_reasons=_reasons(t["reasons"]))
        rows.append(row)
    base = book.baseline
    other = None
    if not isinstance(counts, Failed) and OTHER in counts:
        t = counts[OTHER]
        other = {"name": "No scenario (regime vetoed or unknown)", "alerts": t["alerts"], "refusals": t["refusals"],
                 "data_refusals": t["data_refusals"], "top_reasons": _reasons(t["reasons"])}
    return {"status": "ok", "rows": rows, "other": other,
            "decisions": None if not isinstance(counts, Failed) else counts.reason,
            "baseline": {"hash": base["config_hash"], "live_hash": base["live_hash"], "matches": bool(base["matches"]),
                         "text": ("the live router's settings are the frozen baseline" if base["matches"] else
                                  f"the live router's settings ({base['live_hash']}) differ from the frozen baseline "
                                  f"({base['config_hash']})")}}


def maturity_block(book: Any) -> dict:
    if isinstance(book, Failed):
        return _unread("The scenario settings", book.reason)
    groups = {"approved": [], "shadow-validated": [], "experimental": []}
    for s in (book.scenarios.values() if book is not None else []):
        groups.setdefault(s.maturity, []).append({"id": s.scenario_id, "enabled": bool(s.enabled),
                                                  "paper_only": family_standing.edge_gate(f"SCENARIO_{s.scenario_id}", "")})
    return {"status": "ok", "groups": [{"maturity": MATURITY_WORDS.get(k, k), "scenarios": v,
                                        "on": sum(1 for x in v if x["enabled"])} for k, v in groups.items()],
            "text": "a switched-on scenario raises a live alert only with a proven edge; without one it is recorded on paper"}


# ---------------------------------------------------------------------------------------------------------- capacity
def open_lane_ideas(store) -> list[dict]:
    """The lane's alerts whose idea is still open (any session: an idea held overnight counts), each with the root and
    side of its lane alert, when it fired and whether a target was reached (the cap's slot facts)."""
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT i.symbol, i.family, i.opened_session, l.session, l.symbol, l.side, MIN(l.fired_at),"
            " json_extract(i.payload_json, '$.targets_hit') FROM ideas i JOIN option_lane_log l ON l.idea_id=i.idea_id"
            " AND l.mode=i.mode AND l.state='ALERTED' WHERE i.mode=? AND i.status='ACTIVE' GROUP BY i.idea_id"
            " ORDER BY i.opened_session, i.symbol", (store.mode,)).fetchall()
    return [{"symbol": r[0], "family": r[1], "session": r[2], "alert_session": r[3], "root": r[4], "side": r[5],
             "fired_at": r[6], "target_hit": bool(r[7])} for r in rows]


def lane_cap() -> dict:
    """The lane's own open-alert cap and the index roots it leaves out of it, read as the live lane reads them
    (option_lane.check.settings of the config with the owner's switches)."""
    from ideas import runtime_switches
    from ideas.ideas.option_lane import check
    from shared.contracts.ideas_params import load_params
    cfg = check.settings(runtime_switches.apply(load_params()))
    quality = cfg.get("quality") or {}   # the optional quality filters: never looser than the four tests, so the tighter wins
    spread = min([cfg["max_half_spread_pct"], *([quality["max_half_spread_pct"]] if "max_half_spread_pct" in quality else [])])
    oi = max([cfg["min_oi_lots"], *([quality["min_oi_lots"]] if "min_oi_lots" in quality else [])])
    # T-4244: the numbers a refusal's words quote (the lane's own settings, config/ideas.yaml option_lane; none invented)
    limits = {"max_half_spread_pct": spread, "min_oi_lots": oi, "min_volume_lots": cfg["min_volume_lots"],
              "quote_max_age_s": cfg["quote_max_age_s"], "min_minutes_left": cfg["min_minutes_left"],
              "max_open_alerts": cfg["max_open_alerts"]}
    return {"cap": cfg["max_open_alerts"], "index_roots": tuple(cfg["index_roots"]), "limits": limits}


def cap_slots(open_rows: list[dict], index_roots: tuple, today: str) -> list[dict]:
    """The cap's slots held now, counted the lane's way (option_lane.open_cap): today's alerts on a stock that are still
    open and have not reached a target; alerts fired in one minute on one side share a slot (slot_of). Read from the
    stored ideas, so an alert that ended inside the newest minute can still show here for that minute."""
    slots: dict[tuple, list[str]] = {}
    for r in open_rows:
        if r.get("alert_session") != today or r.get("root") in index_roots or r.get("target_hit"):
            continue
        slots.setdefault((str(r.get("fired_at") or "")[:16], str(r.get("side") or "")), []).append(str(r["symbol"]))
    return [{"side": side, "words": f"{', '.join(names)} {SIDE_WORDS.get(side, side)}".strip(), "alerts": len(names)}
            for (_minute, side), names in sorted(slots.items())]


def capacity_block(open_rows: list[dict] | Failed, book: Any, counts: dict | Failed, lane: dict | Failed | None = None,
                   rows: list[dict] | Failed | None = None, today: str | None = None) -> dict:
    """T-3894 (live 17 Nov 2026: the card said "no open-position cap is set for the lane" while the lane refused alerts
    at its cap of 3): the cap is the lane's own setting (``lane``: lane_cap), with the slots held now and the session's
    alerts the cap refused (``rows``: the lane log). A cap that could not be read says so, never "no cap"."""
    if isinstance(open_rows, Failed):
        return _unread("Open lane alerts", open_rows.reason)
    budgets = []
    if book is not None and not isinstance(book, Failed) and not isinstance(counts, Failed):
        for s in book.rules():
            limit = s.settings["risk"]["max_alerts_per_session"]
            by = (counts.get(s.scenario_id) or {}).get("alerted_by") or Counter()
            # T-3699: the budget is per underlying and side (T-3693), never a sum across them
            used = [{"root": root, "side": side, "words": f"{root} {SIDE_WORDS.get(side, side)}".strip(), "used": n,
                     "full": n >= limit} for (root, side), n in sorted(by.items(), key=lambda kv: (-kv[1], kv[0]))]
            budgets.append({"id": s.scenario_id, "name": s.name, "limit": limit, "by": used,
                            "most": used[0] if used else None, "full": any(r["full"] for r in used)})
    known = isinstance(lane, dict)
    cap = lane["cap"] if known else None
    slots = cap_slots(open_rows, lane["index_roots"], today or "") if cap is not None else []
    refused = (None if rows is None or isinstance(rows, Failed)
               else sum(1 for r in decisions(rows) if r["state"] == "REFUSED" and r.get("failed_check") == "open_cap"))
    if not known:
        why = lane.reason if isinstance(lane, Failed) else "the lane's settings were not read"
        cap_text = f"the lane's open-alert cap could not be read: {why}"
    elif cap is None:
        cap_text = "no open-alert cap is set for the lane"
    else:
        cap_text = (f"at most {cap} stock alerts open at once (an index alert takes no slot; alerts of one minute on one "
                    f"side share a slot): {len(slots)} of {cap} slots held now"
                    + ("" if refused is None else f", {refused} refused by the cap this session"))
    return {"status": "ok", "open": len(open_rows), "cap": cap, "cap_known": known,
            "slots": {"taken": len(slots), "of": cap, "rows": slots} if cap is not None else None,
            "cap_refusals": refused,
            "open_rows": [{"text": f"{r['symbol']} · {str(r['family'] or '').replace('_', ' ').lower()}",
                           "session": r["session"]} for r in open_rows[:10]],
            "cap_text": cap_text, "budgets": budgets}


# ------------------------------------------------------------------------------------------------------ registration
def recorded_hashes(entries: dict | Failed) -> set | None:
    """Every config hash the research registry holds a strategy record for (None when it could not be read)."""
    if isinstance(entries, Failed):
        return None
    return {e.get("config_hash") for e in entries["strategies"] if e.get("config_hash")}


def registration_block(rows: list[dict] | Failed, book: Any, entries: dict | Failed) -> dict:
    """MM-MVP-026: does every alert's scenario config hash resolve to a research record? The session's alerts whose
    hash has none (act: an alert of settings nobody recorded) and the switched-on scenarios with none (watch: the
    nightly scenario_records job has not recorded them yet) are 'unregistered'."""
    if isinstance(entries, Failed):
        return _unread("The research registry", entries.reason)
    recorded = recorded_hashes(entries)
    alerts: dict[tuple, int] = Counter()
    if not isinstance(rows, Failed):
        for row in decisions(rows):
            if row["state"] == "ALERTED" and row.get("scenario_hash") and row["scenario_hash"] not in recorded:
                alerts[(scenario_of(row), row["scenario_hash"])] += 1
    configured = []
    if book is not None and not isinstance(book, Failed):
        configured = [{"id": s.scenario_id, "config_hash": s.config_hash}
                      for s in sorted(book.scenarios.values(), key=lambda x: x.scenario_id)
                      if s.enabled and s.available and s.config_hash not in recorded]
    unregistered = [{"scenario": sid, "config_hash": h, "alerts": n} for (sid, h), n in sorted(alerts.items())]
    if unregistered:
        tone = "act"
        text = (f"{sum(alerts.values())} alert(s) with scenario settings that have no research record: "
                + ", ".join(f"{u['scenario']} ({u['config_hash']})" for u in unregistered))
    elif configured:
        tone = "watch"
        text = ("switched-on scenarios with no research record yet: "
                + ", ".join(f"{c['id']} ({c['config_hash']})" for c in configured))
    else:
        tone, text = "info", "every switched-on scenario and every alert's settings have a research record"
    return {"status": "ok", "tone": tone, "unregistered": unregistered, "unregistered_configured": configured,
            "decisions_read": not isinstance(rows, Failed), "text": text}


# ------------------------------------------------------------------------------------------------------- performance
def _summaries(results: Any) -> list[dict]:
    """The result blocks of an experiment that carry trades and a net total (any depth one)."""
    out = []
    if not isinstance(results, dict):
        return out
    for name, block in results.items():
        if isinstance(block, dict) and "trades" in block and "total" in block:
            out.append({"name": str(name).replace("_", " "), "trades": block.get("trades"),
                        "net": block.get("total"), "win": block.get("win"), "pf": block.get("pf"),
                        "max_drawdown": block.get("max_dd")})
    return out


def performance_block(entries: dict | Failed) -> dict:
    """The research registry's strategies (newest version each) and latest experiments. The block's label is the
    owner's words for every result recorded so far: each was judged on the days it was tuned on, so it is a comparison
    after the initial tuning, never independent validation; each experiment also shows the label it was recorded with."""
    if isinstance(entries, Failed):
        return {**_unread("The research registry", entries.reason), "label": POST_TUNING_WORDS}
    latest: dict[str, dict] = {}
    for e in entries["strategies"]:
        latest[e["id"]] = e
    strategies = []
    for e in latest.values():
        periods = e.get("periods") or {}
        strategies.append({"id": e["id"], "maturity": str(e.get("maturity") or "").replace("_", " ").lower(),
                           "regime": e.get("regime"), "scenario": e.get("scenario"), "config_hash": e.get("config_hash"),
                           "version": e.get("version"), "note": e.get("note"),
                           "validation": (f"tuned on {len(periods.get('tuned_on') or [])} days, judged on "
                                          f"{len(periods.get('judged_on') or [])}")})
    experiments = []
    for e in sorted(entries["experiments"], key=lambda x: str(x.get("recorded_at")))[-EXPERIMENTS_SHOWN:][::-1]:
        experiments.append({"name": e.get("name"), "recorded_at": e.get("recorded_at"), "status": e.get("status"),
                            "decision": e.get("decision"), "validation": e.get("validation"),
                            "results": _summaries(e.get("results"))})
    count = len(strategies) + len(entries["experiments"])
    return {"status": "ok", "label": POST_TUNING_WORDS, "strategies": strategies, "experiments": experiments,
            "text": "no research entry yet" if not count else f"{len(strategies)} strategies, "
                                                             f"{len(entries['experiments'])} experiments recorded"}


def read_registry(base: Path | None = None) -> dict:
    """The registry's entries as stored: one write-once JSON file each under strategies/ and experiments/
    (backtest/research/registry.py writes them; the files are the shared format, read here as files, no research code
    imported). Its folder is ``MM_RESEARCH_REGISTRY``; unset or missing on this service = could not be read."""
    named = os.getenv("MM_RESEARCH_REGISTRY", "").strip()
    root = base or (Path(named) if named else None)
    if root is None:
        raise FileNotFoundError("the research registry folder is not set on this service (MM_RESEARCH_REGISTRY)")
    if not root.is_dir():
        raise FileNotFoundError(f"no research registry at {root} on this service")
    out = {}
    for kind in ("strategies", "experiments"):
        folder = root / kind
        rows = [_registry_file(p) for p in sorted(folder.glob("*.json"))] if folder.is_dir() else []
        out[kind] = sorted(rows, key=lambda e: str(e.get("recorded_at")))
    return out


def _registry_file(path: Path) -> dict:
    """One registry file, parsed once while it is unchanged (20 Nov 2026): the files are write-once, so a build only lists the
    folder and stats each file; a file that changed (or is new) is read again."""
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _KEPT:
        held = _REGISTRY_KEPT.get(str(path))
    if held is not None and held[0] == stamp:
        return held[1]
    body = json.loads(path.read_text(encoding="utf-8"))
    with _KEPT:
        _REGISTRY_KEPT[str(path)] = (stamp, body)
    return body


# ------------------------------------------------------------------------------------------------------------ verdict
def verdict(phase: str, collector: dict, freshness: dict, regime: dict, counts: dict | Failed,
            session: str | None, today: str) -> dict:
    """No opportunity, data failure, alerting or market closed: one word and one line."""
    if phase == "unverified":
        return {"word": "Calendar not verified", "tone": "watch", "kind": "unverified",
                "text": "the session calendar is not verified for today: verdicts held back"}
    data_down = []
    if collector.get("status") != "ok":
        data_down.append(collector["reason"])
    elif collector.get("tone") == "act":
        data_down.append(f"collector: {collector.get('text') or collector.get('word')}")
    if phase == "session" and freshness.get("status") == "ok" and freshness.get("tone") == "act":
        data_down.append(freshness["text"])
    if isinstance(counts, Failed):
        return {"word": "Could not tell", "tone": "act", "kind": "unknown",
                "text": f"the lane's decisions could not be read: {counts.reason}"}
    totals = {k: sum(t[k] for t in counts.values()) for k in ("alerts", "refusals", "data_refusals")}
    when = "today" if session == today else (f"on {session}, the last session with a decision" if session else "today")
    if phase == "session" and regime.get("status") == "ok" and regime.get("tone") == "act":
        data_down.append(regime["text"])
    if phase == "session" and data_down:
        return {"word": "Data failure", "tone": "act", "kind": "data", "text": "; ".join(data_down), **totals}
    if totals["alerts"] and phase != "session":
        # T-4164 (live 19 Nov, market closed: 'Lane now: Alerting'): the lane alerts only in session; off-session the
        # alerts are the last session's record, said as such
        return {"word": "Market closed", "tone": "info", "kind": "closed", **totals,
                "text": f"{totals['alerts']} alert(s) {when}; {totals['refusals']} not alerted"}
    if totals["alerts"]:
        return {"word": "Alerting", "tone": "info", "kind": "alerting", **totals,
                "text": f"{totals['alerts']} alert(s) {when}; {totals['refusals']} not alerted"}
    if totals["data_refusals"] and totals["data_refusals"] * 2 >= totals["refusals"]:
        return {"word": "Data failure", "tone": "act" if phase == "session" else "watch", "kind": "data", **totals,
                "text": f"{totals['data_refusals']} of {totals['refusals']} decisions {when} refused because data "
                        "could not be read"}
    if phase != "session":
        return {"word": "Market closed", "tone": "info", "kind": "closed", **totals,
                "text": f"no alert {when}; {totals['refusals']} setup(s) judged and not alerted" if session
                else "no lane decision recorded yet"}
    return {"word": "No opportunity", "tone": "info", "kind": "quiet", **totals,
            "text": ("data is flowing; " + (f"{totals['refusals']} setup(s) judged, none qualified" if totals["refusals"]
                                             else "no trigger yet today"))}


# ------------------------------------------------------------------------------------------------------------ the body
def build(now: datetime, *, phase: str, engine: dict | None, engine_error: str | None, resting: str | None,
          session: str | None, rows: list[dict] | Failed, open_rows: list[dict] | Failed, book: Any,
          registry_entries: dict | Failed, lane: dict | Failed | None = None, indices: dict | Failed | None = None,
          bars: dict | Failed | None = None, history: list[dict] | Failed | None = None,
          timing: dict | Failed | None = None) -> dict:
    """The part's body (pure: every source passed in, a Failed for one that could not be read). ``indices``: the stored
    ticks per index, ``bars``: the stocks' stored 1-minute bars of the last session (stock_bars), ``history``: the
    earlier sessions' alert counts (lane_history); each is optional and only words the cards. ``timing``: T-4012, the
    lane's alert speed of the session (option_lane/timing_read.py); left out of the body when None."""
    import shared.session
    today = now.astimezone(shared.session.IST).date().isoformat()
    counts = rows if isinstance(rows, Failed) else tally(rows)
    collector = _attempt(lambda: collector_block(engine, engine_error, phase, resting,
                                                 None if isinstance(indices, Failed) else indices))
    if isinstance(collector, dict) and collector.get("status") == "ok":
        collector["stock_bars"] = None if isinstance(bars, Failed) else bars
    freshness = _attempt(lambda: freshness_block(engine, engine_error, phase, resting))
    blocks = {"collector": collector, "freshness": freshness,
              "regime": _attempt(lambda: regime_block(rows, session, today)),
              "scenarios": _attempt(lambda: scenarios_block(book, counts, recorded_hashes(registry_entries))),
              "maturity": _attempt(lambda: maturity_block(book)),
              "capacity": _attempt(lambda: capacity_block(open_rows, book, counts, lane, rows, today)),
              "registration": _attempt(lambda: registration_block(rows, book, registry_entries)),
              "performance": _attempt(lambda: performance_block(registry_entries)),
              "lane": _attempt(lambda: lane_block(rows, session, history, lane)),
              **({} if timing is None else {"timing": timing})}
    for name, block in list(blocks.items()):
        if isinstance(block, Failed):
            blocks[name] = _unread(name.capitalize(), block.reason)
    head = _attempt(lambda: verdict(phase, blocks["collector"], blocks["freshness"], blocks["regime"], counts,
                                    session, today))
    if isinstance(head, Failed):
        head = {"word": "Could not tell", "tone": "act", "kind": "unknown", "text": head.reason}
    reasons: Counter = Counter()
    if not isinstance(counts, Failed):
        for t in counts.values():
            reasons.update(t["reasons"])
    return {"schema": SCHEMA, "computed_at": now.astimezone(timezone.utc).isoformat(), "phase": phase,
            "session": session, "session_is_today": session == today, "verdict": head,
            "top_reasons": _reasons(reasons, 5), **blocks, "read_only": True}


def _book():
    from ideas import runtime_switches
    from ideas.ideas.option_lane.scenarios import registry
    from shared.contracts.ideas_params import load_params
    return registry.load(runtime_switches.apply(load_params()))   # exactly what the live lane reads (service.params)


def timing_block(store, session: str | None, finished: bool = False) -> dict | None:
    """T-4012: p50 / p95 of the session's lane alerts from candle close to alert (option_lane/timing_read.py), against the
    lane's own target and hard limit (ideas.yaml option_lane); None when there is no session to read. ``finished``: the
    session is over (not today), so what was read of it is kept (20 Nov 2026)."""
    if session is None:
        return None
    from ideas.ideas.option_lane import timing_read
    from shared.contracts.ideas_params import load_params
    lane = load_params()["option_lane"]
    key = _kept_key(store, session)
    with _KEPT:
        held = _ALERTS_KEPT.get(key) if finished else None
    if held is not None and time.monotonic() - held[0] < BARS_KEPT_S:
        alerts = held[1]   # 20 Nov 2026: a finished session's alert chain is read again only after BARS_KEPT_S (today's, each build)
    else:
        alerts = timing_read.alert_rows(store, session)
        if finished:
            with _KEPT:
                _ALERTS_KEPT[key] = (time.monotonic(), alerts)
                _trim(_ALERTS_KEPT)
    return timing_read.build(alerts, session, float(lane["target_delay_s"]), float(lane["hard_delay_s"]))


NOT_ASKED = "not asked yet"   # the engine error of an off-session build that has had no answer from the collector yet
ENGINE_REREAD_OFF_SESSION_S = 60.0   # UNCALIBRATED technical bound: how often an off-session build lets the collector be asked again
_ENGINE = threading.Lock()
_ENGINE_KEPT: dict[str, Any] = {"at": None, "engine": None, "error": None, "flight": False}   # the last off-session answer


def _engine_refresh() -> None:
    """The one background GET /health of the off-session lane: keeps its answer (a failure keeps None, never an old body)."""
    from ideas import data_collection
    try:
        engine, error = data_collection._engine_health()   # the one GET /health reader
    except Exception as exc:  # noqa: BLE001 - a failed ask is "no answer", said as such
        engine, error = None, type(exc).__name__
    with _ENGINE:
        _ENGINE_KEPT.update(at=time.monotonic(), engine=engine, error=error, flight=False)


def engine_off_session(now: datetime, schedule) -> tuple[dict | None, str | None]:
    """T-4260 (live 20-21 Nov 2026, build_ms 4,300-7,900 against 154: the collector rests by design off-session, its host
    name does not answer and the name lookup alone waited 4-8 s before the 3 s bound of the read applied). Off-session this
    part never waits for the collector: while the rest cycle says it rests (shared.collector_state, the one reader) it is
    not asked at all and the part says so at once; otherwise the answer of the last ask is served and ONE background ask,
    at most every ``ENGINE_REREAD_OFF_SESSION_S``, replaces it. Nothing asked yet: no answer (the part says the collector's
    state is being read); asked and not answered: the collector is not answering while the market is closed. In session the collector is still waited for (it must answer: fail closed)."""
    import shared.collector_state as rest_state
    if rest_state.resting(now, reader="ideas.system_strategies", schedule=schedule):
        return None, "collector resting"
    with _ENGINE:
        due = _ENGINE_KEPT["at"] is None or time.monotonic() - _ENGINE_KEPT["at"] >= ENGINE_REREAD_OFF_SESSION_S
        start = due and not _ENGINE_KEPT["flight"]
        if start:
            _ENGINE_KEPT["flight"] = True
        engine, error = _ENGINE_KEPT["engine"], _ENGINE_KEPT["error"]
        if _ENGINE_KEPT["at"] is None:
            error = NOT_ASKED
    if start:
        threading.Thread(target=_engine_refresh, name="strategies-collector", daemon=True).start()
    return engine, error


def collect(store, now: datetime, *, registry_base: Path | None = None) -> dict:
    """Read every source (a worker thread) and build the body. 20 Nov 2026: in session the collector's /health (an HTTP read of
    up to its 3 s bound) is asked beside the store and file reads, not before them, so a slow collector no longer adds its wait
    to theirs. T-4260: off-session it is never waited for (``engine_off_session``)."""
    import shared.session
    from concurrent.futures import Future, ThreadPoolExecutor
    from ideas import data_collection, ops_board
    schedule = shared.session.load()
    phase, _ = data_collection.phase_of(now, schedule)
    if phase == "closed":
        answered: Future = Future()
        answered.set_result(engine_off_session(now, schedule))
        return _collect_rest(store, now, registry_base, schedule, phase, answered, ops_board)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="strategies-collector") as pool:
        asked = pool.submit(lambda: data_collection._engine_health())   # the one GET /health reader
        return _collect_rest(store, now, registry_base, schedule, phase, asked, ops_board)


def _backtest_root() -> Path | None:
    value = os.getenv("MM_BACKTEST_DATA_DIR", "").strip() or os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    return Path(value) if value else None


def _collect_rest(store, now: datetime, registry_base: Path | None, schedule, phase: str, asked, ops_board) -> dict:
    import shared.session
    from ideas import data_collection
    today = now.astimezone(shared.session.IST).date().isoformat()
    session = _attempt(lambda: lane_session(store, today))
    rows = session if isinstance(session, Failed) else ([] if session is None else _attempt(lambda: lane_rows(store, session)))
    root = _backtest_root()
    newest_closed = _attempt(lambda: data_collection.phase_of(now, schedule)[1])
    # the stocks' bars of the last closed session (in session the day's bars are still being built: not counted)
    bars = None if phase == "session" or isinstance(newest_closed, Failed) or newest_closed is None else _attempt(
        lambda: stock_bars(root, newest_closed.isoformat(),
                           shared.session.previous_session(newest_closed, schedule=schedule).isoformat()))
    open_rows = _attempt(lambda: open_lane_ideas(store))
    book, entries, lane = _attempt(_book), _attempt(lambda: read_registry(registry_base)), _attempt(lane_cap)
    indices = _attempt(lambda: data_collection.index_sessions(root))
    history = None if not isinstance(session, str) else _attempt(lambda: lane_history(store, session))
    timing = None if isinstance(session, Failed) else _attempt(
        lambda: timing_block(store, session, finished=isinstance(session, str) and session < today))
    engine, engine_error = asked.result()
    resting = ops_board.collector_resting(now, schedule=schedule) if engine is None else None
    if engine is None and engine_error == NOT_ASKED:
        resting = "Collector state is being read in the background (it is not waited for while the market is closed)"
    return build(now, phase=phase, engine=engine, engine_error=engine_error, resting=resting,
                 session=None if isinstance(session, Failed) else session, rows=rows, open_rows=open_rows, book=book,
                 registry_entries=entries, lane=lane, indices=indices, bars=bars, history=history, timing=timing)


def reader(store) -> Callable[[], Any]:
    """The prepared part's build: one off-loop read of every source."""
    import asyncio
    from ideas import clock

    async def read() -> dict:
        return await asyncio.to_thread(collect, store, clock.now())
    return read
