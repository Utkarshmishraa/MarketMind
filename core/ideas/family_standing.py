"""Paper only families (owner 19 Nov 2026 21:00): a losing rule keeps running and being measured, but raises no alert.

Config: config/family_standing.yaml (the owner's list, the automatic rule's switch and its record start). One reader of it,
here. Paper only means: the idea is still recorded and scored in the paper ledger, it is labelled "Paper only: no edge yet"
on Ideas and in the Day review with its measured record, and it raises NO takeable alert (no sound, no notification, no
Take now row). Nothing is switched off, nothing here approves, sizes or orders anything.

Who is paper only (``standing``):
* ``owner``: a family on the owner's list. It leaves only by an owner edit of that list made after ``gate_passed`` says its
  paper record passes the gate; never automatic.
* ``auto``: the rule written as code. ``measured_loss``: the rolling record since ``auto_demote.record_since`` has at least
  validation.yaml ``reporting.min_n`` priced ideas on at least ideas.yaml ``card_readiness.type_proof_min_sessions``
  sessions and the 95 % session-clustered interval of its net rupees per lot after costs lies wholly below zero. The nightly
  paper ledger run (``refresh``) appends the demotion to the ledger's append-only ``family_standing`` table; the same run
  appends the promotion only when ``gate_passed`` holds on the ideas recorded SINCE the demotion (an out-of-sample paper
  record), never because a week looked better.

The record is the ledger's own: LIVE rows, CLOSED with a net after costs (the scorecard's "priced"). Pure given the rows;
the ledger readers are read only, the one writer is ``refresh`` (jobs, with the ledger build).
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import yaml

from config_cache import load_yaml
from ideas import clock as clk
from ideas.read_flights import sqlite_stamp
from shared.contracts.money import rupees
from shared.session import previous_session

_log = logging.getLogger(__name__)
CONFIG_ENV = "MIA_FAMILY_STANDING_CONFIG"
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "family_standing.yaml"
OWNER, AUTO = "owner", "auto"
PAPER_ONLY, LIVE = "PAPER_ONLY", "LIVE"           # the states of a standing row
LABEL = "Paper only"
DAY_REVIEW_LABEL = "Paper only: no edge yet"
SILENT_KEY = "paper_only"                          # the mark of a standing-silenced idea's silent reason (store.save_ideas)
SILENT_REASON = "family_paper_only"

TABLE = """
CREATE TABLE IF NOT EXISTS family_standing (
  id INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('PAPER_ONLY','LIVE')),
  decided_at TEXT NOT NULL, session TEXT, reason TEXT NOT NULL, n INTEGER, sessions INTEGER, mean_net REAL,
  ci_low REAL, ci_high REAL);
CREATE INDEX IF NOT EXISTS family_standing_family ON family_standing(family, id);
CREATE TRIGGER IF NOT EXISTS family_standing_no_update BEFORE UPDATE ON family_standing
  BEGIN SELECT RAISE(ABORT, 'family_standing is append-only'); END;
CREATE TRIGGER IF NOT EXISTS family_standing_no_delete BEFORE DELETE ON family_standing
  BEGIN SELECT RAISE(ABORT, 'family_standing is append-only'); END;
