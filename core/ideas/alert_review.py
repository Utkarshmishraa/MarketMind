"""T-1343 phase 1: the nightly alert review. Deterministic flaw tags per LIVE entered idea, from stored evidence only.

What a tag says: "this alert had this flaw", measured after the session from what core recorded (idea events, the
notification log, the paper ledger, the archived 1-minute bars of the underlying, the recorded quote tape and the
owner's closed trades). It is a REVIEW LABEL: nothing here gates, sizes, routes, silences or approves anything, no
gate / policy / risk module imports it (guard test), and no code path writes a live rule from it. The owner approves
every rule change through the normal ticket + gate + deploy.

Definitions and cuts: docs/reviews/2026-10/t1343-flaw-tags-v1-prereg.md (written before any scoring); the cuts are in
config/alert_review.yaml (all UNCALIBRATED). The tag version is the definitions version plus a hash of the cuts, so a
changed cut writes new rows and rows of an older version are never rewritten.

Every row is (idea_id, event_id, tag, tag_version, status, value, reason): TAGGED (the flaw is present; ``value``
holds the measured numbers), CLEAR (checked and absent) or UNAVAILABLE (an input is missing; ``reason`` says which and
the ticket that fixes it). A missing input is never CLEAR.

Inputs (read only): the paper ledger's LIVE rows of the session (ideas/paper_ledger.py; which ideas were
entered and how they ended), idea_events / idea_notify_log / idea_alert_snapshots of the trading database, the
successor chain (ideas.ideas.store_rows.successor_id), the archived 1-minute bars of the underlying
(``<minute dir>/minute/<SYMBOL>.json``, parsed by shared.contracts.bar.bars_from_kite, resampled to 5 minutes by
ideas.bar_source.resample, ATR from shared.contracts.indicators.atr), the session's quote tape
(ideas.session_outcomes.session_tape) and the Trade Tracker's closed trades
(ideas.personal_summary_router.fetch_past_day). T-1587: an idea's own trade is its recorded idea-position link
first (idea_position_links ENTERED / CLOSED with a Tracker position id: a Desk approval, or the automatic AUTO_ALERT link
of a buy made in Kite), joined to the Tracker trade of that id for the fill; only ideas without one fall back to the
ideas.ideas.personal_match SESSION_MATCH. No market-data client and no broker client is used: a session
whose bars are not archived yet is DEFERRED, never fetched.

Storage: two tables in the paper-ledger side file (``<db stem>-paper-ledger.sqlite3``, the paper_replay precedent), no
new database file. A run replaces the current version's rows of its session (idempotent); no row is ever updated.

Batch job (config/batches.yaml ``alert_review``, after paper_ledger):
    python -m ideas.alert_review --session YYYY-MM-DD
Exit 2 = configuration / missing input (idea database not found): not retried (T-930).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from shared.contracts.event_kinds import closes_idea
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders
from ideas.paper_ledger import LIVE, PaperLedger, ledger_path
from ideas import clock as clk
from shared.contracts import trades_client   # T-2838: the one trades URL rule
from shared.contracts.numeric import to_float
from ideas.alert_review_tags import CLEAR, MEANING_SHORT, TAGGED, TAGGERS, TAGS, TAG_ORDER, UNAVAILABLE, _at, tag_idea

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA_VERSION = "alert_review/1"
TAG_DEFINITIONS = "flaw_tags/2"   # /2 (T-1351): + REENTRY_AFTER_STOP
LABEL = "PAPER / SIMULATED"
EXIT_CONFIG_ERROR = 2
CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "alert_review.yaml"
MINUTE_DIR_ENV = "MIA_MINUTE_HISTORY_DIR"
DEFAULT_MINUTE_DIR = BACKTEST_DATA_DIR / "minute_history"
ENTRY_TYPES = ("ACTIVATED", "NEW_IDEA")


def _minute_file_name(symbol) -> str:
    """The minute-archive file stem: an index by its Kite spot name (one alias home, shared.contracts.kite_names:
    NIFTY / NIFTY 50 -> NIFTY_50), a stock by its own name."""
    from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_root
    root = index_root(str(symbol))
    return (INDEX_SPOT_NAMES[root] if root else str(symbol)).replace(" ", "_")


TABLE = """
CREATE TABLE IF NOT EXISTS alert_review_tags (
  session TEXT NOT NULL, idea_id TEXT NOT NULL, event_id TEXT, chain_id TEXT NOT NULL, tag TEXT NOT NULL,
  tag_version TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('TAGGED','CLEAR','UNAVAILABLE')),
  value_json TEXT, reason TEXT, CHECK (status <> 'UNAVAILABLE' OR reason IS NOT NULL),
  PRIMARY KEY (idea_id, tag, tag_version));
CREATE INDEX IF NOT EXISTS alert_review_tags_session ON alert_review_tags(session, tag_version);
CREATE TRIGGER IF NOT EXISTS alert_review_tags_no_update BEFORE UPDATE ON alert_review_tags
  BEGIN SELECT RAISE(ABORT, 'alert review tags are never rewritten (T-1343)'); END;
