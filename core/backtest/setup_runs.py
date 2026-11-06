"""T-3103 'Test a setup': the runner behind the Backtest tab, through a jobs spool like Test a day (backtest.sandbox.day_runs).

    python -m backtest.setup_runs work                (the jobs loop starts it while a request waits; one run at a time)
    python -m backtest.setup_runs compute --run <dir> (one run's child process)

Flow (each service writes only its own store, T-1640):

1. ``submit`` (ideas, POST /api/ideas/setup-test/runs) checks the setup and writes one request file in the ideas-owned
   volume (MIA_SETUP_TEST_DIR/requests). It refuses every problem at once, inside the change freeze
   (shared.session.change_freeze: no heavy work in session), and a second run while one waits or runs.
2. The jobs loop sees it (read-only mount) and starts ``work``, which runs ``compute`` as a low-priority child in the run
   folder of the jobs-owned volume (MIA_SETUP_TEST_RUNS_DIR). ``status.json`` says QUEUED -> RUNNING -> DONE / FAILED /
   REFUSED with the reason. The worker checks the freeze again: a request that waited into the session is refused.
3. ``compute`` reads the ideas store, the paper ledger and the recorded bars READ-ONLY (backtest.tools.alert_filter_lab, no
   Kite), adds the trial rows, and writes ``result.json`` and ``view.json`` in its own folder. Nothing else is written:
   not an alert, a rule, a setting or a live store.
4. The read side (ideas, read-only mount of the jobs volume) serves a saved result at any time, in session too.

Each run with a new setup adds a row to the runtime trial ledger (backtest.trial_ledger), plus one per nearby setting tried:
the count of tries is on the result, because more tries mean more chance of a lucky result. The same setup again adds none.

Saved setups are one JSON file per name in the ideas-owned volume (MIA_SETUP_TEST_DIR/setups). RESEARCH ONLY: this tool
never changes live alerts, and nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from backtest import alert_filter as af
from backtest import setup_view
from backtest.sandbox import day_runs
from backtest.sandbox.day_runs import _read_json, _write_json

HOME_ENV, RUNS_ENV = "MIA_SETUP_TEST_DIR", "MIA_SETUP_TEST_RUNS_DIR"
STATUS_FILE, REQUEST_FILE, VIEW_FILE, RESULT_FILE = "status.json", "request.json", "view.json", "result.json"
QUEUED, RUNNING, DONE, FAILED, REFUSED = day_runs.QUEUED, day_runs.RUNNING, day_runs.DONE, day_runs.FAILED, day_runs.REFUSED
OPEN_STATES = (QUEUED, RUNNING)
TIMEOUT_S = 3600        # measured 10 min wall with the nearby settings (6 Nov); ABANDONED_AFTER_S in day_runs covers this
RUNS_SHOWN = 30
DEFAULT_DAYS_BACK = 30
NAME_MAX = 60
CONFIG_ERROR = 2        # batches.yaml config_error_exit_codes
MODULE = "backtest.setup_runs"
LAYERS = ["REAL_OPTION"]
RUN_ID = re.compile(r"^S\d{8}T\d{6}Z$")
HELD = ("Runs are held {start}-{end} IST on trading days: a run is heavy work and shares the machine with the live market "
        "system. Saved results stay readable.")


class SetupTestError(Exception):
    """A refused request: ``status`` is the HTTP status; ``problems`` the form's marks, when any."""

    def __init__(self, status: int, message: str, problems: list[dict] | None = None) -> None:
        super().__init__(message)
        self.status, self.problems = status, problems


def _dir(env: str) -> Path | None:
    value = os.getenv(env, "").strip()
    return Path(value) if value else None


def requests_dir() -> Path | None:
    home = _dir(HOME_ENV)
    return home / "requests" if home else None


def setups_dir() -> Path | None:
    home = _dir(HOME_ENV)
    return home / "setups" if home else None


def runs_dir() -> Path | None:
    return _dir(RUNS_ENV)


def _today(now: datetime) -> date:
    import shared.session
    return now.astimezone(shared.session.IST).date()