"""


@dataclass(frozen=True)
class Config:
    auto: bool = False
    since: str | None = None
    owner: dict = field(default_factory=dict)       # family -> {decided, basis}
    problems: tuple = ()
    # live_edge (owner 9 Dec 2026, "fewer, better ideas"): only a family with an edge may raise a live idea. ``edge_on`` False is the
    # one explicit switch; a missing block is ON (fail closed). ``edge_grades``: the research grades that count (the grade words of
    # ideas.my_strategies.GRADES); ``edge_families``: family -> basis, an owner-listed family whose measured record earns it a live idea.
    edge_on: bool = True
    edge_grades: frozenset = frozenset({"Proven", "Small edge"})
    edge_families: dict = field(default_factory=dict)
    edge_symbols: dict = field(default_factory=dict)   # family -> frozenset of the only symbols it is cleared on
    edge_markets: dict = field(default_factory=dict)   # family -> frozenset of the only market types it is live in


def _parse(raw: dict) -> Config:
    auto = raw.get("auto_demote") or {}
    since = auto.get("record_since")
    if since is not None:
        since = str(since)
        datetime.strptime(since, "%Y-%m-%d")
    owner = {}
    for item in raw.get("paper_only") or []:
        family = str(item["family"]).strip()
        if not family or family in owner:
            raise ValueError(f"paper_only: family {family!r} is empty or listed twice")
        after = str(item["after"])   # paper only on every session AFTER this one (the decision's own day already ran)
        datetime.strptime(after, "%Y-%m-%d")
        owner[family] = {"decided": str(item["decided"]), "after": after, "basis": str(item.get("basis") or "")}
    edge = raw.get("live_edge") or {}
    grades = frozenset(str(g) for g in edge.get("grades", ("Proven", "Small edge")))
    families, symbols, markets = {}, {}, {}
    for item in edge.get("families") or []:
        family = str(item["family"]).strip()
        if not family or family in families:
            raise ValueError(f"live_edge: family {family!r} is empty or listed twice")
        if item.get("markets"):   # live only while NIFTY's trend up to the last close is one of these
            named = frozenset(str(m) for m in item["markets"])
            if not named <= {"up", "sideways", "down"}:
                raise ValueError(f"live_edge: {family!r} markets must be up, sideways or down")
            markets[family] = named
        elif item.get("symbols"):   # cleared on these symbols only; everywhere else the family still needs its edge
            symbols[family] = frozenset(str(s).upper() for s in item["symbols"])
        else:
            families[family] = str(item.get("basis") or "")
    return Config(auto.get("enabled") is True, since, owner, (), edge.get("enabled") is not False, grades, families, symbols,
                  markets)


def load(path: Path | str | None = None) -> Config:
    """The config. Unreadable or malformed: nothing is paper only (the reason in ``problems``, logged); the lane then
    alerts as before, the visible failure is the warning and the test that reads the shipped file."""
    source = Path(path or os.environ.get(CONFIG_ENV) or DEFAULT_CONFIG)
    try:
        return _parse(load_yaml(source) or {})
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        problem = f"{type(exc).__name__}: {exc}"[:300]
        _log.warning("family_standing_config_problem problem=%s", problem)
        return Config(problems=(problem,))


# -- live ideas need an edge --------------------------------------------------------------------------------------------
NO_EDGE_WORDS = "No proven edge yet: shown as a paper idea until its record earns a live alert"


OPTION_LOSS_WORDS = "It lost on the option itself after time decay: shown as a paper idea, never a live alert"


def option_result(family: str) -> float | None:
    """A My strategy's own recorded result on the option (``backtest.after_decay_r``, R after costs and modelled time
    decay) from my_strategies.yaml; None when the setup records none or ``family`` is not a My strategy."""
    from ideas.ideas import my_strategies
    row = my_strategies.parse_file().by_family(family)
    value = (row.backtest or {}).get("after_decay_r") if row is not None else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


_MARKET_TODAY: dict = {}


def market_today(today: date | None = None) -> str | None:
    """"up", "sideways" or "down": the backtest's own label (backtest.selection.regime.trend on NIFTY's day candles before
    ``today``), so a setup is live only in the market type its record was measured in. None while it cannot be read or the
    candles do not reach the last session: the setup then stays on paper."""
    day = today or clk.today()
    if day in _MARKET_TODAY:
        return _MARKET_TODAY[day]
    try:
        from backtest.selection import load_config as selection_config
        from backtest.selection.regime import before, trend
        from ideas.config import trading_db_path
        from ideas.ideas.my_strategies import market_of_label
        from ideas.ideas.store import IdeaStore
        bars = before(IdeaStore(trading_db_path(), "live").daily_bars("NIFTY_50"), day)
        if not bars or bars[-1].session < previous_session(day):
            return None
        word = market_of_label(trend(bars, selection_config())["trend"])
    except Exception as exc:  # noqa: BLE001 - an unreadable market is never guessed: the setup stays on paper
        _log.warning("market_today_unreadable error=%s", f"{type(exc).__name__}: {exc}"[:200])
        return None
    if word == "unknown":
        return None
    _MARKET_TODAY[day] = word
    return word


def edge_hold(cfg: Config, family: str, grade: str | None, option_r: float | None = None,
              market: str | None = None) -> str | None:
    """Why a decision of ``family`` (its research ``grade`` word, e.g. "Small edge") may NOT be a live idea, in plain words; None when it
    may. Live only with a graded edge (``cfg.edge_grades``) or on the owner's ``live_edge.families`` list. Fails closed: a config that
    could not be read holds every family. ``live_edge.enabled: false`` is the one switch that lifts the rule. Pure."""
    if cfg.problems:
        return "Held to paper: the live-edge rule could not be read"
    # owner 11 Dec 2026 ("only let option-profitable setups go live"): a grade of the index move never outweighs a loss
    # recorded on the option itself
    if cfg.edge_on and option_r is not None and option_r <= 0:
        return OPTION_LOSS_WORDS
    if not cfg.edge_on or grade in cfg.edge_grades or family in cfg.edge_families:
        return None
    allowed = cfg.edge_markets.get(family)
    if allowed:
        now = market or market_today()
        if now in allowed:
            return None
        return (f"Paper today: it is live only in a market that is {' or '.join(sorted(allowed))}, "
                f"and today's reads {now or 'not known'}")
    return NO_EDGE_WORDS


def edge_gate(family: str, grade: str | None) -> str | None:
    """``edge_hold`` on the shipped config: the one callable the live lane (LaneDeps.edge_gate) and the idea engine's commit pass use."""
    return edge_hold(load(), family, grade, option_result(family))