CREATE TABLE IF NOT EXISTS alert_review_runs (
  session TEXT NOT NULL, tag_version TEXT NOT NULL, built_at TEXT NOT NULL, ideas INTEGER NOT NULL,
  rows INTEGER NOT NULL, tagged INTEGER NOT NULL, unavailable INTEGER NOT NULL, fingerprint TEXT NOT NULL,
  inputs_json TEXT NOT NULL, PRIMARY KEY (session, tag_version));
"""
COLUMNS = ("session", "idea_id", "event_id", "chain_id", "tag", "tag_version", "status", "value_json", "reason")


# -- configuration ---------------------------------------------------------------------------------------------------
def load_cuts(path: Path = CONFIG_FILE) -> dict:
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return dict(data["tags"])


def tag_version(cuts: dict) -> str:
    digest = hashlib.sha256(json.dumps(cuts, sort_keys=True).encode()).hexdigest()[:8]
    return f"{TAG_DEFINITIONS}@{digest}"


# -- small helpers ---------------------------------------------------------------------------------------------------


def bearish(row: dict) -> bool | None:
    """True when the idea profits from a fall of the underlying (long PE / short CE / short stock)."""
    from ideas.paper_replay import direction
    bet = direction(row)
    return None if bet is None else bet == "BEARISH"


# -- bars ------------------------------------------------------------------------------------------------------------
def minute_file(minute_dir: Path, symbol: str) -> Path:
    name = _minute_file_name(symbol)
    return Path(minute_dir) / "minute" / f"{name}.json"


def session_minute_bars(minute_dir: Path, symbol: str, session: date) -> list | None:
    """The archived 1-minute candles of ``symbol`` for ``session`` (ideas.candles.Candle, closed), or None when
    the archive has no bar of that session. Read only; never fetched."""
    from ideas.candles import UTC, Candle
    from shared.contracts.bar import bars_from_kite
    path = minute_file(minute_dir, symbol)
    try:
        candles = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    except (OSError, ValueError):
        return None
    day = session.isoformat()
    bars = [b for b in bars_from_kite([c for c in candles if str(c[0])[:10] == day]) if b.session == session]
    if not bars:
        return None
    return [Candle(b.ts.astimezone(UTC), b.ts.astimezone(UTC) + timedelta(minutes=1), b.open, b.high, b.low, b.close,
                   int(b.volume), True, "1m") for b in bars]


def five_minute_bars(bars_1m: list) -> list:
    from ideas.bar_source import resample
    return resample(bars_1m, "5m", max(b.close_time for b in bars_1m))


# -- evidence of one idea --------------------------------------------------------------------------------------------
def entry_event(events: list[dict]) -> dict | None:
    return next((e for e in events if e["type"] in ENTRY_TYPES), None)


def exit_event(events: list[dict], entry: dict | None) -> dict | None:
    """The event that ended the idea at or after its entry. T-2530: the one rule ``closes_idea`` (a terminal kind, or a
    staged target TARGET_n_HIT the engine marked final), so an idea that ended on its final staged target has an
    exit."""
    after = _at((entry or {}).get("at"))
    for e in events:
        if (closes_idea(e["type"], (e.get("detail") or {}).get("final"))
                and (after is None or (_at(e["at"]) or after) >= after)):
            return e
    return None


def level_inputs(events: list[dict]) -> dict | None:
    return next((e["detail"]["level_inputs"] for e in events if isinstance(e["detail"].get("level_inputs"), dict)),
                None)


assert tuple(TAGGERS) == TAG_ORDER


# -- successor chains ------------------------------------------------------------------------------------------------
def chains(idea_ids: set[str], shown_entry: dict[str, bool]) -> dict[str, dict]:
    """{idea_id: {chain_id, position, size, earlier_shown}} over the successor links (store.successor_id) among
    ``idea_ids``; an idea outside any chain is its own chain of size 1."""
    from ideas.ideas.store_rows import successor_id
    nxt = {i: successor_id(i) for i in idea_ids}
    nxt = {i: s for i, s in nxt.items() if s in idea_ids}
    has_prev = set(nxt.values())
    out: dict[str, dict] = {}
    for root in sorted(i for i in idea_ids if i not in has_prev):
        members, cursor = [root], root
        while cursor in nxt and nxt[cursor] not in members:
            cursor = nxt[cursor]
            members.append(cursor)
        for pos, member in enumerate(members):
            out[member] = {"chain_id": root, "position": pos, "size": len(members),
                           "earlier_shown": any(shown_entry.get(m) for m in members[:pos])}
    for i in idea_ids - set(out):   # a cycle (never expected): each its own chain
        out[i] = {"chain_id": i, "position": 0, "size": 1, "earlier_shown": False}
    return out


# -- re-entries after a stop (T-1351) --------------------------------------------------------------------------------
def _contract_key(payload: dict) -> tuple | None:
    if not payload.get("symbol") or not payload.get("side"):
        return None
    option_type = (payload.get("contract") or {}).get("option_type") if payload.get("kind") == "OPTION" else None
    return payload["symbol"], payload.get("kind"), payload["side"], option_type


def reentries(found: dict) -> dict[str, dict | None]:
    """{idea_id: {} (none) | the earlier stopped idea's fact | None (payload / events missing)} over the session's
    ideas (``read_session``): an idea is a re-entry when an earlier idea on its contract ended at its stop before this
    idea's first event. Pure."""
    from shared.contracts.event_kinds import STOP_HIT_KINDS
    stops: dict[tuple, list] = {}
    for idea_id in found["ids"]:
        key = _contract_key(found["payloads"].get(idea_id) or {})
        stop = next((e for e in found["events"].get(idea_id, []) if e["type"] in STOP_HIT_KINDS), None)
        entry = entry_event(found["events"].get(idea_id, []))
        if key is not None and stop is not None and _at(stop["at"]) is not None:
            stops.setdefault(key, []).append((_at(stop["at"]), idea_id, stop, entry))
    out: dict[str, dict | None] = {}
    for idea_id in found["ids"]:
        key = _contract_key(found["payloads"].get(idea_id) or {})
        events = found["events"].get(idea_id, [])
        first = _at(events[0]["at"]) if events else None
        if key is None or first is None:
            out[idea_id] = None
            continue
        earlier = [s for s in stops.get(key, []) if s[1] != idea_id and s[0] <= first]
        if not earlier:
            out[idea_id] = {}
            continue
        at, other, stop, entry = max(earlier, key=lambda s: (s[0], s[1]))
        out[idea_id] = {"earlier_stopped": other, "stop_event": stop["type"], "stop_at": clk.ist_hhmm(at),
                        "earlier_entry": to_float((entry or {}).get("price")), "earlier_exit": to_float(stop.get("price"))}
    return out


# -- reading one session (read only) ---------------------------------------------------------------------------------
def _table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def ledger_rows(ledger: PaperLedger, session: str) -> list[dict] | None:
    """The session's LIVE paper-ledger rows, or None when the ledger has no run for the session."""
    if not ledger.exists():
        return None
    with ledger.read() as conn:
        if not _table(conn, "paper_ledger_runs") or conn.execute(
                "SELECT 1 FROM paper_ledger_runs WHERE session=?", (session,)).fetchone() is None:
            return None
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE session=? AND provenance=? "
                                              "ORDER BY entry_at, idea_id", (session, LIVE))]
    return rows


