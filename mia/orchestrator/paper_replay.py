"""T-831 REPLAY scoring of candidate rule versions over recorded sessions (REPLAY / SIMULATED; never an order).

What a REPLAY row says: had the candidate rule version been the live rule on that recorded session, this idea would
(or would not) have been entered, and one lot at its entry, stop and targets under the idea's own recorded exit
management would have made this much. Nothing is placed, modified or cancelled; nothing live changes.

Engine (selection replay): the recorded LIVE session is read through the same read model the LIVE paper ledger uses
(orchestrator.paper_ledger.entered_items -> orchestrator.session_outcomes.build: idea events, outcomes, quote tape).
A candidate rule version is a pre-registered SELECTION rule over that session's entered ideas, applied in entry-time
order with only point-in-time inputs (earlier admitted ideas; the NIFTY context published before the entry). The
admitted ideas keep their recorded lifecycle: these variants change WHICH ideas are entered, not their levels or exits
(level / exit variants are replayed on bars by replay_lab/tools/target_exit_study.py, T-557 / T-858). Limitation: an
idea a variant would have let through but the live rules never generated cannot appear.

Fills (labelled per row, paper_ledger.paper_row with alert_quote=False): entry_fill_basis TAPE = the recorded ask
within paper_ledger.TAPE_WINDOW_S (60 s) of the entry, else CANDLE = the card's entry (candle trigger); exit TAPE (the
recorded bid at a stop exit, T-859) else CANDLE. Costs: config/costs.yaml exactly as the LIVE ledger.

Storage: the SAME ledger file as LIVE (``<db stem>-paper-ledger.sqlite3``), its own table ``paper_replay`` (provenance
and basis REPLAY, keyed by rule version x idea), so REPLAY rows can never enter a LIVE score (paper_scores.score reads
the LIVE table and counts provenance LIVE only). Idempotent: a run replaces its (rule version, session) rows.

Pre-registration first: every candidate except ``current`` names its pre-registration document; a run refuses when
that file is missing or does not state the variant's id and parameters exactly (written before any replay run).

    python -m orchestrator.paper_replay --rule-version current --rule-version t857-cap2-15m \\
        --sessions 2026-10-15..2026-10-16 [--db D] [--ledger L] [--tapes ROOT ...] [--json OUT]
Several --rule-version values are scored together (Holm across the candidates, paper_scores.score_replay).

T-1850 (alert review phase 3): rule ``staged_params``. An alert candidate of the nightly search (orchestrator/
alert_candidates.py: one staged parameter of config/ideas.yaml changed to one value) is a rule version too: the staged
engine replays the recorded session with that parameter set (replay_lab.tools.promote.staged_ledger, read-only caches,
no downloads) and its labelled trades are stored here as REPLAY rows (family STAGED, outcome STAGED_REPLAY, rupees per
lot after costs as the promotion check labels them; no R figure). Its pre-registration is the candidate grid of
config/alert_review.yaml: a candidate id that the grid does not list exactly is refused.

    python -m orchestrator.paper_replay --rule-version "WICK_ACTIVATION:activation_filters.close_beyond_range_bars=2" ...
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from orchestrator.paper_ledger import COLUMNS, LIVE, PaperLedger, _at, ledger_path, paper_row
from orchestrator import clock as clk

_log = logging.getLogger(__name__)

REPLAY = "REPLAY"
CURRENT = "current"
LABEL = "REPLAY / SIMULATED"
NOTE = ("REPLAY / SIMULATED: a candidate rule version replayed over recorded sessions (source date per row); 1 lot at "
        "the card's entry, stop and targets under the idea's recorded exit. Never mixed into LIVE scores. Decision "
        "support only: no order was or will be placed, modified or cancelled; no live rule changes.")
REPO = Path(__file__).resolve().parents[2]
# In the Docker image the code lives at /opt/mia and the build context ships the pre-registrations under mia/docs/reviews
# (deploy/docker/context-paths.txt); in a checkout they are at the repository's docs/reviews.
MIA = Path(__file__).resolve().parents[1]
EXIT_CONFIG_ERROR = 2
CONTEXT_STALE_S = 60.0      # orchestrator/config.py freshness_seconds default: the live NIFTY context card's stale rule
EXTRA = ("rule_version_id", "source_rule_version", "source_provenance", "admitted", "replay_reason")
TABLE = """
CREATE TABLE IF NOT EXISTS paper_replay (
  rule_version_id TEXT NOT NULL, idea_id TEXT NOT NULL, session TEXT NOT NULL, provenance TEXT NOT NULL,
  basis TEXT NOT NULL, family TEXT, rule_version TEXT NOT NULL, source_rule_version TEXT, source_provenance TEXT,
  gate_verdict TEXT NOT NULL, gate_code TEXT, kind TEXT, side TEXT, symbol TEXT, tradingsymbol TEXT, horizon TEXT,
  lot_size REAL, regime_label TEXT, entry_at TEXT, card_entry REAL, stop REAL, target_1 REAL, targets_json TEXT NOT NULL,
  risk_points REAL, levels_valid INTEGER NOT NULL, entry_fill REAL, entry_fill_basis TEXT, entry_quote_at TEXT,
  outcome TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','CLOSED')), exit_type TEXT, exit_at TEXT,
  exit_fill REAL, exit_fill_basis TEXT, gross_r REAL, gross_rupees_1_lot REAL, costs_rupees_1_lot REAL,
  net_rupees_1_lot REAL, net_r REAL, cost_basis TEXT,
  admitted INTEGER NOT NULL, replay_reason TEXT NOT NULL,
  PRIMARY KEY (rule_version_id, idea_id),
  CHECK (provenance = 'REPLAY' AND basis = 'REPLAY'));