def cleared_on(family: str, symbol: str | None, cfg: Config | None = None) -> bool:
    """Whether ``family`` is listed as cleared on exactly this ``symbol`` (live_edge.families ``symbols``). Fails closed."""
    cfg = cfg or load()
    return not cfg.problems and str(symbol or "").upper() in cfg.edge_symbols.get(family, ())


def level_alerts(symbol: str, side: str, grade: str | None = None, cfg: Config | None = None) -> bool:
    """Whether a close past ``symbol``'s last-session level on ``side`` (CE above the high, PE below the low) can be a live alert
    under the same holds the lane applies, so no screen promises an alert for a paper rule. Fails closed."""
    from shared.contracts.kite_names import INDEX_LABELS
    cfg = cfg or load()
    word = "BREAKOUT" if side == "CE" else "BREAKDOWN"
    families = (f"STAGED_{word}", f"INDEX_{word}") if symbol in INDEX_LABELS else (f"INTRADAY_{word}",)
    return not cfg.problems and any(f not in cfg.owner and (edge_hold(cfg, f, grade) is None or cleared_on(f, symbol, cfg))
                                    for f in families)


PAPER_WORDS = {OWNER: "You moved it to paper after it lost on its record",
               AUTO: "It lost money after costs on its paper record, so it moved to paper"}


def paper_reason(cfg: Config, marks: dict[str, dict], family: str, grade: str | None) -> str | None:
    """Why a screen must say "Paper only" for ``family`` instead of "Alerts on", in plain words; None when it may alert live.
    The two holds the live lane applies, in one place: ``marks`` (``paper_families``: the owner's list and the demotions),
    then ``edge_hold``. Pure."""
    mark = marks.get(family)
    return PAPER_WORDS[mark["source"]] if mark else edge_hold(cfg, family, grade, option_result(family))


