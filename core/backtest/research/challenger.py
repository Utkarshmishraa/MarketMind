"""The options lane's nightly challenger (owner 7 Nov 2026: "run challengers against the current best on sessions kept out
of choosing"; T-3203). SIMULATED, research only: it NEVER changes a setting or live behaviour.

One after-close step (config/batches.yaml ``lane_challenger``, after ``lane_scorecard``):

* the input is the newest scoring-only lane matrix table (backtest.sandbox.lane_matrix ``--csv``) in
  ``<scorecard folder>/matrix`` (or ``--csv``); none there = nothing to challenge tonight (said, exit 0);
* backtest.research.tuning runs on it unchanged: the live option_lane rule (the regime router read from config/ideas.yaml
  by lane_matrix.router, read-only) against every candidate of the grid, chosen on the development days and judged on
  the FIXED dated holdout window (config/validation.yaml lane_tuning; T-3496: never development, read once per
  period and only when complete; review C F-3), each run a backtest.trial_ledger row with the running try count;
* the challenger is the tuning run's first proposal (a development leader that stays positive under base AND stress,
  multiple-testing corrected, on the held-out days); with none, the best development leader is recorded as the night's
  challenger that did not beat the live rule;
* the result goes to ``<scorecard folder>/challengers/<session>.json`` (+ the tuning report beside it), and where the
  research registry is mounted (MM_RESEARCH_REGISTRY, as the scorecard) to the existing registries: one experiment row
  with the evidence, and a strategy row of maturity CANDIDATE when the challenger beats the live rule (once per
  candidate). Nothing is applied: a challenger waits for the owner's approval and a release.

Resources (owner 11 Nov 2026: heavy processes yield to the machine): it waits for a running backtest (the run lock and a
stale-cache rebuild, backtest.core.run_wait, at most WAIT_MAX_SECONDS), then holds the run lock for its own run, so
one heavy run at a time; it does not start while the container's memory or the VM's free memory is past the rebuild
guard's limits (backtest.core.stale_check). A yield is recorded in the night's file and the job ends without work
(never DEFERRED: a deferred job would hold the night rest). The night hold is the runner's (``hold: night``).

    python -m backtest.research.challenger --session YYYY-MM-DD [--csv MATRIX.csv] [--data-dir R] [--out DIR]
        [--register]

Decision support only: no Kite call, no order, no setting written, nothing read by a live gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

import yaml

SCHEMA = "lane_challenger/1"
LABEL = ("SIMULATED: the options lane tuning loop (backtest.research.tuning) on recorded days; the live rule against "
         "the grid, chosen on development days, judged once on a fixed dated holdout window; nothing applied")
OUT_DIR = "challengers"
MATRIX_DIR = "matrix"
BEATS, HOLDS, NO_INPUT, YIELDED = "BEATS_LIVE", "LIVE_HOLDS", "NO_INPUT", "YIELDED"
WAITS_FOR_OWNER = (BEATS,)
# the container's memory in use / its limit above which the step does not start (the rebuild guard stops at 0.92;
# starting needs head-room). OPERATIONS value, UNCALIBRATED.
START_MEMORY_RATIO = 0.80
# the longest it waits for a running backtest before yielding for the night (inside its batches.yaml timeout, 3600 s).
# OPERATIONS value, UNCALIBRATED.
WAIT_MAX_SECONDS = 15 * 60.0
IDEAS_YAML = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"


def newest_matrix(folder: Path) -> Path | None:
    """The newest ``*.csv`` lane matrix table in ``folder`` (by name: the tables are date-named), or None."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    tables = sorted(folder.glob("*.csv"))
    return tables[-1] if tables else None


