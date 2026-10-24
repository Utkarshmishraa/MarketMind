"""T-1021 (owner 18 Oct): the Backtest page showed nothing although the nightly backtest runs. Read-only summary of the
latest COMPLETE backtest-gate run per idea family and side, from the same gate cache the ideas gate reads
(replay_lab/backtest/gate_store.py; one source, R-109).

T-1683 (perf probe 24 Oct: this read took 1.6-1.8 s cold): it read EVERY cell of a version (~29 000 rows of a 133 MB
table, by a full scan, twice when the page falls back to the older version) to use the 192 UNIVERSE ones, and hashed
the ~50 fingerprinted files again. It now reads only the UNIVERSE cells (index cells_version_scope) and the memoised
version (gate_store.current_version).

Totals come from the UNIVERSE cells of the live config version: every modelled trade sits in exactly one
(family, side, regime, layer) cell there, so adding the cells up counts each trade once. Expectancy (net rupees per
trade after modelled costs, the gate's own unit) and T1 rate are trade-weighted averages of the cells. Certification is the first holdout verdict per family and side (the holdout is used once). Anything
unreadable is stated as UNAVAILABLE, never as zero.

T-1535: each row also carries `expectancy_ci`, the likely range of that average. Each cell's interval is the gate's
session-clustered bootstrap (backtest.yaml gate_cache.bootstrap, two-sided at its ci_level). The cells hold disjoint
trades, so the trade-weighted average's half-width is sqrt(sum (w_i * h_i)^2) with w_i = n_i / N and h_i the cell's
half-width (normal approximation; the level is the cells' own, so it cancels). One cell is passed through exactly. A
cell without an interval (under the bootstrap's min_trades) leaves the family range unknown (None), never guessed.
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


def _family_ci(group: list[dict], mean: float | None) -> list[float] | None:
    """The likely range of a family's trade-weighted expectancy from its cells' bootstrap intervals (see module doc)."""
    used = [c for c in group if int(c.get("n") or 0) and _num(c.get("expectancy")) is not None]
    if mean is None or not used:
        return None
    lows, highs = [_num(c.get("ci_low")) for c in used], [_num(c.get("ci_high")) for c in used]
    if any(v is None for v in lows + highs):
        return None
    if len(used) == 1:
        return [round(lows[0], 2), round(highs[0], 2)]
    total = sum(int(c["n"]) for c in used)
    half = sum((int(c["n"]) / total * (hi - lo) / 2) ** 2 for c, lo, hi in zip(used, lows, highs)) ** 0.5
    return [round(mean - half, 2), round(mean + half, 2)]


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
        expectancy = round(sum(k * v for k, v in exp_w) / sum(k for k, _ in exp_w), 4) if exp_w else None
        rows.append({
            "family": family, "side": side, "trades": n, "cells": len(group),
            "expectancy_rs": expectancy, "expectancy_ci": _family_ci(group, expectancy),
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


def certification_of(rows: list[dict], family: str) -> tuple[bool, bool]:
    """(certified, owner approved) of one family from summary rows (any side): the one reading of the T-1152 evidence."""
    mine = [r for r in rows if r.get("family") == family]
    return (any(r.get("certification") == "CERTIFIED" for r in mine),
            any(r.get("approval") == "APPROVED" for r in mine))


def family_submit_allowed(family: str, summary: Callable[[], dict] | None = None) -> tuple[bool, str]:
    """T-1776: may engine signals of ``family`` become inbox ideas? Only with a CERTIFIED backtest verdict for the CURRENT
    rule version AND the owner's approval reference (T-1152); a machine override to submit alone is never enough. Every
    read failure, an older-version or empty cache refuses (fail closed). T-1034's readiness check joins here when built."""
    try:
        s = (summary or build_summary)()
    except Exception as exc:  # noqa: BLE001 - unreadable evidence refuses submit
        return False, f"backtest summary unreadable ({type(exc).__name__})"
    if s.get("state") != "OK":
        return False, f"backtest summary {s.get('state')}: {s.get('reason') or 'no current-version verdict'}"
    certified, approved = certification_of(s.get("families") or [], family)
    if not certified:
        return False, f"{family} has no CERTIFIED backtest verdict"
    if not approved:
        return False, f"{family} is CERTIFIED without an owner approval reference"
    return True, f"{family} CERTIFIED and owner-approved"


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
        families = summarize(reader.cells(version, scope="UNIVERSE"), reader.certifications())
        # T-1063: a deploy that changes the version leaves no cells for it until the rebuild; show the latest complete
        # run's own results, stated as an older version (never an empty page, never passed off as current)
        built = (run or {}).get("config_version")
        if not families and built and built != version:
            shown = built
            families = summarize(reader.cells(built, scope="UNIVERSE"), reader.certifications())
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
                     "certification = first holdout verdict; the likely range combines the gate's per-cell bootstrap intervals "
                     "(unknown when a cell has too few trades for one). Replay data, not live results."}


def _open_store() -> tuple[Any, str]:
    from replay_lab.backtest import data_root, gate_store, load_config as backtest_config
    bt = backtest_config()
    root = data_root(bt)
    path = gate_store.store_path(root, bt) if root is not None else None
    if path is None or not path.is_file():
        return None, f"no backtest cache at {path or 'any configured data root'}"
    return gate_store.GateStore(path, read_only=True), gate_store.current_version()


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/backtest/families")
    def backtest_families():   # sync def: threadpool (SQLite reads)
        return build_summary()

    return router
