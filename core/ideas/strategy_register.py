"""Strategy register (owner 22 Oct 2026: "list out rules and strategies on our settings page with their performance as
in how well they are doing and how we are improving the system"). READ MODEL, display only.

One row per strategy family: the idea families of config/rule_sets.yaml and the research strategies of
config/research_strategies.yaml. Each row joins what the repository already computes; nothing here re-implements a
statistic or decides anything:

* stage           LIVE / UNCALIBRATED / SHADOW / RESEARCH / OFF, derived from the config (signal_engine.yaml
                  gateway.mode, risk.yaml idea_gate.mode and backtest_gate.mode, the research stage, enable switches) and
                  the backtest certification; ``stage_reason`` says which value decided it.
* rule version    ideas/rule_version.py (label + hash) or the research spec version.
* evidence        strategies.yaml (class status, citation_verified, evidence counts), the settings_registry statuses of
                  the registry entries covering the family's rule keys (read only) and family_evidence's measured edge.
* live results    paper_scores.scores_view cells of the current rule version (Wilson interval, expectancy in R after
                  costs, INSUFFICIENT_SAMPLE below validation.yaml reporting.min_n).
* backtest        backtest_summary.build_summary rows (per side: trades, expectancy, certification, owner_go_live).
* shadow          observed engine signals and their stored bar outcomes (observed_signals.hit_rate) and, when the
                  signal engine's research ledger is readable from this service, its decision counts.
* trend           current vs previous rule version on the same gate verdict and split: IMPROVING / DEGRADING only when
                  the hit-rate Wilson intervals do not overlap; FLAT when they overlap; INSUFFICIENT otherwise.
* changelog       config/rule_changelog.yaml entries of the family.

Every missing source is stated as UNAVAILABLE with its reason, never as zero. Read only (no write in a GET); never an
order, an approval, a gate or a size.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

from config_cache import load_yaml
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders
from ideas.backtest_summary import certification_of
from ideas.http_perf import off_loop_json

_log = logging.getLogger(__name__)
MIA = Path(__file__).resolve().parents[1]
CONFIG_DIR = MIA / "config"
CHANGELOG = "rule_changelog.yaml"
SCHEMA = 1
LIVE, UNCALIBRATED, SHADOW, RESEARCH, OFF = "LIVE", "UNCALIBRATED", "SHADOW", "RESEARCH", "OFF"
IMPROVING, DEGRADING, FLAT, INSUFFICIENT = "IMPROVING", "DEGRADING", "FLAT", "INSUFFICIENT"
UNAVAILABLE = "UNAVAILABLE"
ENGINE_FAMILY = "INTRADAY_44EMA_PULLBACK"          # ideas/signal_router.py FAMILY
SIGNAL_DATA_ENV = "MIA_SIGNAL_DATA_DIR"            # collector/config.py DATA_DIR_ENV
TREND_BASIS = ("Current vs previous rule version, same gate verdict and split: IMPROVING / DEGRADING only when the "
               "95 % Wilson intervals of the T1-before-stop rate do not overlap; FLAT when they overlap; INSUFFICIENT "
               "when either version lacks a scored sample (below validation.yaml reporting.min_n) or no previous "
               "version exists.")
STAGE_RULE = ("LIVE: reaches the approval inbox (idea gate enforces) and holds a CERTIFIED backtest verdict with an owner "
              "approval reference (APPROVED). UNCALIBRATED: reaches the inbox without an approved certified verdict "
              "(CERTIFIED_NOT_APPROVED counts here; the backtest gate is in shadow and does not hold it). SHADOW: observe-only, recorded and shown, never an inbox item. RESEARCH: a research stage "
              "before SHADOW. OFF: switched off in config.")


def _load(config_dir: Path, name: str) -> dict:
    path = Path(config_dir) / name
    raw = load_yaml(path) if path.is_file() else None   # T-1660: parsed once per file content (config_cache)
    return raw if isinstance(raw, dict) else {}


def _get(tree: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        if not isinstance(tree, dict) or part not in tree:
            return None
        tree = tree[part]
    return tree


# ---- changelog --------------------------------------------------------------------------------------------------

def load_changelog(config_dir: Path | None = None) -> list[dict]:
    """config/rule_changelog.yaml entries, in file order (every field present; a missing one says "not recorded")."""
    raw = _load(Path(config_dir or CONFIG_DIR), CHANGELOG)
    fields = ("family", "from_version", "to_version", "date", "what", "why", "evidence", "approval_ref")
    out = []
    for e in raw.get("entries") or []:
        if isinstance(e, dict) and e.get("family") and e.get("to_version"):
            out.append({k: (str(e[k]) if e.get(k) is not None else (None if k == "from_version" else "not recorded"))
                        for k in fields})
    return out


# ---- stage ------------------------------------------------------------------------------------------------------

def stage_of_idea_family(family: str, cfg: dict, certified: bool, approved: bool = False) -> tuple[str, str]:
    """(stage, reason) for a rule_sets.yaml family from the effective config values."""
    gate_mode = str(_get(cfg["risk"], "idea_gate.mode") or "enforce")    # missing = enforce (risk.yaml comment)
    bt_mode = str(_get(cfg["risk"], "backtest_gate.mode") or "off")
    if family == ENGINE_FAMILY:
        mode = str(_get(cfg["signal_engine"], "gateway.mode") or "observe")
        if not cfg["signal_engine"].get("enabled", True):
            return OFF, "signal_engine.yaml enabled is false"
        if mode == "observe":
            return SHADOW, "signal_engine.yaml gateway.mode is observe: recorded and shown only, no inbox item"
        return UNCALIBRATED, f"signal_engine.yaml gateway.mode is {mode}; every engine threshold is UNCALIBRATED"
    if family == "POSITIONAL_FOLLOWUP" and not _get(cfg["ideas"], "equity.positional_followup_on_flash_stop"):
        return OFF, "ideas.yaml equity.positional_followup_on_flash_stop is false"
    inbox = f"reaches the approval inbox (risk.yaml idea_gate.mode {gate_mode})"
    if certified and approved:   # T-1152: CERTIFIED is evidence; LIVE also needs the owner's approval reference
        return LIVE, f"{inbox} and holds a CERTIFIED backtest verdict with an owner approval reference"
    if certified:
        return UNCALIBRATED, (f"{inbox}; CERTIFIED_NOT_APPROVED: certified backtest verdict without an owner approval "
                              f"reference, and risk.yaml backtest_gate.mode is {bt_mode}")
    return UNCALIBRATED, (f"{inbox}; no CERTIFIED backtest verdict, and risk.yaml backtest_gate.mode is {bt_mode}"
                          + (" so it is held only while its backtest expectancy after costs is negative (T-1357)"
                             if bt_mode == "enforce_negative" else " so it is not held" if bt_mode != "enforce" else ""))


def stage_of_research(spec: dict) -> tuple[str, str]:
    stage = str(spec.get("stage") or "PROPOSED")
    if not spec.get("enabled"):
        return OFF, "research_strategies.yaml enabled is false"
    if stage == "APPROVED" and spec.get("approval"):
        return LIVE, "research_strategies.yaml stage APPROVED with an owner approval reference"
    if stage == "SHADOW":
        return SHADOW, "research_strategies.yaml stage SHADOW: observe-only, research ledger and observed board"
    return RESEARCH, f"research_strategies.yaml stage {stage}: not evaluated live"


# ---- evidence ---------------------------------------------------------------------------------------------------

def registry_status(keys: list[str], registry: dict | None) -> dict:
    """Counts of settings_registry ``status`` over the entries whose yaml source covers one of the family's rule keys."""
    if registry is None:
        return {"state": UNAVAILABLE, "reason": "settings registry unreadable", "counts": {}, "entries": []}
    from ideas.settings_overview import covers
    wanted = []
    for key in keys:
        if str(key).startswith("-"):
            continue
        name, _, dotted = str(key).partition(":")
        wanted.append((f"core/config/{name}", dotted))
    counts: dict[str, int] = {}
    ids = []
    for entry in registry.get("settings") or []:
        src = entry.get("source") or {}
        if src.get("kind") != "yaml":
            continue
        for rel, dotted in wanted:
            path = str(src.get("path") or "")
            if src.get("file") == rel and (not dotted or covers(path, dotted) or covers(dotted, path)):
                counts[str(entry.get("status") or "UNKNOWN")] = counts.get(str(entry.get("status") or "UNKNOWN"), 0) + 1
                ids.append(entry.get("id"))
                break
    return {"state": "OK" if ids else "NONE", "counts": dict(sorted(counts.items())), "entries": ids}


