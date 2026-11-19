"""T-1594 (owner 24 Oct 2026): the Day review. A session's entry cards stay readable after the close, until the next
session's 09:00 (and in history after), each with its PAPER outcome after costs, so the owner can mark which worked.

Owner, 24 Oct: "keep the previous day contract till next morning so we can analyze all alerts post market hours; user
can also provide input on which worked and which failed so we can improve our system".

What this is, and what it is not:
* VISIBILITY ONLY. The lapse rule for trading is unchanged (ideas.yaml approval_lapse, inbox LAPSED): nothing here
  revives, approves, sizes, places, changes or cancels anything. A lapsed card is shown as "Expired before you decided".
* Readers reused (no second engine): the session outcomes read model (ideas/session_outcomes.build: every idea of
  the session with its journal, gates stamped at entry, MFE / MAE) and the nightly paper ledger
  (ideas/paper_ledger.py: 1 lot at the card's entry, stop and targets, net after config/costs.yaml). Before the
  night's ledger run the session outcomes figures are shown, labelled as such. LIVE provenance only.
* The gate verdicts are the ones STORED at the time (the backtest gate and the static risk gate stamped on the entry
  event, the live quote verdict recorded when the card was first shown, the level check); nothing is re-evaluated now.
* Owner feedback per card: verdict worked | did_not_work | right_to_skip, tags from a FIXED list (so they can be
  counted), a note. Stored in the decisions service's own side file ``<db stem>-day-review.sqlite3`` (one current row
  per card, editable; every save is also appended to a history table with who / when). Feedback never changes a
  trading rule by itself: it is evidence for the nightly alert review (alert_review.board_view ``owner_feedback``) and
  the learning loop (``family_counts``), which an owner-approved ticket may act on.

A GET never writes (T-442): the feedback file is only created by the first POST.
"""
from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing
import os
import pickle
import threading
from collections import Counter
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from shared.observability.sqlite_pool import pooled_connection
from ideas import clock as clk
from shared.session import IST
from shared.contracts.numeric import parse_number

_log = logging.getLogger(__name__)

SCHEMA = "day_review/1"
CARDS_SCHEMA = "cards/2"   # T-3975: the card carries its stages, its alert lag and its stop in force; a kept body of the old shape is rebuilt
LABEL = "PAPER / SIMULATED outcomes · your own review"
NOTE = ("Outcomes are PAPER / SIMULATED: 1 lot at the card's entry, stop and targets under the idea's own exit rules, "
        "net after config/costs.yaml. Your marks are review notes: they never change a trading rule by themselves, and "
        "no order was or will be placed, modified or cancelled.")
LIVE = "LIVE"
VERDICTS = {"worked": "Worked", "did_not_work": "Did not work", "right_to_skip": "Right to skip"}
TAGS = {"entry_too_late": "Entry too late", "stop_too_tight": "Stop too tight", "target_too_far": "Target too far",
        "hard_to_exit": "Hard to exit", "against_trend": "Against the trend", "news": "News", "other": "Other"}
NOTE_MAX = 500
BY_MAX = 64
CACHE_TTL_S = 60
SETTLED_BASIS = ("a settled session (after the next session's pre-open): kept until anything stored about its ideas "
                 "or its paper ledger run changes")
# DB audit 17 Nov 2026 (GET /api/ideas/day-review p50 1.5 s, p95 6.5 s live 16 Nov): in session the carried-over ideas
# of the last completed session still get events, so its data stamp moves and every first read after a restart (or
# after the 60 s window) rebuilt the body while the owner waited. The router now serves the session's LAST KEPT body at
# once, labelled stale with when it was built, and builds the fresh one behind it (``stale_ok``).
STALE_BASIS = ("the last kept build of this session, made before the newest changes to its ideas or paper ledger; a "
               "fresh build is under way and replaces it on a later read")
CACHE_MAX_SESSIONS = 4   # kept bodies (each ~0.3-1 MB of rows): the sessions a review looks back over (technical)
DISK_MAX_SESSIONS = 20   # T-2891: bodies kept on disk, newest sessions (about a month of sessions; technical, no trading value)
LOOKBACK_DAYS = 15          # how far back the default looks for the last completed session (long holiday weeks)

# the card's state on the Desk at the time (inbox status of its entry card; T-2111 lane words: Take with care is gone)
STATES = {
    "approved": "You approved",
    "skipped": "You said no",
    "pending": "Not decided",
    "expired": "Expired before you decided",
    "held": "Watch only: backtest says this loses",
    "take_with_care": "Watch only: hard to exit",
    "watch_only": "Watch only",
}
# the outcome groups the page lists, in this order
GROUPS = {
    "target": "Reached target 1",
    "stop": "Stopped out",
    "other_exit": "Closed without target or stop",
    "open": "Still open (carried)",
    "not_triggered": "Entry price never reached",
}
_GROUP_OF = {"T1_BEFORE_STOP": "target", "STOP_FIRST": "stop", "EXPIRED": "other_exit", "OPEN": "open",
             "NOT_ENTERED": "not_triggered"}
_STATUS_STATE = {"APPROVED": "approved", "REJECTED": "skipped", "PENDING_APPROVAL": "pending", "LAPSED": "expired",
                 "HELD_BACKTEST": "held", "INFO_ONLY": "watch_only"}

