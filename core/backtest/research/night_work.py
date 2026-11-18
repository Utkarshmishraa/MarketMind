"""T-3634 (owner 15 Nov 2026, "must not be missed"): the research library's night, planned so every registered line is scored within a week.

Root cause (13 Nov live run: 90.19 of 90 minutes, 35 of 1,335 lines scored; measured on a read-only copy, T-3634 board row): the night ran
rule by rule on one CPU, and every rule read every symbol's whole bar history again (development, forward and its digest: a 5-minute
stock series about 1.3 s a read, three or four reads a rule and symbol), so a 5-minute stock rule took 55-100 CPU-minutes and the library
about 60 CPU-hours: some 40 nights of 90 minutes. The development cache (``dev/<rule>.json`` by its key) already kept an unchanged rule
from rerunning; ``search_correction.run_cached`` caches only the whole-search bootstrap (its key is every rule's development key, so it
changes whenever a rule joins, and a run the night's budget cut short, PARTIAL, is never kept), so neither shortened the development.

Now, each night (``prepare``, before ``research_rules.night`` assembles each rule's result from what is prepared here):
  1. digests   every development series' digest not memoised by its files' stats, per symbol, in parallel;
  2. forward   each symbol's bars are read ONCE and every runnable rule's forward events computed from them, in parallel;
  3. schedule  the rules whose development is not cached are spread over the next ``NIGHTS`` nights by their estimated CPU seconds
               (each rule's own measured seconds a symbol, ``dev/costs.json``; else its detector module's; else ``symbol_seconds``):
               the live-alert rows first, then the heaviest first, each into the first night it fits whole, so heavy rules are spread;
  4. develop   tonight's rules, symbol by symbol (one read a symbol across them all), in parallel; each symbol's part is kept by the
               rule's key, so a cut night carries on where it stopped and never repeats a symbol.
Workers: the backtest's own worker count (``backtest.core.incremental.worker_count``: backtest.yaml parallel, the jobs container's CPU
quota and memory limit, half the CPUs in market hours) under the OFF_HEAVY jobs profile (research_rules is a JOBS_HEAVY_JOBS job,
deploy/ops.conf), or ``night.workers`` when set. The budget is ``night.max_minutes``, or ``night.max_minutes_off_day`` when the next
calendar day is no trading session (``shared.session.next_session``). Labels and grades are unchanged: the whole-search correction still
counts every registered line in its denominator (``research_rules.whole_search``, m = lines registered).
"""
from __future__ import annotations

import math
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

NIGHTS = 7                                   # every registered line scored within a week (grading.SHARDS)
COSTS_FILE = "costs.json"
DEFAULTS = {"max_minutes": 90, "max_minutes_off_day": 240, "search_minutes": 6, "workers": 0,
            "symbol_seconds": {"day": 2.0, "5minute": 25.0}}

_CTX: dict = {}                              # the night's work, read by the forked workers (fork copies it; nothing is pickled in)


def settings(night: dict | None) -> dict:
    return {**DEFAULTS, **(night or {})}


def night_minutes(session: date, night: dict | None, schedule=None, override: float | None = None) -> tuple[float, str]:
    """The night's budget in minutes and why: ``--max-minutes``; else ``max_minutes_off_day`` when the day after ``session`` is no trading
    session (a weekend or holiday follows: the machine is free until the next session's morning); else ``max_minutes``."""
    cfg = settings(night)
    if override is not None:
        return float(override), "--max-minutes"
    import shared.session
    following = shared.session.next_session(session, schedule=schedule)
    if following - session > timedelta(days=1):
        return float(cfg["max_minutes_off_day"]), f"no session until {following.isoformat()}: max_minutes_off_day"
    return float(cfg["max_minutes"]), f"next session {following.isoformat()}: max_minutes"


def worker_total(night: dict | None, config: dict | None) -> int:
    """``night.workers`` when set (> 0); else the backtest's worker count (``incremental.worker_count`` from backtest.yaml parallel and the
    container's CPUs and memory); 1 without a backtest config (a test's data) or without fork (Windows)."""
    import multiprocessing
    asked = int(settings(night)["workers"] or 0)
    if "fork" not in multiprocessing.get_all_start_methods():
        return 1
    if not config:
        return max(1, asked or 1)
    from backtest.core.incremental import worker_count
    return worker_count(config, requested=asked or None)


# ------------------------------------------------------------------------------------------------- the schedule

