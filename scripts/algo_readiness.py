#!/usr/bin/env python3
"""Algo readiness report (owner question 19 Nov 2026: "how ready are we towards automated algo trading, portfolio
optimisation, money management and lot sizing?"). INFORMATION ONLY.

It prints one matrix (component -> PASS / PARTIAL / NOT READY / NOT MEASURED with its evidence and gap) and the numeric
gate (criterion, threshold, where the threshold comes from, how it is measured here, the value now), from READ-ONLY
GETs of the live app (production's origin from deploy/docker/environments.json, the one front door). It is not a gate: nothing reads its result,
it changes no setting and no order. Orders are staged and owner-gated (CLAUDE.md, D-015); this report is a reader: it
has no HTTP method but GET, imports no Kite client and holds no credential. The order layer it measures readiness for
is a design the owner approved on 21 Nov 2026 with ONLY stage 0 built (docs/ARCHITECTURE.md section 14, D-015): the dry-run
order path with its pre-trade controls, risk engine and reconciliation plan; no order service exists.

Honest labels: a threshold marked CITED comes from a file or source named beside it; every other threshold is a
PROPOSAL (UNCALIBRATED) for the owner to decide, never a market rule. A source that does not answer is NOT MEASURED,
never a guessed pass.

Usage:  python scripts/algo_readiness.py [--base <origin>] [--json]
Test:   tests/ops/test_algo_readiness.py (mocked reads, no network)."""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
# T-1575: the live app's origin from the one list of environments, never a literal address
BASE = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]["url"]
TIMEOUT_SECONDS = 60
PASS, PARTIAL, NOT_READY, NOT_MEASURED = "PASS", "PARTIAL", "NOT READY", "NOT MEASURED"
LABEL = ("ALGO READINESS (information only): no order is placed, modified or cancelled by this report or by any part "
         "of MarketMind; thresholds marked UNCALIBRATED are proposals for the owner, not market rules")
CITED_VALIDATION = "CITED: core/config/validation.yaml"
PROPOSAL = "UNCALIBRATED proposal"
SIZING_RISK_PCT = 1.0   # proposal only: the fixed fraction of capital one trade may risk (UNCALIBRATED, owner decides)