FEEDBACK_TABLES = """
CREATE TABLE IF NOT EXISTS day_review_feedback (
  session TEXT NOT NULL, idea_id TEXT NOT NULL, family TEXT, verdict TEXT NOT NULL, tags_json TEXT NOT NULL,
  note TEXT, by TEXT NOT NULL, at TEXT NOT NULL, first_at TEXT NOT NULL, revision INTEGER NOT NULL,
  PRIMARY KEY (session, idea_id));
CREATE INDEX IF NOT EXISTS day_review_feedback_family ON day_review_feedback(family, session);
CREATE TABLE IF NOT EXISTS day_review_feedback_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, idea_id TEXT NOT NULL, family TEXT,
  verdict TEXT NOT NULL, tags_json TEXT NOT NULL, note TEXT, by TEXT NOT NULL, at TEXT NOT NULL, revision INTEGER NOT NULL);
"""


class FeedbackError(ValueError):
    """A feedback body outside the fixed vocabulary or limits (HTTP 422), or a card not in that session (HTTP 404)."""

    def __init__(self, problems: list[str], status: int = 422) -> None:
        super().__init__("; ".join(problems))
        self.problems, self.status = problems, status


# -- the review window -----------------------------------------------------------------------------------------------
def _schedule():
    import shared.session
    return shared.session.load()


def _close_at(sched, day: date) -> datetime | None:
    return sched.at(day, sched.close_time(day, "FO"))


def _after(sched, day: date) -> date | None:
    probe = day
    for _ in range(LOOKBACK_DAYS):
        probe += timedelta(days=1)
        if sched.may_be_session(probe):
            return probe
    return None


def _before(sched, day: date) -> date | None:
    probe = day
    for _ in range(LOOKBACK_DAYS):
        probe -= timedelta(days=1)
        if sched.may_be_session(probe):
            return probe
    return None


def review_period(session: date, sched=None) -> dict:
    """{opens_at: the session's F&O close, closes_at: the next session's pre-open start (09:00 IST)}; None = unknown."""
    sched = sched or _schedule()
    following = _after(sched, session)
    pre = sched.window(following, "CM_CAS", "preopen") if following else None
    opens, closes = _close_at(sched, session), (sched.at(following, pre[0]) if pre else None)
    return {"opens_at": opens.isoformat() if opens else None, "closes_at": closes.isoformat() if closes else None,
            "next_session": following.isoformat() if following else None,
            "source": "config/session_schedule.yaml (F&O close; next session's pre-open start)"}


def period_state(period: dict, now: datetime) -> str:
    """OPEN (close .. next 09:00), HISTORY (after it), NOT_YET (before the close), UNKNOWN (schedule unknown)."""
    try:
        opens = datetime.fromisoformat(period["opens_at"])
    except (TypeError, ValueError):
        return "UNKNOWN"
    if now < opens:
        return "NOT_YET"
    closes = period.get("closes_at")
    return "OPEN" if closes is None or now < datetime.fromisoformat(closes) else "HISTORY"


def settled(session: date, now: datetime | None = None, sched=None) -> bool:
    """T-2891 / T-2939: True when ``session`` is HISTORY at ``now`` (the next session's pre-open has started; the
    market calendar of shared.session): nothing new is triggered for it, so its read models may be kept on its own
    data stamp (store.session_version)."""
    sched = sched or _schedule()
    now = (now or clk.now(IST)).astimezone(IST)
    return period_state(review_period(session, sched), now) == "HISTORY"


def last_completed(now: datetime | None = None, sched=None) -> date | None:
    """The newest session whose close has passed at ``now`` (today after the close, else the session before today)."""
    sched = sched or _schedule()
    now = (now or clk.now(IST)).astimezone(IST)
    today = now.date()
    close = _close_at(sched, today)
    if sched.is_trading_day(today) and close is not None and now >= close:
        return today
    return _before(sched, today)


# -- one card --------------------------------------------------------------------------------------------------------


def _decisive_card(journal: dict) -> dict | None:
    """The inbox card that says what happened to the idea: an approved one first, else the entry card, else the last."""
    from ideas.ideas.entries import IDEA_ENTRY_EVENTS   # a WATCHLIST / APPROACHING card is not an entry card
    cards = [c for c in journal.get("cards") or [] if str(c.get("event_type") or "").upper() in IDEA_ENTRY_EVENTS]
    approved = [c for c in cards if c.get("status") == "APPROVED"]
    if approved:
        return approved[0]
    entry = next((c for c in cards if c.get("status") == journal.get("decision")), None)
    return entry or (cards[-1] if cards else None)


def card_state(item: dict) -> tuple[str, dict | None]:
    """(state code, the decisive inbox card). No entry card = watch only (the idea never became an entry card)."""
    journal = item.get("journal") or {}
    card = _decisive_card(journal)
    if card is None:
        return "watch_only", None
    state = _STATUS_STATE.get(str(card.get("status") or ""), "pending")
    quote = ((card.get("at_alert") or journal.get("at_alert")) or {}).get("quote_verdict")
    if state in ("pending", "expired") and quote == "THIN":
        state = "take_with_care"
    return state, card


