"""The certification rule of a multi-leg Strategy idea family (owner 16 Nov 2026): Not certified -> Paper record ->
Certifiable -> Certified (the owner approves) -> Takeable. Decision support only: nothing here places, sizes or orders.

A family is one research template on one index (gate-store family ``MULTILEG_<TEMPLATE>``, side = the index, market
type ALL, layer ``certification.layer``). Its evidence is the LIVE paper record only (ideas.paper_multileg: every Strategy
idea the Desk showed, followed on its recorded quotes by backtest.multileg_quotes), never a replay or a model.

The rule (config/multileg_certification.yaml ``certification``, UNCALIBRATED), on the stress-cost net of closed trades:

* development = the paper sessions before the frozen out-of-sample window: at least ``min_sessions`` sessions and
  ``min_trades`` closed trades; mean net per trade above 0 with a session-clustered t at least the Bonferroni bound of
  ``alpha`` over the variants tried (grade PROVEN; SMALL EDGE below it with t >= ``small_edge_t``; else NO EDGE); max
  drawdown and worst single loss within their shares of the mean margin blocked;
* the window ``holdout_from`` .. ``holdout_to`` is read ONCE, after its last day and only when development passes: the
  read is appended to the holdout ledger (backtest.core.holdout_once.record_read) and recorded as the family's
  certification in the gate store (CERTIFIED when the window's mean stress net is above 0 on at least
  ``holdout_min_trades`` trades, else NOT_CERTIFIED). A family with any earlier certification is never read again;
* the system says "certifiable" only. The family becomes takeable when the owner approves that CERTIFIED record through
  the existing approval (``approve`` below calls backtest.core.approvals.approve_cell, the write of ``certify approve`` and
  of the go-live button; a withdraw / suspend goes through approvals.act). ``switch`` reads it (manifest.go_live_switch).

Research outputs beside the rule (labelled SIMULATED / MODEL, never part of it): Monte Carlo risk of the paper outcomes
(backtest.quant.montecarlo + risk) and, for a credit structure, its implied against forecast variance
(backtest.quant.volatility).

    python -m backtest.multileg_certify show
    python -m backtest.multileg_certify approve IRON_CONDOR NIFTY --ref "owner, <date>: <words>"
    python -m backtest.multileg_certify withdraw IRON_CONDOR NIFTY --reason "why"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import statistics
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import NormalDist

from backtest import multileg_quotes as mq

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

FAMILY_PREFIX = "MULTILEG_"
REPORT = Path("backtest") / "multileg_quotes" / "certification.json"   # under the backtest data root
NOT_CERTIFIED, PAPER, WAITS, CERTIFIABLE, FAILED, TAKEABLE, HELD = (
    "NOT_CERTIFIED", "PAPER_RECORD", "WAITS_FOR_HOLDOUT", "CERTIFIABLE", "FAILED_HOLDOUT", "TAKEABLE", "APPROVAL_HELD")
PROVEN, SMALL_EDGE, NO_EDGE = "PROVEN", "SMALL EDGE", "NO EDGE"
# Hook (16 Nov 2026): the backtest-correctness agent is building ONE dated holdout table; until it is on develop the
# multi-leg window is read once through the existing holdout ledger (holdout_once.LEDGER when None).
HOLDOUT_LEDGER: Path | None = None
NAMES = {"IRON_CONDOR": "iron condor", "LONG_STRADDLE": "long straddle", "BULL_CALL_DEBIT": "bull call spread",
         "BEAR_PUT_DEBIT": "bear put spread", "BULL_PUT_CREDIT": "bull put spread", "BEAR_CALL_CREDIT": "bear call spread"}


def family_of(template: str) -> str:
    return f"{FAMILY_PREFIX}{template}"


def cell_key(template: str, underlying: str) -> str:
    return f"{template}|{underlying}"


def load_config(path: Path | None = None) -> dict:
    """The whole config/multileg_certification.yaml (``quote_record`` and ``certification``), checked."""
    cfg = mq.load_config(path)
    c = cfg.get("certification") or {}
    try:
        ok = (int(c["min_sessions"]) >= 1 and int(c["min_trades"]) >= 1 and 0 < float(c["alpha"]) < 1
              and float(c["max_drawdown_share_of_margin"]) > 0 and float(c["worst_loss_share_of_margin"]) > 0
              and date.fromisoformat(str(c["holdout_from"])) <= date.fromisoformat(str(c["holdout_to"]))
              and int(c["holdout_min_trades"]) >= 1 and str(c["layer"]))
    except (KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise mq.ConfigError("certification: min_sessions, min_trades, alpha in (0, 1), the two margin shares, "
                             "holdout_from <= holdout_to, holdout_min_trades and layer are required")
    return cfg


def version(cfg: dict, templates: dict) -> str:
    """The certification version: the rule, the quote record settings and the researched templates (a change of any is
    a new version; an approval is bound to one)."""
    body = json.dumps({"cfg": cfg, "templates": templates}, sort_keys=True, default=str).encode()
    return "ml-" + hashlib.sha256(body).hexdigest()[:10]


# ── the rule ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _day(row: dict) -> str:
    return str(row.get("decided_at") or "")[:10]


def clustered_t(rows: list[dict]) -> tuple[float | None, float | None, int]:
    """(mean stress net per trade, session-clustered t of the per-session mean, sessions): the trades of one session
    are one observation (they share the day's market)."""
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(_day(r), []).append(float(r["net_stress"]))
    if not by:
        return None, None, 0
    mean = statistics.fmean(x for xs in by.values() for x in xs)
    days = [statistics.fmean(xs) for xs in by.values()]
    if len(days) < 2:
        return mean, None, len(days)
    sd = statistics.stdev(days)
    t = (statistics.fmean(days) / (sd / math.sqrt(len(days)))) if sd > 0 else (math.inf if statistics.fmean(days) > 0
                                                                             else -math.inf)
    return mean, t, len(days)


def required_t(alpha: float, variants: int) -> float:
    """One-sided Bonferroni bound: z at 1 - alpha / variants."""
    return NormalDist().inv_cdf(1 - float(alpha) / max(int(variants), 1))


def grade(mean: float | None, t: float | None, need: float, small: float) -> str:
    if mean is None or t is None or mean <= 0:
        return NO_EDGE
    return PROVEN if t >= need else SMALL_EDGE if t >= small else NO_EDGE


def _stats(rows: list[dict]) -> dict:
    closed = sorted(rows, key=lambda r: (str(r.get("exit_day")), _day(r)))
    nets = [float(r["net_stress"]) for r in closed]
    margins = [float(r["margin"]) for r in closed if r.get("margin")]
    mean, t, sessions = clustered_t(closed)
    return {"trades": len(closed), "sessions": sessions, "mean": None if mean is None else round(mean, 2),
            "t": None if t is None or not math.isfinite(t) else round(t, 3), "t_raw": t,
            "total": round(sum(nets), 2), "worst": round(min(nets), 2) if nets else None,
            "max_drawdown": mq._max_drawdown(nets), "margin": round(statistics.fmean(margins), 2) if margins else None}


def evaluate(rows: list[dict], cfg: dict, *, today: date, variants: int) -> dict:
    """The development reading of one family's paper rows (closed, stress net known): {state, grade, checks, dev,
    holdout_due, words}. Never reads the holdout window (``read_holdout`` does, once)."""
    c = cfg["certification"]
    h_from, h_to = date.fromisoformat(str(c["holdout_from"])), date.fromisoformat(str(c["holdout_to"]))
    closed = [r for r in rows if r.get("outcome") in mq.CLOSED and isinstance(r.get("net_stress"), (int, float))]
    dev = [r for r in closed if _day(r) and date.fromisoformat(_day(r)) < h_from]
    s = _stats(dev)
    need = required_t(c["alpha"], variants)
    g = grade(s["mean"], s["t_raw"], need, float(c["small_edge_t"]))
    margin = s["margin"]
    checks = [
        ("sessions", s["sessions"] >= int(c["min_sessions"]), f"{s['sessions']} of {c['min_sessions']} sessions"),
        ("trades", s["trades"] >= int(c["min_trades"]), f"{s['trades']} of {c['min_trades']} trades"),
        ("net", s["mean"] is not None and s["mean"] > 0, "net positive after the stress costs"),
        ("edge", g == PROVEN, f"grade {g} (t {s['t']} against {need:.2f} for {variants} variants)"),
        ("drawdown", margin is not None and s["max_drawdown"] <= float(c["max_drawdown_share_of_margin"]) * margin,
         f"max drawdown within {c['max_drawdown_share_of_margin']} x margin"),
        ("worst", margin is not None and s["worst"] is not None
         and -s["worst"] <= float(c["worst_loss_share_of_margin"]) * margin,
         f"worst loss within {c['worst_loss_share_of_margin']} x margin")]
    passed = all(ok for _n, ok, _w in checks)
    s.pop("t_raw")
    state = NOT_CERTIFIED if not rows else WAITS if passed else PAPER
    return {"state": state, "grade": g, "required_t": round(need, 3), "variants": variants, "dev": s,
            "checks": [{"name": n, "ok": bool(ok), "words": w} for n, ok, w in checks], "development_passes": passed,
            "holdout_window": [h_from.isoformat(), h_to.isoformat()], "holdout_due": passed and today > h_to,
            "open": sum(1 for r in rows if r.get("state") == mq.FORMED and r.get("outcome") not in mq.CLOSED),
            "not_formed": sum(1 for r in rows if r.get("state") == mq.NOT_FORMED)}


def holdout_reading(rows: list[dict], cfg: dict) -> dict:
    """The out-of-sample window's figures (only ever computed by ``read_holdout``)."""
    c = cfg["certification"]
    lo, hi = str(c["holdout_from"]), str(c["holdout_to"])
    inside = [r for r in rows if r.get("outcome") in mq.CLOSED and isinstance(r.get("net_stress"), (int, float))
              and lo <= _day(r) <= hi]
    s = _stats(inside)
    s.pop("t_raw")
    s["passed"] = s["trades"] >= int(c["holdout_min_trades"]) and s["mean"] is not None and s["mean"] > 0
    s["sessions_read"] = sorted({_day(r) for r in inside})
    return s


def read_holdout(store, template: str, underlying: str, rows: list[dict], reading: dict, cfg: dict, ver: str,
                 now: datetime, ledger: Path | None = None) -> dict:
    """Read the family's out-of-sample window ONCE (module docstring) and record it; returns the gate-store row or
    {"waits": why}. Refused when development does not pass, the window has not ended, or the family has any earlier
    certification (the window is spent)."""
    from backtest.core import holdout_once
    from backtest.core.gate_rules import ALL_MARKETS
    c = cfg["certification"]
    family, layer = family_of(template), str(c["layer"])
    if not reading.get("holdout_due"):
        return {"waits": "the development record does not pass yet, or the window has not ended"}
    if store.first_certification(family, underlying, ALL_MARKETS, layer) is not None:
        return {"waits": "the window was already read for this family"}
    window = f"MULTILEG {family} {underlying} {layer}"
    try:
        holdout_once.record_read(window, str(c["holdout_from"]), "multi-leg certification (backtest.multileg_certify)",
                                 now.date().isoformat(), None, f"the paper record of {family} {underlying}",
                                 ledger=ledger or HOLDOUT_LEDGER)
    except holdout_once.LedgerNotWritable as exc:
        return {"waits": f"the holdout ledger cannot be written here ({exc}); not read"}
    held = holdout_reading(rows, cfg)
    row = {"family": family, "side": underlying, "market_regime": ALL_MARKETS, "layer": layer, "config_version": ver,
           "dev": reading["dev"], "holdout": held, "verdict": "CERTIFIED" if held["passed"] else "NOT_CERTIFIED",
           "evaluated_at": now.isoformat(), "holdout_sessions": held["sessions_read"]}
    store.record_certification(row)
    return row


def switch(store, template: str, underlying: str, cfg: dict, ver: str) -> dict:
    """The owner go-live switch of one family (backtest.core.manifest.go_live_switch over the gate store): ON only with a
    CERTIFIED record of this version that carries the owner's approval and no later withdraw / suspend. Read only."""
    from backtest.core.gate_rules import ALL_MARKETS
    from backtest.core.manifest import go_live_switch
    layer = str(cfg["certification"]["layer"])
    family = family_of(template)
    cert = store.certification(family, underlying, ALL_MARKETS, layer, ver)
    return go_live_switch(cert, store.latest_approval_action(family, underlying, ALL_MARKETS, layer) if cert else None)


# ── words ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _rupees(x) -> str:
    if x is None:
        return "unknown"
    return f"{'-' if x < 0 else ''}₹{abs(x):,.0f}"


def _d(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d %b %Y")


def words(state: dict, cfg: dict) -> str:
    """The family's state in one plain line (the Ideas row)."""
    c = cfg["certification"]
    dev = state.get("dev") or {}
    s = state.get("state")
    record = (f"Paper record: {dev.get('sessions', 0)} of {c['min_sessions']} sessions, {dev.get('trades', 0)} trades, "
              f"net {_rupees(dev.get('total'))} after costs")
    if s == TAKEABLE:
        return "Certified and approved by you: takeable"
    if s == HELD:
        return f"Certified, but your approval is on hold ({state.get('hold') or 'withdrawn'}): not takeable"
    if s == CERTIFIABLE:
        return f"Certifiable: passed its out-of-sample check; waits for your approval. {record}"
    if s == FAILED:
        return f"Failed its out-of-sample check: not certifiable. {record}"
    if s == WAITS:
        lo, hi = state["holdout_window"]
        return f"{record}: passes; waits for the out-of-sample check {_d(lo)} to {_d(hi)}"
    if s == PAPER:
        return f"{record}: not yet certifiable"
    return "Not certified: no paper record yet"


def final_state(reading: dict, cert: dict | None, sw: dict) -> dict:
    """The reading with the gate store's word on it: an out-of-sample verdict and the owner's switch decide the state."""
    out = dict(reading)
    if cert is not None:
        out["state"] = (TAKEABLE if sw.get("switch") == "ON" else HELD if sw.get("owner_hold")
                        else CERTIFIABLE) if cert.get("verdict") == "CERTIFIED" else FAILED
        out["certified_at"] = cert.get("evaluated_at")
        out["hold"] = (sw.get("owner_hold") or "").lower() or None
    out["takeable"] = out["state"] == TAKEABLE
    out["switch"] = {k: sw.get(k) for k in ("switch", "owner_approved", "approval_ref", "approved_at", "missing")}
    return out


# ── research outputs (labelled, never part of the rule) ───────────────────────────────────────────────────────────
def monte_carlo(rows: list[dict], margin: float | None, seed: int = 20261116, min_trades: int = 5) -> dict:
    """SIMULATED: 2000 paths resampling the paper record's session totals (stress net), strategy risk on the margin."""
    closed = [r for r in rows if r.get("outcome") in mq.CLOSED and isinstance(r.get("net_stress"), (int, float))]
    if len(closed) < min_trades or not margin:
        return {"state": "NOT RUN", "reason": f"needs {min_trades} closed trades and a margin (has {len(closed)})"}
    from backtest.quant import montecarlo, risk
    paths = montecarlo.empirical([r["net_stress"] for r in closed], [_day(r) for r in closed], n_paths=2000,
                                 seed=seed, values_are="net")
    out = risk.strategy_risk(paths, capital=float(margin), ruin_threshold=1.0)
    return {"state": "OK", "label": out["label"], "p_profit": out["p_profit"], "return": out["return"],
            "max_drawdown": out["max_drawdown"], "risk_of_ruin": out.get("risk_of_ruin"),
            "basis": "session totals of the paper record resampled (stationary blocks); capital = mean margin"}


def credit_iv_read(idea: dict, daily_closes: list[float], hold_sessions: int | None) -> dict:
    """MODEL: a credit structure's sold-leg implied variance over its hold against a forecast from the index's
    close-to-close daily variance (a cruder realised variance than an intraday sum; labelled). The ATM IV the idea was
    proposed on stands in for the sold strike's own IV (said in the caveats)."""
    if idea.get("net") != "CREDIT":
        return {"state": "NOT APPLICABLE", "reason": "a debit structure"}
    sold = next((x for x in idea.get("legs") or [] if x.get("side") == "SELL"), None)
    if sold is None or not idea.get("iv") or not idea.get("spot") or len(daily_closes) < 30:
        return {"state": "NOT RUN", "reason": "needs the sold leg, the IV, the spot and 30 stored day closes"}
    from backtest.quant import volatility
    from shared.contracts import strategy_math as sm
    from shared.contracts.strike_rules import years_to_expiry
    rv = [math.log(b / a) ** 2 for a, b in zip(daily_closes, daily_closes[1:]) if a > 0 and b > 0]
    decided = datetime.fromisoformat(str(idea.get("priced_at")))
    expiry = date.fromisoformat(str(idea["expiry"]))
    to_expiry = years_to_expiry(decided, expiry, str(idea.get("underlying")))
    hold_days = max(1, min(int(hold_sessions or 5), max((expiry - decided.date()).days, 1)))
    forecast = volatility.hold_forecast(rv, hold_share=1.0, horizon_days=hold_days, min_obs=30)
    out = volatility.implied_vs_forecast(iv=float(idea["iv"]), hold_years=min(hold_days * 1.4 / 365, to_expiry),
                                         forecast=forecast, spot=float(idea["spot"]), strike=float(sold["strike"]),
                                         years_to_expiry=to_expiry, rate=float(sm.load_config()["risk_free_rate"]), side=str(sold["type"]),
                                         atm_iv=float(idea["iv"]))
    out["caveats"] = [*out.get("caveats", []), "the ATM IV stands in for the sold strike's IV",
                      "forecast from close-to-close daily variance"]
    return out


# ── the nightly report ────────────────────────────────────────────────────────────────────────────────────────────
def report(rows: list[dict], cfg: dict, templates: dict, *, store, now: datetime, cells: list[tuple[str, str]],
           ideas: dict | None = None, closes: dict | None = None, ledger: Path | None = None) -> dict:
    """Evaluate every family of ``cells`` (template, index) on the paper ``rows``, read a due holdout once, attach the
    owner's switch and the research outputs. ``ideas``: the newest idea per cell (for the IV read); ``closes``: {index:
    stored day closes}. Returns the report written by ``write_report``."""
    from backtest.core.gate_rules import ALL_MARKETS
    ver = version(cfg, templates)
    layer = str(cfg["certification"]["layer"])
    out = {}
    for template, underlying in cells:
        mine = [r for r in rows if r.get("template") == template and r.get("underlying") == underlying]
        reading = evaluate(mine, cfg, today=now.date(), variants=len(cells))
        if reading["holdout_due"] and store is not None:
            reading["holdout_read"] = read_holdout(store, template, underlying, mine, reading, cfg, ver, now, ledger)
        cert = store.certification(family_of(template), underlying, ALL_MARKETS, layer, ver) if store else None
        sw = switch(store, template, underlying, cfg, ver) if store else {"switch": "OFF", "missing": "no gate store"}
        state = final_state(reading, cert, sw)
        state["words"] = words(state, cfg)
        state["monte_carlo"] = monte_carlo(mine, (state.get("dev") or {}).get("margin"))
        idea = (ideas or {}).get(cell_key(template, underlying))
        if idea is not None:
            state["iv_read"] = credit_iv_read(idea, (closes or {}).get(underlying) or [],
                                              ((templates.get(template) or {}).get("exits") or {}).get("time_stop_sessions"))
        out[cell_key(template, underlying)] = state
    return {"version": ver, "generated_at": now.isoformat(), "label": "PAPER / SIMULATED: never an order",
            "rule": cfg["certification"], "cells": out}


def write_report(root: Path, body: dict) -> Path:
    path = Path(root) / REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)
    return path


def read_report(root: Path | None) -> dict | None:
    """The newest report (None: none written yet or unreadable: every family then reads Not certified)."""
    if root is None:
        return None
    try:
        return json.loads((Path(root) / REPORT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def takeable(store, template: str, underlying: str, cfg: dict, templates: dict) -> bool:
    """True only when the owner's approval of this version's CERTIFIED record is in force (``switch`` ON). Any doubt
    (no store, a read error) is False: an idea is never takeable without the owner's approval record."""
    if store is None:
        return False
    try:
        return switch(store, template, underlying, cfg, version(cfg, templates)).get("switch") == "ON"
    except Exception as exc:   # noqa: BLE001 - fails closed: not takeable, said in the log
        _log.warning("multileg_takeable_unreadable template=%s underlying=%s error=%s", template, underlying,
                     type(exc).__name__)
        return False


def read_only_store():
    """The gate store, read only (the Desk's reads); None when no backtest data root or store file exists."""
    from backtest.core import data_root, gate_store, load_config as bt_config
    root = data_root(bt_config())
    path = gate_store.store_path(root, bt_config()) if root is not None else None
    return gate_store.GateStore(path, read_only=True) if path is not None and path.is_file() else None


def state_for(body: dict | None, template: str, underlying: str, *, store, cfg: dict, templates: dict) -> dict:
    """What a Strategy idea of ``template`` on ``underlying`` carries: the nightly report's state and words, and
    ``takeable`` read NOW from the gate store's owner approval (never from the report: a withdrawal counts at once)."""
    cell = ((body or {}).get("cells") or {}).get(cell_key(template, underlying)) or {}
    ok = takeable(store, template, underlying, cfg, templates)
    state = cell.get("state") or NOT_CERTIFIED
    if not ok and state == TAKEABLE:
        state = HELD   # the report said approved; the store no longer does
    out = {"state": state, "dev": cell.get("dev"), "holdout_window": cell.get("holdout_window"),
           "hold": cell.get("hold"), "version": (body or {}).get("version"), "as_of": (body or {}).get("generated_at")}
    out["state"] = TAKEABLE if ok else out["state"]
    out["words"] = words(out, cfg)
    out["takeable"] = ok
    return out


# ── command line (owner only, never run by a job) ─────────────────────────────────────────────────────────────────
def _store_and_root():
    from backtest.core import data_root, gate_store, load_config as bt_config
    bt = bt_config()
    root = data_root(bt)
    if root is None or not root.is_dir():
        return None, None
    store = gate_store.GateStore(gate_store.store_path(root, bt))
    store.initialize()
    return store, root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["show", "approve", "withdraw", "suspend", "resume"])
    parser.add_argument("template", nargs="?")
    parser.add_argument("underlying", nargs="?")
    parser.add_argument("--ref", default="", help="approve: the owner's approval reference")
    parser.add_argument("--reason", default="", help="withdraw / suspend / resume: why")
    args = parser.parse_args(argv)
    from backtest.core import approvals, multileg
    store, root = _store_and_root()
    if store is None:
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        return 2
    cfg = load_config()
    templates = dict(multileg.load_config().get("templates") or {})
    if args.command == "show":
        body = read_report(root) or {}
        for key, state in sorted((body.get("cells") or {}).items()):
            print(f"{key}: {state.get('words')}")
        return 0
    if not (args.template and args.underlying):
        print("give the TEMPLATE and the INDEX", file=sys.stderr)
        return 2
    family, side, layer = family_of(args.template.upper()), args.underlying.upper(), str(cfg["certification"]["layer"])
    ledger = approvals.ledger_path(root)
    if args.command == "approve":
        if not args.ref.strip():
            print("an approval needs --ref (the owner's words and date)", file=sys.stderr)
            return 2
        done, errors = approvals.approve_cell(store, family, side, args.ref, version(cfg, templates), [layer], ledger)
    else:
        if not args.reason.strip():
            print("a --reason is required", file=sys.stderr)
            return 2
        done, errors = approvals.act(store, {layer: layer}, family, side, args.command.upper(), args.reason, None,
                                     ledger)
    for r in done:
        print(f"{args.command} {family} {side} {layer}: recorded")
    for e in errors:
        print(f"not recorded: {e}", file=sys.stderr)
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
