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

Each run with new settings adds a row to the setups' own research file (TRIES_FILE in the jobs volume), plus one per nearby
setting tried, and counts per setup: a named setup by its name, an unnamed one by its settings. The count of tries is on the
result, because more tries mean more chance of a lucky result. The same settings again add none. T-3123 (owner, 6 Nov 2026):
these tries are not in the certification count of every family (backtest.trial_ledger); a promoted setup carries its total.

T-3125 (owner, 6 Nov 2026): the named setups of Backtest > My strategies are one list, core/config/my_strategies.yaml (name,
settings, status, evidence), shared with what reads them for the Desk; their saved report figures and tuning notes are
SETUP_CARDS, a file the lead refreshes, joined by id and never recomputed on a read. Their status word is the one proof rule's.

T-3129 (owner, 6 Nov 2026): a run saves a compact chart per idea it lists (backtest.setup_chart), from the same recorded bars.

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

from shared.contracts import setup_evaluator as af
from backtest import setup_chart, setup_view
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
TRIES_FILE = "tries.jsonl"
SETUP_CARDS = Path(__file__).resolve().parent / "setup_cards.json"
STRATEGIES_FILE = Path(__file__).resolve().parents[1] / "config" / "my_strategies.yaml"
LIVE_STATUS = "live"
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
            row.update(top_line=view.get("top_line"), verdict=(view.get("verdict") or {}).get("word"), tries=(view.get("tries") or {}).get("total"))
    return out[:RUNS_SHOWN]


def waiting(requests: Path | None = None, runs: Path | None = None) -> list[dict]:
    """Requests the worker has not started, oldest first, each whole (the worker needs the config). Jobs container only
    (the jobs loop and ``work``): first a RUNNING mark whose process a restart ended is cleared by its owner record, the
    Test-a-day rule (day_runs.clear_stale; never by its age), so it stops refusing the next run at once."""
    requests = requests or requests_dir()
    runs = runs or runs_dir()
    if runs is not None and runs.is_dir():
        day_runs.clear_stale(runs, label="Test a setup")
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


def chart(run_id: str, idea_id: str, runs: Path | None = None) -> dict:
    """One idea's saved chart of a finished run. Reads one small file: no bars, no Kite, no store."""
    runs = runs or runs_dir()
    _valid_run_id(run_id)
    saved = setup_chart.load(runs / run_id, idea_id) if runs else None
    if saved is None:
        raise SetupTestError(404, "This run has no chart for that idea. Runs before charts existed need running again.")
    return saved


# ----------------------------------------------------------------------------- the named setups (My strategies)

def my_strategies(path: Path | None = None) -> list[dict]:
    """The one list of named setups: [{id, name, settings, status, evidence}]."""
    from config_cache import load_yaml
    return list((load_yaml(path or STRATEGIES_FILE) or {}).get("strategies") or [])


def live_line(strategies: list[dict]) -> str:
    """Which named setups are live on alerts, with their evidence, in plain words."""
    live = [s for s in strategies if s.get("status") == LIVE_STATUS]
    if not live:
        return "None of these is on live alerts: they run only here, when you press run. Never an order."
    names = "; ".join(f"{s['name']} ({s['evidence']})" for s in live)
    rest = "The rest run only here, when you press run." if len(live) < len(strategies) else ""
    return " ".join(w for w in (f"Live on alerts, approved by you and not proven: {names}. Alerts only, never an order.", rest) if w)


def named_setups(now: datetime, *, runs: Path | None = None, requests: Path | None = None, cards: Path | None = None,
                 strategies: Path | None = None) -> dict:
    """The named setups' cards, from saved files only. The status word comes from the proof rule, whatever a file says."""
    runs = runs or runs_dir()
    saved = _read_json(cards or SETUP_CARDS) or {}
    rule = setup_view.verdict_of([], proof_settings())
    finished = [r for r in all_runs(now, requests, runs) if r["state"] == DONE]
    tries = tries_count(runs / TRIES_FILE) if runs else {}
    listed = my_strategies(strategies)
    out = []
    for item in listed:
        name = item["name"]
        mine = [r for r in finished if (r.get("name") or "").casefold() == name.casefold()]
        card = (saved.get("cards") or {}).get(item["id"]) or {}
        tuning = card.get("tuning") or {}
        out.append({"id": item["id"], "name": name, "config": checked(item.get("settings")), "evidence": item["evidence"],
                    "live": item.get("status") == LIVE_STATUS, "status": rule["word"], "status_why": rule["why"], "label": card.get("label"),
                    "result": card.get("result"), "sample": card.get("sample"), "facts": card.get("facts") or [], "runs_on": card.get("runs_on"),
                    "tuning": tuning, "tries": {"report": tuning.get("tries") or 0, "here": tries.get(setup_key(name, None), 0)},
                    "last_run": {k: mine[0].get(k) for k in ("run_id", "from", "to", "top_line", "verdict")} if mine else None})
    return {"cards": out, "line": live_line(listed), "refreshed": saved.get("refreshed"), "source": saved.get("source"), "no_change": setup_view.NO_CHANGE}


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