def gate_rows(item: dict, card: dict | None) -> list[dict]:
    """The gate verdicts stored at the time, in plain words; a gate with nothing stored says so (never 'passed')."""
    gates = item.get("gates") or {}
    out = []
    bt = gates.get("backtest")
    out.append({"gate": "backtest", "name": "Backtest", "verdict": (bt or {}).get("verdict"),
                "code": (bt or {}).get("code"),
                "words": (str(bt.get("reason") or bt.get("verdict") or "no reason stored")) if bt else "not stored for this card"})
    risk = gates.get("risk")
    failed = ", ".join(risk.get("failed") or []) if isinstance(risk, dict) else ""
    out.append({"gate": "risk", "name": "Risk checks at entry", "verdict": (risk or {}).get("verdict"),
                "words": (f"{risk.get('verdict')}{' · failed: ' + failed if failed else ''}") if risk
                else "not stored for this card"})
    alert = (card or {}).get("at_alert") or (item.get("journal") or {}).get("at_alert") or {}
    verdict = alert.get("quote_verdict")
    spread = parse_number(alert.get("spread_pct"))
    out.append({"gate": "liquidity", "name": "Live quote when shown", "verdict": verdict,
                "words": (f"{verdict}{f' · spread {spread:.1f} %' if spread is not None else ''}" if verdict else
                          alert.get("quote_missing_reason") or "no quote recorded when the card was shown")})
    out.append({"gate": "levels", "name": "Entry, stop and targets", "verdict": "OK" if item.get("levels_valid") else "INVALID",
                "words": "consistent" if item.get("levels_valid") else (item.get("levels_issue") or "not consistent")})
    return out


def outcome_block(item: dict, ledger_row: dict | None) -> dict:
    """The PAPER outcome: the nightly ledger row when built, else the session outcomes figures (labelled)."""
    code = item.get("outcome") or "NOT_ENTERED"
    entry, stop = parse_number(item.get("entry")), parse_number(item.get("stop"))
    risk = abs(entry - stop) if entry is not None and stop is not None and entry != stop else None
    mfe, mae = parse_number(item.get("mfe_r")), parse_number(item.get("mae_r"))
    exit_type = str(item.get("exit_type") or "")
    block = {"code": code, "group": _GROUP_OF.get(code, "other_exit"), "words": GROUPS[_GROUP_OF.get(code, "other_exit")],
             "target_reached": code == "T1_BEFORE_STOP" or exit_type.startswith("TARGET"),
             "stop_reached": code == "STOP_FIRST" or "STOP" in exit_type,
             "exit_type": item.get("exit_type"), "exit_reason": item.get("exit_reason"), "exit_at": item.get("exit_at"),
             "max_favourable_r": mfe, "max_adverse_r": mae,
             "max_favourable_points": round(mfe * risk, 2) if mfe is not None and risk else None,
             "max_adverse_points": round(mae * risk, 2) if mae is not None and risk else None,
             "label": "PAPER / SIMULATED"}
    if ledger_row is not None:
        block.update({"basis": "PAPER_LEDGER", "basis_words": "nightly paper ledger (1 lot, net after costs)",
                      "entry": parse_number(ledger_row.get("entry_fill")), "entry_basis": ledger_row.get("entry_fill_basis"),
                      "exit": parse_number(ledger_row.get("exit_fill")), "exit_basis": ledger_row.get("exit_fill_basis"),
                      "net_rupees_1_lot": parse_number(ledger_row.get("net_rupees_1_lot")),
                      "costs_rupees_1_lot": parse_number(ledger_row.get("costs_rupees_1_lot")),
                      "net_r": parse_number(ledger_row.get("net_r")), "cost_basis": ledger_row.get("cost_basis"),
                      "status": ledger_row.get("status")})
    else:
        settled = code not in ("NOT_ENTERED", "OPEN")
        block.update({"basis": "SESSION_OUTCOMES" if code != "NOT_ENTERED" else "NONE",
                      "basis_words": ("before tonight's paper ledger: the session outcomes figures (candle fills, "
                                      "fallback slippage)") if code != "NOT_ENTERED" else "never entered: no trade to price",
                      "entry": entry if code != "NOT_ENTERED" else None, "entry_basis": "CARD" if code != "NOT_ENTERED" else None,
                      "exit": parse_number(item.get("exit_price")) if settled else None,
                      "exit_basis": "CANDLE" if settled and item.get("exit_price") is not None else None,
                      "net_rupees_1_lot": parse_number(item.get("net_rupees_1_lot")),
                      "costs_rupees_1_lot": parse_number(item.get("costs_rupees_1_lot")),
                      "net_r": parse_number(item.get("r_multiple")), "cost_basis": None,
                      "status": "CLOSED" if settled else ("OPEN" if code == "OPEN" else None)})
    return block


def own_trade(item: dict) -> dict | None:
    """The owner's own trade linked to the idea (the idea-position link, else the Tracker match), or None."""
    journal = item.get("journal") or {}
    link, match = journal.get("link"), journal.get("personal_match")
    if not link and not journal.get("taken"):   # T-3460: the derived match's take (personal_match.taken), incl. nearby
        return None
    return {"taken": journal.get("taken"), "link": link,
            "match": match if isinstance(match, dict) else None,
            "words": ("you took this trade" if journal.get("taken") else
                      "linked, not taken" if journal.get("taken") is False else "linked trade")}