def class_evidence(family: str, strategies: dict) -> dict:
    fam = (strategies.get("families") or {}).get(family)
    if not isinstance(fam, dict):
        return {"state": "NOT_LISTED", "reason": "not in strategies.yaml (no published strategy class mapped)"}
    cls_id = fam.get("class")
    cls = (strategies.get("classes") or {}).get(cls_id) or {}
    return {"state": "OK", "status": fam.get("status"), "class": cls_id, "class_name": cls.get("name"),
            "mapping": fam.get("mapping"), "nearest_class": fam.get("nearest_class"),
            "citation_verified": bool(cls.get("citation_verified")) if cls else False,
            "evidence": len(cls.get("evidence") or []), "counter_evidence": len(cls.get("counter_evidence") or [])}


# ---- live results and trend -------------------------------------------------------------------------------------

def _cell_view(c: dict) -> dict:
    keep = ("rule_version", "gate_verdict", "split", "status", "n", "min_n", "hits", "stops", "expired", "open",
            "sessions", "hit_rate", "hit_rate_ci", "ci_level", "no_skill_rate", "break_even_after_costs", "note")
    out = {k: c.get(k) for k in keep}
    exp = c.get("expectancy_r") or {}
    out["expectancy_r"] = exp.get("mean")
    out["expectancy_r_ci"] = exp.get("ci")
    out["expectancy_n"] = exp.get("n")
    return out


