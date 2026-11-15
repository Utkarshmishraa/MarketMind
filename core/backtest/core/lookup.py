"""The backtest lookup view writer (T-190, T-3004): the jobs side of ``shared.contracts.backtest_lookup``.

``write_view`` (the jobs loop, every tick) turns the stats file written by ``python -m backtest.core.cli run`` into the
lookup view the ideas service reads: the statistics trimmed to the card's fields, the evidence fingerprint this code
computes over today's inputs (T-368), the backtest.yaml version and the lookup settings. It rewrites the file only when
the statistics or their inputs change. ``backtest_for`` answers the same block in-process (``cli show``). It never
computes a backtest.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from backtest.core import MODELLED, REAL_OPTION, data_root, load_config
from shared.contracts import backtest_lookup as contract

_written: dict[str, tuple] = {}   # view path -> the source stamp it was last written from (this process)


def stats_path(config: dict) -> Path | None:
    root = data_root(config)
    if root is None:
        return None
    return root / (config.get("data") or {}).get("stats_file", "backtest/stats.json")


def _summary(summary: dict | None) -> dict | None:
    """The card's fields of one summary; a legacy summary (before T-293) gets its baseline block from the one helper."""
    out = contract.trim(summary)
    if out and out.get("n") and not isinstance(out.get("baseline"), dict):
        from backtest.baseline import rate_block
        rate = out.get("t1_rate")
        out["baseline"] = rate_block(None if rate is None else float(rate) * int(out["n"]), int(out["n"]))
    return out


def _groups(groups: dict) -> dict:
    return {group: {key: {split: _summary((cell or {}).get(split)) for split in ("development", "holdout")}
                    for key, cell in (layers or {}).items()}
            for group, layers in (groups or {}).items()}


def record(config: dict | None = None, path: Path | None = None) -> dict:
    """The view record of the current statistics and inputs (pure apart from the reads)."""
    from backtest.core import stats as stats_module
    config = config or load_config()
    path = path or stats_path(config)
    raw = json.loads(path.read_text(encoding="utf-8")) if path is not None and path.is_file() else None
    stats = None
    if raw:
        stats = {"generated_at": raw.get("generated_at"), "config_version": raw.get("config_version"),
                 "evidence_fingerprint": raw.get("evidence_fingerprint"), "layers": raw.get("layers"),
                 "symbols": {symbol: _groups(groups) for symbol, groups in (raw.get("symbols") or {}).items()},
                 "universe": _groups(raw.get("universe") or {}),
                 "not_evaluated": [r for r in ((raw.get("not_evaluated") or {}).get("rows") or [])
                                   if r.get("layer") in {REAL_OPTION, MODELLED}],
                 **{k: raw.get(k) for k in ("costs_version", "horizon_sessions", "label_horizons",
                                            "slippage_source", "lots")}}
    return {"schema": contract.SCHEMA, "inputs_sha256": contract.inputs_digest(),
            "config_version": config.get("config_version"),
            "expected_fingerprint": stats_module.current_fingerprint(config),
            "lookup": {"max_age_days": (config.get("lookup") or {}).get("max_age_days")}, "stats": stats}


def backtest_for(symbol: str | None, family: str | None, side: str | None, kind: str | None = "OPTION", *,
                 config: dict | None = None, stats_path: Path | None = None) -> dict:
    """Both layers' statistics for (symbol, family, side), in-process (``cli show``); never raises."""
    try:
        return contract.answer(record(config, stats_path), symbol, family, side, kind)
    except Exception as exc:  # noqa: BLE001 - a diagnostic read
        return contract.unavailable(f"backtest lookup failed ({type(exc).__name__})")


def write_view(config: dict | None = None) -> Path | None:
    """Write the lookup view under the backtest data root when its source changed; None without a data root."""
    config = config or load_config()
    root = data_root(config)
    if root is None:
        return None
    source = stats_path(config)
    target = contract.view_path(root)
    try:
        st = source.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    key = (stamp, contract.inputs_digest(), config.get("config_version"))
    if _written.get(str(target)) == key and target.is_file():
        return target
    view = {**record(config, source), "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(view, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(target)
    _written[str(target)] = key
    return target