def build_card(item: dict, ledger_row: dict | None) -> dict:
    state, card = card_state(item)
    contract = item.get("tradingsymbol") or item.get("symbol")
    option = str(item.get("option_type") or "").upper()
    direction = ("CE (up)" if option == "CE" else "PE (down)" if option == "PE" else
                 "up" if str(item.get("side") or "BUY") == "BUY" else "down")
    return {"idea_id": item.get("idea_id"), "symbol": item.get("symbol"), "contract": contract,
            "direction": direction, "side": item.get("side"), "family": item.get("family") or "UNKNOWN",
            "kind": item.get("kind"), "time": item.get("entry_at") or item.get("triggered_at"),
            "shown_at": (card or {}).get("received_at"), "state": state, "state_words": STATES[state],
            "decision_note": (card or {}).get("decision_note"),
            "levels": {"entry": parse_number(item.get("entry")), "stop": parse_number(item.get("stop")),
                       "targets": [t for t in (item.get("targets") or []) if parse_number(t) is not None]},
            "gates": gate_rows(item, card), "outcome": outcome_block(item, ledger_row), "own_trade": own_trade(item),
            # T-3975 (Day review table): the signal and alert times, the lag, what the idea did and when, the stop in force
            "signal_at": item.get("triggered_at"), "entry_at": item.get("entry_at"),
            "alert_lag": item.get("trigger_lag") if isinstance(item.get("trigger_lag"), dict) else None,
            "stages": item.get("stages") if isinstance(item.get("stages"), list) else [],
            "stop_pair": item.get("stop_pair") if isinstance(item.get("stop_pair"), dict) else None,
            "option_type": item.get("option_type"), "feedback": None}


# -- the feedback store ----------------------------------------------------------------------------------------------
def feedback_path(trading_db: "str | Path") -> Path:
    from ideas.side_stores import side_path
    return side_path(trading_db, "day-review")


class FeedbackStore:
    """The owner's marks. ``connect`` creates the schema (the POST); ``read`` never creates anything (GETs)."""

    def __init__(self, database_path: "str | Path") -> None:
        self.database_path = Path(database_path)

    @contextmanager
    def connect(self) -> Iterator:
        with pooled_connection(self.database_path, busy_ms=30000, foreign_keys=False) as conn:
            conn.executescript(FEEDBACK_TABLES)
            yield conn

    @contextmanager
    def read(self) -> Iterator:
        with pooled_connection(self.database_path, busy_ms=500, foreign_keys=False) as conn:
            conn.execute("PRAGMA query_only = ON")
            try:
                yield conn
            finally:
                conn.execute("PRAGMA query_only = OFF")

    def _rows(self, sql: str, args: tuple) -> list[dict]:
        if not self.database_path.is_file():
            return []
        with self.read() as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='day_review_feedback'").fetchone() is None:
                return []
            return [_feedback(dict(r)) for r in conn.execute(sql, args)]

    @property
    def kept_dir(self) -> Path:
        """T-2891: the folder of the bodies kept on disk: derived answers one file per session beside the marks, never in
        the marks' database (a GET creates no database and changes no stored data, T-442)."""
        return self.database_path.with_name(f"{self.database_path.stem}-kept")

    def kept_body(self, session: str) -> tuple[str, str, dict] | None:
        """(data key, bar-source stamp, body) of the session's kept body, or None. An unreadable file is a rebuild (logged),
        never an error on the read."""
        try:
            row = json.loads((self.kept_dir / f"{session}.json").read_text(encoding="utf-8"))
            return row["data_key"], row["sources_stamp"], row["body"]
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            _log.warning("day_review_kept_body_unreadable session=%s error=%s", session, type(exc).__name__)
            return None

    def keep_body(self, session: str, data_key: str, sources_stamp: str, body: dict) -> None:
        """Keep the session's body (atomic replace), the newest DISK_MAX_SESSIONS sessions only. A failed write costs the
        next cold read a rebuild (logged), never this read's answer."""
        target = self.kept_dir / f"{session}.json"
        partial = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            self.kept_dir.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps({"data_key": data_key, "sources_stamp": sources_stamp, "body": body}),
                               encoding="utf-8")
            os.replace(partial, target)
            for old in sorted(self.kept_dir.glob("*.json"), reverse=True)[DISK_MAX_SESSIONS:]:
                old.unlink(missing_ok=True)
        except OSError as exc:
            _log.warning("day_review_kept_body_not_saved session=%s error=%s", session, type(exc).__name__)
            partial.unlink(missing_ok=True)

    @property
    def table_dir(self) -> Path:
        """T-3975: the day tables, one file per finished session, beside the kept bodies: the rows the owner sees on Trades and
        the research code reads (ideas/day_table.py)."""
        return self.database_path.with_name(f"{self.database_path.stem}-table")

    def kept_table(self, session: str) -> dict | None:
        """The stored day table of a finished session, or None. An unreadable file is a rebuild (logged)."""
        try:
            return json.loads((self.table_dir / f"{session}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            _log.warning("day_table_unreadable session=%s error=%s", session, type(exc).__name__)
            return None

    def keep_table(self, session: str, table: dict) -> None:
        """Store the session's day table (atomic replace; every session is kept: a table is a few dozen rows). A failed write
        costs the research code one rebuild (logged), never the page's answer."""
        target = self.table_dir / f"{session}.json"
        partial = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            self.table_dir.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
            os.replace(partial, target)
        except OSError as exc:
            _log.warning("day_table_not_saved session=%s error=%s", session, type(exc).__name__)
            partial.unlink(missing_ok=True)

    def for_session(self, session: str) -> dict[str, dict]:
        return {r["idea_id"]: r for r in self._rows("SELECT * FROM day_review_feedback WHERE session=?", (session,))}

    def between(self, first: str, last: str) -> list[dict]:
        return self._rows("SELECT * FROM day_review_feedback WHERE session BETWEEN ? AND ? ORDER BY session, idea_id",
                          (first, last))

    def save(self, *, session: str, idea_id: str, family: str | None, verdict: str, tags: list[str], note: str | None,
             by: str) -> dict:
        at = clk.now(IST).isoformat()
        tags_json = json.dumps(tags)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT first_at, revision FROM day_review_feedback WHERE session=? AND idea_id=?",
                               (session, idea_id)).fetchone()
            revision = (old["revision"] + 1) if old else 1
            conn.execute("INSERT OR REPLACE INTO day_review_feedback (session, idea_id, family, verdict, tags_json, note,"
                         " by, at, first_at, revision) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (session, idea_id, family, verdict, tags_json, note, by, at, old["first_at"] if old else at,
                          revision))
            conn.execute("INSERT INTO day_review_feedback_history (session, idea_id, family, verdict, tags_json, note, by,"
                         " at, revision) VALUES (?,?,?,?,?,?,?,?,?)",
                         (session, idea_id, family, verdict, tags_json, note, by, at, revision))
            row = conn.execute("SELECT * FROM day_review_feedback WHERE session=? AND idea_id=?",
                               (session, idea_id)).fetchone()
        return _feedback(dict(row))