# the gate: (id, stage, criterion, threshold text, source, how it is measured here)
GATE = (
    ("G0.1", "G0 start building (shadow only)", "owner decisions recorded: account, capital, max daily loss, families",
     "4 of 4 recorded", PROPOSAL, "owner answer on the board; risk-budget 'confirmed' flag"),
    ("G0.2", "G0 start building (shadow only)", "decision that supersedes D-006 / D-013 for the automation path only "
     "(a daily-loss and a per-trade limit that BLOCK an order)", "recorded", PROPOSAL, "docs/DECISIONS.md row"),
    ("G0.3", "G0 start building (shadow only)", "a family worth automating, or the owner's written choice to build the "
     "plumbing first", "1 family at SMALL EDGE or better, or owner note", PROPOSAL, "research-loop tiers"),
    ("G1.1", "G1 shadow -> tiny live (owner approves each order)", "deflated Sharpe of the family", ">= 0.95",
     CITED_VALIDATION + " backtest_gate.dsr_min (convention of Bailey and Lopez de Prado 2014, not set by the paper)",
     "backtest gate report / research-loop PROVEN tier"),
    ("G1.2", "G1 shadow -> tiny live (owner approves each order)", "labelled trades of the family, development and holdout",
     ">= 200 each, >= 40 sessions", CITED_VALIDATION + " minimum_sample", "backtest families view"),
    ("G1.3", "G1 shadow -> tiny live (owner approves each order)", "forward paper sessions of the family", ">= 60",
     PROPOSAL, "paper-scorecard sessions"),
    ("G1.4", "G1 shadow -> tiny live (owner approves each order)", "forward paper net R per trade, lower 95% bound",
     "> 0", PROPOSAL, "research-loop report best[].expectancy_r_ci"),
    ("G1.5", "G1 shadow -> tiny live (owner approves each order)", "live paper record vs replay of the same sessions",
     "no group flagged (fdr q 0.10)", "CITED: research-loop drift basis", "research-loop drift.flagged"),
    ("G1.6", "G1 shadow -> tiny live (owner approves each order)", "shadow dry-run sessions with orders built, 0 duplicate "
     "orders, every refusal explained", ">= 20 sessions", PROPOSAL, "/api/trades/dry-run/summary per session"),
    ("G1.7", "G1 shadow -> tiny live (owner approves each order)", "capital vs the smallest lot's stop loss at the "
     f"proposed risk of {SIZING_RISK_PCT:g}% per trade", "capital >= worst 1-lot loss / risk fraction", PROPOSAL,
     "risk-budget equity; worst closed dry-run loss"),
    ("G1.8", "G1 shadow -> tiny live (owner approves each order)", "order-path controls built and drilled: price band "
     "or circuit check, market-hours guard, broker reconciliation, restart recovery, service-down stops orders",
     "5 of 5, drill logged", PROPOSAL, "tests plus a drill log (stage 0: tests on the dry-run record)"),
    ("G1.9", "G1 shadow -> tiny live (owner approves each order)", "Kite static IP registered for order calls",
     "registered", "CITED: support.zerodha.com static-ip (mandatory for API orders from 1 Apr 2026)",
     "owner action; not readable here"),
    ("G2.1", "G2 tiny live -> supervised automation", "live fills at tiny size", ">= 100 fills, >= 40 sessions", PROPOSAL,
     "broker order book (read-only)"),
    ("G2.2", "G2 tiny live -> supervised automation", "real slippage per fill vs the modelled slippage",
     "mean <= 1.5 x modelled over >= 30 fills", PROPOSAL, "dry-run model vs order-history fills"),
    ("G2.3", "G2 tiny live -> supervised automation", "live net R per trade, lower 95% bound", "> 0", PROPOSAL,
     "personal record / order history"),
    ("G2.4", "G2 tiny live -> supervised automation", "unexplained order, position or fill differences vs the broker",
     "0 over 20 sessions", PROPOSAL, "reconciliation job (not built)"),
    ("G2.5", "G2 tiny live -> supervised automation", "limit breaches and max drawdown", "0 breaches; drawdown <= the "
     "owner's cap", PROPOSAL, "risk engine log (not built)"),
    ("G2.7", "G2 tiny live -> supervised automation", "broker-side rejected-order rate; rejects caused by our own rules "
     "(band, lot, margin)", "<= 2% of orders; 0 own-rule rejects", PROPOSAL, "orders ledger (not built)"),
    ("G2.8", "G2 tiny live -> supervised automation", "max daily loss, enforced in code (owner decides the figure)",
     "proposal 2% of capital, never breached", PROPOSAL, "risk engine log (not built)"),
    ("G2.9", "G2 tiny live -> supervised automation", "drawdown stop (halts until the owner re-arms)",
     "proposal 10% peak to trough", PROPOSAL, "risk engine log (not built)"),
    ("G2.6", "G2 tiny live -> supervised automation", "orders per second", "<= 1 (the exchange threshold for "
     "registration is 10 a second)", "CITED: SEBI circular 4 Feb 2025 para I(c); threshold value: Zerodha Z-Connect "
     "6 May 2025 and kite.trade forum (NSE circular text UNVERIFIED)", "pacing config min_seconds_between_orders"),
)