def read_session(store, session: str, ledger_ids: list[str]) -> dict:
    """Events, payloads, notify rows and first-shown snapshots of the session's LIVE ideas (read only)."""
    with store.connect() as conn:
        quarantined = ({r[0] for r in conn.execute("SELECT idea_id FROM idea_quarantine")}
                       if _table(conn, "idea_quarantine") else set())
        ids = {r[0] for r in conn.execute("SELECT idea_id FROM ideas WHERE mode=? AND opened_session=?", (LIVE, session))}
        ids = (ids | set(ledger_ids)) - quarantined
        marks = ",".join("?" * len(ids)) or "''"
        events: dict[str, list[dict]] = {}
        for r in conn.execute(f"SELECT event_id, idea_id, type, at, price, bar_time, detected_at, detail_json FROM "
                              f"idea_events WHERE mode=? AND void_reason IS NULL AND idea_id IN ({marks}) "
                              f"ORDER BY at, rowid", (LIVE, *sorted(ids))):
            item = dict(r)
            item["detail"] = json.loads(item.pop("detail_json") or "{}")
            events.setdefault(item["idea_id"], []).append(item)
        payloads = {r[0]: json.loads(r[1]) for r in conn.execute(
            f"SELECT idea_id, payload_json FROM ideas WHERE idea_id IN ({marks})", tuple(sorted(ids)))}
        notify = {r[0]: int(r[1]) for r in conn.execute(
            f"SELECT event_id, shown FROM idea_notify_log WHERE mode=? AND idea_id IN ({marks})", (LIVE, *sorted(ids)))} \
            if _table(conn, "idea_notify_log") else {}
        snapshots: dict[str, dict] = {}
        if _table(conn, "idea_alert_snapshots"):
            for r in conn.execute(f"SELECT * FROM idea_alert_snapshots WHERE mode=? AND idea_id IN ({marks}) "
                                  f"ORDER BY first_shown_at", (LIVE, *sorted(ids))):
                snapshots.setdefault(r["idea_id"], dict(r))
        links: dict[str, dict] = {}
        if _table(conn, "idea_position_links"):   # T-1587: the latest recorded link of the idea (journal.load order)
            for r in conn.execute(f"SELECT idea_id, link_id, state, link_basis, position_id, approved_at, entered_at "
                                  f"FROM idea_position_links WHERE idea_id IN ({marks}) "
                                  f"ORDER BY COALESCE(approved_at, ''), link_id", tuple(sorted(ids))):
                links[r["idea_id"]] = dict(r)
    return {"ids": ids, "events": events, "payloads": payloads, "notify": notify, "snapshots": snapshots,
            "links": links}