def _feedback(row: dict) -> dict:
    tags = json.loads(row.pop("tags_json") or "[]")
    return {**row, "tags": tags, "verdict_words": VERDICTS.get(row.get("verdict"), row.get("verdict")),
            "tag_words": [TAGS.get(t, t) for t in tags]}


def validate(body: dict) -> dict:
    """The cleaned feedback body, or FeedbackError listing every problem in plain words."""
    problems = []
    try:
        session = date.fromisoformat(str(body.get("session") or "")).isoformat()
    except ValueError:
        session = None
        problems.append("session must be a date (YYYY-MM-DD)")
    idea_id = str(body.get("idea_id") or "").strip()
    if not idea_id or len(idea_id) > 200:
        problems.append("idea_id is required (at most 200 characters)")
    verdict = body.get("verdict")
    if verdict not in VERDICTS:
        problems.append(f"verdict must be one of {', '.join(VERDICTS)}")
    raw_tags = body.get("tags") or []
    if not isinstance(raw_tags, list):
        problems.append("tags must be a list")
        raw_tags = []
    unknown = [str(t) for t in raw_tags if t not in TAGS]
    if unknown:
        problems.append(f"unknown tag(s) {', '.join(unknown[:5])}: allowed {', '.join(TAGS)}")
    tags = [t for t in TAGS if t in raw_tags]          # fixed order, no duplicates
    note = body.get("note")
    note = str(note).strip() if note is not None else ""
    if len(note) > NOTE_MAX:
        problems.append(f"note is longer than {NOTE_MAX} characters")
    if "other" in tags and not note:
        problems.append("the tag 'other' needs a note saying what it was")
    by = str(body.get("by") or "owner").strip()[:BY_MAX] or "owner"
    if problems:
        raise FeedbackError(problems)
    return {"session": session, "idea_id": idea_id, "verdict": verdict, "tags": tags, "note": note or None, "by": by}


def idea_family(store, idea_id: str, session: str) -> str | None:
    """The idea's family when it is a LIVE idea of ``session``; FeedbackError(404) otherwise (read only)."""
    with store.connect() as conn:
        known = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ideas'").fetchone()
        row = conn.execute("SELECT family, opened_session, mode FROM ideas WHERE idea_id=?",
                           (idea_id,)).fetchone() if known else None
    if row is None or row["opened_session"] != session or str(row["mode"]).upper() != LIVE:
        raise FeedbackError([f"no LIVE card {idea_id} on {session}"], status=404)
    return row["family"]


def save_feedback(store, feedback: FeedbackStore, body: dict) -> dict:
    clean = validate(body)
    family = idea_family(store, clean["idea_id"], clean["session"])
    saved = feedback.save(family=family, **clean)
    invalidate(clean["session"])
    _log.info("day_review_feedback_saved session=%s verdict=%s tags=%d revision=%s", clean["session"],
              clean["verdict"], len(clean["tags"]), saved["revision"])
    return saved


def family_counts(rows: list[dict]) -> dict[str, dict]:
    """Per family: how many cards the owner marked worked / did not work / right to skip, and each tag's count.
    Counts only (data for the learning loop); never a rate or a verdict on a rule."""
    out: dict[str, dict] = {}
    for r in rows:
        fam = r.get("family") or "UNKNOWN"
        block = out.setdefault(fam, {"reviewed": 0, **{v: 0 for v in VERDICTS}, "tags": Counter()})
        block["reviewed"] += 1
        block[r["verdict"]] = block.get(r["verdict"], 0) + 1
        block["tags"].update(r.get("tags") or [])
    return {fam: {**b, "tags": {t: b["tags"][t] for t in TAGS if b["tags"][t]}} for fam, b in sorted(out.items())}


# -- the read --------------------------------------------------------------------------------------------------------
_cache: dict[str, tuple[float, Any, dict]] = {}
_lock = threading.Lock()


def invalidate(session: str | None = None) -> None:
    with _lock:
        if session is None:
            _cache.clear()
        else:
            _cache.pop(session, None)


