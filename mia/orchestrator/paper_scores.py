"""T-830 honest scoring of the paper ledger (orchestrator/paper_ledger.py). PAPER / SIMULATED, decision support only.

Per family x rule version x backtest-gate verdict (and per validation split): n decided, T1-before-stop hits, the
Wilson interval of the hit rate, the no-skill and after-costs break-even rate for the cell's median geometry, and the
expectancy in R after costs (config/costs.yaml) with a session-clustered bootstrap interval, plus the worst day.

Every statistic comes from the one reporting baseline (replay_lab/baseline.py): the same Wilson interval, the same
break-even formulas, the same bootstrap and the same minimum sample, validation.yaml ``reporting.min_n``. Below that
minimum a cell is INSUFFICIENT_SAMPLE: its counts are shown, its rate, interval and expectancy are not (no new
threshold). Samples are never pooled across rule versions or gate verdicts. Only LIVE rows count; REPLAY / SIMULATED /
DEMO rows are reported as excluded. Sessions are split chronologically (replay_lab/splits.embargoed_split): development
and holdout cells are separate. Holm adjustment applies when variants are compared (T-831 REPLAY variants); the live
ledger holds one variant per cell, so none is applied and the response says so.

Nothing here approves, sizes or executes anything; AI never reads it as a verdict. Refinement of a rule happens only
through pre-registered variants and the existing promote / backtest gate, approved by the user.
"""
from __future__ import annotations

from statistics import median

from orchestrator.paper_ledger import DECIDED, LABEL, LIVE, NOTE, SCHEMA_VERSION, PaperLedger

INSUFFICIENT = "INSUFFICIENT_SAMPLE"
OK = "OK"
MULTIPLE_COMPARISONS = ("Holm adjustment applies only when candidate variants are compared (T-831 REPLAY); the live "
                        "ledger has one variant per cell, so none is applied.")
CELL_KEYS = ("family", "rule_version", "gate_verdict", "split")


def _settings() -> dict:
    from replay_lab.baseline import settings
    return settings()


def split_of(sessions: list[str]) -> tuple[dict[str, str], dict]:
    """({session: development | embargo | holdout}, split block) from replay_lab.splits (validation.yaml)."""
    from replay_lab.splits import embargoed_split
    split = embargoed_split(sessions)
    where = {s: name for name in ("development", "embargo", "holdout") for s in split[name]}
    return where, {k: split[k] for k in ("rule", "development", "embargo", "holdout", "holdout_fraction",
                                          "embargo_sessions")}


def score_cell(rows: list[dict], cfg: dict | None = None) -> dict:
    """The honest block for one cell's LIVE rows."""
    from replay_lab.baseline import (break_even_rate, break_even_rate_after_costs, expectancy_interval,
                                     wilson_interval)
    cfg = cfg or _settings()
    min_n = int(cfg["min_n"])
    decided = [r for r in rows if r["outcome"] in DECIDED]
    hits = sum(r["outcome"] == "T1_BEFORE_STOP" for r in decided)
    n = len(decided)
    rr = [abs(r["target_1"] - r["card_entry"]) / r["risk_points"] for r in decided
          if r.get("target_1") is not None and r.get("card_entry") is not None and r.get("risk_points")]
    priced = [r for r in rows if r["status"] == "CLOSED" and r.get("net_r") is not None]
    cost_r = [(r["gross_r"] - r["net_r"]) for r in priced if r.get("gross_r") is not None]
    days: dict[str, float] = {}
    for r in priced:
        days[r["session"]] = days.get(r["session"], 0.0) + float(r["net_r"])
    sufficient = n >= min_n
    rr_med = median(rr) if rr else None
    cost_med = median(cost_r) if cost_r else None
    block = {"status": OK if sufficient else INSUFFICIENT, "n": n, "min_n": min_n, "hits": hits,
             "stops": sum(r["outcome"] == "STOP_FIRST" for r in decided),
             "expired": sum(r["outcome"] == "EXPIRED" for r in decided),
             "open": sum(r["status"] == "OPEN" for r in rows), "entered": len(rows),
             "sessions": len({r["session"] for r in rows}),
             "reward_risk_median": round(rr_med, 3) if rr_med is not None else None,
             "no_skill_rate": break_even_rate(rr_med),
             "break_even_after_costs": break_even_rate_after_costs(rr_med, cost_med),
             "hit_rate": None, "hit_rate_ci": None, "ci_level": cfg["ci_level"],
             "expectancy_r": {"n": len(priced), "mean": None, "ci": None, "resampled": None},
             "worst_day_r": None, "fill_basis": _count(rows, "entry_fill_basis"),
             "exit_basis": _count([r for r in rows if r["status"] == "CLOSED"], "exit_fill_basis")}
    if not sufficient:
        block["note"] = f"INSUFFICIENT SAMPLE: n={n} decided, minimum {min_n} (validation.yaml reporting.min_n); no rate shown"
        return block
    block["hit_rate"] = round(hits / n, 4)
    block["hit_rate_ci"] = wilson_interval(hits, n, cfg["ci_level"])
    if priced:
        exp = expectancy_interval([float(r["net_r"]) for r in priced], [r["session"] for r in priced],
                                  int(cfg["bootstrap_samples"]), float(cfg["ci_level"]), int(cfg["bootstrap_seed"]))
        block["expectancy_r"] = {"n": exp["n"], "mean": exp["mean"], "ci": exp["ci"], "resampled": exp.get("resampled")}
        worst = min(days.items(), key=lambda kv: (kv[1], kv[0]))
        block["worst_day_r"] = {"session": worst[0], "net_r": round(worst[1], 4)}
    block["note"] = None
    return block


