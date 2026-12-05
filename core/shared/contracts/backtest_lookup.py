"""T-3004: the backtest lookup view, the one contract between the jobs container and the ideas service's evidence reads.

The jobs loop (``backtest.core.lookup.write_view``, every tick, rewritten only when the statistics or their inputs
change) writes what the approval card and the picks need from the night's backtest statistics (``stats.json``) as one
plain file under the backtest data root (``backtest/lookup_view.json``): the statistics trimmed to the card's fields,
the fingerprint the jobs container's backtest code computes over today's inputs (T-368), the backtest.yaml version,
the lookup settings and the sha256 of the config files that fingerprint is built from. The ideas service reads it here
and never imports the backtest package (T-3004, T-3377).

The reader fails closed: no file, an unreadable file, another schema, or a view written for other config files than
the ones deployed is ``UNAVAILABLE`` with its reason, never a figure. Statistics produced under other inputs than the
writer's current ones read ``STALE`` with the reason (as the in-process lookup did). Evidence for a human only: it never
approves, blocks or routes. ``backtest_for`` never raises.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

from config_cache import memo_by_stat
from shared.data_dirs import BACKTEST_DATA_DIR, CORE_ROOT

SCHEMA = 1
FILE = "backtest/lookup_view.json"   # under the backtest data root (MM_BACKTEST_DATA_DIR in every container)
REAL_OPTION, MODELLED, UNAVAILABLE = "REAL_OPTION", "MODELLED", "UNAVAILABLE"
# the config files the evidence fingerprint is computed from (backtest.core.stats.current_fingerprint)
INPUTS = ("backtest.yaml", "costs.yaml", "validation.yaml")
LAYER_ORDER = (f"{REAL_OPTION}|minute", f"{MODELLED}|5minute", f"{MODELLED}|minute")
FIELDS = ("n", "still_open", "t1_rate", "expectancy_rupees", "total_rupees", "worst_trade_rupees", "worst_day_rupees",
          "max_drawdown_rupees", "avg_time_to_t1_minutes", "from", "to", "sessions", "baseline")
EXPLAIN = {REAL_OPTION: "Real Kite option candles of live contracts (expired contracts have no Kite history, so "
                        "this covers only recent months).",
           MODELLED: "Same entry rules on the underlying's own candles over a long period; option premium is "
                     "Black-Scholes-modelled (realised-volatility IV proxy). Not real option prices."}
TEXT = {
    "NO_ROOT": "no backtest data root (MM_BACKTEST_DATA_DIR)",
    "NO_VIEW": "no backtest lookup file (the jobs container writes it)",
    "VIEW_UNREADABLE": "the backtest lookup file could not be read",
    "VIEW_VERSION_MISMATCH": "the backtest lookup was written for other backtest settings or another file schema",
}


class LookupViewError(Exception):
    def __init__(self, code: str, detail: str = ""):
        self.code, self.detail = code, detail
        super().__init__(f"{TEXT[code]}{f' ({detail})' if detail else ''}")


def unavailable(reason: str, **extra) -> dict:
    return {"status": UNAVAILABLE, "reason": reason, "layers": {}, "primary": None, **extra}


def data_root() -> Path:
    """The backtest data root: MM_BACKTEST_DATA_DIR, with MIA_BACKTEST_DATA_DIR as a migration fallback."""
    value = os.getenv("MM_BACKTEST_DATA_DIR", "").strip() or os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    return Path(value) if value else BACKTEST_DATA_DIR


def view_path(root: Path | str) -> Path:
    return Path(root) / FILE


def input_paths(config_dir: Path | None = None) -> list[Path]:
    folder = Path(config_dir) if config_dir is not None else CORE_ROOT / "config"
    return [folder / name for name in INPUTS]


def inputs_digest(config_dir: Path | None = None) -> str:
    """sha256 over the fingerprint's config files, in INPUTS order; a missing file counts as empty."""
    paths = input_paths(config_dir)

    def compute() -> str:
        digest = sha256()
        for path in paths:
            digest.update(path.name.encode())
            digest.update(path.read_bytes() if path.is_file() else b"")
        return digest.hexdigest()
    return memo_by_stat(f"backtest_lookup.inputs|{paths[0].parent}", paths, compute)


def trim(summary: dict | None) -> dict | None:
    if not summary:
        return None
    return {k: summary.get(k) for k in FIELDS if k in summary}


def read(root: Path | str | None = None, *, config_dir: Path | None = None) -> dict:
    """The deployed lookup view, fail closed (LookupViewError); parsed once per file state."""
    path = view_path(root if root is not None else data_root())
    if not path.is_file():
        raise LookupViewError("NO_VIEW", f"none at {path}")

    def parse() -> dict:
        try:
            record = json.loads(path.read_bytes())
        except (OSError, ValueError) as exc:
            raise LookupViewError("VIEW_UNREADABLE", type(exc).__name__) from exc
        if not isinstance(record, dict):
            raise LookupViewError("VIEW_UNREADABLE", "not a mapping")
        return record
    record = memo_by_stat(f"backtest_lookup.view|{path}", [path], parse)
    if record.get("schema") != SCHEMA or record.get("inputs_sha256") != inputs_digest(config_dir):
        raise LookupViewError("VIEW_VERSION_MISMATCH")
    return record