RECORDED = "RECORDED_LINK"
TAKEN_STATES = ("ENTERED", "CLOSED")


def recorded_match(link: dict | None, by_id: dict[str, dict] | None, trades_reason: str | None) -> dict | None:
    """T-1587: the match a recorded idea-position link gives (ideas.ideas.store idea_position_links): the Desk
    approval link or the automatic AUTO_ALERT link of a buy made in Kite. An ENTERED / CLOSED link with a Tracker
    position id is MATCHED on that position (the fill price is the Tracker trade with that id; ``entry_price`` None when
    the Tracker read failed or did not list it). Any other link gives None: the session match decides (a lapsed or
    skipped approval does not prove the owner did not buy it in Kite later)."""
    if not link or link.get("state") not in TAKEN_STATES or not link.get("position_id"):
        return None
    pid = str(link["position_id"])
    basis = f"{RECORDED} ({link.get('link_basis') or 'UNKNOWN'})"
    trade = (by_id or {}).get(pid)
    reason = None
    if trade is None:
        reason = (f"the linked Tracker position {pid} was not in the Tracker read" if by_id is not None
                  else f"the fill of the linked Tracker position {pid} was not read ({trades_reason or 'no Tracker read'})")
    return {"state": "MATCHED", "position_id": pid, "basis": basis, "link_basis": link.get("link_basis"),
            "entry_price": (trade or {}).get("entry_price"), "reason": reason}


def trade_matches(rows: list[dict], found: dict, session: date, trades: list[dict] | None,
                  trades_reason: str | None = None) -> dict[str, dict] | None:
    """{idea_id: match} for the session's rows. T-1587: a recorded link (``recorded_match``) wins, for a shown or an
    unshown alert alike (the owner bought a held card in Kite on 23 Oct); otherwise the personal_match SESSION_MATCH for
    ideas whose entry alert was shown, NOT_SHOWN for the others. Without a Tracker read only the recorded links are
    known; None when there is neither."""
    links = found.get("links") or {}
    by_id = None if trades is None else {str(t.get("id")): t for t in trades}
    out: dict[str, dict] = {}
    for row in rows:
        recorded = recorded_match(links.get(row["idea_id"]), by_id, trades_reason)
        if recorded is not None:
            out[row["idea_id"]] = recorded
    if trades is None:
        return out or None
    from ideas.ideas import personal_match
    from shared.contracts import nearby_strike
    linked = {m["position_id"] for m in out.values()}
    positions = [{"id": t.get("id"), "tradingsymbol": t.get("tradingsymbol"), "side": t.get("side"),
                  "opened_at": t.get("entry_at"), "entry_price": t.get("entry_price")} for t in trades
                 if str(t.get("id")) not in linked]   # a position a recorded link holds is never matched twice
    shown = []
    for row in rows:
        if row["idea_id"] in out:
            continue
        events = found["events"].get(row["idea_id"], [])
        entry = entry_event(events)
        if entry is None or not found["notify"].get(entry["event_id"]):
            out[row["idea_id"]] = {"state": "NOT_SHOWN"}
            continue
        shown.append({"idea_id": row["idea_id"], "kind": row.get("kind"), "symbol": row.get("symbol"),
                      "side": row.get("side"), "contract": {"tradingsymbol": row.get("tradingsymbol")},
                      "events": [e for e in events if e["type"] in personal_match.ALERT_EVENTS
                                 and found["notify"].get(e["event_id"])]})
    by_id = {str(p["id"]): p for p in positions}
    for idea_id, result in personal_match.match(shown, positions, session, nearby_strike.load_rule()).items():
        if result["state"] == "MATCHED" and result.get("nearby_label"):   # T-3460: another strike's premium
            result = {**result, "entry_price": None}
        elif result["state"] == "MATCHED":
            result = {**result, "entry_price": (by_id.get(str(result["position_id"])) or {}).get("entry_price")}
        out[idea_id] = result
    return out


def evidence(row: dict, found: dict, chain: dict, matches: dict | None, trades_reason: str | None, tape,
             tape_reason: str | None, reentry: dict | None = None) -> dict:
    events = found["events"].get(row["idea_id"], [])
    entry = entry_event(events)
    return {"row": row, "events": events, "entry": entry, "exit": exit_event(events, entry),
            "level_inputs": level_inputs(events), "notify": found["notify"], "chain": chain,
            "snapshot": found["snapshots"].get(row["idea_id"]), "bearish": bearish(row),
            "trade_match": None if matches is None else matches.get(row["idea_id"]), "trades_reason": trades_reason,
            "tape": tape, "tape_reason": tape_reason, "reentry": reentry}