def live_rule_hash(path: Path = IDEAS_YAML) -> str | None:
    """The 12-hex hash of the live option_lane block (config/ideas.yaml, read-only): which rule was challenged."""
    try:
        block = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("option_lane")
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(block, dict):
        return None
    return hashlib.sha256(json.dumps(block, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def memory_reason(memory: Callable[[], tuple[float, float] | None] | None = None,
                  vm_free: Callable[[], float | None] | None = None, vm_floor: float | None = None) -> str | None:
    """Why the machine has no room for the step now, or None. The rebuild guard's own readings."""
    from backtest.core import stale_check
    memory = memory or stale_check.cgroup_memory_mb
    vm_free = vm_free or stale_check.vm_available_mb
    mem = memory()
    if mem is not None and mem[1] > 0 and mem[0] / mem[1] >= START_MEMORY_RATIO:
        return f"the jobs container uses {mem[0]:,.0f} of {mem[1]:,.0f} MB"
    if vm_floor is None:
        try:
            vm_floor = stale_check.vm_free_floor_mb()
        except Exception:  # noqa: BLE001 - no floor configured: no VM check
            vm_floor = None
    free = vm_free()
    if vm_floor is not None and free is not None and free < vm_floor:
        return f"the machine has {free:,.0f} MB free (floor {vm_floor:,.0f} MB)"
    return None


def challenge(results: dict, session: str, live_hash: str | None) -> dict:
    """Pure: the night's challenger from a tuning run's results, compared with the live rule on the held-out days."""
    live = results["live"]
    proposals, leaders = results.get("proposals") or [], results.get("leaders") or []
    pick = proposals[0] if proposals else (leaders[0] if leaders else None)
    beats = bool(proposals) and bool(live["holdout"]) and pick["holdout"]["stress"] > live["holdout"]["stress"]
    return {"schema": SCHEMA, "label": LABEL, "session": session, "verdict": BEATS if beats else HOLDS,
           "decision": ("waits for the owner's approval; nothing applied" if beats
                        else "the live rule stays; nothing applied"),
           "live_rule_hash": live_hash, "days": results["days"], "development": results["dev"],
           "held_out": results["holdout"], "walk_forward": results.get("walk_forward"),
           "window": results.get("window"), "holdout_state": results.get("holdout_state"),
           "holdout_read_at": results.get("holdout_read_at"), "trials": results.get("trials"),
           "candidates": results.get("candidates"),
           "live": {k: live[k] for k in ("words", "dev", "holdout")},
           "challenger": {k: pick[k] for k in ("key", "words", "dev", "holdout", "passes")} if pick else None}


def rupees(v: float) -> str:
    """Rupees in words the owner reads: -₹1,234 / ₹1,234."""
    return f"-₹{abs(v):,.0f}" if v < 0 else f"₹{v:,.0f}"


def plain(body: dict) -> str:
    """One sentence for the night's record and the morning line's source."""
    if body["verdict"] in (NO_INPUT, YIELDED):
        return f"lane challenger not run: {body['reason']}"
    c, live = body.get("challenger"), body["live"]["holdout"]
    t = body.get("trials") or {}
    label = f"; lane settings UNCALIBRATED after {t['running_total']:,} tries" if t.get("running_total") is not None else ""
    window = body.get("window") or [None, None]
    days = (f"the holdout window {window[0]} to {window[1]} ({len(body['held_out'])} day(s))" if body["held_out"]
            else f"no day of the holdout window {window[0]} to {window[1]} yet")
    if body["verdict"] == BEATS:
        return (f"lane challenger beats the live rule on {days}: stress {rupees(c['holdout']['stress'])} vs "
                f"{rupees(live['stress'])} ({c['words']}); waits for your approval{label}")
    if not live:
        state = body.get("holdout_state")
        why = "not complete yet, so not read" if state == "WINDOW_OPEN" else "not read"
        return f"no lane challenger can beat the live rule tonight: {days} is {why}{label}"
    seen = f" (judged on {body['holdout_read_at']}, not read again)" if body.get("holdout_state") == "SPENT" else ""
    return f"no lane challenger beat the live rule on {days}{seen} (live stress {rupees(live['stress'])}){label}"


def write(body: dict, out_dir: Path, md: str | None = None) -> Path:
    folder = Path(out_dir) / OUT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{body['session']}.json"
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, path)
    if md:
        (folder / f"{body['session']}.md").write_text(md, encoding="utf-8")
    return path


def read(out_dir: Path, session: str) -> dict | None:
    try:
        data = json.loads((Path(out_dir) / OUT_DIR / f"{session}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def register(body: dict, path: Path, matrix: Path, base: Path | None = None) -> list[Path]:
    """The night's experiment row with its evidence; a CANDIDATE strategy row when it beats the live rule (once per
    candidate: the strategy register versions an id, it never rewrites one)."""
    from backtest.research import registry
    c = body.get("challenger") or {}
    out = [registry.register_experiment({
        "name": f"lane-challenger-{body['session']}",
        "hypothesis": "a grid candidate beats the live options-lane rule under stress on held-out days",
        "baseline": f"the live option_lane rule (config hash {body['live_rule_hash']})",
        "candidate": c.get("words") or "none", "changes": [c["words"]] if c.get("words") else [],
        "dataset": {"days": body["days"], "matrix": registry.file_ref(matrix), "challenger_file": str(path)},
        "assumptions": [LABEL], "results": {"live": body["live"], "challenger": c or None,
                                            "walk_forward": body.get("walk_forward")},
        "decision": body["decision"], "reason": "nightly lane challenger (owner 7 Nov 2026)", "status": "OK",
        "tuned_on": body["development"], "judged_on": body["held_out"]}, base)]
    if body["verdict"] == BEATS:
        sid = f"lane-challenger-{c['key']}"
        if not any(e.get("id") == sid for e in registry.read("strategies", base)):
            out.append(registry.register_strategy({
                "id": sid, "parent": "lane-regime-router", "regime": "uptrend / downtrend / sideways",
                "scenario": "options lane qualification", "config_hash": c["key"],
                "periods": {"tuned_on": body["development"], "judged_on": body["held_out"]},
                "metrics": {"dev": c["dev"], "holdout": c["holdout"], "live_holdout": body["live"]["holdout"]},
                "maturity": "CANDIDATE", "note": c["words"]}, base))
    return out


def yield_reason(root: Path | None, *, wait_budget: float, memory: Callable[[], str | None]) -> str | None:
    """Why the step yields tonight, or None: a backtest run or rebuild still holds the run lock after the chain's wait
    budget, or the machine has no room."""
    if root is not None:
        from backtest.core import run_wait
        if run_wait.wait_until_free(Path(root), wait_budget, also_busy=lambda: run_wait.rebuild_in_progress(Path(root))) \
                is None:
            return f"a backtest run still holds the run lock ({run_wait.holder_line(Path(root))})"
    return memory()


def _hold_lock(root: Path | None):
    if root is None:
        return None, True
    from backtest.core.cli import single_run_lock
    handle = single_run_lock(Path(root))
    return handle, handle is not None


def _read_inputs(root: Path):
    """T-4095: the backtest input lock, shared, for the whole tuning (backtest.core.input_guard: the settled-close
    re-read holds it exclusive while it rewrites the stored bars). (handle, why not) without waiting."""
    from backtest.core import input_guard
    handle = input_guard.take(root, exclusive=False, role="lane challenger")
    if handle is None:
        return None, ("the settled-close re-read is writing the stored bars ("
                      f"{input_guard.holder_line(input_guard.holder(root), input_guard.wall_now())})")
    return handle, None


def main(argv=None, *, tune: Callable | None = None, yielding: Callable[..., str | None] | None = None,
         lock: Callable | None = None, inputs: Callable | None = None) -> int:
    parser = argparse.ArgumentParser(description="The options lane's nightly challenger (SIMULATED; nothing applied).")
    parser.add_argument("--session", required=True)
    parser.add_argument("--csv", help="a lane_matrix table (default: the newest in <out>/matrix)")
    parser.add_argument("--data-dir", help="the replay data root (default MIA_BACKTEST_DATA_DIR)")
    parser.add_argument("--out", help="the scorecard folder (default $MIA_SCORECARD_DIR)")
    parser.add_argument("--register", action="store_true", help="add the night's rows to the research registry")
    args = parser.parse_args(argv)
    from shared.contracts import batch_result as job_result
    data_dir = args.data_dir or os.getenv("MIA_BACKTEST_DATA_DIR")
    out_dir = args.out or os.getenv("MIA_SCORECARD_DIR")
    if not data_dir or not out_dir:
        print("CONFIG: --data-dir / MIA_BACKTEST_DATA_DIR and --out / MIA_SCORECARD_DIR are required", file=sys.stderr)
        return 2
    if hasattr(os, "nice"):
        os.nice(10)   # below the live services: CPU work beside the stack
    stamp = {"schema": SCHEMA, "label": LABEL, "session": args.session}
    matrix = Path(args.csv) if args.csv else newest_matrix(Path(out_dir) / MATRIX_DIR)
    if matrix is None or not matrix.is_file():
        body = {**stamp, "verdict": NO_INPUT, "reason": f"no lane matrix table in {Path(out_dir) / MATRIX_DIR}",
                "decision": "nothing to challenge"}
        write(body, Path(out_dir))
        print(plain(body))
        job_result.report(0, 0, 0, detail=plain(body))
        return 0
    if yielding is None:
        from backtest.core.run_wait import budget_seconds

        def yielding():
            return yield_reason(Path(data_dir), wait_budget=min(budget_seconds(), WAIT_MAX_SECONDS),
                                memory=memory_reason)
    from shared.observability.progress import Progress
    progress = Progress("lane challenger")
    progress.start(f"session {args.session}, matrix {matrix.name}; waits while a backtest run holds the data")
    why = yielding()
    held, ok = (lock or _hold_lock)(Path(data_dir)) if why is None else (None, False)
    if why is None and not ok:
        why = "a backtest run took the run lock"
    reading = None
    if why is None:
        reading, why = (inputs or _read_inputs)(Path(data_dir))
        if why is not None and held is not None and hasattr(held, "close"):
            held.close()
    if why is not None:
        body = {**stamp, "verdict": YIELDED, "reason": why, "decision": "nothing run; the next night tries again"}
        write(body, Path(out_dir))
        print(plain(body))
        job_result.report(0, 0, 0, detail=plain(body))
        return 0
    progress.say("tuning started")
    try:
        from backtest.research import tuning
        md, out = (tune or tuning.run)(SimpleNamespace(csv=str(matrix), data_dir=str(data_dir), session=args.session))
    finally:
        for handle in (reading, held):
            if handle is not None and hasattr(handle, "close"):
                handle.close()
    progress.finish()
    body = challenge(out["results"], args.session, live_rule_hash())
    body["matrix"] = {"path": str(matrix), "sha256": hashlib.sha256(matrix.read_bytes()).hexdigest()}
    path = write(body, Path(out_dir), md)
    line = plain(body)
    print(f"{line} ({path})")
    if args.register:
        # the registry is the host's folder; a service without it (the jobs container: no registry mount, the
        # store-mount guard keeps that bind read-only) says so, never fails (the same rule as the scorecard)
        if os.getenv("MM_RESEARCH_REGISTRY"):
            for p in register(body, path, matrix):
                print("registered", p)
        else:
            print("registry rows not written: MM_RESEARCH_REGISTRY is not set on this machine (the challenger file is "
                  "the night's record)")
    job_result.report(1, 1, 1, detail=line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
