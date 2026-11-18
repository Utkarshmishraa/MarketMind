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
   sub-unit is recomputed in full. The store key covers the code and every setting that enters a trade, in parts
   (T-3481, ``store_key`` / ``unit_key``): a change to the shared part recomputes everything (in parallel), a change
   to one family's own rule code or config sections only the sub-units that replay that family. REAL_OPTION is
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


# T-3255 (8 Nov 2026, the owner's in-session rebuild: 8 and 12 workers read 9.3-9.4 GB of the 10 GB jobs cap; "workers
# peak ~1.5 GB each on 10-year data"): the pool is also sized from the container's memory limit. Defaults when
# backtest.yaml parallel.worker_memory_mb / parallel.memory_headroom_mb are not set (UNCALIBRATED, from that log).
WORKER_MEMORY_MB = 1536
MEMORY_HEADROOM_MB = 1024   # the parent's merge and the rejected-candidate stream


def container_memory_limit_mb() -> float | None:
    """This container's memory limit in MB (cgroup v2, else v1), or None when unlimited or unreadable."""
    from backtest.core.stale_check import cgroup_memory_mb
    mem = cgroup_memory_mb()
    return None if mem is None else mem[1]


def worker_memory_mb(config: dict, measured_mb: float | None = None) -> float:
    """MB one worker is counted at: parallel.worker_memory_mb, or the measured peak of this run's workers when that is
    higher (T-4059: 17 Nov workers held 0.96-1.04 GB each against the 768 MB setting)."""
    par = config.get("parallel") or {}
    per = float(par.get("worker_memory_mb") or WORKER_MEMORY_MB)
    return max(per, float(measured_mb or 0.0))