def tag_session(rows: list[dict], found: dict, session: date, cuts: dict, bars_of, trades: list[dict] | None,
                trades_reason: str | None, tape, tape_reason: str | None) -> list[dict]:
    """Every tag row of the session's LIVE entered ideas (pure given its inputs; ``bars_of(symbol)`` -> (5m bars or
    None, reason)). Deterministic: the same inputs give the same rows in the same order."""
    version = tag_version(cuts)
    live = [r for r in rows if r.get("provenance") == LIVE]
    shown_entry = {}
    for idea_id in found["ids"]:
        entry = entry_event(found["events"].get(idea_id, []))
        shown_entry[idea_id] = bool(entry and found["notify"].get(entry["event_id"]))
    chain_of = chains(set(found["ids"]) | {r["idea_id"] for r in live}, shown_entry)
    matches = trade_matches(live, found, session, trades, trades_reason)
    again = reentries(found)
    out = []
    for row in sorted(live, key=lambda r: (str(r.get("entry_at") or ""), r["idea_id"])):
        ev = evidence(row, found, chain_of[row["idea_id"]], matches, trades_reason, tape, tape_reason,
                      again.get(row["idea_id"]))
        bars5, why = bars_of(row.get("symbol"))
        for item in tag_idea(ev, bars5, why, cuts):
            out.append({"session": session.isoformat(), "idea_id": row["idea_id"],
                        "event_id": (ev["entry"] or {}).get("event_id"), "chain_id": ev["chain"]["chain_id"],
                        "tag": item["tag"], "tag_version": version, "status": item["status"],
                        "value_json": None if item["value"] is None else json.dumps(item["value"], sort_keys=True),
                        "reason": item["reason"]})
    return out


# -- storage ---------------------------------------------------------------------------------------------------------
def fingerprint(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]