def _ledger_built_at(conn, session: str) -> str | None:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "paper_ledger_runs" not in tables:
        return None
    run = conn.execute("SELECT built_at FROM paper_ledger_runs WHERE session=?", (session,)).fetchone()
    return run["built_at"] if run is not None else None


def ledger_version(ledger, session: str) -> str | None:
    """The session's ledger version, the kept body's version: one indexed row, never the ledger body.
    5 Nov (slow list, Paper page 9.1 s): every read, a kept one too, read all the session's LIVE ledger rows only to
    take this stamp. T-2891 (live 12 Nov 09:12: cold reads of 4-9 Nov 1.9-3.2 s in session): it was the run's built_at,
    and the nightly ledger re-writes every earlier session still holding an OPEN row (paper_ledger.sessions_to_refresh,
    up to 20) with a new built_at although its rows are the same, so the kept bodies of those sessions went stale each
    night. It is now the run's content (the rows' fingerprint and the costs version): a rerun on the same evidence keeps
    the body."""
    if ledger is None or not ledger.exists():
        return None
    with ledger.read() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "paper_ledger_runs" not in tables:
            return None
        run = conn.execute("SELECT fingerprint, costs_version FROM paper_ledger_runs WHERE session=?",
                           (session,)).fetchone()
    return None if run is None else f"{run['fingerprint']}:{run['costs_version']}"


def _ledger_rows(ledger, session: str) -> tuple[dict[str, dict] | None, str | None]:
    """({idea_id: LIVE ledger row}, built_at) for the session, or (None, None) when the ledger has no run for it."""
    if ledger is None or not ledger.exists():
        return None, None
    with ledger.read() as conn:
        built_at = _ledger_built_at(conn, session)
        if built_at is None:
            return None, None
        rows = {r["idea_id"]: dict(r) for r in conn.execute(
            "SELECT * FROM paper_ledger WHERE session=? AND provenance=?", (session, LIVE))}
    return rows, built_at


def in_own_process(fn, *args):
    """T-2891: ``fn(*args)`` in one short-lived process of its own, so a long read of files holds this service's GIL (and
    with it the event loop and the passes) for nothing. ``fn`` and its arguments are picklable; a failure raises. Also
    the Backtest page's equity curves (T-3273, ideas/backtest_view.py)."""
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(fn, *args).result()


def bar_sources(symbols: list, session: date) -> dict:
    """recorded.session_sources of the session's underlyings, built once per state of the files it reads.
    5 Nov (slow list: Paper page 9.1 s, Day review 8.0 s; live probe 8.7 s cold, 27 ms kept, the session outcomes
    build behind it 0.1-0.3 s): the 150 underlyings' bar sources (each a 5-minute and a 1-minute series tail, the gzip
    partitions read whole) were rebuilt every time the body's 60 s window ran out, although for a reviewed session
    they change only when the backtest cache or the recording is written. Same answer; config_cache.memo_by_stat.
    T-2891: the build runs in a process of its own (in_own_process). A process that cannot start or fails is logged and
    the read answers from this thread, as before."""
    from backtest.core import data_root, load_config, recorded
    from config_cache import memo_by_stat
    names = tuple(sorted({s for s in symbols if s}))
    config = load_config()
    root = data_root(config)
    if root is None or not root.is_dir():
        return recorded.session_sources(list(names), session, config)

    def build() -> dict:
        try:
            return in_own_process(recorded.session_sources, list(names), session, config)
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError, pickle.PicklingError, BrokenExecutor) as exc:
            _log.warning("day_review_bar_sources_own_process_failed error=%s", type(exc).__name__)
            return recorded.session_sources(list(names), session, config)
    return memo_by_stat(("day_review_bar_sources", str(root), session.isoformat(), names),
                        recorded.session_source_inputs(names, session, config, root), build)


def bar_sources_stamp(symbols: list, session: date) -> str:
    """T-2891: the state of every file bar_sources reads for these underlyings (the same inputs as its memo), so a body
    kept on disk is never served once the backtest cache or the recording behind its bar-source labels was written."""
    from backtest.core import data_root, load_config, recorded
    from ideas.read_flights import file_stamp
    names = tuple(sorted({s for s in symbols if s}))
    config = load_config()
    root = data_root(config)
    if root is None or not root.is_dir():
        return "no-data-root"
    inputs = recorded.session_source_inputs(names, session, config, root)
    return hashlib.sha256(repr(file_stamp(*inputs)).encode()).hexdigest()


def _body_from_disk(feedback: FeedbackStore, iso: str, session: date, data_key: str) -> dict | None:
    """T-2891: the kept body when the session's data and its bar-source files are as they were when it was built."""
    row = feedback.kept_body(iso)
    if row is None or row[0] != data_key:
        return None
    if _sources_final(row[2]):
        return row[2]
    return row[2] if row[1] == bar_sources_stamp([c.get("symbol") for c in row[2]["cards"]], session) else None


def _kept_sources(feedback: FeedbackStore, iso: str, symbols: list, stamp: str) -> dict | None:
    """T-2891 (live 13 Nov in session: first reads of 12 Nov 1.06 s, 11 Nov 2.22 s; repeats 50-70 ms): in session the
    ideas carried over from a past session still get events, so its data stamp moves and the body is rebuilt; the
    rebuild also re-read every underlying's bar sources in a new process although those files had not changed. The kept
    body's bar sources are reused when they cover the same underlyings and are final or their files' stamp is the
    same; anything else reads them again (None)."""
    row = feedback.kept_body(iso)
    if row is None:
        return None
    kept = row[2] or {}
    sources = kept.get("bar_sources") or {}
    if set((sources.get("symbols") or {})) != {s for s in symbols if s}:
        return None
    return sources if _sources_final(kept) or row[1] == stamp else None