def form(now: datetime) -> dict:
    """What the form draws: every parameter in plain words, its starting values and the dates to offer."""
    from backtest.tools.alert_filter_lab import RESEARCH_FROM
    today = _today(now)
    return {"configured": requests_dir() is not None, "groups": setup_view.form_fields(), "defaults": af.DEFAULT_CONFIG,
            "date_from": max((today - timedelta(days=DEFAULT_DAYS_BACK)).isoformat(), RESEARCH_FROM), "date_to": today.isoformat(),
            "earliest": RESEARCH_FROM, "freeze": day_runs.freeze(now), "does_not_change_alerts": setup_view.NO_CHANGE,
            "starting_values": "Starting values: the owner's sentence and house values, not tuned or validated."}


def checked(config: dict | None, extra: list[str] | None = None) -> dict:
    """The full setup, or a 422 naming every problem at once (with any date problems) in plain words."""
    problems = list(extra or [])
    cfg = None
    try:
        cfg = af.validate_config(config)
    except af.ConfigError as error:
        problems += error.problems
    if problems:
        raise SetupTestError(422, "Fix the marked settings.", setup_view.problems_in_words(problems))
    return cfg


def date_problems(date_from, date_to, now: datetime) -> list[str]:
    from backtest.tools.alert_filter_lab import RESEARCH_FROM
    out, days = [], {}
    for key, value in (("date_from", date_from), ("date_to", date_to)):
        try:
            days[key] = date.fromisoformat(str(value))
        except ValueError:
            out.append(f"{key}: a date like 2026-10-15")
    if out:
        return out
    if days["date_from"] > days["date_to"]:
        out.append("date_from: must not be after the to date")
    if days["date_to"] > _today(now):
        out.append("date_to: cannot be in the future")
    if days["date_from"].isoformat() < RESEARCH_FROM:
        out.append(f"date_from: no recorded candles before {RESEARCH_FROM}")
    return out


def state_of(request: dict, runs: Path | None, now: datetime) -> dict:
    """A request with its run folder's status (QUEUED while the worker has not started it)."""
    status = _read_json(runs / request["run_id"] / STATUS_FILE) if runs else None
    out = {k: v for k, v in request.items() if k != "config"} | (status or {"state": QUEUED})
    if day_runs._abandoned(status, now):
        out.update(state=FAILED, error=day_runs.ABANDONED)
    return out


def all_runs(now: datetime, requests: Path | None = None, runs: Path | None = None) -> list[dict]:
    """Every request with its state and top line, newest first."""
    requests = requests or requests_dir()
    runs = runs or runs_dir()
    if requests is None or not requests.is_dir():
        return []
    rows = [r for p in requests.glob("*.json") if (r := _read_json(p)) and r.get("run_id")]
    out = sorted((state_of(r, runs, now) for r in rows), key=lambda r: r["run_id"], reverse=True)
    for row in out[:RUNS_SHOWN]:
        if row["state"] == DONE and runs:
            view = _read_json(runs / row["run_id"] / VIEW_FILE) or {}
            row.update(top_line=view.get("top_line"), verdict=(view.get("verdict") or {}).get("word"))
    return out[:RUNS_SHOWN]


def waiting(requests: Path | None = None, runs: Path | None = None) -> list[dict]:
    """Requests the worker has not started, oldest first, each whole (the worker needs the config)."""
    requests = requests or requests_dir()
    runs = runs or runs_dir()
    if requests is None or not requests.is_dir():
        return []
    rows = [r for p in requests.glob("*.json") if (r := _read_json(p)) and r.get("run_id")]
    return sorted((r for r in rows if not (runs and (runs / r["run_id"] / STATUS_FILE).exists())), key=lambda r: r["requested_at"])