CREATE INDEX IF NOT EXISTS paper_replay_session ON paper_replay(session);
CREATE TABLE IF NOT EXISTS paper_replay_runs (
  rule_version_id TEXT NOT NULL, session TEXT NOT NULL, built_at TEXT NOT NULL, params_json TEXT NOT NULL,
  preregistration TEXT, rows INTEGER NOT NULL, admitted INTEGER NOT NULL, fingerprint TEXT NOT NULL,
  tape_status TEXT, context_status TEXT, PRIMARY KEY (rule_version_id, session));
"""
REPLAY_COLUMNS = COLUMNS + EXTRA


# -- direction and the NIFTY context ---------------------------------------------------------------------------------
def direction(row: dict) -> str | None:
    """BULLISH / BEARISH market bet of an entered idea: a long CE (short PE) is bullish, a long PE (short CE) bearish;
    a non-option idea follows its side. None when unknown (an option without a CE / PE symbol)."""
    side = str(row.get("side") or "BUY").upper()
    if row.get("kind") == "OPTION":
        name = str(row.get("tradingsymbol") or "").upper()
        kind = "CE" if name.endswith("CE") else "PE" if name.endswith("PE") else None
        if kind is None:
            return None
        bullish = (kind == "CE") == (side == "BUY")
    else:
        bullish = side == "BUY"
    return "BULLISH" if bullish else "BEARISH"


def context_at(timeline: list[tuple[datetime, dict]], at: datetime | None) -> tuple[dict | None, bool]:
    """(the latest NIFTY context published at or before ``at``, stale?) — point in time, never a later card."""
    if at is None:
        return None, True
    known = [(t, c) for t, c in timeline if t <= at]
    if not known:
        return None, True
    moment, context = max(known, key=lambda tc: tc[0])
    return context, (at - moment).total_seconds() > CONTEXT_STALE_S


def nifty_agreement(row: dict, timeline: list[tuple[datetime, dict]]) -> dict:
    """The live card's own label (orchestrator.nifty_context.label: fresh, integrity PASS, bias = idea direction)."""
    from orchestrator import nifty_context
    bias = direction(row)
    context, stale = context_at(timeline, _at(row.get("entry_at")))
    probe = {"family": row.get("family"),
             "contract": {"option_type": {"BULLISH": "CE", "BEARISH": "PE"}.get(bias or "", "")}}
    return nifty_context.label(context, probe, stale=stale)


def context_timeline(trading_db: "str | Path") -> Callable[[date], tuple[list[tuple[datetime, dict]], str]]:
    """session -> ([(as_of, nifty_context)], status) from the recorded NIFTY decisions (read only)."""
    from orchestrator.storage import Repository
    repo = Repository(Path(trading_db))

    def load(session: date) -> tuple[list[tuple[datetime, dict]], str]:
        out = []
        for payload in repo.decisions_for_date(session.isoformat()):
            context = payload.get("nifty_context") if isinstance(payload, dict) else None
            moment = _at((context or {}).get("as_of"))
            if isinstance(context, dict) and moment is not None:
                out.append((moment, context))
        out.sort(key=lambda tc: tc[0])
        return out, ("OK" if out else "UNAVAILABLE: no NIFTY context recorded for this session")
    return load


