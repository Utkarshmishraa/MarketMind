"""T-1021 (owner 18 Oct): the Backtest page showed nothing although the nightly backtest runs. Read-only summary of the
latest COMPLETE backtest-gate run per idea family and side, from the same gate cache the ideas gate reads
(replay_lab/backtest/gate_store.py; one source, R-109).

Totals come from the UNIVERSE cells of the live config version: every modelled trade sits in exactly one
(family, side, regime, layer) cell there, so adding the cells up counts each trade once. Expectancy (net rupees per
trade after modelled costs, the gate's own unit) and T1 rate are trade-weighted averages of the cells. Certification is the first holdout verdict per family and side (the holdout is used once). Anything
unreadable is stated as UNAVAILABLE, never as zero.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

import logging

from fastapi import APIRouter

log = logging.getLogger(__name__)   # routed through market_observability by the service setup


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def summarize(cells: list[dict], certifications: list[dict]) -> list[dict]:
    """One row per (family, side) from UNIVERSE cells; pure, so it is tested without a cache."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for c in cells:
        if c.get("scope") == "UNIVERSE" and c.get("family") and c.get("side"):
            groups[(c["family"], c["side"])].append(c)
    verdicts: dict[tuple, dict] = {}
    for cert in sorted(certifications, key=lambda r: str(r.get("evaluated_at") or "")):
        key = (cert.get("family"), cert.get("side"))
        if cert.get("repeat") or key in verdicts:
            continue
        verdicts[key] = cert
    rows = []
    for (family, side), group in sorted(groups.items()):
        n = sum(int(c.get("n") or 0) for c in group)
        weighted = [(int(c.get("n") or 0), _num(c.get("expectancy"))) for c in group]
        exp_w = [(k, v) for k, v in weighted if k and v is not None]
        t1_w = [(int(c.get("n") or 0), _num(c.get("t1_rate"))) for c in group if c.get("n") and _num(c.get("t1_rate")) is not None]
        froms = [c["from_session"] for c in group if c.get("from_session")]
        tos = [c["to_session"] for c in group if c.get("to_session")]
        cert = verdicts.get((family, side))
        rows.append({
            "family": family, "side": side, "trades": n, "cells": len(group),
            "expectancy_rs": round(sum(k * v for k, v in exp_w) / sum(k for k, _ in exp_w), 4) if exp_w else None,
            "t1_rate": round(sum(k * v for k, v in t1_w) / sum(k for k, _ in t1_w), 4) if t1_w else None,
            "from_session": min(froms) if froms else None, "to_session": max(tos) if tos else None,
            "certification": (cert or {}).get("verdict") or "NOT_CERTIFIED",
            "certified_at": (cert or {}).get("evaluated_at"),
            # T-1152: a CERTIFIED cell needs the owner's approval reference before the gate can route it ELIGIBLE
            "approval": (("APPROVED" if str(cert.get("approval_ref") or "").strip() else "CERTIFIED_NOT_APPROVED")
                         if (cert or {}).get("verdict") == "CERTIFIED" else None),
            "approval_ref": (cert or {}).get("approval_ref"),
        })
    return rows


def attach_samples(families: list[dict], samples: list[dict]) -> None:
    """T-1056: each family row carries its stored example trades (newest wins and stops, as evidence); a cache written
    before the examples existed gives none, stated by the page as "examples appear after the next nightly run"."""
    by: dict[tuple, dict[str, list]] = {}
    for s in samples:
        by.setdefault((s.get("family"), s.get("side")), {"win": [], "loss": []}).setdefault(s.get("kind"), []).append(
            {k: v for k, v in s.items() if k not in ("family", "side", "kind")})
    for row in families:
        got = by.get((row["family"], row["side"]), {})
        row["examples"] = {"wins": got.get("win", []), "losses": got.get("loss", [])}


def build_summary(open_store: Callable[[], tuple[Any, str]] | None = None) -> dict:
    """Latest COMPLETE run's family table plus its freshness; any failure is UNAVAILABLE with the reason."""
    from orchestrator import backtest_freshness
    try:
        freshness = backtest_freshness.current_cached()
    except Exception as exc:  # noqa: BLE001
        freshness = {"state": "UNAVAILABLE", "stale": True, "message": f"freshness unknown ({type(exc).__name__})"}
    try:
        reader, version = (open_store or _open_store)()
        if reader is None:
            return {"state": "UNAVAILABLE", "reason": version, "families": [], "freshness": freshness}
        run = reader.latest_run("COMPLETE")
        shown = version
        families = summarize(reader.cells(version), reader.certifications())
        # T-1063: a deploy that changes the version leaves no cells for it until the rebuild; show the latest complete
        # run's own results, stated as an older version (never an empty page, never passed off as current)
        built = (run or {}).get("config_version")
        if not families and built and built != version:
            shown = built
            families = summarize(reader.cells(built), reader.certifications())
        attach_samples(families, reader.samples(shown) if hasattr(reader, "samples") else [])
    except Exception as exc:  # noqa: BLE001 - unreadable cache: stated, never zero
        log.warning("backtest_summary_unreadable error=%s", type(exc).__name__)
        return {"state": "UNAVAILABLE", "reason": f"backtest cache unreadable ({type(exc).__name__})",
                "families": [], "freshness": freshness}
    older = bool(families) and shown != version
    return {"state": ("OLDER_VERSION" if older else "OK") if families else "EMPTY", "config_version": version, "shown_version": shown,
            "older_note": ("These results were built for an older version of the rules or code; the rebuild for the "
                           "current version runs right after a deploy outside market hours, else after the close.") if older else None,
            "run": {k: (run or {}).get(k) for k in ("run_id", "started_at", "finished_at", "trials", "cells", "status")},
            "families": families, "freshness": freshness,
            "basis": "Modelled trades on the development sessions (the gate's basis), expectancy in net rupees per trade after modelled costs; "
                     "certification = first holdout verdict. Replay data, not live results."}


def _open_store() -> tuple[Any, str]:
    from replay_lab.backtest import data_root, gate_store, load_config as backtest_config
    bt = backtest_config()
    root = data_root(bt)
    path = gate_store.store_path(root, bt) if root is not None else None
    if path is None or not path.is_file():
        return None, f"no backtest cache at {path or 'any configured data root'}"
    return gate_store.GateStore(path, read_only=True), gate_store.gate_config_version()


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/backtest/families")
    def backtest_families():   # sync def: threadpool (SQLite reads)
        return build_summary()

    return router