def _sources_final(body: dict) -> bool:
    """A kept body whose every underlying's bars are Kite exchange history: that label cannot change. Live 6 Nov: the
    after-close fetch rewrites each symbol's current-year file, so the stamp moved every evening and every kept body of
    every past session was rebuilt on its next read."""
    from backtest.core.recorded import KITE
    sources = body.get("bar_sources") or {}
    rows = (sources.get("symbols") or {}).values()
    return sources.get("status") == "OK" and bool(rows) and all(r.get("source") == KITE for r in rows)


def fill_kept(store, ledger, feedback: FeedbackStore, latest: date, *, costs_cfg=None, now: datetime | None = None,
              sched=None) -> int:
    """T-2891: build and keep the bodies of the sessions before ``latest``, newest first, up to DISK_MAX_SESSIONS, each
    one whose kept body is missing or stale (kept_fresh), so a past session's first read is one file. Off-market only, one at a time (the caller's thread). A session in progress keeps its CPU: nothing is built.
    Returns the bodies built."""
    import shared.session
    now = (now or clk.now(IST)).astimezone(IST)
    if shared.session.settled_since(now) is None:
        return 0
    sched, built, day = sched or _schedule(), 0, latest
    for _ in range(DISK_MAX_SESSIONS - 1):
        day = _before(sched, day)
        if day is None:
            break
        if kept_fresh(store, ledger, feedback, day):
            continue
        view(store, ledger, feedback, day, costs_cfg=costs_cfg, now=now, sched=sched)
        built += 1
    return built


def kept_fresh(store, ledger, feedback: FeedbackStore, session: date) -> bool:
    """T-2891: the session's body on disk is still its answer (same data stamp, same bar sources). Live 12 Nov: the fill
    stopped at the first session holding ANY kept body, so a stale one (its data moved since) and every session behind
    it waited for their first read in session (1.9-3.2 s) to be rebuilt."""
    iso = session.isoformat()
    data_key = json.dumps((ledger_version(ledger, iso), store.session_version(iso), CARDS_SCHEMA))
    return _body_from_disk(feedback, iso, session, data_key) is not None


def _paper_only_labels(cards: list[dict], ledger, iso: str) -> None:
    """Owner 19 Nov 2026: a card of a paper only family on a session after it went paper only says so ('Paper only: no edge
    yet') with its measured record and what promotion takes (ideas/family_standing.views). Earlier sessions keep what
    they were: sent. A failed read leaves the cards as they are (logged), never a failed review."""
    from ideas import family_standing
    try:
        views = family_standing.views(ledger)
    except Exception as exc:  # noqa: BLE001
        _log.warning("day_review_standing_failed error=%s", type(exc).__name__)
        return
    for card in cards:
        view = views.get(card.get("family"))
        if view is not None and iso > view["after"]:
            card["paper_only"] = {"label": view["label"], "record": view["record"], "promote": view["promote"],
                                  "gate": view["gate"]}
            card["state_words"] = view["label"]   # "In Ideas: Paper only: no edge yet"


def _cards(store, ledger, session: date, costs_cfg, positions, positions_reason) -> dict:
    from ideas import session_outcomes
    iso = session.isoformat()
    ledger_by_id, built_at = _ledger_rows(ledger, iso)
    report = session_outcomes.build(store, session, costs_cfg, limit=2000, positions=positions,
                                    positions_reason=positions_reason)
    live = [i for i in report["items"] if i.get("provenance") == LIVE]
    cards = [build_card(i, (ledger_by_id or {}).get(i.get("idea_id"))) for i in live]
    _paper_only_labels(cards, ledger, iso)
    return {"cards": cards, "excluded_not_live": len(report["items"]) - len(live), "ledger_built_at": built_at,
            "outcome_basis": "the nightly paper ledger (1 lot each, net after costs)" if built_at else
            "the paper ledger is not built for this session yet (nightly job paper_ledger): session outcomes figures",
            "personal_match_basis": report.get("personal_match_basis"), "costs_basis": report.get("costs_basis")}


def _rank(card: dict) -> tuple:
    return (card["feedback"] is not None, list(GROUPS).index(card["outcome"]["group"]), str(card["time"] or ""),
            str(card["idea_id"]))