# -- the record ------------------------------------------------------------------------------------------------------
def record_of(rows: list[dict], family: str, since: str | None = None, validation: dict | None = None) -> dict | None:
    """The measured record of ``family`` over the LIVE, CLOSED, priced ``rows`` (paper_ledger columns) of sessions from
    ``since`` on: {n, sessions, mean_net, t1_share, ci (low, high) | None, by_session}. None without a priced idea. The
    interval is the session-clustered bootstrap of the mean net rupees per lot (paper_scores.session_interval:
    whole sessions resampled), at validation.yaml reporting ci_level."""
    from ideas.paper_ledger import LIVE as LIVE_ROWS
    mine = [r for r in rows if r.get("family") == family and r.get("provenance", LIVE_ROWS) == LIVE_ROWS
            and r.get("status", "CLOSED") == "CLOSED" and r.get("net_rupees_1_lot") is not None
            and (since is None or str(r.get("session") or "") >= since)]
    if not mine:
        return None
    from ideas import paper_scores
    values = [float(r["net_rupees_1_lot"]) for r in mine]
    labels = [str(r.get("session") or "") for r in mine]
    ci = paper_scores.session_interval(values, labels, paper_scores.reporting_settings(validation))
    by_session: dict[str, list[float]] = {}
    for v, s in zip(values, labels):
        by_session.setdefault(s, []).append(v)
    decided = [r for r in mine if r.get("outcome") in ("T1_BEFORE_STOP", "STOP_FIRST", "EXPIRED")]
    t1 = sum(r.get("outcome") == "T1_BEFORE_STOP" for r in decided)
    return {"n": len(values), "sessions": len(by_session), "mean_net": sum(values) / len(values),
            "t1_share": (t1 / len(decided)) if decided else None, "ci": tuple(ci) if ci else None,
            "by_session": {s: by_session[s] for s in sorted(by_session)}}


def measured_loss(record: dict | None, need_n: int, need_sessions: int) -> bool:
    """The automatic demotion rule: enough priced ideas on enough sessions and the interval wholly below zero."""
    return bool(record and record["n"] >= need_n and record["sessions"] >= need_sessions
                and record["ci"] is not None and record["ci"][1] < 0)


def gate_passed(record: dict | None, proof: dict) -> bool:
    """The gate a paper only family must pass to be promoted: the paper part of the owner's proof rule
    (card_readiness.type_proof, ideas.yaml card_readiness type_proof_*): at least ``type_proof_min_ideas`` priced ideas on
    ``type_proof_min_sessions`` sessions, no one session over ``type_proof_max_session_share`` of them, a mean net per lot
    above ``type_proof_min_mean_net_rupees`` and the low end of the session-clustered ``type_proof_ci_level`` interval
    above it too. Fails closed on any missing figure."""
    if not record or record["n"] < proof["type_proof_min_ideas"] or record["sessions"] < proof["type_proof_min_sessions"]:
        return False
    floor = float(proof["type_proof_min_mean_net_rupees"])
    if record["mean_net"] <= floor:
        return False
    biggest = max(len(v) for v in record["by_session"].values())
    if biggest / record["n"] > proof["type_proof_max_session_share"]:
        return False
    from ideas.paper_scores import clustered_lower_bound
    low = clustered_lower_bound(record["by_session"], proof["type_proof_bootstrap_samples"], proof["type_proof_ci_level"],
                                proof["type_proof_bootstrap_seed"])
    return low is not None and low > floor


def need_of(proof: dict, validation: dict | None = None) -> tuple[int, int]:
    """(priced ideas, sessions) the demotion rule and the promotion gate need: validation.yaml reporting.min_n and the
    proof rule's session minimum (no value of its own)."""
    from ideas import paper_scores
    return int(paper_scores.reporting_settings(validation)["min_n"]), int(proof["type_proof_min_sessions"])


# -- words -----------------------------------------------------------------------------------------------------------
def record_line(record: dict | None) -> str:
    """'138 ideas, 17 % reached target 1, −₹1,024 per lot after costs, no edge'; not yet measured: said so."""
    if not record:
        return "Not measured yet: no priced idea since it went paper only"
    t1 = "" if record["t1_share"] is None else f", {round(record['t1_share'] * 100)} % reached target 1"
    return f"{record['n']} ideas{t1}, {rupees(record['mean_net'])} per lot after costs, no edge"


def promote_line(proof: dict, need_n: int) -> str:
    """What it takes to be promoted, in plain words (the gate: validation.yaml minimum sample + the proof rule's paper part)."""
    return (f"Needs a variant with a positive result after costs on later days: at least {need_n} priced ideas over "
            f"{proof['type_proof_min_sessions']} or more trading days, no day over {proof['type_proof_max_session_share']:.0%} "
            f"of them, and the low end of the {proof['type_proof_ci_level']:.0%} range of the average above zero "
            "(the gate in validation.yaml and ideas.yaml).")


