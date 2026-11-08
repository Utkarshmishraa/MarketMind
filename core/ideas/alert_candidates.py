"""T-1346 phase 2: the stored alert candidates of the nightly search (REPLAY / SIMULATED; never a rule change, never an
order) and the pre-registered grid they were drawn from (``config/alert_review.yaml candidates.grid``).

The search replayed the staged option engine, which is retired with the old option lanes, so no new candidate is
evaluated; the stored evaluations stay readable for the owner's decisions (ideas/tuning_decisions.py) and the
Test-a-day candidate runs. Storage: ``alert_candidate_evaluations`` in the paper-ledger side file, append-only.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from ideas.alert_review import CONFIG_FILE, TAGS
from ideas.paper_ledger import PaperLedger

_log = logging.getLogger(__name__)
LABEL = "REPLAY / SIMULATED"
SCOPE = "ALERT_REVIEW"
PASS, FAIL, PENDING, REFUSED_SPENT, DROPPED_CAP = "PASS", "FAIL", "PENDING_SAMPLE", "REFUSED_SPENT_HOLDOUT", "DROPPED_CAP"
DEV_FAIL = "DEVELOPMENT_FAIL"

TABLE = """
CREATE TABLE IF NOT EXISTS alert_candidate_evaluations (
  evaluation_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, tag TEXT NOT NULL, param TEXT NOT NULL,
  value_json TEXT NOT NULL, evaluated_at TEXT NOT NULL, params_version TEXT, verdict TEXT NOT NULL,
  open INTEGER NOT NULL DEFAULT 0, holdout_sessions TEXT NOT NULL, holdout_trades INTEGER NOT NULL,
  result_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS alert_candidate_evaluations_candidate ON alert_candidate_evaluations(candidate_id);
CREATE TRIGGER IF NOT EXISTS alert_candidate_evaluations_no_update BEFORE UPDATE ON alert_candidate_evaluations
  BEGIN SELECT RAISE(ABORT, 'alert candidate evaluations are append-only (T-1346)'); END;
CREATE TRIGGER IF NOT EXISTS alert_candidate_evaluations_no_delete BEFORE DELETE ON alert_candidate_evaluations
  BEGIN SELECT RAISE(ABORT, 'alert candidate evaluations are append-only (T-1346)'); END;
"""


# -- configuration -----------------------------------------------------------------------------------------------------

def validation_rules() -> dict:
    """config/validation.yaml through its one loader (backtest.splits), for this module and tuning_decisions."""
    from backtest.splits import load_validation
    return load_validation()


def load_settings(path: Path = CONFIG_FILE) -> dict:
    """config/alert_review.yaml ``candidates``; KeyError / ValueError when unusable (the job exits as a config error)."""
    import yaml
    cfg = dict((yaml.safe_load(path.read_text(encoding="utf-8")) or {})["candidates"])
    for tag in cfg["grid"]:
        if TAGS.get(tag, ("", ""))[1] != "TUNABLE":
            raise ValueError(f"candidates.grid.{tag}: only TUNABLE flaw tags have candidates")
    return cfg


def grid(settings: dict) -> list[dict]:
    """Every candidate of the pre-registered grid: one staged parameter changed to one value."""
    out = []
    for tag, params in sorted((settings.get("grid") or {}).items()):
        for param, values in sorted(params.items()):
            for value in values:
                overrides: dict = {}
                node = overrides.setdefault("staged", {})
                parts = param.split(".")
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                node[parts[-1]] = value
                out.append({"candidate_id": f"{tag}:{param}={json.dumps(value)}", "tag": tag, "param": param,
                            "value": value, "overrides": overrides})
    return out


# -- evaluation (pure) ---------------------------------------------------------------------------------------------------


# -- storage -------------------------------------------------------------------------------------------------------------

class CandidateStore:
    """The append-only evaluations table in the paper-ledger side file."""

    def __init__(self, ledger: PaperLedger) -> None:
        self.ledger = ledger

    def _ready(self, conn) -> bool:
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_candidate_evaluations'"
                            ).fetchone() is not None

    def append(self, rows: list[dict]) -> None:
        with self.ledger.connect() as conn:
            conn.executescript(TABLE)
            conn.executemany("INSERT INTO alert_candidate_evaluations (evaluation_id, candidate_id, tag, param, "
                             "value_json, evaluated_at, params_version, verdict, open, holdout_sessions, "
                             "holdout_trades, result_json) VALUES (:evaluation_id, :candidate_id, :tag, :param, "
                             ":value_json, :evaluated_at, :params_version, :verdict, :open, :holdout_sessions, "
                             ":holdout_trades, :result_json)", rows)

    def rows(self) -> list[dict]:
        if not self.ledger.exists():
            return []
        with self.ledger.read() as conn:
            if not self._ready(conn):
                return []
            return [dict(r) for r in conn.execute("SELECT * FROM alert_candidate_evaluations ORDER BY evaluated_at")]

    def spent(self, candidate_id: str, sessions: list[str]) -> set[str]:
        used: set[str] = set()
        for row in self.rows():
            if row["candidate_id"] == candidate_id:
                used |= set(json.loads(row["holdout_sessions"]))
        return used & set(sessions)

    def open_rows(self, decided: set[str] | None = None) -> list[dict]:
        """OPEN candidates (a holdout PASS inside the per-tag cap) without an owner decision yet."""
        return [r for r in self.rows() if r["open"] and r["evaluation_id"] not in (decided or set())]
