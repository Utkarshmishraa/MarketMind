"""Parallel, incremental backtest compute (T-971). Read-only replay; nothing here approves, sizes or places a trade.

Two things make the nightly ``run --gate`` fast without changing a single number:

1. **Parallel.** The work is split into units, one per F&O underlying (MODELLED at each interval, then REAL_OPTION)
   and one per stock (EQUITY). A process pool computes them, each worker reading only its own symbol's files, and
   the parent merges the results strictly in the serial order (universe order, then the stock list), so trades,
   rejected candidates, NOT_EVALUATED rows, stats.json and the gate cache are the ones a serial run writes. One
   worker = the same code in process (the serial path).

2. **Incremental.** Each MODELLED / EQUITY sub-unit (layer, interval, symbol) keeps its outputs in a store under the
   replay data dir (``data.incremental_dir``) with a *resume point* R and a digest of every input before R. R is the
   latest session such that every output produced before R is final: its horizon ended before R (complete), no
   idea of the simulator is still open across R, and so no busy window or open position carries into R. The next
   night recomputes only sessions >= R when the digest of the current inputs before R is unchanged, and keeps the
   stored outputs before R; otherwise (backfill, rewritten history, lot change, new code or settings) that
   sub-unit is recomputed in full. The store key covers gate_config_version (code + gate settings) plus every other
   setting that enters a trade, so a code or config change recomputes everything (in parallel). REAL_OPTION is
   always recomputed (its option files and catalogue grow every day; it is a few sessions). A missing, corrupt or
   foreign record is a full recompute of that sub-unit, never an error.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import time as clock
from bisect import bisect_left
from datetime import date, datetime, time, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable

import yaml

STORE_SCHEMA = 1
FAR = "9999-12-31"
WORKERS_ENV = "MIA_BACKTEST_WORKERS"


# ── worker count ──────────────────────────────────────────────────────────────────────────────────────────────

def effective_cpus(cgroup_root: Path = Path("/sys/fs/cgroup"), available: int | None = None) -> int:
    """CPUs this process may use: the affinity set, capped by a cgroup v2/v1 CPU quota (a container's ``--cpus``;
    os.cpu_count() alone reports the host's CPUs inside a container)."""
    n = available
    if n is None:
        try:
            n = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            n = os.cpu_count() or 1
    try:
        quota, period = (Path(cgroup_root) / "cpu.max").read_text(encoding="utf-8").split()[:2]
        if quota != "max":
            n = min(n, max(1, math.ceil(int(quota) / int(period))))
    except (OSError, ValueError):
        try:
            quota = int((Path(cgroup_root) / "cpu" / "cpu.cfs_quota_us").read_text(encoding="utf-8"))
            period = int((Path(cgroup_root) / "cpu" / "cpu.cfs_period_us").read_text(encoding="utf-8"))
            if quota > 0 and period > 0:
                n = min(n, max(1, math.ceil(quota / period)))
        except (OSError, ValueError):
            pass
    return max(1, n)


def worker_count(config: dict, now: datetime | None = None, cpus: int | None = None,
                 requested: int | None = None) -> int:
    """Processes for one run: ``requested`` (CLI), else env MIA_BACKTEST_WORKERS, else backtest.yaml
    ``parallel.workers``, else min(parallel.max_workers (4), CPUs - 1). Never more than the CPUs, at least 1, and
    inside market hours (the fetch blackout window, weekdays 08:45-15:45 IST) at most half the CPUs, so a catch-up
    run never starves the live services."""
    from replay_lab.backtest.data import in_blackout
    par = config.get("parallel") or {}
    cpus = cpus or effective_cpus()
    default = max(1, min(int(par.get("max_workers", 4)), cpus - 1))
    env = os.environ.get(WORKERS_ENV, "").strip()
    n = requested or (int(env) if env.isdigit() and int(env) > 0 else 0) or int(par.get("workers") or 0) or default
    n = max(1, min(int(n), cpus))
    if in_blackout(now or datetime.now(timezone.utc), config):
        n = max(1, min(n, cpus // 2))
    return n


# ── store key ─────────────────────────────────────────────────────────────────────────────────────────────────

def store_key(config: dict) -> dict:
    """Version of everything that enters a stored output: gate_config_version (ideas / strategies / costs /
    validation / risk.backtest_gate / backtest engine + gate_cache blocks + implementation files, this module
    included) plus selection.yaml (regime labels), market_rates.yaml and the backtest.yaml keys that choose the
    inputs (caches, index symbols, universe catalogue, stats regime)."""
    from replay_lab.backtest import gate_store
    version = gate_store.gate_config_version()
    digest = sha256(f"marketmind-backtest-store-v{STORE_SCHEMA}\n{version}\n".encode())
    for name in ("selection.yaml", "market_rates.yaml"):
        path = gate_store.CONFIG_DIR / name
        digest.update(name.encode() + b"\n" + (path.read_bytes() if path.is_file() else b"<missing>"))
    data, fetch = config.get("data") or {}, config.get("fetch") or {}
    blocks = {"engine": config.get("engine"), "stats": config.get("stats"), "gate_cache": config.get("gate_cache"),
              "data.existing": data.get("existing"), "data.cache_dir": data.get("cache_dir"),
              "data.storage": data.get("storage"), "fetch.index_symbols": fetch.get("index_symbols"),
              "fetch.total_market_catalogue": fetch.get("total_market_catalogue"),
              "fetch.vix_symbol": fetch.get("vix_symbol")}
    digest.update(json.dumps(blocks, sort_keys=True, default=str).encode())
    return {"gate_config_version": version, "key": digest.hexdigest()[:16]}


# ── store ─────────────────────────────────────────────────────────────────────────────────────────────────────

class UnitStore:
    """Per sub-unit records ``<dir>/v<schema>/<LAYER>_<interval>/<SYMBOL>.json.gz``, each written atomically by the
    worker that computed it. A record of another key (code / settings changed) is ignored, never deleted."""

    def __init__(self, directory: Path, key: dict) -> None:
        self.directory = Path(directory) / f"v{STORE_SCHEMA}"
        self.key = key

    def path(self, layer: str, interval: str, symbol: str) -> Path:
        from replay_lab.backtest import file_name
        return self.directory / f"{layer}_{interval}" / f"{file_name(symbol)}.json.gz"

    def load(self, layer: str, interval: str, symbol: str) -> tuple[dict | None, str]:
        """(record, reason): reason MISSING / CORRUPT / VERSION_CHANGED / OK."""
        path = self.path(layer, interval, symbol)
        if not path.is_file():
            return None, "MISSING"
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                record = json.load(handle)
            if not isinstance(record, dict) or record.get("schema") != STORE_SCHEMA:
                return None, "CORRUPT"
            if record.get("key") != self.key["key"]:
                return None, "VERSION_CHANGED"
            if record.get("unit") != [layer, interval, symbol]:
                return None, "CORRUPT"
            for field in ("trades", "trade_days", "rejected", "rejected_days", "gaps", "spans"):
                if not isinstance(record.get(field), list):
                    return None, "CORRUPT"
            if len(record["trades"]) != len(record["trade_days"]) or \
                    len(record["rejected"]) != len(record["rejected_days"]):
                return None, "CORRUPT"
            return record, "OK"
        except (OSError, ValueError, EOFError, TypeError):
            return None, "CORRUPT"

    def save(self, layer: str, interval: str, symbol: str, record: dict) -> None:
        path = self.path(layer, interval, symbol)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as handle:
            json.dump({"schema": STORE_SCHEMA, "key": self.key["key"],
                       "gate_config_version": self.key["gate_config_version"], "unit": [layer, interval, symbol],
                       **record}, handle, separators=(",", ":"), default=str)
        os.replace(tmp, path)


def store_dir(root: Path, config: dict) -> Path:
    return Path(root) / ((config.get("data") or {}).get("incremental_dir") or "backtest/incremental")


# ── digests and resume points ─────────────────────────────────────────────────────────────────────────────────

def _start(day: date) -> datetime:
    from orchestrator.ideas.series import IST
    return datetime.combine(day, time(0, 0), IST)


def bars_digest(bars, before: date, digest=None):
    """Feed every bar strictly before ``before`` (IST day) into ``digest``."""
    digest = digest or sha256()
    cutoff = _start(before)
    for b in bars:
        if b.ts < cutoff:
            digest.update(repr((b.ts.isoformat(), b.open, b.high, b.low, b.close, b.volume)).encode())
    digest.update(b"|")
    return digest


def inputs_digest(inputs: dict, before: date, extra: Any) -> str:
    digest = sha256(json.dumps(extra, sort_keys=True, default=str).encode() + b"\n")
    bars_digest(inputs.get("series") or [], before, digest)
    bars_digest(inputs.get("daily") or [], before, digest)
    return digest.hexdigest()


def resume_point(sessions: list[date], trades: list[dict], trade_days: list[str],
                 spans: list[tuple[str, str | None]]) -> date | None:
    """The latest session R (at most the last one) such that every output produced before R is final at R: each
    trade's horizon is complete and ends before R, and every simulated idea that entered before R closed before R.
    Each output excludes the interval (its day, its end] for R; R = the latest session outside all of them."""
    if not sessions:
        return None
    blocks: list[tuple[str, str]] = []
    for trade, day in zip(trades, trade_days):
        end = trade.get("horizon_end")
        blocks.append((day, end if trade.get("horizon_complete") and end else FAR))
    for entry, closed in spans:
        blocks.append((entry, closed or FAR))
    blocks.sort()
    starts: list[str] = []
    ends: list[str] = []
    for a, b in blocks:
        if starts and a <= ends[-1]:
            ends[-1] = max(ends[-1], b)
        else:
            starts.append(a)
            ends.append(b)
    for s in reversed(sessions):
        iso = s.isoformat()
        i = bisect_left(starts, iso) - 1          # the merged block with the latest start before s
        if i < 0 or iso > ends[i]:
            return s
    return sessions[0]


def _days(marks: list, n_trades: int, n_rejected: int) -> tuple[list[str], list[str]]:
    trade_days: list[str] = [None] * n_trades   # type: ignore[list-item]
    rejected_days: list[str] = [None] * n_rejected   # type: ignore[list-item]
    for i, (day, t0, r0) in enumerate(marks):
        t1 = marks[i + 1][1] if i + 1 < len(marks) else n_trades
        r1 = marks[i + 1][2] if i + 1 < len(marks) else n_rejected
        trade_days[t0:t1] = [day] * (t1 - t0)
        rejected_days[r0:r1] = [day] * (r1 - r0)
    return trade_days, rejected_days


def _non_decreasing(values: list) -> bool:
    return all(a is not None and b is not None and a <= b for a, b in zip(values, values[1:])) and \
        all(v is not None for v in values)


def _json(row: dict) -> str:
    """Exactly the line ``engine.write_rejected_candidates`` writes."""
    return json.dumps(row, separators=(",", ":"), default=str)


def _normal(trade: dict) -> dict:
    """A trade as it comes back from the store (JSON types), so fresh and stored trades are identical objects."""
    return json.loads(json.dumps(trade, separators=(",", ":"), default=str))


# ── one sub-unit ──────────────────────────────────────────────────────────────────────────────────────────────

def _incremental(store: UnitStore | None, full: bool, layer: str, interval: str, symbol: str,
                 compute: Callable[..., list[dict]], extra: Callable[[date], Any]) -> dict:
    """Run ``compute(rejected, gaps, marks, spans, resume)`` for one sub-unit, resuming from the store when its
    inputs before the stored resume point are unchanged, and write the new record."""
    record, reason = (None, "FULL_REQUESTED") if full else (store.load(layer, interval, symbol) if store
                                                            else (None, "NO_STORE"))
    state: dict = {"since": None, "reason": reason}

    def resume(inputs: dict) -> date | None:
        state["inputs"] = inputs
        if record is None or not record.get("resume_from"):
            state["reason"] = state["reason"] if record is None else "NO_RESUME_POINT"
            return None
        since = date.fromisoformat(record["resume_from"])
        if inputs_digest(inputs, since, extra(since)) != record.get("digest"):
            state["reason"] = "INPUTS_CHANGED"
            return None
        state["since"], state["reason"] = since, "RESUMED"
        return since

    rejected: list[dict] = []
    gaps: list[tuple] = []
    marks: list = []
    spans: list = []
    fresh = [_normal(t) for t in compute(rejected, gaps, marks, spans, resume)]
    fresh_days, fresh_rejected_days = _days(marks, len(fresh), len(rejected))
    fresh_rejected = [_json(r) for r in rejected]
    fresh_gaps = [[g[2], g[3]] for g in gaps]
    since = state["since"]
    if since is not None:
        iso = since.isoformat()
        keep_t = [i for i, d in enumerate(record["trade_days"]) if d < iso]
        keep_r = [i for i, d in enumerate(record["rejected_days"]) if d < iso]
        trades = [record["trades"][i] for i in keep_t] + fresh
        trade_days = [record["trade_days"][i] for i in keep_t] + fresh_days
        rejected_rows = [record["rejected"][i] for i in keep_r] + fresh_rejected
        rejected_days = [record["rejected_days"][i] for i in keep_r] + fresh_rejected_days
        gap_rows = [g for g in record["gaps"] if g[0] < iso] + fresh_gaps
        span_rows = [list(s) for s in record["spans"] if s[0] < iso] + [list(s) for s in spans]
    else:
        trades, trade_days, rejected_rows, rejected_days = fresh, fresh_days, fresh_rejected, fresh_rejected_days
        gap_rows, span_rows = fresh_gaps, [list(s) for s in spans]
    inputs = state.get("inputs")
    sessions = (inputs or {}).get("sessions") or []
    computed = [s for s in sessions if since is None or s >= since]
    point = None
    if inputs is not None and _non_decreasing(trade_days) and _non_decreasing(rejected_days):
        point = resume_point(sessions, trades, trade_days, [tuple(s) for s in span_rows])
    if store is not None:
        store.save(layer, interval, symbol, {
            "resume_from": point.isoformat() if point else None,
            "digest": inputs_digest(inputs, point, extra(point)) if point else None,
            "last_session": sessions[-1].isoformat() if sessions else None,
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "trades": trades, "trade_days": trade_days, "rejected": rejected_rows, "rejected_days": rejected_days,
            "gaps": gap_rows, "spans": span_rows})
    return {"trades": trades, "rejected": rejected_rows,
            "gaps": [(layer, symbol, day, code) for day, code in gap_rows],
            "mode": "INCREMENTAL" if since is not None else "FULL", "reason": state["reason"],
            "sessions": len(sessions), "computed_sessions": len(computed)}


# ── workers ───────────────────────────────────────────────────────────────────────────────────────────────────

_W: dict = {}


def init_worker(config: dict, root: str, store: dict | None, full: bool) -> None:
    """Per process: pin the session schedule, build the Context (params, costs, labelling) once."""
    import market_schedule
    from replay_lab.backtest import engine
    from replay_lab.backtest.data import Cache
    market_schedule.pin()
    cache = Cache(Path(root), config)
    ctx = engine.Context(config, cache)
    stats_cfg = config.get("stats") or {}
    bench = cache.daily(stats_cfg.get("regime_benchmark", "NIFTY 50"))
    _W.clear()
    _W.update(config=config, ctx=ctx, regime=engine.regime_labeller(ctx), bench=bench, full=full,
              store=UnitStore(Path(store["dir"]), store["key"]) if store else None, bench_digests={})


def _bench_digest(before: date) -> str:
    memo = _W["bench_digests"]
    if before not in memo:
        memo[before] = bars_digest(_W["bench"], before).hexdigest()
    return memo[before]


def _modelled(underlying: str, interval: str) -> dict:
    from replay_lab.backtest import MODELLED, engine
    ctx, regime = _W["ctx"], _W["regime"]
    catalogue = ctx.cache.contracts().get(underlying, [])
    lot = catalogue[0].lot_size if catalogue else None

    def compute(rejected, gaps, marks, spans, resume):
        return engine.modelled_trades(ctx, underlying, interval, regime, rejected, resume=resume, marks=marks)

    return _incremental(_W["store"], _W["full"], MODELLED, interval, underlying, compute,
                        lambda before: {"lot": lot, "bench": _bench_digest(before)})


def _equity(symbol: str) -> dict:
    from replay_lab.backtest import engine
    from replay_lab.backtest.data import snapshot_entries
    ctx, regime, config = _W["ctx"], _W["regime"], _W["config"]
    rel = (config.get("fetch") or {}).get("total_market_catalogue")
    interval = f"{int(ctx.equity.get('bar_minutes', 15))}minute"

    def universe(before: date) -> list:
        if not rel:
            return []
        path = Path(ctx.cache.root) / rel
        cutoff = _start(before)
        out = []
        for fetched_at, name, p in snapshot_entries(path.parent, path.stem):
            if fetched_at < cutoff:
                try:
                    size = p.stat().st_size
                except OSError:
                    size = None
                out.append([name, fetched_at.isoformat(), size])
        return sorted(out)

    def compute(rejected, gaps, marks, spans, resume):
        return engine.equity_trades(ctx, symbol, regime, rejected, gaps, resume=resume, marks=marks, spans=spans)

    return _incremental(_W["store"], _W["full"], engine.EQUITY, interval, symbol, compute,
                        lambda before: {"universe": universe(before), "bench": _bench_digest(before)})


def _real_option(underlying: str) -> dict:
    from replay_lab.backtest import REAL_OPTION, engine
    rejected: list[dict] = []
    gaps: list[tuple] = []
    trades = engine.real_option_trades(_W["ctx"], underlying, _W["regime"], rejected, gaps)
    return {"trades": [_normal(t) for t in trades], "rejected": [_json(r) for r in rejected], "gaps": list(gaps),
            "mode": "FULL", "reason": "ALWAYS_FULL", "sessions": None, "computed_sessions": None,
            "layer": REAL_OPTION}


def run_unit(task: tuple) -> dict:
    """One unit: ("FO", underlying, intervals, layers) or ("EQ", symbol). Outputs in the serial order."""
    from replay_lab.backtest import MODELLED, REAL_OPTION
    started = clock.monotonic()
    parts = []
    if task[0] == "FO":
        _, underlying, intervals, layers = task
        if MODELLED in layers:
            parts += [_modelled(underlying, interval) for interval in intervals]
        if REAL_OPTION in layers:
            parts.append(_real_option(underlying))
    else:
        parts.append(_equity(task[1]))
    return {"task": task, "trades": [t for p in parts for t in p["trades"]],
            "rejected": [r for p in parts for r in p["rejected"]], "gaps": [g for p in parts for g in p["gaps"]],
            "parts": [{k: p.get(k) for k in ("mode", "reason", "sessions", "computed_sessions")} for p in parts],
            "seconds": round(clock.monotonic() - started, 3), "pid": os.getpid()}


# ── driver ────────────────────────────────────────────────────────────────────────────────────────────────────

def _pool_context():
    """fork where it is safe (Linux, no other thread in this process: nothing re-imports the caller's main module and
    the workers start instantly); forkserver when threads exist; spawn elsewhere (Windows)."""
    import multiprocessing
    import threading
    methods = multiprocessing.get_all_start_methods()
    if "fork" in methods and threading.active_count() == 1:
        return multiprocessing.get_context("fork")
    return multiprocessing.get_context("forkserver" if "forkserver" in methods else "spawn")


def compute_units(config: dict, root: Path, tasks: list[tuple], workers: int, store: dict | None, full: bool,
                  on_result: Callable[[int, dict], None]) -> None:
    """Compute ``tasks`` and hand each result to ``on_result`` strictly in task order (deterministic merge)."""
    par = config.get("parallel") or {}
    if workers <= 1 or len(tasks) <= 1:
        import market_schedule
        init_worker(config, str(root), store, full)
        try:
            for i, task in enumerate(tasks):
                on_result(i, run_unit(task))
        finally:
            market_schedule.unpin()
            _W.clear()
        return
    mp = _pool_context()
    if hasattr(mp, "set_forkserver_preload"):
        try:
            mp.set_forkserver_preload(["replay_lab.backtest.engine", "replay_lab.backtest.incremental"])
        except (ValueError, RuntimeError):
            pass
    with mp.Pool(workers, initializer=init_worker, initargs=(config, str(root), store, full),
                 maxtasksperchild=int(par.get("max_tasks_per_worker", 200))) as pool:
        for i, result in enumerate(pool.imap(run_unit, tasks, chunksize=1)):
            on_result(i, result)