def write_session(ledger: PaperLedger, session: str, version: str, rows: list[dict], inputs: dict) -> dict:
    """Replace the current version's rows of ``session`` in one transaction; other versions are never touched."""
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM alert_review_tags WHERE session=? AND tag_version=?", (session, version))
        conn.executemany(f"INSERT INTO alert_review_tags ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                         [tuple(r[c] for c in COLUMNS) for r in rows])
        summary = {"session": session, "tag_version": version, "ideas": len({r["idea_id"] for r in rows}),
                   "rows": len(rows), "tagged": sum(r["status"] == TAGGED for r in rows),
                   "unavailable": sum(r["status"] == UNAVAILABLE for r in rows), "fingerprint": fingerprint(rows)}
        conn.execute("INSERT OR REPLACE INTO alert_review_runs (session, tag_version, built_at, ideas, rows, tagged, "
                     "unavailable, fingerprint, inputs_json) VALUES (?,?,?,?,?,?,?,?,?)",
                     (session, version, clk.now().isoformat(), summary["ideas"], summary["rows"],
                      summary["tagged"], summary["unavailable"], summary["fingerprint"],
                      json.dumps(inputs, sort_keys=True)))
    return summary


# -- the flaw board (GET) --------------------------------------------------------------------------------------------
MULTIPLE = ("{m} tags are shown side by side: intervals are not adjusted for multiple comparisons, and a tag's "
            "association with an outcome is not its cause.")
BOARD_NOTE = ("PAPER / SIMULATED: outcomes are the paper ledger's 1 lot at the card's entry, stop and targets (net "
              "after costs where modelled), counted once per successor chain. Review labels only: no tag changes a "
              "rule, and no order was or will be placed, modified or cancelled.")
def _envelope(ledger: PaperLedger, **body) -> dict:
    return {"schema": SCHEMA_VERSION, "label": LABEL, "basis": "PAPER", "simulated": True,
            "decision_support_only": True, "orders": "none: the alert review never places, modifies or cancels an order",
            "live_rule_change": "none: tags are review labels; the owner approves any rule change (ticket + gate)",
            "note": BOARD_NOTE, **body}


def _outcome(rows: list[dict], cfg: dict | None) -> dict:
    from ideas.paper_scores import OK, score_cell
    block = score_cell(rows, cfg) if rows else {**score_cell([], cfg)}
    priced = [r for r in rows if r.get("status") == "CLOSED" and to_float(r.get("net_rupees_1_lot")) is not None]
    block["net_rupees_1_lot"] = (round(sum(float(r["net_rupees_1_lot"]) for r in priced), 2)
                                 if block["status"] == OK and priced else None)
    block["net_rupees_priced"] = len(priced) if block["status"] == OK else None
    return block


def board(tag_rows: list[dict], ledger_by_id: dict[str, dict], cfg: dict | None = None) -> list[dict]:
    """Per tag: chains tagged / clear / unavailable (with reasons), and the paper outcome of the tagged chains vs the
    clear ones; one outcome per successor chain (its newest member that has a ledger row)."""
    out = []
    for tag in TAG_ORDER:
        mine = [r for r in tag_rows if r["tag"] == tag]
        per_chain: dict[str, list[dict]] = {}
        for r in mine:
            per_chain.setdefault(r["chain_id"], []).append(r)
        status_of, outcome_of = {}, {}
        for chain_id, members in per_chain.items():
            states = {m["status"] for m in members}
            status_of[chain_id] = TAGGED if TAGGED in states else CLEAR if CLEAR in states else UNAVAILABLE
            ranked = sorted((m for m in members if m["idea_id"] in ledger_by_id),
                            key=lambda m: (str(ledger_by_id[m["idea_id"]].get("entry_at") or ""), m["idea_id"]))
            if ranked:
                outcome_of[chain_id] = ledger_by_id[ranked[-1]["idea_id"]]
        group, kind, meaning = TAGS[tag]
        reasons = Counter(r["reason"] for r in mine if r["status"] == UNAVAILABLE)
        out.append({"tag": tag, "group": group, "kind": kind, "meaning": meaning, "meaning_short": MEANING_SHORT[tag],
                    "chains": {s: sum(v == s for v in status_of.values()) for s in (TAGGED, CLEAR, UNAVAILABLE)},
                    "alerts": {s: sum(r["status"] == s for r in mine) for s in (TAGGED, CLEAR, UNAVAILABLE)},
                    "unavailable_reasons": [{"reason": k, "n": v} for k, v in sorted(reasons.items(),
                                                                                      key=lambda kv: (-kv[1], kv[0]))],
                    "tagged": _outcome([outcome_of[c] for c, s in sorted(status_of.items()) if s == TAGGED
                                        and c in outcome_of], cfg),
                    "untagged": _outcome([outcome_of[c] for c, s in sorted(status_of.items()) if s == CLEAR
                                          and c in outcome_of], cfg)})
    return effects(out, cfg)


# Owner 5 Nov 2026 ("the trader can't tell if a flaw hurts"): per tag, does the flaw go with a lower target-1-first
# rate than the clear alerts? A pooled two-proportion test per tag (backtest.baseline.two_proportion_p), Holm across
# the tags that have enough decided outcomes on BOTH sides (validation.yaml reporting.min_n), alpha = 1 - ci_level.
# TOO_FEW when either side is below min_n: no difference is shown then. Association only, never the cause.
HURTS, HELPS, NO_CLEAR_EFFECT, TOO_FEW = "HURTS", "HELPS", "NO_CLEAR_EFFECT", "TOO_FEW"
EFFECT_BASIS = ("target 1 hit before the stop, share of decided paper outcomes (one per successor chain), flagged vs "
                "clear alerts; two-proportion test, Holm-adjusted across the {m} flaws with enough outcomes on both "
                "sides at alpha {alpha}")


def effects(tags: list[dict], cfg: dict | None) -> list[dict]:
    from ideas.paper_scores import rate_differences
    tested = rate_differences({t["tag"]: (t["tagged"], t["untagged"]) for t in tags}, cfg)
    basis = EFFECT_BASIS.format(m=tested["tested"], alpha=tested["alpha"])
    for t in tags:
        d = tested["pairs"].get(t["tag"])
        if d is None:
            t["effect"] = {"verdict": TOO_FEW, "diff_pts": None, "p": None, "p_adjusted": None, "basis": basis}
            continue
        verdict = (HURTS if d["diff_pts"] < 0 else HELPS) if d["differs"] and d["diff_pts"] else NO_CLEAR_EFFECT
        t["effect"] = {"verdict": verdict, "diff_pts": d["diff_pts"], "p": d["p"], "p_adjusted": d["p_adjusted"], "basis": basis}
    return tags


def board_view(ledger: PaperLedger, weeks: int = 1, cuts: dict | None = None, cfg: dict | None = None,
               feedback=None) -> dict:
    """GET body: the flaw board of the current tag version over the last ``weeks`` weeks of tagged sessions (anchored
    on the newest tagged session). Read only: never creates the ledger file or a table."""
    cuts = cuts or load_cuts()
    version = tag_version(cuts)
    if not ledger.exists():
        return _envelope(ledger, status="UNAVAILABLE", tag_version=version, reason="the paper ledger has not been built yet")
    with ledger.read() as conn:
        if not _table(conn, "alert_review_tags"):
            return _envelope(ledger, status="UNAVAILABLE", tag_version=version,
                             reason="no alert review stored yet (nightly batch job alert_review)")
        sessions = [r[0] for r in conn.execute("SELECT session FROM alert_review_runs WHERE tag_version=? "
                                               "ORDER BY session", (version,))]
        if not sessions:
            return _envelope(ledger, status="UNAVAILABLE", tag_version=version,
                             reason="no alert review stored for the current tag version yet")
        start = (date.fromisoformat(sessions[-1]) - timedelta(days=7 * max(1, int(weeks)) - 1)).isoformat()
        window = [s for s in sessions if s >= start]
        marks = ",".join("?" * len(window))
        tag_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM alert_review_tags WHERE tag_version=? AND session IN ({marks}) ORDER BY session, idea_id, "
            f"tag", (version, *window))]
        ledger_by_id = {r["idea_id"]: dict(r) for r in conn.execute(
            f"SELECT * FROM paper_ledger WHERE provenance=? AND session IN ({marks})", (LIVE, *window))} \
            if _table(conn, "paper_ledger") else {}
        held_rows = ([dict(r) for r in conn.execute(f"SELECT * FROM paper_held_track WHERE session IN ({marks}) "
                                                    f"ORDER BY session, entry_at, idea_id", window)]
                     if _table(conn, "paper_held_track") else None)
    from ideas.paper_scores import _settings
    cfg = cfg or _settings()
    tags = board(tag_rows, ledger_by_id, cfg)
    return _envelope(ledger, status="OK", tag_version=version, weeks=int(weeks), sessions=window,
                     owner_feedback=owner_feedback(feedback, window),
                     ideas=len({r["idea_id"] for r in tag_rows}), chains=len({r["chain_id"] for r in tag_rows}),
                     min_n=int(cfg["min_n"]), min_n_source="config/validation.yaml reporting.min_n",
                     multiple_comparisons=MULTIPLE.format(m=len(tags)), cuts=cuts, tags=tags,
                     held_track=held_block(held_rows), your_takes=takes_block(list(ledger_by_id.values())))