# -- candidate rule versions -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Candidate:
    """One candidate rule version: a pre-registered selection rule over a recorded session's entered ideas."""
    id: str
    ticket: str
    rule: str                       # "all" | "cap_same_direction" | "nifty_agrees"
    params: dict = field(default_factory=dict)
    preregistration: str | None = None
    needs_context: bool = False

    def spec(self) -> str:
        """The exact text the pre-registration must contain."""
        return f"{self.id}: rule={self.rule} params={json.dumps(self.params, sort_keys=True)}"


STAGED_PARAMS = "staged_params"   # T-1850: an alert candidate's staged parameter set, replayed by the staged engine
STAGED_GRID = "mia/config/alert_review.yaml"   # its pre-registration: the bounded candidate grid (candidates.grid)
T857_PREREG = "docs/reviews/2026-10/t857-preregistration.md"
CANDIDATES = {c.id: c for c in (
    Candidate(CURRENT, "T-831", "all"),
    Candidate("t857-cap2-15m", "T-857", "cap_same_direction", {"max_new": 2, "window_minutes": 15}, T857_PREREG),
    Candidate("t857-cap4-15m", "T-857", "cap_same_direction", {"max_new": 4, "window_minutes": 15}, T857_PREREG),
    Candidate("t857-nifty-agrees", "T-857", "nifty_agrees", {"stale_after_seconds": CONTEXT_STALE_S}, T857_PREREG,
              needs_context=True),
)}


def staged_grid() -> dict[str, dict]:
    """T-1850: the alert-candidate grid by candidate id (orchestrator.alert_candidates, the one grid reader)."""
    from orchestrator import alert_candidates
    return {c["candidate_id"]: c for c in alert_candidates.grid(alert_candidates.load_settings())}


def candidate_of(cid: str, grid: dict[str, dict] | None = None) -> Candidate:
    """A fixed rule version (CANDIDATES) or an alert candidate of the grid (rule staged_params); KeyError otherwise."""
    if cid in CANDIDATES:
        return CANDIDATES[cid]
    found = (grid if grid is not None else staged_grid()).get(cid)
    if found is None:
        raise KeyError(cid)
    return Candidate(cid, "T-1850", STAGED_PARAMS, {"overrides": found["overrides"], "param": found["param"],
                                                    "value": found["value"]}, STAGED_GRID)


def check_preregistration(candidate: Candidate, repo: Path = REPO, mia: Path = MIA) -> None:
    """Refuse a candidate whose pre-registration file is missing or does not state its id and parameters."""
    if candidate.rule == STAGED_PARAMS:   # T-1850: the grid itself is the pre-registration, read through its owner
        listed = staged_grid().get(candidate.id)
        if listed is None or listed["overrides"] != candidate.params.get("overrides"):
            raise ValueError(f"{candidate.id}: not in the alert candidate grid ({STAGED_GRID} candidates.grid) exactly")
        return
    if candidate.preregistration is None:
        if candidate.id != CURRENT:
            raise ValueError(f"{candidate.id}: no pre-registration document")
        return
    path = next((p for p in (repo / candidate.preregistration, mia / candidate.preregistration) if p.is_file()),
                repo / candidate.preregistration)
    if not path.is_file():
        raise ValueError(f"{candidate.id}: pre-registration {candidate.preregistration} not found (write it first)")
    if candidate.spec() not in path.read_text(encoding="utf-8"):
        raise ValueError(f"{candidate.id}: pre-registration does not state '{candidate.spec()}' exactly")