def live_block(family: str, version: str, scores: dict | None) -> dict:
    if not scores or scores.get("status") != "OK":
        return {"state": UNAVAILABLE, "reason": (scores or {}).get("reason") or "paper ledger unreadable", "cells": []}
    cells = [_cell_view(c) for c in scores.get("cells") or [] if c.get("family") == family
             and c.get("rule_version") == version]
    if not cells:
        return {"state": INSUFFICIENT, "reason": "no LIVE paper-ledger rows for this rule version yet", "cells": [],
                "min_n": scores.get("min_n")}
    ok = [c for c in cells if c["status"] == "OK"]
    return {"state": "OK" if ok else INSUFFICIENT, "cells": cells, "min_n": scores.get("min_n"),
            "headline": max(ok or cells, key=lambda c: (c["status"] == "OK", c["n"] or 0))}


def _overlap(a: list, b: list) -> bool:
    return not (a[0] > b[1] or b[0] > a[1])


def trend(family: str, current: str, previous: str | None, scores: dict | None) -> dict:
    base = {"basis": TREND_BASIS, "current": current, "previous": previous}
    if not previous:
        return {**base, "state": INSUFFICIENT, "reason": "no previous rule version recorded"}
    if not scores or scores.get("status") != "OK":
        return {**base, "state": INSUFFICIENT, "reason": "paper ledger unavailable"}
    by = {}
    for c in scores.get("cells") or []:
        if c.get("family") == family and c.get("status") == "OK" and c.get("hit_rate_ci"):
            by[(c["rule_version"], c["gate_verdict"], c["split"])] = c
    calls = []
    for (ver, verdict, split), cur in by.items():
        if ver != current or (previous, verdict, split) not in by:
            continue
        prev = by[(previous, verdict, split)]
        a, b = cur["hit_rate_ci"], prev["hit_rate_ci"]
        state = FLAT if _overlap(a, b) else (IMPROVING if a[0] > b[1] else DEGRADING)
        calls.append({"gate_verdict": verdict, "split": split, "state": state, "current_ci": a, "previous_ci": b,
                      "current_n": cur["n"], "previous_n": prev["n"]})
    if not calls:
        return {**base, "state": INSUFFICIENT, "reason": "no scored sample (n >= min_n) for both versions in one cell"}
    states = {c["state"] for c in calls}
    if len(states) == 1:
        state, reason = next(iter(states)), None
    elif states == {IMPROVING, FLAT} or states == {DEGRADING, FLAT}:
        state, reason = (states - {FLAT}).pop(), None
    else:
        state, reason = FLAT, "cells disagree: no overall change shown"
    return {**base, "state": state, "reason": reason, "cells": calls}