def memory_worker_cap(config: dict, limit_mb: float | None, measured_mb: float | None = None) -> int | None:
    """Workers that fit ``limit_mb``: (limit - parallel.memory_headroom_mb) / worker_memory_mb (the setting, or the
    measured per-worker peak when higher), at least 1; None when there is no limit."""
    if not limit_mb or limit_mb <= 0:
        return None
    par = config.get("parallel") or {}
    headroom = par.get("memory_headroom_mb")
    headroom = float(MEMORY_HEADROOM_MB if headroom is None else headroom)
    return max(1, int((limit_mb - headroom) // worker_memory_mb(config, measured_mb)))


_READ = object()


def worker_count(config: dict, now: datetime | None = None, cpus: int | None = None,
                 requested: int | None = None, memory_limit_mb: Any = _READ) -> int:
    """Processes for one run: ``requested`` (CLI), else env MIA_BACKTEST_WORKERS, else backtest.yaml
    ``parallel.workers``, else min(parallel.max_workers, CPUs - 1). Never more than the CPUs, never more than the
    container's memory limit holds (T-3255, memory_worker_cap; a request is capped too), at least 1, and inside market
    hours (the fetch blackout window, weekdays 08:45-15:45 IST) at most half the CPUs, so a catch-up run never starves
    the live services. ``memory_limit_mb``: the limit in MB, None = no limit; default reads this container's cgroup."""
    from backtest.core.data import in_blackout
    par = config.get("parallel") or {}
    cpus = cpus or effective_cpus()
    default = max(1, min(int(par.get("max_workers", 4)), cpus - 1))
    env = os.environ.get(WORKERS_ENV, "").strip()
    n = requested or (int(env) if env.isdigit() and int(env) > 0 else 0) or int(par.get("workers") or 0) or default
    n = max(1, min(int(n), cpus))
    cap = memory_worker_cap(config, container_memory_limit_mb() if memory_limit_mb is _READ else memory_limit_mb)
    if cap is not None:
        n = min(n, cap)
    if in_blackout(now or datetime.now(timezone.utc), config):
        n = max(1, min(n, cpus // 2))
    return n


# ── store key ─────────────────────────────────────────────────────────────────────────────────────────────────

def store_key(config: dict) -> dict:
    """Version of everything that enters a stored output, in parts (T-3481). ``shared``: the shared part of the
    backtest inputs (gate_store.part_digests of gate_store.run_inputs: engine, data, stats, this module, the shared
    contracts, every setting no family owns) plus selection.yaml (regime labels), market_rates.yaml and the
    backtest.yaml keys that choose the inputs (caches, index symbols, universe catalogue, stats regime; the engine
    block without the families' own selection). ``parts``: each family part's own rule code and config sections
    (gate_store.FAMILY_PARTS). A sub-unit's record is keyed by ``unit_key`` (the shared part plus the parts whose
    families its layer and symbol replay), so a change to one family's rule recomputes only that family's sub-units.
    ``key`` covers every part (the run checkpoint)."""
    from backtest.core import gate_store
    version = gate_store.gate_config_version()
    parts = gate_store.part_digests(gate_store.run_inputs())
    digest = sha256(f"marketmind-backtest-store-v{STORE_SCHEMA}\n{parts['shared']}\n".encode())
    for name in ("selection.yaml", "market_rates.yaml"):
        path = gate_store.CONFIG_DIR / name
        digest.update(name.encode() + b"\n" + (path.read_bytes() if path.is_file() else b"<missing>"))
    owned = {f for spec in gate_store.FAMILY_PARTS.values() for f in spec["families"]}
    engine = config.get("engine")
    if isinstance(engine, dict):   # each family's own selection is in its part
        engine = {**engine, "families": [f for f in (engine.get("families") or ()) if f not in owned]}
    data, fetch = config.get("data") or {}, config.get("fetch") or {}
    blocks = {"engine": engine, "stats": config.get("stats"), "gate_cache": config.get("gate_cache"),
              "data.existing": data.get("existing"), "data.cache_dir": data.get("cache_dir"),
              "data.storage": data.get("storage"), "fetch.index_symbols": fetch.get("index_symbols"),
              "fetch.total_market_catalogue": fetch.get("total_market_catalogue"),
              "fetch.vix_symbol": fetch.get("vix_symbol")}
    digest.update(json.dumps(blocks, sort_keys=True, default=str).encode())
    shared = digest.hexdigest()[:16]
    selected = set((config.get("engine") or {}).get("families") or ())   # the run's own selection, per part
    own = {p: sha256(json.dumps([h, sorted(selected & set(gate_store.FAMILY_PARTS[p]["families"]))]).encode())
           .hexdigest()[:16] for p, h in parts["parts"].items()}
    whole = sha256(json.dumps([shared, own], sort_keys=True).encode()).hexdigest()[:16]
    return {"gate_config_version": version, "key": whole, "shared": shared, "parts": own,
            "part_layers": {p: list(spec["layers"]) for p, spec in gate_store.FAMILY_PARTS.items()},
            "part_symbols": gate_store.part_symbols()}


def unit_parts(key: dict, layer: str, symbol: str) -> list[str]:
    """The family parts one sub-unit replays: those whose layers include ``layer`` and, when a part names its
    symbols, whose symbols include ``symbol``."""
    return sorted(p for p, layers in key["part_layers"].items()
                  if layer in layers and (key["part_symbols"].get(p) is None or symbol in key["part_symbols"][p]))


def unit_key(key: dict, layer: str, symbol: str) -> str:
    """The store key of one sub-unit: the shared part plus its own family parts (unit_parts)."""
    raw = json.dumps([key["shared"], [[p, key["parts"][p]] for p in unit_parts(key, layer, symbol)]],
                     separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()[:16]


# ── store ─────────────────────────────────────────────────────────────────────────────────────────────────────

class UnitStore:
    """Per sub-unit records ``<dir>/v<schema>/<LAYER>_<interval>/<SYMBOL>.json.gz``, each written atomically by the
    worker that computed it. A record of another key (the code or settings of the shared part or of one of its own
    family parts changed, unit_key) is ignored, never deleted."""

    def __init__(self, directory: Path, key: dict) -> None:
        self.directory = Path(directory) / f"v{STORE_SCHEMA}"
        self.key = key

    def path(self, layer: str, interval: str, symbol: str) -> Path:
        from backtest.core import file_name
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
            if record.get("key") != unit_key(self.key, layer, symbol):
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
            json.dump({"schema": STORE_SCHEMA, "key": unit_key(self.key, layer, symbol),
                       "gate_config_version": self.key["gate_config_version"], "unit": [layer, interval, symbol],
                       **record}, handle, separators=(",", ":"), default=str)
        os.replace(tmp, path)


def store_dir(root: Path, config: dict) -> Path:
    return Path(root) / ((config.get("data") or {}).get("incremental_dir") or "backtest/incremental")


# ── digests and resume points ─────────────────────────────────────────────────────────────────────────────────

def _start(day: date) -> datetime:
    from shared.session import IST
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
    import shared.session
    from backtest.core import engine
    from backtest.core.data import Cache
    shared.session.pin()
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
    from backtest.core import MODELLED, engine
    ctx, regime = _W["ctx"], _W["regime"]
    catalogue = ctx.cache.contracts().get(underlying, [])
    lot = catalogue[0].lot_size if catalogue else None
    # T-3127 / T-3607: every stock is scaled by the dated NSE lots of its contracts, so a revised lot recomputes it
    lots = engine.model_lots(ctx.model)
    dated = lots.inputs(underlying) if lots is not None else None

    def compute(rejected, gaps, marks, spans, resume):
        return engine.modelled_trades(ctx, underlying, interval, regime, rejected, resume=resume, marks=marks,
                                      not_evaluated=gaps)

    return _incremental(_W["store"], _W["full"], MODELLED, interval, underlying, compute,
                        lambda before: {"lot": lot, "bench": _bench_digest(before),
                                        **({"dated_lots": dated} if dated is not None else {})})


def _equity(symbol: str) -> dict:
    from backtest.core import engine
    from backtest.core import fo_eligibility
    from backtest.core.data import liquidity_universe, snapshot_entries, stored_universe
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

    # T-1582, T-2756: a universe enters as what this stock read from it before the resume point, not as the whole file:
    # one night's new session inside a universe's window changed the file's digest and recomputed every stock in full
    universes = (liquidity_universe(ctx.cache.root, config), stored_universe(ctx.cache.root, config))
    if fo_eligibility.selected(config):   # T-4128: what this stock read from the fo_eod universe enters the same way
        universes += (fo_eligibility.universe(ctx.cache.root, config),)
    return _incremental(_W["store"], _W["full"], engine.EQUITY, interval, symbol, compute,
                        lambda before: {"universe": universe(before),
                                        "liquidity": [u.as_of(symbol, before) if u is not None else None for u in universes],
                                        "bench": _bench_digest(before)})


def _real_option(underlying: str) -> dict:
    from backtest.core import REAL_OPTION, engine
    rejected: list[dict] = []
    gaps: list[tuple] = []
    trades = engine.real_option_trades(_W["ctx"], underlying, _W["regime"], rejected, gaps)
    return {"trades": [_normal(t) for t in trades], "rejected": [_json(r) for r in rejected], "gaps": list(gaps),
            "mode": "FULL", "reason": "ALWAYS_FULL", "sessions": None, "computed_sessions": None,
            "layer": REAL_OPTION}


def _release_unit_memos() -> None:
    """T-3480: drop what one unit memoised for its own symbol, so a worker does not grow with every symbol it computes:
    the daily (low, high) bands of the unit's symbol (Cache._bands) and NIFTY 50's whole intraday series that the
    BANKNIFTY trial reads (engine._nifty_session; ~1 M minute bars). Both are rebuilt when a later unit needs them."""
    ctx = _W.get("ctx")
    if ctx is None:
        return
    ctx.__dict__.pop("trial_nifty_memo", None)
    bands = getattr(ctx.cache, "_bands", None)
    if bands is not None:
        bands.clear()


def run_unit(task: tuple) -> dict:
    """One unit: ("FO", underlying, intervals, layers) or ("EQ", symbol). Outputs in the serial order."""
    from backtest.core import MODELLED, REAL_OPTION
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
    _release_unit_memos()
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


# ── run checkpoint (T-1549) ───────────────────────────────────────────────────────────────────────────────────

# T-1549 (23 Oct: three jobs restarts in one evening each restarted `stale_check --rebuild` at symbol 1, ~70 min for
# 219 symbols): the store above keeps each sub-unit's trades, but a restarted run still re-read every symbol's history,
# recomputed every REAL_OPTION unit (always full) and the sessions after each resume point, about a third of a full
# build. A run now also keeps every finished unit's whole result in a checkpoint keyed by the run key below; a restart
# with the same key merges those results unchanged and computes only the units it has not finished. The key covers
# the store key (gate_config_version = code + settings), the exact task list (symbols, intervals, layers, order), the
# full flag and a fingerprint of every input file (path, size, mtime) under the folders the replay reads, so any new
# code, setting or data (a fetch, a backfill) starts a fresh checkpoint. Deleted when the run's units are all merged.
# T-3566 (14 Nov 2026: a rebuild stopped after 20 of 224 symbols restarted from symbol 1 with the same version, and the
# log could not say why): in-flight temp files of a concurrent atomic write are not inputs, and each checkpoint keeps
# its key parts (store key, unit list, full flag, input manifest), so a restart that cannot reuse it names the part
# and the input files that changed (engine progress line + summary ``checkpoint_reset``).
CHECKPOINT_DIR = "run-checkpoint"
KINDS = ("day", "5minute", "minute", "options_minute")


def input_dirs(root: Path, config: dict) -> list[Path]:
    """Every folder under the data root the replay reads its inputs from: the backtest's own candle cache (each kind),
    the existing replay caches named in data.existing, the catalogue folder, and the folders of the universe and
    sector catalogues."""
    root = Path(root)
    data, fetch = config.get("data") or {}, config.get("fetch") or {}
    own = root / data.get("cache_dir", "backtest")
    dirs = {own / kind for kind in KINDS} | {root / "catalogue"}
    for patterns in (data.get("existing") or {}).values():
        for pattern in patterns or []:
            first = Path(str(pattern)).parts[0]
            if "{" not in first:
                dirs.add(root / first)
    gate = ((config.get("gate_cache") or {}).get("peer") or {})
    for rel in (fetch.get("total_market_catalogue"), gate.get("sector_catalogue")):
        if rel:
            dirs.add((root / rel).parent)
    return sorted(dirs)


def in_flight(name: str) -> bool:
    """T-3566: a temp file of an atomic write in progress (``x.json.tmp``, ``x.json.gz.<pid>.tmp``): never read by the
    replay (it reads only the file the rename publishes), so it is not an input."""
    return name.endswith(".tmp")


def input_manifest(root: Path, config: dict) -> list[str]:
    """One line per folder (``D <folder>``) and per input file (relative path, size, mtime_ns) under ``input_dirs``,
    sorted inside each folder (a missing folder counts too); in-flight temp files are left out (T-3566)."""
    root = Path(root)
    lines = []
    for folder in input_dirs(root, config):
        lines.append(f"D {folder.relative_to(root).as_posix() if folder.is_relative_to(root) else folder}")
        entries = []
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames.sort()
            for name in filenames:
                if in_flight(name):
                    continue
                path = Path(dirpath) / name
                try:
                    st = path.stat()
                except OSError:
                    continue
                entries.append(f"{path.relative_to(root).as_posix()}\t{st.st_size}\t{st.st_mtime_ns}")
        lines += sorted(entries)
    return lines


def manifest_fingerprint(lines: list[str]) -> str:
    digest = sha256(b"marketmind-backtest-inputs-v1\n")
    for line in lines:
        digest.update(line.encode() + b"\n")
    return digest.hexdigest()


def data_fingerprint(root: Path, config: dict) -> str:
    """sha256 of (relative path, size, mtime_ns) of every input file under ``input_dirs`` (``input_manifest``)."""
    return manifest_fingerprint(input_manifest(root, config))


def manifest_changes(old: list[str], new: list[str], limit: int = 10) -> list[str]:
    """T-3566: the input files that differ between two manifests, in words (at most ``limit``, then a count)."""
    def table(lines):
        return {line.split("\t", 1)[0]: line for line in lines if not line.startswith("D ")}
    before, after = table(old), table(new)
    rows = ([f"new {p}" for p in sorted(after.keys() - before.keys())]
            + [f"gone {p}" for p in sorted(before.keys() - after.keys())]
            + [f"changed {p}" for p in sorted(p for p in before.keys() & after.keys() if before[p] != after[p])])
    return rows[:limit] + ([f"... and {len(rows) - limit} more"] if len(rows) > limit else [])


class RunCheckpoint:
    """Finished unit results of one run key: ``<incremental_dir>/run-checkpoint/<key>/<index>.json.gz``, each written
    atomically by the parent as the result arrives. A record whose task differs, or that cannot be read, is computed
    again (never an error). Checkpoints of any other key are deleted when a run starts (one run at a time per data
    root: cli.single_run_lock)."""

    PARTS = "key-parts.gz"   # T-3566: what the key was made of, so a restart can say why it did not match

    def __init__(self, directory: Path, key: str, parts: dict | None = None) -> None:
        self.base = Path(directory) / CHECKPOINT_DIR
        self.key = key
        self.directory = self.base / key
        self.parts = parts
        self.reset_reason: str | None = None

    @classmethod
    def for_run(cls, root: Path, config: dict, store_key: dict, tasks: list[tuple], full: bool) -> "RunCheckpoint":
        manifest = input_manifest(root, config)
        payload = {"store": store_key.get("key"), "tasks": [list(t) for t in tasks], "full": bool(full),
                   "inputs": manifest_fingerprint(manifest)}
        key = sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:20]
        parts = {"store": payload["store"], "full": payload["full"], "inputs": payload["inputs"],
                 "tasks": sha256(json.dumps(payload["tasks"], default=str).encode()).hexdigest()[:20],
                 "units": len(tasks), "manifest": manifest}
        return cls(store_dir(root, config), key, parts)

    def _write_parts(self) -> None:
        if self.parts is None or (self.directory / self.PARTS).is_file():
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f"{self.PARTS}.{os.getpid()}.tmp"
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=1) as handle:
            json.dump(self.parts, handle, separators=(",", ":"))
        os.replace(tmp, self.directory / self.PARTS)

    def why_not(self, other: Path) -> str:
        """T-3566: why an earlier run's checkpoint ``other`` does not match this run, in words."""
        try:
            with gzip.open(other / self.PARTS, "rt", encoding="utf-8") as handle:
                old = json.load(handle)
        except (OSError, ValueError, EOFError):
            return "its key parts were not recorded (a checkpoint from before T-3566)"
        new = self.parts or {}
        why = []
        if old.get("store") != new.get("store"):
            why.append("code or settings changed (store key)")
        if old.get("tasks") != new.get("tasks"):
            why.append(f"the unit list changed ({old.get('units')} -> {new.get('units')} units)")
        if old.get("full") != new.get("full"):
            why.append("the full flag changed")
        if old.get("inputs") != new.get("inputs"):
            changes = manifest_changes(old.get("manifest") or [], new.get("manifest") or [])
            why.append("input files changed: " + ("; ".join(changes) or "folders changed"))
        return ", ".join(why) or "unknown"

    def path(self, index: int) -> Path:
        return self.directory / f"{index:05d}.json.gz"

    def prune_others(self) -> None:
        """Delete every other key's checkpoint; one that held finished units leaves ``reset_reason`` (T-3566)."""
        import shutil
        if self.base.is_dir():
            for child in sorted(self.base.iterdir()):
                if child.name != self.key:
                    held = sum(1 for _ in child.glob("*.json.gz")) if child.is_dir() else 0
                    if held and self.reset_reason is None:
                        self.reset_reason = f"{held} finished unit(s) not reused: {self.why_not(child)}"
                    shutil.rmtree(child, ignore_errors=True)
        self._write_parts()

    def load(self, index: int, task: tuple) -> dict | None:
        path = self.path(index)
        if not path.is_file():
            return None
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError, EOFError):
            return None
        result = record.get("result") if isinstance(record, dict) else None
        if record.get("key") != self.key or record.get("task") != json.loads(json.dumps(list(task))) \
                or not isinstance(result, dict):
            return None
        return {**result, "task": task}

    def save(self, index: int, result: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path(index)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=1) as handle:
            json.dump({"key": self.key, "task": list(result["task"]),
                       "result": {k: v for k, v in result.items() if k != "task"}}, handle,
                      separators=(",", ":"), default=str)
        os.replace(tmp, path)

    def clear(self) -> None:
        import shutil
        shutil.rmtree(self.directory, ignore_errors=True)


def compute_units(config: dict, root: Path, tasks: list[tuple], workers: int, store: dict | None, full: bool,
                  on_result: Callable[[int, dict], None], checkpoint: RunCheckpoint | None = None,
                  progress: Callable[[str], None] | None = None) -> None:
    """Compute ``tasks`` and hand each result to ``on_result`` strictly in task order (deterministic merge). With a
    ``checkpoint`` (T-1549), units it holds are merged from it unchanged and every newly computed unit is saved to it.
    An earlier run's checkpoint that does not match is deleted and ``progress`` says why (T-3566)."""
    done: dict[int, dict] = {}
    if checkpoint is not None:
        checkpoint.prune_others()
        if checkpoint.reset_reason and progress:
            progress(f"run checkpoint of the stopped run: {checkpoint.reset_reason}")
        for i, task in enumerate(tasks):
            hit = checkpoint.load(i, task)
            if hit is not None:
                done[i] = {**hit, "from_checkpoint": True}
    todo = [i for i in range(len(tasks)) if i not in done]

    def emit_until(limit: int, state: list[int]) -> None:
        while state[0] < limit:
            on_result(state[0], done.pop(state[0]))
            state[0] += 1

    state = [0]

    def computed(i: int, result: dict) -> None:
        emit_until(i, state)
        if checkpoint is not None:
            checkpoint.save(i, result)
        on_result(i, result)
        state[0] = i + 1

    if todo:
        _compute(config, root, [(i, tasks[i]) for i in todo], workers, store, full, computed, say=progress)
    emit_until(len(tasks), state)


def _compute(config: dict, root: Path, indexed: list[tuple[int, tuple]], workers: int, store: dict | None, full: bool,
             on_result: Callable[[int, dict], None], say: Callable[[str], None] | None = None) -> None:
    tasks = [task for _, task in indexed]
    if workers <= 1 or len(tasks) <= 1:
        import shared.session
        init_worker(config, str(root), store, full)
        try:
            for (i, _), task in zip(indexed, tasks):
                on_result(i, run_unit(task))
        finally:
            shared.session.unpin()
            _W.clear()
        return
    _PoolRun(config, root, indexed, workers, store, full, on_result,
             say or (lambda line: print(line, flush=True))).run()


# ── a pool that survives a killed worker (T-4059) ─────────────────────────────────────────────────────────────

# 17 Nov 2026 evening: `run_wait --session 2026-11-17 --gate` started 12 workers of about 1 GB each in the jobs container
# that the watchdog had clamped to 8.5 GB of the 12 GB VM; the kernel killed one worker for memory (OOMKilled true),
# multiprocessing.Pool started a replacement, the unit the dead worker held never returned, and the run sat at
# `equity 329/758` until its 2-hour timeout. Now (1) every pool re-reads the container's memory limit when it starts and
# every MEMORY_CHECK_SECONDS while it runs, counts a worker at the setting or at the measured peak of its workers
# (proportional set size, shared pages split), and never runs more workers than the limit holds: a lower limit or a
# heavier worker lets the running units finish and goes on with fewer workers; (2) a worker that exits with an error or a
# signal is seen at the next poll: the pool stops, one plain line says which step lost how many workers, the units it
# had not returned go again on a new pool with fewer workers (finished units are kept: they are merged in task order
# and saved to the run checkpoint as before), at most MAX_POOL_RESTARTS times; no unit finishing for STALL_MINUTES stops
# the run with a plain failure. Every wait is bounded (POOL_POLL_SECONDS). Results are the ones of an uninterrupted run:
# a unit's result does not depend on the worker or the pool that computed it. Values UNCALIBRATED (T-4059).
POOL_POLL_SECONDS = 5.0
MEMORY_CHECK_SECONDS = 30.0
STALL_MINUTES = 30.0
MAX_POOL_RESTARTS = 3
QUEUE_PER_WORKER = 2   # units handed to the pool ahead per worker (a finished worker never waits for the parent)


GROW_LIMIT_FACTOR = 1.2   # the limit must grow this much over the one the pool was sized for before it grows too
GROW_MIN_EXTRA = 2        # and the pool grows only for at least this many more workers (a restart costs the running units)


class WorkerPoolFailed(RuntimeError):
    """The pool could not finish: workers were lost more often than MAX_POOL_RESTARTS, or nothing finished in time."""


def worker_peak_mb(pid: int) -> float | None:
    """MB one worker holds: its proportional set size (shared pages split between the processes sharing them; Linux
    smaps_rollup), else its resident size; None when it cannot be read (the process ended, not Linux)."""
    for name, key in (("smaps_rollup", "Pss:"), ("status", "VmRSS:")):
        try:
            for line in Path(f"/proc/{pid}/{name}").read_text(encoding="utf-8").splitlines():
                if line.startswith(key):
                    return int(line.split()[1]) / 1024
        except (OSError, ValueError, IndexError):
            continue
    return None


def _start_pool(mp, workers: int, config: dict, root: Path, store: dict | None, full: bool):
    """A multiprocessing Pool of ``workers`` started with the stop signals blocked (T-3437: its helper threads inherit
    the block); (pool, the mask to put back inside the pool's ``with``, the pool's retire flag). The flag set to 1
    before the parent terminates a pool on purpose (a lost worker, a stall) tells its workers that the SIGTERM of
    ``terminate()`` is not a stop of the run, so they do not pass it on to the parent (T-3255's handler)."""
    par = config.get("parallel") or {}
    retire = mp.Value("b", 0, lock=False)
    held = block_stop_signals()
    try:
        pool = mp.Pool(workers, initializer=_init_pool_worker,
                       initargs=(os.getpid(), config, str(root), store, full, retire),
                       maxtasksperchild=int(par.get("max_tasks_per_worker", 200)))
    except BaseException:
        restore_signal_mask(held)
        raise
    return pool, held, retire


def _gb(mb: float) -> str:
    return f"{mb / 1024:.1f} GB"


def _step(task: tuple) -> str:
    return f"F&O {task[1]}" if task[0] == "FO" else f"equity {task[1]}"


class _PoolRun:
    """Runs the units on one pool after another until all are merged (see the block above)."""

    def __init__(self, config: dict, root: Path, indexed: list[tuple[int, tuple]], workers: int, store: dict | None,
                 full: bool, on_result: Callable[[int, dict], None], say: Callable[[str], None]) -> None:
        par = config.get("parallel") or {}
        self.config, self.root, self.store, self.full, self.on_result, self.say = config, root, store, full, on_result, say
        self.indexed = indexed
        self.asked = max(1, min(int(workers), len(indexed)))
        self.poll = float(par.get("pool_poll_seconds") or POOL_POLL_SECONDS)
        self.memory_every = float(par.get("memory_check_seconds") or MEMORY_CHECK_SECONDS)
        self.stall = float(par.get("stall_minutes") or STALL_MINUTES) * 60
        restarts = par.get("max_pool_restarts")
        self.max_restarts = int(MAX_POOL_RESTARTS if restarts is None else restarts)
        self.buffered: dict[int, dict] = {}   # position -> result, until every earlier position is merged
        self.finished: set[int] = set()
        self.next_out = 0
        self.measured = 0.0                   # the peak MB of one worker seen in this run
        self.start_limit: float | None = None

    # memory --------------------------------------------------------------------------------------------------------
    def fit(self, n: int) -> tuple[int, float | None]:
        """(workers of ``n`` the container's memory limit holds now, the limit in MB or None)."""
        limit = container_memory_limit_mb()
        cap = memory_worker_cap(self.config, limit, self.measured)
        return (n if cap is None else max(1, min(n, cap))), limit

    def sized_line(self, n: int, asked: int, limit: float | None, why: str = "the memory limit holds no more") -> str:
        per = worker_memory_mb(self.config, self.measured)
        line = (f"backtest pool: {n} worker{'s' if n != 1 else ''}, about {per:.0f} MB a worker, "
                + (f"memory limit {_gb(limit)}" if limit else "no memory limit"))
        return line + (f" (was {asked}: {why})" if n < asked else "")

    def measure(self, pool) -> None:
        for proc in list(getattr(pool, "_pool", None) or []):
            mb = worker_peak_mb(proc.pid) if proc.pid else None
            if mb is not None and mb > self.measured:
                self.measured = mb

    # merge -----------------------------------------------------------------------------------------------------------
    def emit(self) -> None:
        while self.next_out in self.buffered:
            i = self.indexed[self.next_out][0]
            self.on_result(i, self.buffered.pop(self.next_out))
            self.next_out += 1

    # driver ----------------------------------------------------------------------------------------------------------
    def run(self) -> None:
        n, limit = self.fit(self.asked)
        self.start_limit = limit   # a limit that GROWS later (the watchdog's heavy profile) lets the pool grow too
        self.say(self.sized_line(n, self.asked, limit))
        restarts = 0
        mp = _pool_context()
        if hasattr(mp, "set_forkserver_preload"):
            try:
                mp.set_forkserver_preload(["backtest.core.engine", "backtest.core.incremental"])
            except (ValueError, RuntimeError):
                pass
        with stop_on_term():
            while len(self.finished) < len(self.indexed) and restarts <= self.max_restarts:
                todo = [p for p in range(len(self.indexed)) if p not in self.finished]
                ending = self.one_pool(mp, n, todo)
                if ending is None:
                    break
                kind, value, line = ending
                if kind == "lost":
                    restarts += 1
                    if restarts > self.max_restarts:
                        raise WorkerPoolFailed(f"{line}; workers were lost {restarts} times in this run, so it stops "
                                               f"now instead of waiting (the units merged so far are kept in the run checkpoint)")
                    n, limit = self.fit(max(1, n - max(1, value)))
                    self.say(f"{line}; the {len(self.indexed) - len(self.finished)} units left go on with "
                             f"{n} worker{'s' if n != 1 else ''}")
                else:   # "shrink": the limit or the measured worker memory holds fewer workers now
                    n = value
                    self.say(line)
        self.emit()

    def one_pool(self, mp, n: int, todo: list[int]):
        """Run ``todo`` on a pool of ``n`` workers. None = all finished; else (kind, value, plain line)."""
        pool, held, retire = _start_pool(mp, n, self.config, self.root, self.store, self.full)
        queue = list(reversed(todo))
        inflight: dict[int, Any] = {}
        seen: dict[int, Any] = {}
        now = clock.monotonic()
        last_progress, next_check = now, now + self.memory_every
        draining: tuple[int, str] | None = None
        ending = None
        with pool:
            restore_signal_mask(held)   # a signal held during the start arrives here, inside the with (terminate runs)
            for proc in list(getattr(pool, "_pool", None) or []):
                seen.setdefault(proc.pid, proc)
            while (queue or inflight) and ending is None:
                while queue and draining is None and len(inflight) < QUEUE_PER_WORKER * n:
                    pos = queue.pop()
                    inflight[pos] = pool.apply_async(run_unit, (self.indexed[pos][1],))
                if inflight:
                    inflight[min(inflight)].wait(self.poll)
                for pos in sorted(p for p, res in inflight.items() if res.ready()):
                    self.buffered[pos] = inflight.pop(pos).get()   # a unit's own error stops the run, as before
                    self.finished.add(pos)
                    last_progress = clock.monotonic()
                self.emit()
                for proc in list(getattr(pool, "_pool", None) or []):
                    seen.setdefault(proc.pid, proc)
                lost = [p for p in seen.values() if p.exitcode not in (None, 0)]
                now = clock.monotonic()
                if lost:
                    units = [self.indexed[p][1] for p in sorted(inflight)]
                    where = ", ".join(_step(t) for t in units[:3]) + (f" and {len(units) - 3} more" if len(units) > 3 else "")
                    codes = sorted({p.exitcode for p in lost})
                    why = "killed, most likely for memory" if any(c < 0 for c in codes) else f"ended with code {codes}"
                    ending = ("lost", len(lost),
                              f"backtest pool: {len(lost)} of {n} worker{'s' if n != 1 else ''} lost ({why}) at unit "
                              f"{self.next_out + 1} of {len(self.indexed)} while computing {where or 'nothing'}")
                elif now - last_progress > self.stall:
                    retire.value = 1
                    raise WorkerPoolFailed(f"backtest pool: no unit finished for {self.stall / 60:.0f} minutes at unit "
                                           f"{self.next_out + 1} of {len(self.indexed)}; the run stops instead of "
                                           f"waiting (the units merged so far are kept in the run checkpoint)")
                elif now >= next_check:
                    next_check = now + self.memory_every
                    self.measure(pool)
                    fits, limit = self.fit(n)
                    if fits < n and draining is None:
                        draining = (fits, self.sized_line(fits, n, limit, "the memory limit or the measured worker "
                                                                         "memory holds fewer now"))
                    elif (draining is None and limit is not None and self.start_limit is not None
                          and limit > self.start_limit * GROW_LIMIT_FACTOR and len(queue) > n):
                        # 18 Nov 2026 04:19: the rebuild started in the idle-sized container (3 workers); the watchdog gave
                        # the heavy profile a minute later and the run stayed at 3 workers for 200 minutes. The limit grew:
                        # the running units finish, then the rest goes on with the workers the new limit holds.
                        self.start_limit = limit
                        ceiling = worker_count(self.config, memory_limit_mb=None)
                        target = self.fit(ceiling)[0]
                        if target >= n + GROW_MIN_EXTRA:
                            draining = (target, f"backtest pool: the memory limit grew to {_gb(limit)}: the units left go on "
                                                f"with {target} workers (was {n})")
                if draining is not None and not inflight and queue and ending is None:
                    ending = ("shrink", draining[0], draining[1])
            if ending is None or ending[0] == "shrink":
                pool.close()   # idle workers leave on their own: the with's terminate() would signal them
                pool.join()
            else:
                retire.value = 1   # the with's terminate() retires this pool; its workers must not stop the run
        return ending


# ── stopping a run (T-3255) ───────────────────────────────────────────────────────────────────────────────────

# 8 Nov 2026 13:00-13:17: a SIGTERM did not end `backtest.core.cli run --gate --workers N`. multiprocessing's Pool
# replaces a worker that dies and the unit that worker held never returns, so the parent waited for ever beside fresh
# workers; a parent that died left its busy workers running as orphans until their unit ended (the 12/8/6-worker
# attempts stacked to 9.3-9.4 GB of the 10 GB cap). Now one SIGTERM / SIGHUP anywhere in the run ends all of it: the
# parent stops the pool (terminate) and exits 128 + the signal; a worker told to stop tells the parent first; a worker
# whose parent is gone (kill -9) gets SIGTERM from the kernel (Linux parent-death signal) and stops too.

STOP_SIGNALS = ("SIGTERM", "SIGHUP")

# T-3437 (13 Nov nightly, under load: "the run did not stop" in 15 s): the kernel hands a signal sent to a process to
# any thread that does not block it. Python runs its handler only in the main thread, and a main thread waiting in a
# lock (the parent in pool.imap, a worker in a long C call) is not woken when the signal lands on another thread (the
# Pool's task / result / worker handlers, a worker's orphan watch): the stop then waited until the next result. The
# helper threads now start with the stop signals blocked, so the kernel can only deliver them to the main thread.


def block_stop_signals():
    """Block SIGTERM / SIGHUP in this thread (threads started meanwhile inherit the block); the old mask, or None where
    signal masks do not exist (Windows) or off the main thread."""
    import signal
    import threading
    if not hasattr(signal, "pthread_sigmask") or threading.current_thread() is not threading.main_thread():
        return None
    sigs = {getattr(signal, n) for n in STOP_SIGNALS if hasattr(signal, n)}
    return signal.pthread_sigmask(signal.SIG_BLOCK, sigs)


def restore_signal_mask(held) -> None:
    import signal
    if held is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)


def unblock_stop_signals() -> None:
    import signal
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {getattr(signal, n) for n in STOP_SIGNALS if hasattr(signal, n)})