def shared_inputs(root: Path | str | None = None) -> dict:
    """What every backtest_for call of one list read shares: the view, read once (or the reason it cannot be read).
    Never raises."""
    try:
        return {"view": read(root), "error": None}
    except LookupViewError as exc:
        return {"view": None, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - never break the caller (the inbox): every row reads UNAVAILABLE
        return {"view": None, "error": f"backtest lookup failed ({type(exc).__name__})"}


def answer(view: dict, symbol: str | None, family: str | None, side: str | None, kind: str | None = "OPTION",
           now: datetime | None = None) -> dict:
    """Both layers' statistics for (symbol, family, side) from one view record; UNAVAILABLE with a reason when none."""
    if (kind or "").upper() != "OPTION":
        return unavailable("only option idea families are backtested (T-190)")
    if not symbol or not family or side not in {"CE", "PE"}:
        return unavailable("idea has no symbol, family or option side")
    stats = view.get("stats")
    if not stats:
        return unavailable("no backtest statistics yet (python -m backtest.core.cli run)")
    group = f"{family}|{side}"
    # sessions of this symbol the replay could not evaluate point in time (shown, never counted as a pass)
    gaps = [r for r in stats.get("not_evaluated") or [] if r.get("symbol") == symbol]
    own = ((stats.get("symbols") or {}).get(symbol) or {}).get(group) or {}
    uni = (stats.get("universe") or {}).get(group) or {}
    layers = {}
    for key in sorted(set(own) | set(uni), key=lambda k: LAYER_ORDER.index(k) if k in LAYER_ORDER else 99):
        layer, interval = key.split("|", 1)
        mine, fam = own.get(key) or {}, uni.get(key) or {}
        layers[key] = {"layer": layer, "interval": interval, "explain": EXPLAIN.get(layer),
                       "period": (stats.get("layers") or {}).get(key),
                       "symbol": {"development": mine.get("development"), "holdout": mine.get("holdout")},
                       "universe": {"development": fam.get("development"), "holdout": fam.get("holdout")}}
    if not layers:
        return unavailable(f"no backtested trades for {family} {side} in any layer",
                           generated_at=stats.get("generated_at"), not_evaluated=gaps)
    primary = next((k for k in LAYER_ORDER if k in layers and
                    ((layers[k]["symbol"]["development"] or {}).get("n") or 0) > 0), None)
    generated = stats.get("generated_at")
    max_age = (view.get("lookup") or {}).get("max_age_days")
    stale = False
    if generated and isinstance(max_age, (int, float)):
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(generated)
        stale = age.total_seconds() > max_age * 86400
    # F9-9: numbers computed under a different backtest.yaml than the one now committed are stale too
    live_version, stats_version = view.get("config_version"), stats.get("config_version")
    version_mismatch = bool(live_version and stats_version and live_version != stats_version)
    # T-368: config_version covers backtest.yaml, but not costs.yaml or the validation/split rules. The writer
    # records the fingerprint over all of those inputs; a missing one is legacy statistics that cannot be verified.
    recorded = stats.get("evidence_fingerprint")
    fingerprint_mismatch = not isinstance(recorded, str) or recorded != view.get("expected_fingerprint")
    stale = stale or version_mismatch or fingerprint_mismatch
    reason = None if primary else f"no backtested {symbol} trades for this family; universe numbers only"
    if version_mismatch:
        reason = ("stats were produced with a different backtest.yaml than the one now in use; rerun backtest_run"
                  + (f" ({reason})" if reason else ""))
    elif fingerprint_mismatch:
        reason = ("stats are missing or have a different validation/split/cost fingerprint than the current "
                  "configuration; rerun backtest_run" + (f" ({reason})" if reason else ""))
    return {"status": "STALE" if stale else "OK", "reason": reason,
            "symbol": symbol, "family": family, "side": side, "primary": primary, "layers": layers,
            "generated_at": generated, "config_version": stats_version,
            "costs_version": stats.get("costs_version"), "horizon_sessions": stats.get("horizon_sessions"),
            # T-2735: the family's own label horizon (SAME_DAY_PLAN_EXIT for option cards) and the slippage basis
            "label_horizon": (stats.get("label_horizons") or {}).get(family),
            "slippage_source": stats.get("slippage_source"),
            "lots": stats.get("lots"), "not_evaluated": gaps}


def backtest_for(symbol: str | None, family: str | None, side: str | None, kind: str | None = "OPTION", *,
                 shared: dict | None = None, root: Path | str | None = None) -> dict:
    """The card's backtest block from the jobs-written view; UNAVAILABLE with a reason when it cannot be read.
    ``shared`` (shared_inputs()): the view read once per list read."""
    try:
        if (kind or "").upper() != "OPTION" or not symbol or not family or side not in {"CE", "PE"}:
            return answer({}, symbol, family, side, kind)
        shared = shared if shared is not None else shared_inputs(root)
        if shared.get("view") is None:
            return unavailable(shared.get("error") or TEXT["NO_VIEW"])
        return answer(shared["view"], symbol, family, side, kind)
    except Exception as exc:  # noqa: BLE001 - never break the caller (the inbox)
        return unavailable(f"backtest lookup failed ({type(exc).__name__})")