# ---- shadow ------------------------------------------------------------------------------------------------------

def observed_counts(connect: Callable | None) -> dict:
    """{family: {observed, outcomes: observed_signals.hit_rate}} from engine_signals + observed_signal_outcomes."""
    if connect is None:
        return {"_state": UNAVAILABLE, "_reason": "no live idea store"}
    import sqlite3
    from ideas.observed_signals import hit_rate
    try:
        with connect() as conn:
            rows = conn.execute("SELECT signal_id, payload_json FROM engine_signals WHERE status='observed'").fetchall()
            try:
                outs = {r["signal_id"]: dict(r) for r in conn.execute("SELECT * FROM observed_signal_outcomes")}
            except sqlite3.OperationalError:
                outs = {}
    except sqlite3.OperationalError:
        return {"_state": "NONE", "_reason": "no observed signal recorded yet"}
    fams: dict[str, list] = {}
    for r in rows:
        try:
            fam = json.loads(r["payload_json"] or "{}").get("family") or ENGINE_FAMILY
        except ValueError:
            fam = ENGINE_FAMILY
        fams.setdefault(fam, []).append(r["signal_id"])
    return {fam: {"observed": len(ids), "outcomes": hit_rate([outs[i] for i in ids if i in outs])}
            for fam, ids in fams.items()}


def research_ledger_path(config_dir: Path | None = None) -> Path:
    """The signal engine's ledger (collector/config.py: env MIA_SIGNAL_DATA_DIR, else data.root, else default)."""
    root = os.environ.get(SIGNAL_DATA_ENV) or _get(_load(Path(config_dir or CONFIG_DIR), "signal_engine.yaml"), "data.root")
    base = Path(root) if root else BACKTEST_DATA_DIR / "market_minds"
    return base / "state" / "engine.sqlite3"


def research_counts(path: Path) -> dict:
    """{strategy_id: {version: {decisions, candidates, rejected, delivered, sessions}}}; read only, never creates it."""
    if not Path(path).is_file():
        return {"_state": UNAVAILABLE, "_reason": "the signal engine's research ledger is not readable from this service"}
    from shared.observability.sqlite_pool import pooled_connection
    import sqlite3
    try:
        with pooled_connection(path, busy_ms=500, foreign_keys=False) as conn:
            conn.execute("PRAGMA query_only = ON")
            rows = conn.execute(
                "SELECT strategy_id, version, COUNT(*) AS decisions, SUM(status='CANDIDATE') AS candidates, "
                "SUM(status='REJECTED') AS rejected, SUM(delivery='OBSERVE') AS delivered, COUNT(DISTINCT session) AS "
                "sessions, MIN(session) AS first_session, MAX(session) AS last_session FROM research_ledger "
                "GROUP BY strategy_id, version").fetchall()
    except sqlite3.OperationalError as exc:
        return {"_state": UNAVAILABLE, "_reason": f"research ledger unreadable ({type(exc).__name__})"}
    out: dict[str, dict] = {}
    for r in rows:
        out.setdefault(r["strategy_id"], {})[r["version"]] = {k: (r[k] or 0) if k not in ("first_session", "last_session")
                                                              else r[k] for k in r.keys() if k not in ("strategy_id", "version")}
    return out