def _count(rows: list[dict], key: str) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        name = str(r.get(key) or "NONE")
        out[name] = out.get(name, 0) + 1
    return dict(sorted(out.items()))


def score(rows: list[dict], cfg: dict | None = None) -> dict:
    """Cells over the LIVE rows of the ledger (any rows: dicts with the paper_ledger columns)."""
    cfg = cfg or _settings()
    live = [r for r in rows if r["provenance"] == LIVE]
    excluded = _count([r for r in rows if r["provenance"] != LIVE], "provenance")
    where, split = split_of(sorted({r["session"] for r in live}))
    groups: dict[tuple, list[dict]] = {}
    for r in live:
        key = (r["family"], r["rule_version"], r["gate_verdict"], where.get(r["session"], "development"))
        groups.setdefault(key, []).append(r)
    cells = [{**dict(zip(CELL_KEYS, key)), **score_cell(group, cfg)} for key, group in sorted(groups.items())]
    return {"cells": cells, "split": split, "excluded_non_live": excluded, "live_rows": len(live),
            "min_n": int(cfg["min_n"]), "min_n_source": "config/validation.yaml reporting.min_n",
            "multiple_comparisons": MULTIPLE_COMPARISONS}


def _rows(conn, session: str | None = None) -> list[dict]:
    sql = "SELECT * FROM paper_ledger" + (" WHERE session=?" if session else "") + " ORDER BY session, entry_at, idea_id"
    return [dict(r) for r in conn.execute(sql, (session,) if session else ())]


def _envelope(**body) -> dict:
    return {"schema": SCHEMA_VERSION, "label": LABEL, "basis": "PAPER", "simulated": True, "decision_support_only": True,
            "orders": "none: the paper ledger never places, modifies or cancels an order", "note": NOTE, **body}


def unavailable(reason: str) -> dict:
    return _envelope(status="UNAVAILABLE", reason=reason)


def scores_view(ledger: PaperLedger) -> dict:
    """GET body: every cell's honest block. Read only (never creates the ledger file)."""
    if not ledger.exists():
        return unavailable("the paper ledger has not been built yet (nightly batch job paper_ledger)")
    with ledger.read() as conn:
        rows = _rows(conn)
        runs = [dict(r) for r in conn.execute("SELECT session, built_at, rows, live_rows, open_rows FROM paper_ledger_runs"
                                              " ORDER BY session")]
    return _envelope(status="OK", sessions=[r["session"] for r in runs], runs=runs, **score(rows))


def session_view(ledger: PaperLedger, session: str) -> dict:
    """GET body: the ledger rows of one session (LIVE and non-LIVE, each with its provenance). Read only."""
    if not ledger.exists():
        return unavailable("the paper ledger has not been built yet (nightly batch job paper_ledger)")
    with ledger.read() as conn:
        rows = _rows(conn, session)
        run = conn.execute("SELECT session, built_at, rows, live_rows, open_rows FROM paper_ledger_runs WHERE session=?",
                           (session,)).fetchone()
    if run is None:
        return _envelope(status="UNAVAILABLE", session=session, reason="no paper ledger run for this session", items=[])
    import json
    for r in rows:
        r["targets"] = json.loads(r.pop("targets_json") or "[]")
        r["levels_valid"] = bool(r["levels_valid"])
    return _envelope(status="OK", session=session, run=dict(run), items=rows)