def held_block(rows: list[dict] | None) -> dict:
    """T-1588: the held-idea counterfactual track of the board's sessions, per family x market type (held_track.score)."""
    from ideas import held_track
    if rows is None:
        return {"status": "UNAVAILABLE", "reason": "no held track stored yet (nightly batch job paper_ledger)"}
    return {"status": "OK", "label": "HELD (counterfactual) / PAPER", "note": held_track.NOTE,
            **held_track.score(rows, held_track.promotion_rule())}


def takes_block(rows: list[dict]) -> dict:
    """T-1587: how many of the board's entered ideas carry the owner's own take from a recorded idea-position link (the
    paper ledger's taken / take_basis), and the paper net of the taken ones. Counts only; a missing link is unknown."""
    if not rows or "taken" not in rows[0]:
        return {"status": "UNAVAILABLE", "reason": "the paper ledger rows carry no take yet (rebuilt by the next run)"}
    taken = [r for r in rows if r.get("taken") == 1]
    priced = [r for r in taken if to_float(r.get("net_rupees_1_lot")) is not None]
    return {"status": "OK", "ideas": len(rows), "taken": len(taken),
            "skipped": sum(r.get("taken") == 0 for r in rows), "no_link": sum(r.get("taken") is None for r in rows),
            "by_basis": dict(sorted(Counter(r.get("take_basis") for r in taken).items(), key=lambda kv: str(kv[0]))),
            "taken_paper_net_rupees_1_lot": round(sum(float(r["net_rupees_1_lot"]) for r in priced), 2) if priced else None,
            "note": "Paper net at the card's entry, not your fills; your fills are in the Trade Tracker."}


def owner_feedback(feedback, sessions: list[str]) -> dict:
    """T-1594: the owner's own Day review marks over the board's sessions, per idea family (counts only). Evidence for
    the review beside the tags; it never changes a tag, an outcome or a rule."""
    if feedback is None or not sessions:
        return {"status": "UNAVAILABLE", "reason": "no Day review marks read", "reviewed": 0, "families": {}}
    from ideas import day_review
    rows = feedback.between(sessions[0], sessions[-1])
    return {"status": "OK", "reviewed": len(rows), "families": day_review.family_counts(rows),
            "basis": "your Day review marks (worked / did not work / right to skip, fixed tags), counts only"}


# -- the batch job ---------------------------------------------------------------------------------------------------
def _tracker_trades(url: str | None, session: str) -> tuple[list[dict] | None, str | None]:
    import asyncio
    from ideas.personal_summary_router import fetch_past_day
    body, reason = asyncio.run(fetch_past_day(url, session))
    if body is None:
        return None, reason
    items = body.get("items") if isinstance(body, dict) else None
    return ([i for i in items if isinstance(i, dict)], None) if isinstance(items, list) else \
        (None, "unexpected Trade Tracker response")