def schedule_nights(work: list[tuple[str, float, bool]], capacities: list[float]) -> dict:
    """Spread ``work`` [(rule, CPU seconds left, live)] over nights of ``capacities`` CPU seconds (the last one repeats past the list).
    Live rows first, in their order; then the rest heaviest first, each wholly into the first night with room for it; a rule no
    night holds whole goes last, from the first night with room on (its symbols carry over). Returns {"nights": [[rule, ...]], "whole":
    {night: [rule]}, "first": {rule: night}, "needed": nights until every rule is done}."""
    room: list[float] = []
    nights: list[list[str]] = []
    whole: dict[int, list[str]] = defaultdict(list)
    first: dict[str, int] = {}

    def grow(k: int) -> None:
        while len(room) <= k:
            room.append(float(capacities[min(len(room), len(capacities) - 1)]) if capacities else 0.0)
            nights.append([])

    def spill(name: str, seconds: float, start: int) -> None:
        k, left = start, seconds
        while True:
            grow(k)
            if room[k] > 0 or left <= 0:
                take = min(room[k], left)
                room[k] -= take
                left -= take
                nights[k].append(name)
                if name not in first and left <= 1e-9:
                    whole[k].append(name)   # it fits in its first night
                first.setdefault(name, k)
                if left <= 1e-9:
                    return
            k += 1
            if k > 10_000:   # no capacity at all: never placed (said in the projection)
                return

    live = [w for w in work if w[2]]
    rest = sorted((w for w in work if not w[2]), key=lambda w: (-w[1], w[0]))
    for name, seconds, _ in live:
        grow(0)
        spill(name, seconds, next((k for k in range(len(room)) if room[k] > 0), len(room)))
    grow(max(NIGHTS, len(room)) - 1)
    oversized = []
    for name, seconds, _ in rest:   # first fit, heaviest first: two heavy rules that cannot share a night land on different nights
        k = next((i for i in range(len(room)) if room[i] >= seconds), None)
        if k is None:
            oversized.append((name, seconds))
            continue
        room[k] -= seconds
        nights[k].append(name)
        whole[k].append(name)
        first[name] = k
    for name, seconds in oversized:   # bigger than any night: the room left, from the first night on (its symbols carry over)
        spill(name, seconds, next((k for k in range(len(room)) if room[k] > 0), len(room)))
    used = [k for k, names in enumerate(nights) if names]
    return {"nights": nights, "whole": dict(whole), "first": first, "needed": (max(used) + 1) if used else 0}


def symbol_seconds(row: dict, costs: dict, cfg: dict) -> float:
    """A rule's estimated CPU seconds a symbol: its own measured figure, else the mean of its detector module's measured rules, else the
    house value of its bar size (``symbol_seconds``, UNCALIBRATED first values from the T-3634 measurement)."""
    rules = costs.get("rules") or {}
    own = (rules.get(row["name"]) or {}).get("symbol_seconds")
    if own is not None:
        return float(own)
    module = str(row["detector"]).split(":", 1)[0]
    peers = [float(v["symbol_seconds"]) for v in rules.values() if v.get("module") == module and v.get("symbol_seconds") is not None]
    if peers:
        return sum(peers) / len(peers)
    return float((cfg["symbol_seconds"] or {}).get(row["timeframe"], max(cfg["symbol_seconds"].values())))


# ------------------------------------------------------------------------------------------------- the work units (forked workers)

def _unit(job: tuple[str, str]) -> dict:
    """One symbol's share of one step, in a worker (or inline): ``digest`` the series digests, ``forward`` every listed rule's forward
    events, ``develop`` every listed rule's development part (written under the rule's parts folder, by its key)."""
    from backtest import research_rules as rr
    step, symbol = job
    ctx, data = _CTX, _CTX["data"]
    before = dict(getattr(data, "fo_counts", {}) or {})
    got: dict = {"step": step, "symbol": symbol, "seconds": {}, "errors": {}, "skipped": [], "forward": {}, "digests": {}}
    if step == "digest":
        for kind in ctx["digest"][symbol]:
            name = f"{kind}|{symbol}"
            got["digests"][name] = (rr.series_digest(data, kind, symbol), (getattr(data, "bars_memo", {}) or {}).get(name))
        return got
    for name in ctx[step][symbol]:
        if time.time() >= ctx["deadline"]:
            got["skipped"].append(name)
            continue
        row, started = ctx["rows"][name], time.monotonic()
        try:
            if step == "forward":
                got["forward"][name] = rr.forward_events(row, data, symbol, ctx["session"])
            else:
                market, half_cut = rr.dev_context(data)
                part = rr.symbol_part(row, data, symbol, ctx["costs"], market, half_cut)
                rr._write_json(rr._symbol_file(ctx["out"] / "dev" / name, symbol), {"key": ctx["keys"][name], **part})
        except rr.HoldoutReadError:
            raise
        except Exception as exc:  # noqa: BLE001 - one broken rule is recorded FAILED with its reason; the others go on
            got["errors"][name] = f"{type(exc).__name__}: {exc}"
        got["seconds"][name] = time.monotonic() - started
    if ctx.get("forked"):
        after = getattr(data, "fo_counts", {}) or {}
        got["fo_counts"] = {k: v - before.get(k, 0) for k, v in after.items() if v != before.get(k, 0)}
    return got