def select(candidate: Candidate, entered: list[dict], timeline: list[tuple[datetime, dict]] | None = None
           ) -> dict[str, tuple[bool, str]]:
    """{idea_id: (admitted, reason)} in entry-time order (ties by idea id), point-in-time inputs only."""
    order = sorted(entered, key=lambda r: (str(r.get("entry_at") or ""), str(r.get("idea_id"))))
    out: dict[str, tuple[bool, str]] = {}
    admitted: list[tuple[datetime, str]] = []
    for row in order:
        iid = str(row.get("idea_id"))
        if candidate.rule == "all":
            out[iid] = (True, "CURRENT_RULES")
            continue
        at, bias = _at(row.get("entry_at")), direction(row)
        if at is None or bias is None:
            out[iid] = (False, "NO_ENTRY_TIME" if at is None else "DIRECTION_UNKNOWN")   # fail closed
            continue
        if candidate.rule == "cap_same_direction":
            window = timedelta(minutes=int(candidate.params["window_minutes"]))
            recent = sum(1 for t, b in admitted if b == bias and at - window < t <= at)
            if recent >= int(candidate.params["max_new"]):
                out[iid] = (False, f"CAP_{bias}_{recent}_IN_{candidate.params['window_minutes']}M")
                continue
            out[iid] = (True, f"WITHIN_CAP_{bias}")
        elif candidate.rule == "nifty_agrees":
            label = nifty_agreement(row, timeline or [])
            if label["agreement"] != "AGREES":
                out[iid] = (False, f"NIFTY_{label['agreement']}: {label['why']}")
                continue
            out[iid] = (True, f"NIFTY_AGREES: {label['why']}")
        else:
            raise ValueError(f"unknown rule {candidate.rule}")
        admitted.append((at, bias))
    return out


# -- rows and storage ------------------------------------------------------------------------------------------------
def replay_row(item: dict, session: str, candidate: Candidate, decision: tuple[bool, str], costs_cfg: dict | None,
               tape) -> dict:
    """One REPLAY ledger row: the LIVE ledger's row shape, cost handling and fills (tape else candle), relabelled."""
    row = paper_row(item, session, costs_cfg, tape, alert_quote=False)
    source = row["rule_version"]
    row.update(provenance=REPLAY, basis=REPLAY, rule_version_id=candidate.id, source_rule_version=source,
               source_provenance=item.get("provenance") or "UNKNOWN",
               rule_version=source if candidate.id == CURRENT else f"{source}+{candidate.id}",
               admitted=1 if decision[0] else 0, replay_reason=decision[1])
    return row


def staged_rows(candidate: Candidate, session: str, trades: list[dict]) -> list[dict]:
    """T-1850: the staged engine's labelled trades of one session ([{session, entry_at, net_rupees}], promote ledger
    form) as REPLAY rows of this table. Fields the staged replay does not produce stay null (no R, no fills); every row
    is admitted (the parameter set decides which ideas exist, not a selection over recorded ones)."""
    rows = []
    mine = sorted((t for t in trades if str(t.get("session")) == session), key=lambda t: str(t.get("entry_at") or ""))
    for i, t in enumerate(mine):
        row = {c: None for c in REPLAY_COLUMNS}
        row.update(rule_version_id=candidate.id, idea_id=f"staged:{candidate.id}:{session}:{i}", session=session,
                   provenance=REPLAY, basis=REPLAY, family="STAGED", rule_version=f"staged+{candidate.id}",
                   source_rule_version="staged", source_provenance="STAGED_REPLAY", gate_verdict="N/A",
                   entry_at=t.get("entry_at"), targets_json="[]", levels_valid=0, outcome="STAGED_REPLAY",
                   status="CLOSED", net_rupees_1_lot=t.get("net_rupees"),
                   cost_basis="replay_lab.tools.scoreboard label_trades (the promotion check labels)", admitted=1,
                   replay_reason=f"STAGED_PARAMS: {candidate.params.get('param')}={json.dumps(candidate.params.get('value'))}")
        rows.append(row)
    return rows


def fingerprint(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]


def write(ledger: PaperLedger, candidate: Candidate, session: str, rows: list[dict], tape_status: str | None,
          context_status: str | None) -> dict:
    """Replace one (rule version, session) in one transaction: a rerun on the same evidence writes the same rows."""
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM paper_replay WHERE rule_version_id=? AND session=?", (candidate.id, session))
        conn.executemany(f"INSERT INTO paper_replay ({', '.join(REPLAY_COLUMNS)}) VALUES "
                         f"({', '.join('?' * len(REPLAY_COLUMNS))})", [tuple(r[c] for c in REPLAY_COLUMNS) for r in rows])
        summary = {"rule_version_id": candidate.id, "session": session, "rows": len(rows),
                   "admitted": sum(r["admitted"] for r in rows), "fingerprint": fingerprint(rows)}
        conn.execute("INSERT OR REPLACE INTO paper_replay_runs (rule_version_id, session, built_at, params_json, "
                     "preregistration, rows, admitted, fingerprint, tape_status, context_status) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (candidate.id, session, clk.now().isoformat(),
                      json.dumps({"rule": candidate.rule, **candidate.params}, sort_keys=True, default=str), candidate.preregistration,
                      summary["rows"], summary["admitted"], summary["fingerprint"], tape_status, context_status))
    return summary