# -- reads ----------------------------------------------------------------------------------------------------------
def http_get(base: str, path: str) -> Any | None:
    """One GET of the live app: the parsed JSON, or None when it does not answer or answers something unreadable."""
    request = urllib.request.Request(base.rstrip("/") + path, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:   # noqa: S310 (fixed local origin)
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def gather(get: Callable[[str], Any | None]) -> dict:
    """Every read the matrix needs (GET only). ``dry_run`` maps a session to its dry-run summary."""
    scorecard = get("/api/ideas/paper-scorecard")
    sessions = [str(s) for s in ((scorecard or {}).get("sessions") or [])]
    return {"research": get("/api/ideas/research-loop"), "scorecard": scorecard,
            "risk_budget": get("/api/ideas/risk-budget"), "families": get("/api/ideas/backtest/view/families"),
            "paper_capital": get("/api/ideas/paper-capital"),
            "dry_run": {s: get(f"/api/trades/dry-run/summary?session={s}") for s in sessions}}


# -- measures (pure) ------------------------------------------------------------------------------------------------
def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def edge_measure(research: Any) -> dict:
    """What the research loop says about edge: idea types on paper and proven, grade counts of the research cells, the
    nightly search's candidates and the best paper family with its interval."""
    r = _dict(research)
    if not r:
        return {}
    lines = _dict(r.get("report")).get("lines") or []
    match = next((re.search(r"(\d+) idea types on paper; (\d+) proven", str(x)) for x in lines
                  if re.search(r"idea types on paper", str(x))), None)
    cells = _dict(r.get("research_rules")).get("market_cells") or []
    tiers: dict[str, int] = {}
    for cell in cells:
        tier = str(_dict(cell).get("tier") or "?")
        tiers[tier] = tiers.get(tier, 0) + 1
    best = [_dict(b) for b in (_dict(r.get("report")).get("best") or [])]
    top = max(best, key=lambda b: _num(b.get("expectancy_r")) if _num(b.get("expectancy_r")) is not None else -9,
              default={})
    drift = _dict(r.get("drift"))
    return {"types_on_paper": int(match.group(1)) if match else None, "types_proven": int(match.group(2)) if match else None,
            "cell_tiers": tiers, "cells": len(cells), "tries": _dict(r.get("research_rules")).get("tries_counted"),
            "candidates_tonight": len(r.get("candidates") or []), "drift_flagged": drift.get("flagged"),
            "best_family": top.get("family"), "best_r": _num(top.get("expectancy_r")),
            "best_ci": top.get("expectancy_r_ci"), "best_closed": top.get("closed")}


def dry_run_measure(dry_run: Any) -> dict:
    """Shadow dry-run record over the sessions asked: sessions with orders, refusals, simulated fills, mean slippage
    and the worst closed idea (gross rupees, one lot as the ledger sized it)."""
    sessions = {s: _dict(v) for s, v in _dict(dry_run).items() if _dict(v)}
    if not sessions:
        return {}
    with_orders = {s: v for s, v in sessions.items() if (_num(v.get("orders_built")) or 0) > 0}
    worst = None
    for v in with_orders.values():
        for idea in v.get("ideas") or []:
            loss = _num(_dict(idea).get("gross_rupees"))
            if loss is not None and (worst is None or loss < worst):
                worst = loss
    slips = [_num(v.get("slippage_points_mean")) for v in with_orders.values()]
    slips = [s for s in slips if s is not None]
    return {"sessions_read": len(sessions), "sessions_with_orders": len(with_orders),
            "orders_built": sum(int(_num(v.get("orders_built")) or 0) for v in with_orders.values()),
            "orders_refused": sum(int(_num(v.get("orders_refused")) or 0) for v in with_orders.values()),
            "simulated_fills": sum(int(_num(v.get("simulated_fills")) or 0) for v in with_orders.values()),
            "slippage_points_mean": round(sum(slips) / len(slips), 4) if slips else None,
            "worst_closed_gross_rupees": worst, "orders_sent": sum(int(_num(v.get("orders_sent")) or 0)
                                                                   for v in sessions.values())}


def capital_measure(risk_budget: Any, worst_loss: float | None) -> dict:
    """The capital base and what the smallest lot's worst closed loss means against it, plus the capital a fixed fraction
    of SIZING_RISK_PCT per trade would need."""
    equity = _num(_dict(risk_budget).get("equity"))
    out = {"equity": equity, "enforced": _dict(risk_budget).get("enforced"), "worst_loss": worst_loss}
    if equity and worst_loss is not None and worst_loss < 0:
        out["worst_loss_pct_of_equity"] = round(-worst_loss / equity * 100, 1)
        out["capital_needed_for_risk_pct"] = round(-worst_loss / (SIZING_RISK_PCT / 100.0))
    return out


def paper_capital_measure(view: Any) -> dict:
    """The owner's paper capital scenario (GET /api/ideas/paper-capital: the stored paper ledger replayed on 1-5 lakh with
    fixed-fraction risk): the chosen capital's risk budget, ideas taken and skipped, drawdown and worst day, and what one
    lot risks against the risk budget, the heat cap and the daily loss limit. {} when the read is missing or not OK
    (the live build may not carry the route yet): NOT MEASURED, never guessed."""
    v = _dict(view)
    if v.get("status") != "OK":
        return {}
    capital, rules, total = _num(v.get("capital_rupees")), _dict(v.get("rules")), _dict(v.get("total"))
    instruments = [_dict(i) for i in v.get("instruments") or []]
    ideas = sum(int(_num(i.get("ideas")) or 0) for i in instruments)
    passing = sum(int(_num(_dict(i.get("pass_by_capital")).get(str(int(capital or 0)))) or 0) for i in instruments)
    risks: list[float] = []
    for i in instruments:
        risks += [_num(i.get("one_lot_risk_rupees")) or 0.0] * int(_num(i.get("ideas")) or 0)
    risks.sort()
    median_risk = risks[len(risks) // 2] if risks else None
    heat = capital * (_num(rules.get("heat_cap_pct")) or 0) / 100 if capital else None
    daily = capital * (_num(rules.get("daily_loss_limit_pct")) or 0) / 100 if capital else None
    pct = _num(rules.get("risk_per_trade_pct"))
    return {"capital": capital, "risk_pct": pct, "risk_budget": _num(rules.get("risk_budget_rupees")),
            "heat_cap_rupees": heat, "day_limit_rupees": daily, "ideas": _num(total.get("ideas")),
            "taken": _num(total.get("taken")), "skipped": total.get("skipped"),
            "net_rupees": _num(total.get("net_rupees")), "max_drawdown_pct": _num(total.get("max_drawdown_pct")),
            "worst_day": total.get("worst_day"), "sessions": _dict(v.get("sessions")).get("count"),
            "option_ideas": ideas, "option_ideas_one_lot_fits": passing, "median_one_lot_risk": median_risk,
            "capital_for_median_lot": round(median_risk / (pct / 100)) if median_risk and pct else None,
            "one_lot_over_daily_limit": bool(median_risk and daily and median_risk > daily),
            "one_lot_over_heat_cap": bool(median_risk and heat and median_risk > heat)}


def certified_families(families: Any) -> int | None:
    rows = _dict(_dict(families).get("families")).get("rows")
    if not isinstance(rows, list):
        return None
    return sum(1 for r in rows if str(_dict(r).get("certification") or "").upper() in ("CERTIFIED", "APPROVED"))


# -- the matrix -----------------------------------------------------------------------------------------------------
def _row(component: str, status: str, evidence: str, gap: str) -> dict:
    return {"component": component, "status": status, "evidence": evidence, "gap": gap}


def matrix(reads: dict) -> list[dict]:
    edge, dry = edge_measure(reads.get("research")), dry_run_measure(reads.get("dry_run"))
    cap = capital_measure(reads.get("risk_budget"), dry.get("worst_closed_gross_rupees"))
    paper_sessions = len(_dict(reads.get("scorecard")).get("sessions") or []) if reads.get("scorecard") else None
    certified = certified_families(reads.get("families"))
    rows: list[dict] = []

    if not edge:
        rows.append(_row("Edge (a family with out-of-sample edge)", NOT_MEASURED, "research-loop did not answer",
                         "start the stack and re-run"))
    else:
        proven = edge["types_proven"] or 0
        no_edge = edge["cell_tiers"].get("NO EDGE", 0)
        status = PASS if proven and (certified or 0) else NOT_READY
        rows.append(_row(
            "Edge (a family with out-of-sample edge)", status,
            f"{edge['types_on_paper']} idea types on paper, {proven} proven; {no_edge} of {edge['cells']} research cells NO EDGE "
            f"(none PROVEN or SMALL EDGE); {edge['tries']} tries counted; certified families: {certified}; "
            f"candidates tonight: {edge['candidates_tonight']}; best paper family {edge['best_family']} "
            f"{edge['best_r']} R, interval {edge['best_ci']} (n {edge['best_closed']})",
            "no family reaches deflated Sharpe >= 0.95 or a positive lower bound; EMA44 is negative after all costs"))

    if paper_sessions is None:
        rows.append(_row("Forward paper record", NOT_MEASURED, "paper-scorecard did not answer", "re-run"))
    else:
        need = 60
        status = PASS if paper_sessions >= need else (PARTIAL if paper_sessions >= need // 2 else NOT_READY)
        rows.append(_row("Forward paper record", status,
                         f"{paper_sessions} paper sessions on file (6-19 Nov 2026); drift flagged: {edge.get('drift_flagged')}",
                         f"proposal {need} sessions per family (UNCALIBRATED); per-family trade counts are far lower"))

    if not dry:
        rows.append(_row("Execution realism", NOT_MEASURED, "dry-run summary did not answer", "re-run"))
    else:
        rows.append(_row(
            "Execution realism (spread, slippage, fills)", PARTIAL if dry["simulated_fills"] else NOT_READY,
            f"dry-run: {dry['sessions_with_orders']} session(s) with orders, {dry['orders_built']} built, "
            f"{dry['orders_refused']} refused, {dry['simulated_fills']} simulated fills, mean slippage "
            f"{dry['slippage_points_mean']} points (SIMULATED), orders actually sent: {dry['orders_sent']}",
            "slippage is a model on recorded quotes; no real fill exists to compare (NOT MEASURED); modelled option prices "
            "are an upper bound (recorded prices lost about 94-261 rupees more per trade)"))

    rows += [
        _row("Order-path safety", PARTIAL,
             "built in the dry-run path (stage 0 of D-015, tested, nothing is sent): kill switch (dry_run_only), one order per "
             "idea-leg and one entry per identical request, tag of at most 20 alphanumeric characters, pacing >= 1 s plus a "
             "rate planner (Kite 10 a second, 400 a minute, 5000 a day, 25 modifications per order), session guard "
             "(shared.session: continuous session only, not the pre-open), price-band and tick check, freeze-quantity "
             "refusal with the split plan, market-protection rules (0 rejected), broker-reply states (429 back-off, "
             "reject, unknown, halt), reconciliation plan on the dry-run record, 20 entries and 500000 rupees a day; "
             "guard tests tests/ops/test_t2498_no_order_path.py (no order call anywhere)",
             "missing: the day's price band is not known to the repo (no dated band facts), so every order is refused "
             "'band not known' until a quote's circuit limits reach the paper row; freeze limits only for the NSE indices; "
             "restart recovery against the broker and a service-down stop; reconciliation has no broker order book to "
             "read; the stage-1 order layer does not exist (docs/ARCHITECTURE.md section 14, D-015: stages 1 and 2 wait "
             "for the readiness gate)"),
        _row("Risk engine", NOT_READY if cap.get("enforced") is not True else PARTIAL,
             f"risk-budget enforced: {cap.get('enforced')} (personal limits are advisory, D-006; backtests never block, D-013); "
             "alert-quality gates fail closed; portfolio stress and correlation exist for the owner's own positions; a pure "
             "risk engine (trades/risk_engine.py) judges every dry-run order: per-trade risk, daily loss, heat cap, open "
             "lots, drawdown halt, kill switch, limits from the 1 lakh capital scenario (UNCALIBRATED), simulated only",
             "the engine blocks no real order (none exists); the daily-loss, heat, drawdown and open-lot values are "
             "UNCALIBRATED; no expiry-day rule; the supersession of D-006 / D-013 for the automation path is an owner "
             "decision still to record (G0.2)"),
    ]
    pc = paper_capital_measure(reads.get("paper_capital"))
    if pc:
        paper = (f"paper capital {pc['capital']:.0f} rupees at {pc['risk_pct']}% risk (budget {pc['risk_budget']} rupees): "
                 f"{pc['taken']} of {pc['ideas']} ideas taken in {pc['sessions']} sessions, skipped {pc['skipped']}; "
                 f"net {pc['net_rupees']} rupees, max drawdown {pc['max_drawdown_pct']}%, worst day {pc['worst_day']}; "
                 f"median one-lot stop risk {pc['median_one_lot_risk']} rupees vs heat cap {pc['heat_cap_rupees']} and daily "
                 f"loss limit {pc['day_limit_rupees']} rupees (both UNCALIBRATED); {pc['option_ideas_one_lot_fits']} of "
                 f"{pc['option_ideas']} option ideas fit one lot in the risk budget; capital where the median lot fits "
                 f"{pc['capital_for_median_lot']} rupees")
    else:
        paper = "paper-capital scenarios NOT MEASURED (GET /api/ideas/paper-capital missing: not on the live build yet)"
    sizing = paper + "; " + ((f"equity {cap.get('equity')} rupees (Kite margins); worst closed 1-lot dry-run loss {cap.get('worst_loss')} "
              f"= {cap.get('worst_loss_pct_of_equity')}% of equity; capital needed for {SIZING_RISK_PCT:g}% risk per trade "
              f"{cap.get('capital_needed_for_risk_pct')} rupees") if cap.get("equity") else "Kite equity not readable")
    rows += [
        _row("Money management and lot sizing", NOT_READY,
             "lot sizes by date from the catalogue; Kite margin and charges calculations (read-only); fixed-fraction and "
             "Kelly reports in core/backtest/core/sizing.py (report only, martingale refused); " + sizing,
             "no live sizing rule (risk percent removed, T-882); the smallest lot risks more than the risk budget, the heat "
             "cap and the daily loss limit of a 1 lakh start, so one stopped-out lot breaches the day limit; the dry-run "
             "caps (20 entries, 500000 rupees a day) exceed the capital; per-index and per-stock caps not defined"),
        _row("Portfolio optimisation", NOT_READY,
             "inputs: index and stock correlations and betas (portfolio_risk), volatility, Monte Carlo and jump simulation "
             "(core/backtest/quant), stress tables",
             "no allocator; no usable strategy return series (a few families, weeks of paper) to estimate covariance; "
             "optimising on this history would fit noise"),
        _row("Data integrity", PARTIAL,
             "capture check and recovery (live_reconcile, capture_recover), one session owner (core/shared/session.py: "
             "holidays, special sessions, closing auction), F&O membership point in time",
             "bhavcopy gaps 2016 and 2021 listed; recovery is a fill from history, a loss still not recovered is an alert; "
             "option prices in backtests are modelled"),
        _row("Monitoring and alerting", PARTIAL,
             "host watchdog heals services, morning go/no-go, capture and perf alerts, /api/trades/health",
             "nothing stops an order when a service or the feed is down, because no order path exists; needs a dead-man switch "
             "and a feed-freshness check inside the order path"),
        _row("Infrastructure", NOT_READY,
             "Docker stack on the owner's PC; Kite allows one session per API key (a dev login logs the live machine out); "
             "two accounts are registered",
             "static IP for order calls is mandatory since 1 Apr 2026 (Zerodha) and is not registered yet (owner: shared at "
             "the weekend); a home connection needs a fixed address or a hosted egress; one change per calendar week"),
        _row("Security", PARTIAL,
             "secrets only in the server's Kite env file; no order code in any service (guard); read-only Kite allowlist",
             "an order-capable token is a new class of secret: separate key, order service isolated, never in the web app"),
        _row("Compliance and audit logs", PARTIAL,
             "every dry-run order stored with request, simulated response, tag and refusal reason",
             "exchange algo-ID tagging is done by the broker (SEBI 4 Feb 2025 para II b); how Kite exposes it is UNVERIFIED"),
        _row("Owner operating process", NOT_READY,
             "decision support only; owner approves nothing that sends an order today",
             "approval step per order, daily start and stop ritual, and the decisions in the roadmap are not defined"),
    ]
    return rows


def gate_current(reads: dict) -> dict[str, str]:
    """The value now of each measurable gate criterion; anything not measurable here says NOT MEASURED."""
    edge, dry = edge_measure(reads.get("research")), dry_run_measure(reads.get("dry_run"))
    cap = capital_measure(reads.get("risk_budget"), dry.get("worst_closed_gross_rupees"))
    sessions = len(_dict(reads.get("scorecard")).get("sessions") or []) if reads.get("scorecard") else None
    certified = certified_families(reads.get("families"))
    cur = {g[0]: NOT_MEASURED for g in GATE}
    cur["G0.1"] = "0 of 4 recorded (risk-budget confirmed: " + str(_dict(reads.get("risk_budget")).get("confirmed")) + ")"
    cur["G0.2"] = "not recorded (D-006 and D-013 stand)"
    if edge:
        cur["G0.3"] = f"{edge['types_proven']} proven types; research cells {edge['cell_tiers']}"
        cur["G1.1"] = f"0 families at DSR >= 0.95 ({edge['types_proven']} proven; certified: {certified})"
        cur["G1.4"] = f"best {edge['best_family']} {edge['best_r']} R, interval {edge['best_ci']}"
        cur["G1.5"] = f"flagged: {edge['drift_flagged']}"
    if certified is not None:
        cur["G1.2"] = f"certified families (the gate's own verdict on these samples): {certified}"
    if sessions is not None:
        cur["G1.3"] = f"{sessions} paper sessions (family counts lower)"
    if dry:
        cur["G1.6"] = f"{dry['sessions_with_orders']} session(s) with orders"
        cur["G2.6"] = "1 per second by config (dry run); no live order exists"
    pc = paper_capital_measure(reads.get("paper_capital"))
    if pc and pc.get("capital_for_median_lot"):
        cur["G1.7"] = (f"paper capital {pc['capital']:.0f} vs {pc['capital_for_median_lot']} for the median lot at "
                       f"{pc['risk_pct']}% risk; {pc['option_ideas_one_lot_fits']} of {pc['option_ideas']} option ideas fit")
    elif cap.get("capital_needed_for_risk_pct"):
        cur["G1.7"] = f"capital {cap['equity']} vs needed {cap['capital_needed_for_risk_pct']}"
    cur["G1.8"] = ("3 of 5 built as tested pure code on the dry-run record (market-hours guard, price-band check that "
                   "refuses 'band not known' until a band feed exists, reconciliation plan); restart recovery and the "
                   "service-down stop are not built; no drill logged")
    cur["G1.9"] = "pending (owner: shared at the weekend); not readable here"
    cur["G2.1"] = "0 live fills (no order path)"
    cur["G2.2"] = "0 real fills; dry-run slippage is simulated"
    cur["G2.4"] = "reconciliation plan built on the dry-run record only; no broker orders to compare"
    cur["G2.5"] = "risk engine built (pure, dry-run verdicts only); no live limit log"
    cur["G2.7"] = "no live orders: not measurable (the dry-run refuses own-rule breaches before any send)"
    cur["G2.8"] = "daily loss limit in the risk engine (dry-run verdicts only, 2% of capital UNCALIBRATED); not live"
    cur["G2.9"] = "drawdown halt in the risk engine (dry-run verdicts only, 10% UNCALIBRATED); not live"
    return cur


def build(reads: dict) -> dict:
    rows = matrix(reads)
    cur = gate_current(reads)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"label": LABEL, "orders": "none: this report only reads", "counts": counts, "matrix": rows,
            "gate": [{"id": g[0], "stage": g[1], "criterion": g[2], "threshold": g[3], "source": g[4], "measured_by": g[5],
                      "current": cur[g[0]]} for g in GATE]}


def text(report: dict) -> str:
    out = [report["label"], "", "READINESS MATRIX  " + "  ".join(f"{k}: {v}" for k, v in sorted(report["counts"].items()))]
    for r in report["matrix"]:
        out += [f"[{r['status']:<12}] {r['component']}", f"    evidence: {r['evidence']}", f"    gap:      {r['gap']}"]
    out += ["", "GATE (thresholds CITED or UNCALIBRATED proposals)"]
    stage = None
    for g in report["gate"]:
        if g["stage"] != stage:
            stage = g["stage"]
            out.append(stage)
        out += [f"  {g['id']} {g['criterion']}", f"      threshold: {g['threshold']}  [{g['source']}]",
                f"      now: {g['current']}"]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = build(gather(lambda path: http_get(args.base, path)))
    print(json.dumps(report, indent=1) if args.json else text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