class RunStopped(SystemExit):
    """Raised in the parent by SIGTERM / SIGHUP: unwinds through the pool's ``with`` (terminate), exit 128 + signal."""

    def __init__(self, signum: int) -> None:
        super().__init__(128 + int(signum))
        self.signum = int(signum)


class stop_on_term:
    """While a pool runs, SIGTERM / SIGHUP raise RunStopped in the main thread (once; a second signal during the
    teardown is ignored). Outside the main thread, or where the signals do not exist, it changes nothing."""

    def __enter__(self):
        import signal
        import threading
        self.saved: dict = {}
        if threading.current_thread() is not threading.main_thread():
            return self
        state = {"stopping": False}

        def handler(signum, _frame):
            if state["stopping"]:
                return
            state["stopping"] = True
            print(f"backtest run: signal {signum} received: stopping the worker pool", flush=True)
            raise RunStopped(signum)
        for name in STOP_SIGNALS:
            sig = getattr(signal, name, None)
            if sig is not None:
                self.saved[sig] = signal.signal(sig, handler)
        return self

    def __exit__(self, *exc) -> bool:
        import signal
        for sig, previous in self.saved.items():
            signal.signal(sig, previous)
        return False


def _exit_when_orphaned() -> None:
    """A daemon thread that waits on the parent's sentinel (multiprocessing.parent_process: ready when the process that
    started this worker ends) and then ends this worker at once instead of finishing a unit nobody will read. Not the
    kernel's parent-death signal: that fires when the starting *thread* ends, and the Pool starts replacement workers
    from a helper thread."""
    import multiprocessing
    import threading
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch() -> None:
        parent.join()
        os._exit(143)
    threading.Thread(target=watch, name="orphan-watch", daemon=True).start()


def _init_pool_worker(parent: int, config: dict, root: str, store: dict | None, full: bool, retire=None) -> None:
    """A pool worker: a SIGTERM / SIGHUP to it stops the whole run (it tells the run's parent ``parent`` while that is
    alive in this process group, then exits), and it ends by itself when the process that started it is gone. A pool
    the parent retires on purpose (``retire`` set, T-4059) just exits."""
    import signal

    def handler(signum, _frame):
        try:
            retiring = retire is not None and bool(retire.value)
            if not retiring and parent != os.getpid() and os.getpgid(parent) == os.getpgrp():
                os.kill(parent, signal.SIGTERM)
        except OSError:
            pass   # the parent is gone already
        os._exit(128 + int(signum))
    for name in STOP_SIGNALS:
        sig = getattr(signal, name, None)
        if sig is not None:
            signal.signal(sig, handler)
    # T-3437: the orphan watch starts with the stop signals blocked, so they reach this main thread; then unblock
    # here (a worker is forked from a parent thread that blocks them; one held since the fork arrives now).
    block_stop_signals()
    _exit_when_orphaned()
    unblock_stop_signals()
    init_worker(config, root, store, full)