# -- the ledger's standing rows ----------------------------------------------------------------------------------------
def states(ledger) -> dict[str, dict]:
    """{family: its newest standing row} of the ledger file; {} when the file or the table is not there (read only)."""
    import sqlite3
    if not ledger.exists():
        return {}
    try:
        with ledger.read() as conn:
            rows = conn.execute("SELECT family, state, decided_at, session, reason, n, sessions, mean_net, ci_low, ci_high "
                                "FROM family_standing ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return {}
    keys = ("family", "state", "decided_at", "session", "reason", "n", "sessions", "mean_net", "ci_low", "ci_high")
    return {r[0]: dict(zip(keys, r)) for r in rows}


def standing(cfg: Config, rows_states: dict[str, dict]) -> dict[str, dict]:
    """{family: {source, since, why}} of every paper only family: the owner's list, then the automatic demotions that
    no later promotion row cancelled."""
    out = {f: {"source": OWNER, "since": v["decided"], "after": v["after"], "why": v["basis"]} for f, v in cfg.owner.items()}
    for family, row in rows_states.items():
        if row["state"] == PAPER_ONLY and family not in out and cfg.auto:
            day = row["session"] or row["decided_at"][:10]
            out[family] = {"source": AUTO, "since": day, "after": day, "why": row["reason"]}
    return out


_MEMO: dict = {}


def paper_families(ledger, cfg: Config | None = None) -> dict[str, dict]:
    """``standing`` of the live ledger, read again when its database or WAL changed. Never raises: an
    unreadable ledger gives the owner's list alone (the automatic demotions are then not known; logged)."""
    import sqlite3
    cfg = cfg or load()
    try:
        stamp = sqlite_stamp(ledger.database_path)
        key = (str(ledger.database_path), stamp, cfg)   # a frozen dataclass: equal config, same answer
        if _MEMO.get("key") != key:
            _MEMO.update(key=key, value=standing(cfg, states(ledger)))
        return _MEMO["value"]
    except (OSError, sqlite3.Error):
        _log.warning("family_standing_unreadable", exc_info=True)
        return standing(cfg, {})


def refresh(ledger, proof: dict, cfg: Config | None = None, now: datetime | None = None, validation: dict | None = None) -> list[dict]:
    """The nightly rule (jobs, after the ledger build): append a PAPER_ONLY row for each family not yet paper only whose
    record since ``record_since`` is a measured loss, and a LIVE row for each automatically demoted family whose record
    SINCE its demotion passes the gate. The owner's list is never touched. Returns the rows written."""
    cfg = cfg or load()
    if not cfg.auto or not ledger.exists():
        return []
    need_n, need_sessions = need_of(proof, validation)
    now = now or clk.now()
    with ledger.read() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT provenance, status, session, family, outcome, net_rupees_1_lot FROM paper_ledger "
            "WHERE provenance='LIVE' AND status='CLOSED' AND net_rupees_1_lot IS NOT NULL")]
    held = states(ledger)
    written = []
    for family in sorted({r["family"] for r in rows if r["family"]} - set(cfg.owner)):
        row = held.get(family)
        if row is not None and row["state"] == PAPER_ONLY:
            after = _since(rows, family, row["session"], validation)
            if gate_passed(after, proof):
                written.append(_row(family, LIVE, now, rows, "Promoted by the gate: its paper record since it went paper "
                                    "only passes the proof rule", after))
            continue
        # a promoted family starts a new record: what it lost before the gate let it back never demotes it again
        rec = (_since(rows, family, row["session"], validation) if row is not None
               else record_of(rows, family, since=cfg.since, validation=validation))
        if measured_loss(rec, need_n, need_sessions):
            written.append(_row(family, PAPER_ONLY, now, rows, "Demoted by the rule: a measured loss, the interval of its "
                                f"net per lot after costs wholly below zero over {rec['n']} ideas on {rec['sessions']} sessions", rec))
    if written:
        with ledger.connect() as conn:
            conn.executescript(TABLE)
            conn.executemany(
                "INSERT INTO family_standing (family, state, decided_at, session, reason, n, sessions, mean_net, ci_low, ci_high) "
                "VALUES (:family, :state, :decided_at, :session, :reason, :n, :sessions, :mean_net, :ci_low, :ci_high)", written)
        _MEMO.clear()
    return written