def setup_key(name: str | None, config: dict | None) -> str:
    """What the tries count under: a named setup keeps its count while its settings are tuned; else its settings."""
    return name.casefold() if name else f"settings:{config_hash(config or {})}"


def tries_count(path: Path) -> dict[str, int]:
    """{setup: tries}. Any row that cannot be read counts for nothing here: the file is per setup, not a shared bar."""
    from backtest import trial_ledger
    out: dict[str, int] = {}
    for row in trial_ledger.read_rows(path):
        if row.get("setup"):
            out[row["setup"]] = out.get(row["setup"], 0) + 1
    return out


def record_tries(config: dict, grid: list[dict] | None, name: str | None, evaluated_at: str, path: Path) -> dict:
    """Rows in the setups' own file for these settings and each nearby setting tried (none again for settings already tried
    under this setup): {total of this setup, added}."""
    from backtest import trial_ledger
    key, version = setup_key(name, config), config_hash(config)
    held = {(r.get("setup"), r.get("variant")) for r in trial_ledger.read_rows(path)}
    variants = [f"setup:{version}", *(f"setup:{version}|{g['variant']}" for g in grid or [])]
    rows = [{"setup": key, "variant": v, "version": version, "evaluated_at": evaluated_at, "exploratory": True, "module": MODULE}
            for v in variants if (key, v) not in held]
    if rows:
        trial_ledger.append_jsonl(path, rows)
    return {"total": tries_count(path).get(key, 0), "added": len(rows)}


def proof_settings() -> dict | None:
    """The proof rule's settings; None (the verdict fails closed) when they cannot be read."""
    from ideas.ideas.card_readiness import settings
    from shared.contracts.ideas_params import load_params
    try:
        return settings(load_params())
    except (KeyError, TypeError, ValueError, OSError):
        return None


def compute(folder: Path, paths=None, ledger: Path | None = None, now: datetime | None = None) -> dict:
    """One run: read-only over the stores; writes only the run folder and the setups' tries file. The edited config is the
    reading."""
    from backtest.tools import alert_filter_lab as lab
    now = now or datetime.now(timezone.utc)
    request = _read_json(folder / REQUEST_FILE)
    if request is None:
        raise RuntimeError("the run's request could not be read")
    first, last = request["from"], request["to"]
    report_day = lab.WINNERS_DAY if first <= lab.WINNERS_DAY <= last else None
    keep: dict = {}
    result = lab.run(paths or live_paths(), first, last, request["config"], report_day, grid=bool(request.get("nearby")), single=True, keep=keep)
    tries = record_tries(result["config"], result.get("grid"), request.get("name"), _today(now).isoformat(), ledger or folder.parent / TRIES_FILE)
    saved = setup_view.page(result, tries, proof_cfg=proof_settings(), reading_name=lab.SINGLE_READING, winners_day=lab.WINNERS_DAY,
                            name=request.get("name"))
    listed = set(setup_view.listed_ids(saved))
    for row in keep["rows"]:
        facts = lab.facts_of(row, keep["config"]) if row["id"] in listed else None
        if facts is not None:
            setup_chart.save(folder, row["id"], setup_chart.payload(lab.idea_line(row), row, facts, keep["bars_of"](row["symbol"]), keep["config"], keep["memo"]))
    saved["charts"] = True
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
    _write_json(out / STATUS_FILE, {**base, "state": RUNNING, "started_at": now.isoformat(), "owner": day_runs.run_owner()})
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