PROGRESS_EVERY_S = 30.0   # DISPLAY: the most seconds between two progress lines while a step's units finish


class Progress:
    """Owner 17 Nov 2026 ("no container runs without logs ... logs should be printed as and when it arrives"; the night's research
    run worked an hour on 12 CPUs with no line): one line when a step starts, a line as units finish (at most one per
    PROGRESS_EVERY_S, so 761 symbols are not 761 lines), and one when it ends. Plain words; flushed at once."""

    def __init__(self, step: str, total: int, workers: int, *, clock=time.monotonic, write=None):
        self.step, self.total, self.clock = step, total, clock
        self.write = write or (lambda line: print(line, flush=True))
        self.count, self.started = 0, clock()
        self.said_at = self.started
        self.write(f"research rules: {self._words()} step started: {total} symbols on {workers} workers")

    def _words(self) -> str:
        return {"forward": "tonight's signals", "development": "past-data", "digest": "data check"}.get(self.step, self.step)

    def _ran(self) -> str:
        minutes = (self.clock() - self.started) / 60
        return f"{minutes:.0f} min" if minutes >= 1 else f"{(self.clock() - self.started):.0f} s"

    def done(self, symbol) -> None:
        self.count += 1
        if self.count < self.total and self.clock() - self.said_at < PROGRESS_EVERY_S:
            return
        self.said_at = self.clock()
        left = ""
        if 0 < self.count < self.total:
            per = (self.clock() - self.started) / self.count
            left = f", about {per * (self.total - self.count) / 60:.0f} min left"
        self.write(f"research rules: {self._words()} step, {self.count} of {self.total} symbols done "
                   f"(last {symbol or '?'}), {self._ran()} so far{left}")

    def end(self) -> None:
        self.write(f"research rules: {self._words()} step finished: {self.count} of {self.total} symbols in {self._ran()}")


def run_units(step: str, symbols: list[str], workers: int) -> list[dict]:
    """``_unit`` over ``symbols``: inline with one worker, else in a forked pool (fork: the night's data and bars memo are shared, nothing
    pickled in). A unit's HoldoutReadError stops the night."""
    import multiprocessing
    import threading
    if not symbols:
        return []
    jobs = [(step, s) for s in symbols]
    if workers <= 1 or len(jobs) == 1 or threading.active_count() > 1:
        _CTX["forked"] = False
        said = Progress(step, len(jobs), 1)
        out = []
        for j in jobs:
            out.append(_unit(j))
            said.done(j[1])
        said.end()
        return out
    from concurrent.futures import ProcessPoolExecutor
    _CTX["forked"] = _CTX["used_pool"] = True
    said = Progress(step, len(jobs), min(workers, len(jobs)))
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs)), mp_context=multiprocessing.get_context("fork")) as pool:
        out = []
        for got in pool.map(_unit, jobs):   # owner 17 Nov 2026: progress is printed as the units finish, never only at the end
            out.append(got)
            said.done(got.get("symbol"))
    said.end()
    data = _CTX["data"]
    for got in out:
        for k, v in (got.get("fo_counts") or {}).items():
            data.fo_counts[k] += v
    return out


# ------------------------------------------------------------------------------------------------- the night's plan