def view(store, ledger, feedback: FeedbackStore, session: date | None = None, *, costs_cfg=None, positions=None,
         positions_reason: str | None = None, now: datetime | None = None, sched=None, stale_ok: bool = False) -> dict:
    """GET body: the session's cards (unreviewed first, then by outcome group and time) with the owner's marks.
    ``stale_ok`` (DB audit 17 Nov 2026): when the session's kept body on disk is out of date, answer with it at once,
    labelled (``kept.stale`` with its ``built_at``), instead of building; the caller builds the fresh one behind it."""
    sched = sched or _schedule()
    now = (now or clk.now(IST)).astimezone(IST)
    chosen = session or last_completed(now, sched)
    base = {"schema": SCHEMA, "label": LABEL, "note": NOTE, "as_of": now.isoformat(), "verdicts": VERDICTS,
            "tags": TAGS, "states": STATES, "groups": GROUPS, "decision_support_only": True,
            "trading_rule_change": "none: the approval lapse rule is unchanged; this only keeps the cards visible"}
    if chosen is None:
        return {**base, "status": "UNAVAILABLE", "session": None,
                "reason": "no completed session found in the market calendar"}
    iso = chosen.isoformat()
    period = review_period(chosen, sched)
    state = period_state(period, now)
    # T-2891 (live 5 Nov 09:59: GET ?session=2026-11-04 4.92 s against 500 ms): a settled session's body was rebuilt
    # whenever its 60 s window ran out, although nothing of that session changes after the next session opens. A
    # HISTORY session's body is kept on its own data stamp (the ledger run and store.session_version: the session's
    # ideas, events, outcomes, links, cards and notes) with no age limit; the body says so (`kept`).
    settled = state == "HISTORY" and hasattr(store, "session_version")
    # T-2891 (live 6 Nov 10:00: the first read of 2026-11-05 took 6.23 s cold, 0.05 s kept; every restart and the night
    # rest emptied the kept bodies): the body of a session before today, built with no Tracker match (the Tracker lists
    # today's positions only), is kept on disk too, under the same data stamp plus the state of its bar-source files.
    # The start-up warm reads the last completed session (ideas/startup_warm.py), so its first read in session is one
    # row, not a rebuild. `settled` (shared.session) still decides how long a body stays in memory.
    on_disk = positions is None and chosen < now.date() and hasattr(store, "session_version")
    version = ledger_version(ledger, iso)
    data_stamp = (version, store.session_version(iso), CARDS_SCHEMA) if settled or on_disk else None
    built_key = data_stamp if settled else version
    stale = False
    with _lock:
        hit = _cache.get(iso)
    kept = hit is not None and hit[1] == built_key and (settled or hit[0] > clk.monotonic())
    if kept:
        body = hit[2]
    else:
        data_key = json.dumps(data_stamp)
        body = _body_from_disk(feedback, iso, chosen, data_key) if on_disk else None
        kept = body is not None
        if body is None and stale_ok and on_disk:
            row = feedback.kept_body(iso)
            if row is not None and isinstance(row[2], dict) and {"cards", "bar_sources"} <= set(row[2]):
                body, kept, stale = row[2], True, True
        if body is None:
            body = _cards(store, ledger, chosen, costs_cfg, positions, positions_reason)
            body["built_at"] = now.isoformat()
            # T-1800: where each underlying's bars come from that session (Kite, Kite-filled or our own recording, P6(a)).
            # Imported here: the replay data layer imports the market-data gateway client, which alert_review (a user of
            # this module's feedback store) must not load (test_t1343 test_no_market_data_or_broker_client).
            symbols = [c.get("symbol") for c in body["cards"]]
            stamp = bar_sources_stamp(symbols, chosen) if on_disk else ""   # before the read: a write meanwhile rebuilds
            sources = _kept_sources(feedback, iso, symbols, stamp) if on_disk else None
            body = {**body, "bar_sources": sources if sources is not None else bar_sources(symbols, chosen)}
            if on_disk:
                feedback.keep_body(iso, data_key, stamp, body)
        if not stale:   # a stale body is never kept in memory as the session's current answer
            with _lock:
                _cache.pop(iso, None)
                _cache[iso] = (clk.monotonic() + CACHE_TTL_S, built_key, body)
                while len(_cache) > CACHE_MAX_SESSIONS:   # owner 5 Nov: one body per session ever read was kept
                    _cache.pop(next(iter(_cache)))
    marks = feedback.for_session(iso)
    sources = body["bar_sources"]["symbols"]
    cards = [{**c, "feedback": marks.get(c["idea_id"]), "bar_source": (sources.get(c.get("symbol")) or {}).get("source")}
             for c in body["cards"]]
    cards.sort(key=_rank)
    counts = {"cards": len(cards), "reviewed": sum(c["feedback"] is not None for c in cards),
              "to_review": sum(c["feedback"] is None for c in cards),
              "by_group": {g: sum(c["outcome"]["group"] == g for c in cards) for g in GROUPS},
              "by_state": {s: sum(c["state"] == s for c in cards) for s in STATES},
              "by_verdict": {v: sum((c["feedback"] or {}).get("verdict") == v for c in cards) for v in VERDICTS}}
    priced = [c["outcome"]["net_rupees_1_lot"] for c in cards if c["outcome"]["net_rupees_1_lot"] is not None]
    counts["paper_net_rupees_1_lot"] = round(sum(priced), 2) if priced else None
    counts["paper_priced"] = len(priced)
    before = _before(sched, chosen)
    after = period.get("next_session")
    latest = last_completed(now, sched)
    return {**base, "status": "OK", "session": iso, "period": period, "period_state": state,
            "kept": ({"kept": True, "stale": True, "built_at": body.get("built_at"), "basis": STALE_BASIS} if stale else
                     {"kept": kept, "basis": SETTLED_BASIS if settled else f"rebuilt at most every {CACHE_TTL_S} s"}),
            "previous_session": before.isoformat() if before else None,
            "later_session": after if after and latest and after <= latest.isoformat() else None,
            "counts": counts, "cards": cards,
            **{k: body[k] for k in ("bar_sources", "excluded_not_live","ledger_built_at", "outcome_basis", "personal_match_basis",
                                    "costs_basis")}}