def shadow_block(family: str, version: str, observed: dict, research: dict | None) -> dict:
    obs = observed.get(family)
    block: dict[str, Any] = {"observed": obs["observed"] if obs else 0, "outcomes": obs["outcomes"] if obs else None}
    if "_state" in observed:
        block["observed_state"], block["observed_reason"] = observed["_state"], observed["_reason"]
    if research is not None:
        if "_state" in research:
            block["ledger"] = {"state": research["_state"], "reason": research["_reason"]}
        else:
            got = (research.get(family) or {}).get(version)
            block["ledger"] = {"state": "OK", **got} if got else {"state": "NONE", "reason": "no research decision recorded for this version"}
    return block


# ---- build ------------------------------------------------------------------------------------------------------

def _safe(fn: Callable, what: str):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - one unreadable source never hides the others: stated as UNAVAILABLE
        _log.warning("strategy_register_source_unavailable source=%s error=%s", what, type(exc).__name__)
        return None


def build(config_dir: Path | None = None, *, scores: Callable[[], dict] | None = None,
          backtest: Callable[[], dict] | None = None, registry: Callable[[], dict] | None = None,
          evidence: Callable[[], dict] | None = None, observed: Callable[[], dict] | None = None,
          research: Callable[[], dict] | None = None) -> dict:
    """The register. Every source is injectable (tests use fixtures); each failure is stated per source."""
    from ideas import rule_version
    config_dir = Path(config_dir or CONFIG_DIR)
    cfg = {n: _load(config_dir, f"{n}.yaml") for n in ("risk", "signal_engine", "ideas", "strategies", "rule_sets",
                                                        "research_strategies")}
    versions = rule_version.versions(config_dir)
    changelog = _safe(lambda: load_changelog(config_dir), "changelog") or []
    sc = _safe(scores, "paper_ledger") if scores else None
    bt = _safe(backtest, "backtest") if backtest else None
    reg = _safe(registry, "settings_registry") if registry else None
    ev = _safe(evidence, "family_evidence") if evidence else None
    obs = (_safe(observed, "observed") if observed else None) or {"_state": UNAVAILABLE, "_reason": "observed signals unreadable"}
    res = (_safe(research, "research_ledger") if research else None) or {"_state": UNAVAILABLE, "_reason": "research ledger unreadable"}
    bt_rows = (bt or {}).get("families") or []

    def log_of(fam: str, current: str) -> tuple[list[dict], str | None]:
        mine = [e for e in changelog if e["family"] == fam]
        prev = next((e["from_version"] for e in reversed(mine) if e["to_version"] == current), None)
        return list(reversed(mine)), prev

    def backtest_of(fam: str) -> dict:
        if not bt or bt.get("state") not in ("OK", "OLDER_VERSION", "EMPTY"):
            return {"state": UNAVAILABLE, "reason": (bt or {}).get("reason") or "backtest summary unreadable", "sides": []}
        sides = [{k: r.get(k) for k in ("side", "trades", "expectancy_rs", "t1_rate", "certification", "certified_at",
                                        "approval", "approval_ref", "owner_go_live", "from_session", "to_session")} for r in bt_rows if r.get("family") == fam]
        return {"state": bt["state"] if sides else "NONE", "sides": sides,
                **({"reason": "no backtest cell for this family"} if not sides else {}),
                "older_note": bt.get("older_note")}

    rows = []
    for fam, spec in (cfg["rule_sets"].get("families") or {}).items():
        current = versions.get(fam, f"UNVERSIONED:{fam}")
        label, _, digest = current.partition("@")
        btb = backtest_of(fam)
        certified, approved = certification_of([{**s, "family": fam} for s in btb.get("sides") or []], fam)
        stage, why = stage_of_idea_family(fam, cfg, certified, approved)
        entries, prev = log_of(fam, current)
        edge = ((ev or {}).get("families") or {}).get(fam)
        rows.append({
            "family": fam, "label": (edge or {}).get("label") or fam,
            "kind": "SIGNAL_ENGINE" if fam == ENGINE_FAMILY else "IDEA_FAMILY",
            "stage": stage, "stage_reason": why,
            "rule_version": {"version": current, "label": label, "hash": digest or None, "previous": prev},
            "evidence": {"class": class_evidence(fam, cfg["strategies"]),
                         "registry": registry_status(list(spec.get("keys") or []), reg),
                         "measured_edge": ({"verdict": edge["edge"]["verdict"], "reason": edge["edge"].get("verdict_reason"),
                                            "basis": edge.get("basis")} if edge else
                                           {"verdict": UNAVAILABLE if ev is None else "NOT_LISTED"})},
            "live": live_block(fam, current, sc), "backtest": btb,
            "shadow": shadow_block(fam, current, obs, None),
            "trend": trend(fam, current, prev, sc), "changelog": entries,
            "changelog_state": "OK" if any(e["to_version"] == current for e in entries) else "MISSING"})
    for sid, spec in (cfg["research_strategies"].get("strategies") or {}).items():
        if not isinstance(spec, dict):
            continue
        current = str(spec.get("version") or f"UNVERSIONED:{sid}")
        stage, why = stage_of_research(spec)
        entries, prev = log_of(sid, current)
        rows.append({
            "family": sid, "label": str(spec.get("name") or sid), "kind": "RESEARCH_STRATEGY", "stage": stage, "stage_reason": why,
            "rule_version": {"version": current, "label": current, "hash": None, "previous": prev},
            "evidence": {"class": {"state": "NOT_LISTED", "reason": "research strategy: every threshold UNCALIBRATED"},
                         "registry": {"state": "NONE", "counts": {}, "entries": [],
                                      "reason": "research specs are not registered per key"},
                         "measured_edge": {"verdict": "NOT_LISTED"}},
            "live": {"state": "NOT_APPLICABLE", "reason": "observe-only: never an inbox item, so no paper-ledger result",
                     "cells": []},
            "backtest": {"state": "NOT_APPLICABLE", "reason": "not part of the backtest gate", "sides": []},
            "shadow": shadow_block(sid, current, obs, res),
            "trend": {"state": INSUFFICIENT, "basis": TREND_BASIS, "current": current, "previous": prev,
                      "reason": "no scored sample per version for research strategies yet"},
            "changelog": entries,
            "changelog_state": "OK" if any(e["to_version"] == current for e in entries) else "MISSING"})
    order = {LIVE: 0, UNCALIBRATED: 1, SHADOW: 2, RESEARCH: 3, OFF: 4}
    rows.sort(key=lambda r: (order.get(r["stage"], 9), r["family"]))
    sources = {"paper_ledger": "OK" if sc and sc.get("status") == "OK" else UNAVAILABLE,
               "backtest": (bt or {}).get("state") or UNAVAILABLE,
               "settings_registry": "OK" if reg is not None else UNAVAILABLE,
               "family_evidence": "OK" if ev is not None else UNAVAILABLE,
               "observed_signals": obs.get("_state", "OK"), "research_ledger": res.get("_state", "OK")}
    return {"schema": SCHEMA, "families": rows, "stage_rule": STAGE_RULE, "trend_basis": TREND_BASIS,
            "min_n": (sc or {}).get("min_n"), "min_n_source": "config/validation.yaml reporting.min_n",
            "sources": sources, "changelog_file": "core/config/rule_changelog.yaml",
            "paper_label": (sc or {}).get("label"), "decision_support_only": True,
            "note": "Information only: never a gate, an approval, a size or an order."}


def build_router(trading_db: "str | Path", idea_store=None, config_dir: Path | None = None) -> APIRouter:
    from ideas import backtest_summary, family_evidence, paper_scores
    from ideas.paper_ledger import PaperLedger, ledger_path
    from ideas.settings_overview import load_registry
    router = APIRouter()
    ledger = PaperLedger(ledger_path(trading_db))

    def compute() -> dict:
        return build(config_dir, scores=lambda: paper_scores.scores_view(ledger), backtest=backtest_summary.build_summary,
                     registry=load_registry, evidence=family_evidence.build,
                     observed=lambda: observed_counts(idea_store.connect if idea_store is not None else None),
                     research=lambda: research_counts(research_ledger_path(config_dir)))

    @router.get("/api/ideas/strategy-register")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def strategy_register():
        return await asyncio.to_thread(compute)

    return router