@dataclass
class Plan:
    failed: dict = field(default_factory=dict)        # rule -> reason (FAILED)
    waiting: dict = field(default_factory=dict)       # rule -> reason (WAITING_BUDGET: scheduled for a later night)
    seconds: dict = field(default_factory=lambda: defaultdict(lambda: {"forward": 0.0, "development": 0.0}))
    developed: dict = field(default_factory=lambda: defaultdict(int))   # rule -> symbols whose development part was written tonight
    summary: dict = field(default_factory=dict)

    def minutes(self, name: str) -> dict:
        s = self.seconds.get(name) or {}
        return {k: round(float(s.get(k) or 0.0) / 60, 3) for k in ("forward", "development")}


def _absorb(plan: Plan, results: list[dict], step: str) -> dict:
    done: dict = {}
    for got in results:
        for name, sec in got["seconds"].items():
            plan.seconds[name][step] += sec
            if step == "development" and name not in got["errors"]:
                plan.developed[name] += 1
        for name, why in got["errors"].items():
            plan.failed.setdefault(name, why)
        for name, events in got["forward"].items():
            done[(name, got["symbol"])] = events
    return done


def prepare(rows: list[dict], data, costs: dict, session: date, out: Path, night: dict | None, seconds_left: float,
            live: set[str], lines: dict[str, int]) -> Plan:
    """Steps 1-4 above. ``rows``: tonight's rows in run order; ``seconds_left``: wall seconds for the work (the night's budget less the
    whole-search reserve); ``lines``: registered primary lines per rule (the projection's coverage)."""
    from backtest import research_rules as rr
    cfg = settings(night)
    plan, steps, started = Plan(), {}, time.monotonic()
    deadline = time.time() + max(0.0, seconds_left)
    runnable: list[tuple[dict, list[str]]] = []
    for row in rows:
        if row.get("unavailable"):
            continue
        try:
            runnable.append((row, rr.rule_symbols(row, data)))
        except rr.HoldoutReadError:
            raise
        except Exception as exc:  # noqa: BLE001
            plan.failed[row["name"]] = f"{type(exc).__name__}: {exc}"
    workers = worker_total(night, getattr(data, "config", None)) if runnable else 1   # no runnable row reads no data
    _CTX.clear()
    _CTX.update({"data": data, "rows": {r["name"]: r for r, _ in runnable}, "costs": costs, "session": session, "out": out,
                 "deadline": deadline, "keys": {}, "digest": defaultdict(list), "forward": defaultdict(list), "develop": defaultdict(list)})
    # 1. digests of the series whose files' stats changed (or never read), one symbol per unit
    t = time.monotonic()
    known = set(getattr(data, "__dict__", {}).get("_series_digests", {}))
    for row, symbols in runnable:
        try:
            for kind, symbol in rr.row_series(row, data, symbols):
                name = f"{kind}|{symbol}"
                stored = (getattr(data, "bars_memo", {}) or {}).get(name)
                if name in known or (stored and stored.get("stats") == rr._source_stats(data, kind, symbol)):
                    continue
                if kind not in _CTX["digest"][symbol]:
                    _CTX["digest"][symbol].append(kind)
        except Exception as exc:  # noqa: BLE001
            plan.failed.setdefault(row["name"], f"{type(exc).__name__}: {exc}")
    for got in run_units("digest", sorted(_CTX["digest"]), workers):
        for name, (digest, memo) in got["digests"].items():
            data.__dict__.setdefault("_series_digests", {})[name] = digest
            if memo is not None:
                data.__dict__.setdefault("bars_memo", {})[name] = memo
    steps["digests"] = time.monotonic() - t
    # keys: cached (development reused) or pending (the symbols whose part is not kept)
    pending: dict[str, list[str]] = {}
    for row, symbols in runnable:
        name = row["name"]
        if name in plan.failed:
            continue
        try:
            _, _, key = rr.row_key(row, data, costs)
        except rr.HoldoutReadError:
            raise
        except Exception as exc:  # noqa: BLE001
            plan.failed[name] = f"{type(exc).__name__}: {exc}"
            continue
        _CTX["keys"][name] = key
        cached = rr._read_json(out / "dev" / f"{name}.json") or {}
        if cached.get("key") != key:
            pending[name] = [s for s in symbols if not rr.part_done(out / "dev" / name, s, key, row)]
    # 2. forward: every runnable rule, one read of each symbol
    t = time.monotonic()
    for row, symbols in runnable:
        if row["name"] not in plan.failed:
            for s in symbols:
                _CTX["forward"][s].append(row["name"])
    data.__dict__["_forward_done"] = _absorb(plan, run_units("forward", _order(_CTX["forward"]), workers), "forward")
    steps["forward"] = time.monotonic() - t
    # 3. schedule the development work over the next nights
    measured = rr._read_json(out / "dev" / COSTS_FILE) or {}
    by_name = {r["name"]: r for r, _ in runnable}
    work = [(n, len(left) * symbol_seconds(by_name[n], measured, cfg), n in live) for n, left in pending.items() if n not in plan.failed]
    tonight_cap = workers * max(0.0, deadline - time.time())
    later_cap = workers * max(0.0, float(cfg["max_minutes"]) - float(cfg["search_minutes"])) * 60
    sched = schedule_nights(work, [tonight_cap] + [later_cap] * (NIGHTS - 1))
    whole0 = set(sched["whole"].get(0, []))
    partly0 = [n for n in (sched["nights"][0] if sched["nights"] else []) if n not in whole0]
    for name, _, _ in work:
        k = sched["first"].get(name)
        if k is None or k > 0:
            plan.waiting[name] = (f"development scheduled for night {k + 1 if k is not None else '?'} of the next {NIGHTS} (T-3634: the "
                                  "heaviest rules spread across nights; its symbols done are kept)")
    # 4. develop tonight's rules: those whole in tonight first (one read a symbol across them), then the one(s) carried over
    t = time.monotonic()
    for wave in ([n for n in pending if n in whole0], [n for n in pending if n in partly0]):
        _CTX["develop"] = defaultdict(list)
        for name in (n for n in wave if n not in plan.failed):
            for s in pending[name]:
                _CTX["develop"][s].append(name)
        _absorb(plan, run_units("develop", _order(_CTX["develop"]), workers), "development")
    steps["development"] = time.monotonic() - t
    _remember_costs(out, measured, plan, by_name, session)
    plan.summary = _summary(sched, work, lines, workers, tonight_cap, later_cap, steps, started, pending, plan)
    return plan