def submit(body: dict, now: datetime, *, requests: Path | None = None, runs: Path | None = None) -> dict:
    requests = requests or requests_dir()
    if requests is None:
        raise SetupTestError(503, f"Test a setup is not set up on this machine ({HOME_ENV} unset).")
    date_from, date_to = body.get("date_from"), body.get("date_to")
    cfg = checked(body.get("config"), date_problems(date_from, date_to, now))
    f = day_runs.freeze(now)
    if f["held"]:
        raise SetupTestError(423, HELD.format(start=f["start"], end=f["end"]))
    busy = [r for r in all_runs(now, requests, runs) if r["state"] in OPEN_STATES]
    if busy:
        raise SetupTestError(409, f"A run is {busy[0]['state'].lower()}; one at a time.")
    run_id = f"S{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"
    request = {"run_id": run_id, "requested_at": now.isoformat(), "from": date_from, "to": date_to, "nearby": bool(body.get("nearby")),
               "name": _clean_name(body.get("name")) if body.get("name") else None, "config": cfg}
    _write_json(requests / f"{run_id}.json", request)
    return {k: v for k, v in request.items() if k != "config"} | {"state": QUEUED}


def _valid_run_id(run_id: str) -> str:
    if not RUN_ID.match(str(run_id)):
        raise SetupTestError(404, f"no run {run_id!r}")
    return run_id


def view(run_id: str, runs: Path | None = None) -> dict:
    """A finished run's saved result page; readable at any time, in session too."""
    runs = runs or runs_dir()
    _valid_run_id(run_id)
    saved = _read_json(runs / run_id / VIEW_FILE) if runs else None
    if saved is None:
        raise SetupTestError(404, f"run {run_id} has no result yet")
    return {**saved, "run_id": run_id}


def compare(a: str, b: str, runs: Path | None = None) -> dict:
    return setup_view.compare(view(a, runs), view(b, runs))


# ----------------------------------------------------------------------------- saved setups

def _clean_name(name) -> str:
    text = " ".join(str(name or "").split())
    if not 1 <= len(text) <= NAME_MAX:
        raise SetupTestError(422, "Fix the marked settings.", [{"path": "name", "label": "Name", "text": f"1 to {NAME_MAX} characters"}])
    return text


def _setup_file(home: Path, name: str) -> Path:
    return home / f"{hashlib.sha256(name.casefold().encode('utf-8')).hexdigest()[:24]}.json"


def save_setup(name, config: dict | None, now: datetime, *, home: Path | None = None) -> dict:
    """One file per name (a name saved again replaces it). The name is never a path."""
    home = home or setups_dir()
    if home is None:
        raise SetupTestError(503, f"Test a setup is not set up on this machine ({HOME_ENV} unset).")
    text = _clean_name(name)
    saved = {"name": text, "config": checked(config), "saved_at": now.isoformat()}
    _write_json(_setup_file(home, text), saved)
    return saved


def saved_setups(home: Path | None = None) -> list[dict]:
    home = home or setups_dir()
    if home is None or not home.is_dir():
        return []
    rows = [r for p in home.glob("*.json") if (r := _read_json(p)) and r.get("name")]
    return sorted(rows, key=lambda r: r["name"].casefold())


# ----------------------------------------------------------------------------- the jobs worker

def live_paths():
    """The jobs container's own read-only views of the stores; a missing one is the run's failure reason."""
    from backtest.tools.alert_filter_lab import DataPaths
    found = {name: os.getenv(name, "").strip() for name in ("ORCHESTRATOR_DB_PATH", "MIA_PAPER_LEDGER_DB", "MIA_BACKTEST_DATA_DIR")}
    missing = [name for name, value in found.items() if not value]
    if missing:
        raise RuntimeError(f"not set up on this machine: {', '.join(missing)} unset")
    return DataPaths(Path(found["ORCHESTRATOR_DB_PATH"]), Path(found["MIA_PAPER_LEDGER_DB"]), Path(found["MIA_BACKTEST_DATA_DIR"]))


def config_hash(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:12]