def replay_session(store, ledger: PaperLedger, session: date, candidates: list[Candidate], costs_cfg: dict | None,
                   tape_roots=None, contexts: Callable[[date], tuple[list, str]] | None = None,
                   tally: dict | None = None, staged_ledger_of: Callable[[dict, str], list[dict]] | None = None
                   ) -> list[dict]:
    """Replay every candidate over one recorded session. Only LIVE source ideas are replayed; a session with no
    entered LIVE idea writes nothing. ``tally`` counts the sessions with entered ideas and the rows they owe.
    T-1850: a staged_params candidate replays the session with the staged engine instead
    (``staged_ledger_of(overrides, session)`` -> its labelled trades)."""
    from orchestrator.paper_ledger import entered_items
    out = []
    for candidate in [c for c in candidates if c.rule == STAGED_PARAMS]:
        if staged_ledger_of is None:
            raise ValueError(f"{candidate.id}: a staged_params candidate needs the staged engine (staged_ledger_of)")
        trades = staged_ledger_of(candidate.params["overrides"], session.isoformat())
        out.append(write(ledger, candidate, session.isoformat(), staged_rows(candidate, session.isoformat(), trades),
                         "NOT_USED (staged engine)", "NOT_NEEDED"))
    candidates = [c for c in candidates if c.rule != STAGED_PARAMS]
    if not candidates:
        return out
    entered, tape, tape_basis = entered_items(store, session, costs_cfg, tape_roots)
    entered = [r for r in entered if (r.get("provenance") or "") == LIVE]
    if not entered:
        return out
    if tally is not None:
        tally["sessions"] = tally.get("sessions", 0) + 1
        tally["expected"] = tally.get("expected", 0) + len(entered) * len(candidates)
    timeline, context_status = ([], "NOT_NEEDED")
    if any(c.needs_context for c in candidates):
        timeline, context_status = (contexts(session) if contexts else ([], "UNAVAILABLE: no context source"))
    for candidate in candidates:
        decisions = select(candidate, entered, timeline)
        rows = [replay_row(r, session.isoformat(), candidate, decisions[str(r["idea_id"])], costs_cfg, tape)
                for r in entered]
        rows.sort(key=lambda r: (str(r["entry_at"] or ""), r["idea_id"]))
        out.append(write(ledger, candidate, session.isoformat(), rows, tape_basis.get("status"),
                         context_status if candidate.needs_context else "NOT_NEEDED"))
    return out


def run(store, ledger: PaperLedger, sessions: list[date], candidate_ids: list[str], costs_cfg: dict | None,
        tape_roots=None, contexts=None, repo: Path = REPO, staged_ledger_of=None) -> dict:
    """Pre-registration check, replay of every session, then the REPLAY scores of exactly these candidates."""
    grid = staged_grid() if any(c not in CANDIDATES for c in candidate_ids) else {}
    candidates = [candidate_of(c, grid) for c in candidate_ids]
    for candidate in candidates:
        check_preregistration(candidate, repo)
    written, tally = [], {"sessions": 0, "expected": 0}
    for session in sessions:
        written += replay_session(store, ledger, session, candidates, costs_cfg, tape_roots, contexts, tally,
                                  staged_ledger_of)
    from orchestrator import paper_scores
    scores = paper_scores.replay_scores_view(ledger, candidate_ids, [s.isoformat() for s in sessions])
    return {"written": written, "scores": scores, "sessions_asked": len(sessions),
            "sessions_with_ideas": tally["sessions"], "expected_rows": tally["expected"]}