def _order(by_symbol: dict) -> list[str]:
    """The symbols with the most work first (the pool's last units are then the short ones)."""
    return sorted(by_symbol, key=lambda s: (-len(by_symbol[s]), s))


def _remember_costs(out: Path, measured: dict, plan: Plan, rows: dict, session: date) -> None:
    from backtest import research_rules as rr
    rules = dict(measured.get("rules") or {})
    for name, done in plan.developed.items():
        sec = (plan.seconds.get(name) or {}).get("development") or 0.0
        if done and sec > 0 and name not in plan.failed:
            rules[name] = {"symbol_seconds": round(sec / done, 3), "symbols_measured": done, "session": session.isoformat(),
                           "module": str(rows[name]["detector"]).split(":", 1)[0]}
    rr._write_json(out / "dev" / COSTS_FILE, {"rules": rules, "basis": "CPU seconds a symbol of each rule's development, as measured "
                                                                      "on its last night (T-3634)"})


def _summary(sched: dict, work: list, lines: dict, workers: int, tonight_cap: float, later_cap: float, steps: dict, started: float,
             pending: dict, plan: Plan) -> dict:
    left = {n for n, s, _ in work}
    waiting_lines = sum(lines.get(n, 0) for n in left)
    needed = sched["needed"]
    per_rule = {n: plan.minutes(n) for n in sorted(plan.seconds, key=lambda n: -sum(plan.seconds[n].values()))}
    return {"workers": workers, "parallel": bool(_CTX.get("used_pool")), "steps_minutes": {k: round(v / 60, 2) for k, v in steps.items()},
            "minutes_by_rule": per_rule,
            "schedule": {"rules_pending": len(work), "lines_pending": waiting_lines,
                         "cpu_minutes_pending": round(sum(s for _, s, _ in work) / 60, 1),
                         "cpu_minutes_tonight": round(tonight_cap / 60, 1), "cpu_minutes_a_night": round(later_cap / 60, 1),
                         "nights_to_full_coverage": needed, "within_a_week": needed <= NIGHTS,
                         "nights": [len(n) for n in sched["nights"][:max(needed, 1)]],
                         "words": (f"{len(work)} rules ({waiting_lines} lines) still need their development run: about "
                                   f"{math.ceil(sum(s for _, s, _ in work) / 60)} CPU-minutes over {workers} worker(s); projected "
                                   f"{needed} night(s) to score every registered line"
                                   + ("" if needed <= NIGHTS else f", MORE than {NIGHTS}: raise the workers or the budget") + ".")},
            "seconds": round(time.monotonic() - started, 1), "pid": os.getpid()}