def record_trials(config: dict, grid: list[dict] | None, evaluated_at: str, ledger: Path) -> dict:
    """Trial rows for this setup and each nearby setting tried (study_rows_for; none again for a setup already tried), and
    the count so far of this kind of setup: {total, added}."""
    from backtest import trial_ledger
    from backtest.tools.alert_filter_lab import FAMILY, TICKET
    version = config_hash(config)
    variants = [f"setup:{version}", *(f"setup:{version}|{g['variant']}" for g in grid or [])]
    rows = trial_ledger.study_rows_for(TICKET, MODULE, LAYERS, evaluated_at, version, FAMILY, variants)
    added = trial_ledger.register([{**r, "exploratory": True} for r in rows], ledger)
    total = sum(1 for r in trial_ledger.all_trials(ledger) if r.get("family") == FAMILY)
    return {"total": total, "added": added}


def proof_settings() -> dict | None:
    """The proof rule's settings; None (the verdict fails closed) when they cannot be read."""
    from ideas.ideas.card_readiness import settings
    from ideas.ideas.params import load_params
    try:
        return settings(load_params())
    except (KeyError, TypeError, ValueError, OSError):
        return None


def compute(folder: Path, paths=None, ledger: Path | None = None, now: datetime | None = None) -> dict:
    """One run: read-only over the stores; writes only the run folder and the trial rows. The edited config is the reading."""
    from backtest import trial_ledger
    from backtest.tools import alert_filter_lab as lab
    now = now or datetime.now(timezone.utc)
    request = _read_json(folder / REQUEST_FILE)
    if request is None:
        raise RuntimeError("the run's request could not be read")
    first, last = request["from"], request["to"]
    report_day = lab.WINNERS_DAY if first <= lab.WINNERS_DAY <= last else None
    result = lab.run(paths or live_paths(), first, last, request["config"], report_day, grid=bool(request.get("nearby")), single=True)
    tries = record_trials(result["config"], result.get("grid"), _today(now).isoformat(), ledger or trial_ledger.ledger_path())
    saved = setup_view.page(result, tries, proof_cfg=proof_settings(), reading_name=lab.SINGLE_READING, winners_day=lab.WINNERS_DAY,
                            name=request.get("name"))
    _write_json(folder / RESULT_FILE, result)
    _write_json(folder / VIEW_FILE, saved)
    return saved


def work(now: datetime | None = None, *, requests: Path | None = None, runs: Path | None = None, runner=None) -> dict | None:
    """Run the oldest waiting request (one per call). ``runner(cmd, timeout_s)`` -> None | reason (tests)."""
    now = now or datetime.now(timezone.utc)
    runs = runs or runs_dir()
    pending = waiting(requests, runs)
    if not pending or runs is None:
        return None
    request = pending[0]
    out = runs / request["run_id"]
    base = {"run_id": request["run_id"]}
    f = day_runs.freeze(now)
    if f["held"]:
        _write_json(out / STATUS_FILE, {**base, "state": REFUSED, "finished_at": now.isoformat(), "error": HELD.format(start=f["start"], end=f["end"])})
        return _read_json(out / STATUS_FILE)
    _write_json(out / REQUEST_FILE, request)
    _write_json(out / STATUS_FILE, {**base, "state": RUNNING, "started_at": now.isoformat()})
    error = (runner or day_runs._child)([sys.executable, "-m", MODULE, "compute", "--run", str(out)], TIMEOUT_S)
    if error is None and not (out / VIEW_FILE).is_file():
        error = "the run finished without a result"
    _write_json(out / STATUS_FILE, {**base, "state": FAILED if error else DONE, "started_at": now.isoformat(),
                                    "finished_at": datetime.now(timezone.utc).isoformat(), "error": error})
    return _read_json(out / STATUS_FILE)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Test a setup: the jobs-spool worker (research only; no Kite, no orders).")
    parser.add_argument("command", choices=("work", "compute"))
    parser.add_argument("--run", type=Path)
    args = parser.parse_args(argv)
    if args.command == "compute":
        if not args.run:
            print("compute needs --run", file=sys.stderr)
            return CONFIG_ERROR
        compute(args.run)
        return 0
    result = work()
    print(json.dumps(result or {"state": "NOTHING_WAITING"}), flush=True)
    return 0 if not result or result.get("state") != FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