def job_counts(result: dict, label: str) -> tuple[int, int, int, str]:
    """Code review 23 Oct #11: (produced, present, expected, detail) for the batch runner. ``expected`` is the rows the
    sessions' entered LIVE ideas owe (one per idea and rule version), counted apart from what was written, and the
    detail says how many sessions had any, so "nothing to replay" (0 of N sessions, expected 0: OK) is told apart from
    "the replay wrote nothing" (expected > 0, present 0: FAILED). Before, produced = present = expected = rows."""
    rows = sum(int(w.get("rows", 0)) for w in result["written"])
    with_ideas, asked = result.get("sessions_with_ideas", 0), result.get("sessions_asked", 0)
    detail = (f"paper replay (REPLAY / SIMULATED) {label}: {len(result['written'])} rule-version run(s), {rows} rows; "
              f"{with_ideas} of {asked} session(s) had entered LIVE ideas"
              + ("" if with_ideas else ": nothing to replay"))
    return rows, rows, int(result.get("expected_rows", 0)), detail


def staged_engine() -> Callable[[dict, str], list[dict]]:
    """T-1850: (overrides, session) -> the staged engine's labelled trades of that session with the live parameters
    plus ``overrides`` (replay_lab.tools.promote.staged_ledger, the one staged replay; read-only caches, no downloads)."""
    def ledger_of(overrides: dict, session: str) -> list[dict]:
        from orchestrator.ideas.params import load_params
        from replay_lab import staged_replay
        from replay_lab.tools.promote import deep_merge, staged_ledger
        from replay_lab.tools.scoreboard import load_configs
        return staged_ledger([session], deep_merge(load_params(), overrides), staged_replay.DATA, load_configs(),
                             "notified")
    return ledger_of


def parse_sessions(text: str) -> list[date]:
    """'YYYY-MM-DD..YYYY-MM-DD' (inclusive, every calendar day; days without entered ideas write nothing) or a comma
    list."""
    if ".." in text:
        start, end = (date.fromisoformat(p) for p in text.split("..", 1))
        if end < start:
            raise ValueError("session range ends before it starts")
        return [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return sorted({date.fromisoformat(p.strip()) for p in text.split(",") if p.strip()})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-831 REPLAY of candidate rule versions (REPLAY / SIMULATED; "
                                                 "never an order, never a live rule change).")
    parser.add_argument("--rule-version", action="append", required=True,
                        help="candidate rule version id: " + ", ".join(sorted(CANDIDATES)) + ", or an alert candidate "
                             "id of config/alert_review.yaml candidates.grid (T-1850); repeat to score several together")
    parser.add_argument("--sessions", required=True, help="YYYY-MM-DD..YYYY-MM-DD or a comma list")
    parser.add_argument("--db", default=None, help="trading database (default ORCHESTRATOR_DB_PATH or "
                                                   "orchestrator/data/orchestrator.sqlite3)")
    parser.add_argument("--ledger", default=None, help="default: <db stem>-paper-ledger.sqlite3 next to --db")
    parser.add_argument("--tapes", nargs="*", default=None, help="quote tape roots (<root>/<session>/...)")
    parser.add_argument("--json", default=None, help="also write the scores to this file")
    args = parser.parse_args(argv)
    from orchestrator.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    try:
        sessions = parse_sessions(args.sessions)
        grid = staged_grid() if any(c not in CANDIDATES for c in args.rule_version) else {}
        for cid in args.rule_version:
            check_preregistration(candidate_of(cid, grid))
    except KeyError as exc:
        print(f"CONFIG: unknown rule version {exc}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    except ValueError as exc:
        print(f"CONFIG: {exc}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    from orchestrator.ideas.store import IdeaStore
    from replay_lab.outcomes import load_costs
    try:
        costs_cfg = load_costs()
    except Exception as exc:   # rows are still written; rupee and net-R fields stay null with COSTS_UNAVAILABLE
        _log.warning("paper_replay_cost_config_unavailable error=%s", type(exc).__name__)
        costs_cfg = None
    store = IdeaStore(db, "LIVE")   # read use only (never initialised here)
    ledger = PaperLedger(Path(args.ledger) if args.ledger else ledger_path(db))
    result = run(store, ledger, sessions, list(dict.fromkeys(args.rule_version)), costs_cfg, args.tapes,
                 context_timeline(db), staged_ledger_of=staged_engine())
    produced, present, expected, detail = job_counts(result, args.sessions)
    from orchestrator.paper_ledger import report_job
    report_job(produced, present, expected, detail=detail)   # T-831: the batch runner's result file (nightly job)
    text = json.dumps(result, indent=1, default=str)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