def run(store, ledger: PaperLedger, session: date, cuts: dict, minute_dir: Path, *, rows: list[dict] | None = None,
        trades: list[dict] | None = None, trades_reason: str | None = None, tape=None, tape_reason: str | None = None,
        allow_missing_bars: bool = False) -> dict:
    """Tag one session and store it. Returns {"deferred": bool, "reason", "summary", "rows"}."""
    iso = session.isoformat()
    if rows is None:
        rows = ledger_rows(ledger, iso)
        if rows is None:
            return {"deferred": True, "reason": f"the paper ledger has no run for {iso} yet (job paper_ledger)",
                    "summary": None, "rows": []}
    live = [r for r in rows if r.get("provenance") == LIVE]
    cache: dict[str, tuple[list | None, str | None]] = {}

    def bars_of(symbol):
        if symbol not in cache:
            minute = session_minute_bars(minute_dir, symbol, session) if symbol else None
            cache[symbol] = ((five_minute_bars(minute), None) if minute else
                             (None, f"the {iso} 1-minute bars of {symbol} are not archived (job minute_history)"))
        return cache[symbol]

    symbols = sorted({r.get("symbol") for r in live if r.get("symbol")})
    archived = [s for s in symbols if bars_of(s)[0] is not None]
    if live and not archived and not allow_missing_bars:
        return {"deferred": True, "reason": f"no underlying 1-minute bars archived for {iso} yet (job minute_history)",
                "summary": None, "rows": []}
    found = read_session(store, iso, [r["idea_id"] for r in live])
    tagged = tag_session(live, found, session, cuts, bars_of, trades, trades_reason, tape, tape_reason)
    inputs = {"ideas": len(live), "underlyings": len(symbols), "underlyings_archived": len(archived),
              "trades": None if trades is None else len(trades), "trades_reason": trades_reason,
              "tape": tape is not None, "tape_reason": tape_reason}
    summary = write_session(ledger, iso, tag_version(cuts), tagged, inputs)
    return {"deferred": False, "reason": None, "summary": summary, "rows": tagged}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-1343 nightly alert review: flaw tags per LIVE entered idea "
                                                 "(review labels only; never an order, never a rule change).")
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH or "
                                                   "orchestrator/data/orchestrator.sqlite3)")
    parser.add_argument("--ledger", default=None, help="default: <db stem>-paper-ledger.sqlite3 next to --db")
    parser.add_argument("--minute-dir", default=None, help=f"archived bars root (default {MINUTE_DIR_ENV} or "
                                                           "replay_lab/data/minute_history)")
    parser.add_argument("--tapes", nargs="*", default=None, help="quote tape roots (default MIA_QUOTE_TAPE_DIR)")
    parser.add_argument("--tracker-url", default=None, help=f"Trade Tracker (default {trades_client.URL_ENV} or "
                                                            f"{trades_client.DEFAULT_URL})")
    parser.add_argument("--no-tracker", action="store_true", help="do not read the owner's trades (CHASED_FILL "
                                                                  "UNAVAILABLE)")
    parser.add_argument("--trades-file", default=None,
                        help="the owner's trades as a JSON list of Tracker trade items (instead of the Tracker read)")
    parser.add_argument("--from-outcomes", action="store_true",
                        help="tag from the session outcomes read model when the paper ledger has no run yet "
                             "(same rows the ledger would store; costs not modelled)")
    parser.add_argument("--allow-missing-bars", action="store_true",
                        help="tag although no underlying bars are archived (bar tags UNAVAILABLE) instead of deferring")
    parser.add_argument("--json", default=None, help="also write the tag rows to this JSON file")
    args = parser.parse_args(argv)
    session = date.fromisoformat(args.session)
    from ideas.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    try:
        cuts = load_cuts()
    except (OSError, KeyError, ValueError) as exc:
        print(f"CONFIG: config/alert_review.yaml unreadable ({type(exc).__name__})", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    from ideas import paper_ledger, session_outcomes
    from ideas.ideas.store import IdeaStore
    store = IdeaStore(db, LIVE)   # read use only (never initialised here)
    ledger = PaperLedger(Path(args.ledger) if args.ledger else ledger_path(db))
    rows = ledger_rows(ledger, session.isoformat())
    if rows is None and args.from_outcomes:
        rows, _ = paper_ledger.build_rows(store, session, None, args.tapes)
    tape, basis = (session_outcomes.session_tape(session) if args.tapes is None
                   else session_outcomes.session_tape(session, args.tapes))
    if args.no_tracker:
        trades, trades_reason = None, "the owner's trades were not read (--no-tracker)"
    elif args.trades_file:
        trades, trades_reason = json.loads(Path(args.trades_file).read_text(encoding="utf-8")), None
    else:
        url = args.tracker_url or trades_client.base_url() or None
        trades, trades_reason = _tracker_trades(url, session.isoformat())
    minute_dir = Path(args.minute_dir or os.getenv(MINUTE_DIR_ENV, "").strip() or DEFAULT_MINUTE_DIR)
    result = run(store, ledger, session, cuts, minute_dir, rows=rows, trades=trades, trades_reason=trades_reason,
                 tape=tape, tape_reason=basis.get("reason"), allow_missing_bars=args.allow_missing_bars)
    if result["deferred"]:
        paper_ledger.report_job(0, 0, None, detail=f"alert review {session}: DEFERRED, {result['reason']}",
                                deferred=True)
        print(f"DEFERRED: {result['reason']}")
        return 0
    mine = result["summary"]
    detail = (f"alert review {mine['session']}: {mine['ideas']} ideas, {mine['rows']} tag rows ({mine['tagged']} "
              f"tagged, {mine['unavailable']} unavailable), version {mine['tag_version']}")
    paper_ledger.report_job(mine["rows"], mine["rows"], mine["ideas"] * len(TAG_ORDER), detail=detail)
    if args.json:
        Path(args.json).write_text(json.dumps(result["rows"], indent=1, sort_keys=True), encoding="utf-8")
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