def _since(rows, family, session, validation):
    """The record of ``family`` on the sessions AFTER ``session`` (the paper only period: out of sample)."""
    later = [r for r in rows if str(r.get("session") or "") > str(session or "")]
    return record_of(later, family, None, validation)


def _row(family, state, now, rows, reason, rec) -> dict:
    last = max((str(r["session"]) for r in rows if r["family"] == family), default=None)
    return {"family": family, "state": state, "decided_at": now.isoformat(), "session": last, "reason": reason,
            "n": rec["n"] if rec else None, "sessions": rec["sessions"] if rec else None,
            "mean_net": rec["mean_net"] if rec else None, "ci_low": rec["ci"][0] if rec and rec["ci"] else None,
            "ci_high": rec["ci"][1] if rec and rec["ci"] else None}


def view_of(family: str, cfg: Config, held: dict[str, dict], rows: list[dict] | None, proof: dict,
            validation: dict | None = None) -> dict | None:
    """What Ideas and the Day review show for a paper only family: {source, label, record, promote, gate, since, why}; None
    when the family is not paper only. ``rows``: the ledger's priced LIVE rows (None: not readable, the record says so)."""
    mark = standing(cfg, held).get(family)
    if mark is None:
        return None
    need_n, _ = need_of(proof, validation)
    rec = None if rows is None else record_of(rows, family, since=cfg.since, validation=validation)
    # the gate reads the paper only period alone (sessions after the decision): an out-of-sample record
    after = None if rows is None else _since(rows, family, mark["after"], validation)
    return {"source": mark["source"], "label": DAY_REVIEW_LABEL, "since": mark["since"], "after": mark["after"],
            "why": mark["why"],
            "record": record_line(rec), "promote": promote_line(proof, need_n),
            "gate": "Passes the gate: ready to be promoted" if gate_passed(after, proof) else "Does not pass the gate yet"}


_VIEWS: dict = {}


def views(ledger, cfg: Config | None = None, proof: dict | None = None) -> dict[str, dict]:
    """{family: view_of(...)} of every paper only family, for the Ideas read and the Day review: its measured record from
    the live ledger, what promotion takes and whether the gate is passed. Re-read when the database or WAL changed.
    Never raises: an unreadable ledger gives each family its words with "Not measured yet" (logged)."""
    import sqlite3
    cfg = cfg or load()
    try:
        stamp = sqlite_stamp(ledger.database_path)
    except OSError:
        stamp = None
    key = (str(ledger.database_path), stamp, cfg)
    if _VIEWS.get("key") == key:
        return _VIEWS["value"]
    if proof is None:
        from ideas.ideas import card_readiness
        from shared.contracts.ideas_params import load_params
        proof = card_readiness.settings(load_params())
    rows = None
    held: dict = {}
    try:
        held = states(ledger)
        marks = standing(cfg, held)
        if marks and ledger.exists():
            marks_sql = ",".join("?" for _ in marks)
            with ledger.read() as conn:
                rows = [dict(r) for r in conn.execute(
                    "SELECT provenance, status, session, family, outcome, net_rupees_1_lot FROM paper_ledger "
                    f"WHERE provenance='LIVE' AND status='CLOSED' AND net_rupees_1_lot IS NOT NULL AND family IN ({marks_sql})",
                    tuple(marks))]
    except (OSError, sqlite3.Error):
        _log.warning("family_standing_views_unreadable", exc_info=True)
        rows, held = None, {}
    value = {f: v for f in standing(cfg, held) if (v := view_of(f, cfg, held, rows, proof)) is not None}
    _VIEWS.update(key=key, value=value)
    return value
