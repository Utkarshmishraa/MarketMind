"""T-2642 (owner mandate Part 4.3 + Part 6): the performance matrix and the daily / weekly research summary of the
idea outcomes. Read only on the ONE paper-ledger file (ideas/paper_ledger.py rows, ideas/outcome_records.py records,
ideas/paper_replay.py REPLAY rows); decision support only: nothing here gates, sizes, approves or orders anything.

Every number comes from the ledger; every statistic from the one reporting baseline (backtest/baseline.py: the Wilson
interval, the after-costs break-even rate, the session-clustered bootstrap and the minimum sample validation.yaml
``reporting.min_n``, exactly as ideas/paper_scores.py). Below that minimum a row says "too few to judge": its counts and
descriptive sums are shown, its rate, expectancy, interval and profit factor are not.

Three provenances, never blended in one row (``blocks``):
* PAPER_LIVE: the LIVE paper ledger's priced rows joined to their outcome records (record provenance REAL_OPTION,
  MODELLED or EQUITY is a dimension of its own); TEST records are left out;
* REPLAY: the T-831 REPLAY rows of the current rule version (admitted rows), scored with the same maths;
* MODELLED_BACKTEST: the nightly backtest's family figures as ideas/backtest_summary reports them (net rupees per
  modelled trade), never recomputed here.

A win is a closed paper idea with net R after costs > 0, a loss < 0. Untriggered ideas are counted as signals only,
never as results. Drawdowns are in R after costs: over the trade sequence (exit order) and over session totals.
Incremental value of a confirmation: on the same closed ideas of a type, the mean net R of those that passed it
against all of them (the base trigger) and against those that failed it.

Research summary (the after-close job ``outcome_records`` writes it into the ledger file's ``research_summaries``):
counts by stage, the top idea types by net expectancy, the top 5 failure reasons, failures by regime, paper vs backtest
drift per type, and what improved / deteriorated against the earlier sessions. The local AI may only rephrase it.
T-2733: the daily summary view also carries that session's morning research report (ideas/research_loop.py).
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from statistics import median

from ideas import clock as clk, reward_risk
from ideas.outcome_records import (FAILURES, STATES, UNTRIGGERED_STATES, ensure_schema, read_records)
from ideas.paper_ledger import LIVE, PaperLedger

SCHEMA = "performance/1"
_log = logging.getLogger(__name__)
LABEL = "PAPER / SIMULATED"
NOTE = ("Decision support only: paper results of MarketMind's own ideas (1 lot, the paper ledger's fills and costs), "
        "never an order and never your trades. Replay and the modelled backtest are shown apart, never mixed in.")
PAPER_PROVENANCES = ("REAL_OPTION", "MODELLED", "EQUITY")
TOP_N = 5


def _settings() -> dict:
    from backtest.baseline import settings
    return settings()


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _round(value, digits=4):
    return None if value is None else round(value, digits)


# ── units: one trade or signal in one shape, whatever its provenance ────────────────────────────────────────────────
def unit_from_record(rec: dict) -> dict:
    return {"idea_id": rec["idea_id"], "session": rec["session"], "at": rec.get("exit_at") or rec.get("triggered_at")
            or rec.get("signal_at"), "family": rec.get("family") or "UNKNOWN", "side": rec.get("side") or "BUY",
            "kind": rec.get("kind") or "", "provenance": rec.get("provenance"), "state": rec.get("state"),
            "triggered": rec.get("state") not in UNTRIGGERED_STATES, "net_r": _num(rec.get("net_r")),
            "gross_r": _num(rec.get("gross_r")), "net_rupees": _num(rec.get("net_rupees_1_lot")),
            "costs_rupees": _num(rec.get("costs_rupees_1_lot")), "rr": _num(rec.get("reward_risk_t1")),
            "regime": rec.get("regime_label") or "UNAVAILABLE", "confirmations": rec.get("confirmations") or {},
            "failures": rec.get("failures") or []}


def unit_from_replay(row: dict) -> dict:
    priced = row.get("status") == "CLOSED" and _num(row.get("net_r")) is not None
    return {"idea_id": row.get("idea_id"), "session": row.get("session"), "at": row.get("exit_at") or row.get("entry_at"),
            "family": row.get("family") or "UNKNOWN", "side": str(row.get("side") or "BUY").upper(),
            "kind": str(row.get("kind") or "").upper(), "provenance": "REPLAY", "state": row.get("outcome"),
            "triggered": bool(row.get("admitted")), "net_r": _num(row.get("net_r")) if priced else None,
            "gross_r": _num(row.get("gross_r")) if priced else None,
            "net_rupees": _num(row.get("net_rupees_1_lot")) if priced else None,
            "costs_rupees": _num(row.get("costs_rupees_1_lot")) if priced else None,
            "rr": reward_risk.value(row.get("card_entry"), row.get("stop"), [row.get("target_1")], "t1",
                                    side=row.get("side")),
            "regime": row.get("regime_label") or "UNAVAILABLE", "confirmations": {}, "failures": []}


# ── the maths of one row ───────────────────────────────────────────────────────────────────────────────────────────
def max_drawdown(values: list[float]) -> float:
    """Largest peak-to-trough fall of the running sum (R, >= 0)."""
    peak = run = worst = 0.0
    for value in values:
        run += value
        peak = max(peak, run)
        worst = max(worst, peak - run)
    return round(worst, 4)


def too_few(n: int, min_n: int) -> str | None:
    return None if n >= min_n else f"too few to judge (n={n}, needs {min_n})"


def block(units: list[dict], cfg: dict | None = None) -> dict:
    """The honest figures of one matrix row."""
    from backtest.baseline import break_even_rate_after_costs, expectancy_interval, wilson_interval
    cfg = cfg or _settings()
    min_n = int(cfg["min_n"])
    closed = sorted((u for u in units if u["triggered"] and u["net_r"] is not None),
                    key=lambda u: (str(u["at"] or ""), str(u["idea_id"])))
    n = len(closed)
    nets = [u["net_r"] for u in closed]
    wins, losses = sum(v > 0 for v in nets), sum(v < 0 for v in nets)
    rr = [u["rr"] for u in closed if u["rr"] is not None]
    cost_r = [u["gross_r"] - u["net_r"] for u in closed if u["gross_r"] is not None]
    rr_med = median(rr) if rr else None
    cost_med = median(cost_r) if cost_r else None
    days: dict[str, float] = {}
    for u in closed:
        days[u["session"]] = days.get(u["session"], 0.0) + u["net_r"]
    rupees = [u["net_rupees"] for u in closed if u["net_rupees"] is not None]
    costs_rs = [u["costs_rupees"] for u in closed if u["costs_rupees"] is not None]
    gross_sum = sum(u["gross_r"] for u in closed if u["gross_r"] is not None)
    sufficient = n >= min_n
    out = {"signals": len(units), "triggered": sum(1 for u in units if u["triggered"]), "closed": n,
           "wins": wins, "losses": losses, "status": "OK" if sufficient else "INSUFFICIENT_SAMPLE",
           "sample": too_few(n, min_n) or "enough to judge", "min_n": min_n,
           "win_rate": None, "win_rate_ci": None, "ci_level": cfg["ci_level"],
           "reward_risk_median": _round(rr_med, 3),
           "break_even_win_rate": break_even_rate_after_costs(rr_med, cost_med),
           "expectancy_r": None, "expectancy_r_ci": None, "expectancy_rupees": None, "profit_factor": None,
           "net_r_sum": _round(sum(nets)) if nets else None,
           "net_rupees_sum": round(sum(rupees), 2) if rupees else None,
           "max_drawdown_r": max_drawdown(nets) if nets else None,
           "max_drawdown_session_r": max_drawdown([days[s] for s in sorted(days)]) if days else None,
           "worst_session": (min(days.items(), key=lambda kv: (kv[1], kv[0]))[0] if days else None),
           "cost_r_sum": _round(sum(cost_r)) if cost_r else None,
           "cost_rupees_sum": round(sum(costs_rs), 2) if costs_rs else None,
           "cost_share_of_gross": (_round(sum(cost_r) / abs(gross_sum)) if cost_r and gross_sum else None),
           "sessions": len(days), "last_evaluated": max(days) if days else None}
    if sufficient:
        out["win_rate"] = round(wins / n, 4)
        out["win_rate_ci"] = wilson_interval(wins, n, cfg["ci_level"])
        exp = expectancy_interval(nets, [u["session"] for u in closed], int(cfg["bootstrap_samples"]),
                                  float(cfg["ci_level"]), int(cfg["bootstrap_seed"]))
        out["expectancy_r"], out["expectancy_r_ci"] = exp["mean"], exp["ci"]
        out["expectancy_rupees"] = round(sum(rupees) / len(rupees), 2) if rupees else None
        loss_sum = -sum(v for v in nets if v < 0)
        out["profit_factor"] = round(sum(v for v in nets if v > 0) / loss_sum, 3) if loss_sum > 0 else None
    return out


def _regimes(units: list[dict], cfg: dict) -> dict:
    groups: dict[str, list[dict]] = {}
    for u in units:
        groups.setdefault(u["regime"], []).append(u)
    out = {}
    for regime, group in sorted(groups.items()):
        b = block(group, cfg)
        out[regime] = {k: b[k] for k in ("signals", "triggered", "closed", "wins", "losses", "win_rate",
                                         "expectancy_r", "net_r_sum", "sample")}
    return out


def _rows(units: list[dict], key, cfg: dict, names: tuple[str, ...], with_regime: bool = True) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for u in units:
        for k in key(u):
            groups.setdefault(k, []).append(u)
    rows = []
    for k, group in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        row = {**dict(zip(names, k)), **block(group, cfg)}
        if with_regime:
            row["by_regime"] = _regimes(group, cfg)
        rows.append(row)
    return rows


def _checks(u: dict) -> list[tuple]:
    return [(name, "passed" if c.get("passed") is True else "failed" if c.get("passed") is False else "neither")
            for name, c in sorted((u.get("confirmations") or {}).items())]


def incremental(units: list[dict], cfg: dict) -> list[dict]:
    """Per idea type x confirmation, on the same closed ideas: the base trigger (all), passed, failed, and the change
    in mean net R from keeping only the passed ones. A part under the minimum sample shows its n, never a mean."""
    min_n = int(cfg["min_n"])
    out = []
    types: dict[tuple, list[dict]] = {}
    for u in units:
        if u["triggered"] and u["net_r"] is not None:
            types.setdefault((u["family"], u["side"], u["kind"]), []).append(u)
            types.setdefault(("ALL", "ALL", "ALL"), []).append(u)
    for (family, side, kind), group in sorted(types.items()):
        names = sorted({name for u in group for name in (u.get("confirmations") or {})})
        for name in names:
            seen = [u for u in group if name in (u.get("confirmations") or {})]
            passed = [u for u in seen if u["confirmations"][name].get("passed") is True]
            failed = [u for u in seen if u["confirmations"][name].get("passed") is False]

            def part(xs):
                mean = round(sum(x["net_r"] for x in xs) / len(xs), 4) if len(xs) >= min_n else None
                return {"n": len(xs), "mean_net_r": mean, "sample": too_few(len(xs), min_n) or "enough to judge"}
            base, keep, drop = part(seen), part(passed), part(failed)
            delta = (round(keep["mean_net_r"] - base["mean_net_r"], 4)
                     if keep["mean_net_r"] is not None and base["mean_net_r"] is not None else None)
            out.append({"family": family, "side": side, "kind": kind, "confirmation": name, "base": base,
                        "passed": keep, "failed": drop, "delta_mean_net_r": delta,
                        "verdict": (None if delta is None else "adds value" if delta > 0 else "no added value")})
    return out


def matrix(units: list[dict], cfg: dict | None = None) -> dict:
    """Every dimension of one provenance block."""
    cfg = cfg or _settings()
    return {"by_type": _rows(units, lambda u: [(u["family"], u["side"], u["kind"])], cfg, ("family", "side", "kind")),
            "by_provenance": _rows(units, lambda u: [(u["provenance"],)], cfg, ("provenance",), with_regime=False),
            "by_confirmation": _rows(units, _checks, cfg, ("confirmation", "result"), with_regime=False),
            "by_regime": _rows(units, lambda u: [(u["regime"],)], cfg, ("regime",), with_regime=False),
            "incremental": incremental(units, cfg), "overall": block(units, cfg)}


# ── reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def paper_units(records: list[dict]) -> list[dict]:
    """PAPER_LIVE units: LIVE records (REAL_OPTION / MODELLED / EQUITY); TEST and REPLAY records are left out."""
    return [unit_from_record(r) for r in records if r.get("provenance") in PAPER_PROVENANCES
            and str(r.get("store_provenance") or LIVE) == LIVE]


def replay_units(ledger: PaperLedger, rule_version_id: str = "current") -> list[dict]:
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_replay'").fetchone():
            return []
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_replay WHERE rule_version_id=? AND basis='REPLAY'",
                                              (rule_version_id,))]
    return [unit_from_replay(r) for r in rows]


def backtest_families(source=None) -> dict:
    """The nightly backtest's family figures (ideas/backtest_summary page read), or UNAVAILABLE with the reason."""
    try:
        if source is None:
            from ideas.backtest_summary import page_summary as source
        summary = source()
    except Exception as exc:  # noqa: BLE001 - unreadable backtest: stated, never zero
        return {"status": "UNAVAILABLE", "reason": f"backtest summary unreadable ({type(exc).__name__})", "families": []}
    families = [{k: f.get(k) for k in ("family", "side", "trades", "expectancy_rs", "expectancy_ci", "t1_rate",
                                       "certification", "from_session", "to_session", "by_regime")}
                for f in (summary or {}).get("families") or []]
    return {"status": "OK" if families else (summary or {}).get("state") or "EMPTY",
            "reason": (summary or {}).get("reason"), "config_version": (summary or {}).get("shown_version"),
            "families": families,
            "basis": "MODELLED backtest: net rupees per modelled trade after modelled costs (development sessions)"}


def _ledger_key(ledger: PaperLedger) -> tuple:
    parts = []
    for suffix in ("", "-wal"):
        try:
            stat = os.stat(str(ledger.database_path) + suffix)
            parts.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            parts.append(None)
    return (str(ledger.database_path), *parts)


_CACHE: dict = {}


def _by_timeframe(ledger: PaperLedger) -> dict:
    """T-2770: the strategy matrix by timeframe (ideas/tuning_progress.timeframe_rows: the research loop's nightly
    slices, else the committed study), MODELLED / RESEARCH beside the paper matrix, never mixed into a paper row."""
    try:
        from backtest import study_results
        from ideas import research_loop, tuning_progress
        return tuning_progress.timeframe_rows(research_loop.read_bodies(ledger, 30), study_results.read_all())
    except Exception as exc:  # noqa: BLE001 - the block says it is unreadable; the paper matrix still answers
        _log.warning("performance_by_timeframe_unreadable error=%s", type(exc).__name__)
        return {"label": "MODELLED / RESEARCH", "status": "UNAVAILABLE", "rows": [], "timeframes": [],
                "reason": f"by-timeframe research unreadable ({type(exc).__name__})"}


def performance_view(ledger: PaperLedger, backtest_source=None, cfg: dict | None = None) -> dict:
    """GET /api/ideas/performance. Read only; recomputed only when the ledger file changed."""
    envelope = {"schema": SCHEMA, "label": LABEL, "basis": "PAPER", "simulated": True, "decision_support_only": True,
                "orders": "none: nothing here places, modifies or cancels an order", "note": NOTE,
                "states": STATES, "failure_vocabulary": FAILURES}
    if not ledger.exists():
        return {**envelope, "status": "UNAVAILABLE", "reason": "the paper ledger has not been built yet"}
    key = _ledger_key(ledger)
    if _CACHE.get("key") == key and backtest_source is None and cfg is None:
        return _CACHE["view"]
    records = read_records(ledger)
    if not records:
        return {**envelope, "status": "UNAVAILABLE",
                "reason": "no outcome records yet (nightly job outcome_records, after the paper ledger)"}
    cfg = cfg or _settings()
    paper = paper_units(records)
    replay = replay_units(ledger)
    view = {**envelope, "status": "OK", "as_of": clk.now().isoformat(),
            "sessions": sorted({r["session"] for r in records}), "records": len(records),
            "excluded": {"TEST": sum(1 for r in records if r.get("provenance") == "TEST"),
                         "REPLAY_STORE": sum(1 for r in records if r.get("provenance") == "REPLAY")},
            "min_n": int(cfg["min_n"]), "min_n_source": "config/validation.yaml reporting.min_n",
            "blocks": {"PAPER_LIVE": {"label": "PAPER / SIMULATED (live ideas)", **matrix(paper, cfg)},
                       "REPLAY": ({"label": "REPLAY / SIMULATED (current rule version)", **matrix(replay, cfg)}
                                  if replay else {"label": "REPLAY / SIMULATED", "status": "UNAVAILABLE",
                                                  "reason": "no REPLAY run stored"}),
                       "MODELLED_BACKTEST": backtest_families(backtest_source)},
            "by_timeframe": _by_timeframe(ledger)}
    if backtest_source is None and cfg is None:
        _CACHE.update(key=key, view=view)
    return view


def records_view(ledger: PaperLedger, *, family=None, side=None, kind=None, confirmation=None, result=None,
                 regime=None, provenance=None, state=None, session=None, limit: int = 200) -> dict:
    """GET /api/ideas/performance/records: the outcome records behind one matrix row (newest first)."""
    records = read_records(ledger, [session] if session else None)
    keep = []
    for r in reversed(records):
        if any(v is not None and str(r.get(k) or "") != str(v) for k, v in
               (("family", family), ("side", side), ("kind", kind), ("regime_label", regime),
                ("provenance", provenance), ("state", state))):
            continue
        if confirmation:
            check = (r.get("confirmations") or {}).get(confirmation)
            got = None if check is None else ("passed" if check.get("passed") is True else
                                             "failed" if check.get("passed") is False else "neither")
            if got is None or (result and got != result):
                continue
        keep.append(r)
    return {"schema": SCHEMA, "label": LABEL, "status": "OK" if records else "UNAVAILABLE", "total": len(keep),
            "items": keep[:max(1, min(int(limit), 1000))], "states": STATES, "failure_vocabulary": FAILURES}


# ── the research summary ───────────────────────────────────────────────────────────────────────────────────────────
def week_of(session: date) -> tuple[str, date]:
    """(ISO week label, Monday) of a session."""
    year, week, _ = session.isocalendar()
    return f"{year}-W{week:02d}", session - timedelta(days=session.weekday())


def _type_key(u: dict) -> str:
    return f"{u['family']} {u['side']} {u['kind']}".strip()


def _mean(units: list[dict]) -> float | None:
    nets = [u["net_r"] for u in units if u["triggered"] and u["net_r"] is not None]
    return round(sum(nets) / len(nets), 4) if nets else None


def summary(records: list[dict], period_sessions: list[str], earlier_sessions: list[str], kind: str, period: str,
            session: str, backtest: dict, cfg: dict | None = None) -> dict:
    """The research summary of ``period_sessions`` (every number from the stored records)."""
    cfg = cfg or _settings()
    min_n = int(cfg["min_n"])
    mine = [r for r in records if r["session"] in period_sessions]
    units = paper_units(mine)
    before = paper_units([r for r in records if r["session"] in earlier_sessions])
    stages = {code: 0 for code in STATES}
    for r in mine:
        stages[r["state"]] = stages.get(r["state"], 0) + 1
    failures: dict[str, int] = {}
    regimes: dict[str, dict] = {}
    for u in units:
        for code in u["failures"]:
            failures[code] = failures.get(code, 0) + 1
        if u["net_r"] is not None and u["net_r"] < 0:
            entry = regimes.setdefault(u["regime"], {"losses": 0, "reasons": {}})
            entry["losses"] += 1
            for code in u["failures"]:
                entry["reasons"][code] = entry["reasons"].get(code, 0) + 1
    for entry in regimes.values():
        entry["reasons"] = dict(sorted(entry["reasons"].items(), key=lambda kv: (-kv[1], kv[0]))[:3])
    all_paper = paper_units(records)
    types = _rows(all_paper, lambda u: [(u["family"], u["side"], u["kind"])], cfg, ("family", "side", "kind"),
                  with_regime=False)
    judged = sorted((t for t in types if t["expectancy_r"] is not None), key=lambda t: -t["expectancy_r"])
    bt = {(f["family"], f["side"]): f for f in backtest.get("families") or []}
    drift = []
    for t in types:
        f = bt.get((t["family"], t["side"]))
        closed = [u for u in all_paper if (u["family"], u["side"], u["kind"]) == (t["family"], t["side"], t["kind"])
                  and u["net_rupees"] is not None]
        paper_rs = round(sum(u["net_rupees"] for u in closed) / len(closed), 2) if closed else None
        drift.append({"family": t["family"], "side": t["side"], "kind": t["kind"], "paper_n": len(closed),
                      "paper_mean_net_rupees": paper_rs if len(closed) >= min_n else None,
                      "backtest_trades": (f or {}).get("trades"), "backtest_expectancy_rs": (f or {}).get("expectancy_rs"),
                      "drift_rupees": (round(paper_rs - f["expectancy_rs"], 2)
                                       if f and f.get("expectancy_rs") is not None and paper_rs is not None
                                       and len(closed) >= min_n else None),
                      "sample": too_few(len(closed), min_n) or "enough to judge",
                      "note": None if f else "no backtest figure for this type"})
    changes = []
    for key in sorted({_type_key(u) for u in units}):
        now_u = [u for u in units if _type_key(u) == key]
        old_u = [u for u in before if _type_key(u) == key]
        now_m, old_m = _mean(now_u), _mean(old_u)
        n_now = sum(1 for u in now_u if u["net_r"] is not None)
        n_old = sum(1 for u in old_u if u["net_r"] is not None)
        if now_m is None or old_m is None:
            continue
        changes.append({"type": key, "now_mean_net_r": now_m, "now_n": n_now, "earlier_mean_net_r": old_m,
                        "earlier_n": n_old, "change_r": round(now_m - old_m, 4),
                        "direction": "improved" if now_m > old_m else "deteriorated" if now_m < old_m else "unchanged",
                        "sample": too_few(min(n_now, n_old), min_n) or "enough to judge"})
    return {"schema": SCHEMA, "kind": kind, "period": period, "session": session, "sessions": period_sessions,
            "earlier_sessions": {"from": earlier_sessions[0] if earlier_sessions else None,
                                 "to": earlier_sessions[-1] if earlier_sessions else None, "n": len(earlier_sessions)},
            "label": LABEL, "counts_by_stage": stages, "ideas": len(mine), "overall": block(units, cfg),
            "top_types": [{k: t[k] for k in ("family", "side", "kind", "closed", "expectancy_r", "expectancy_r_ci",
                                             "win_rate", "net_r_sum")} for t in judged[:TOP_N]],
            "top_types_note": None if judged else f"no idea type has {min_n} closed paper ideas yet: too few to judge",
            "top_failures": [{"code": c, "plain": FAILURES.get(c, c), "count": n}
                             for c, n in sorted(failures.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_N]],
            "regime_failures": dict(sorted(regimes.items())),
            "drift": drift, "drift_basis": ("paper: mean net rupees per paper idea (1 lot, all stored sessions); "
                                            "backtest: " + str(backtest.get("basis") or backtest.get("reason") or "")),
            "changes": {"improved": [c for c in changes if c["direction"] == "improved"],
                        "deteriorated": [c for c in changes if c["direction"] == "deteriorated"]},
            "ai_text": None, "ai_rule": "the local AI may only rephrase these numbers; no number comes from it",
            "built_at": clk.now().isoformat()}


EARLIER_SESSIONS = 20   # the daily summary compares the session with this many stored sessions before it


def write_summaries(ledger: PaperLedger, session: date, backtest_source=None, cfg: dict | None = None) -> dict:
    """Build and store the daily summary of ``session`` and the weekly summary of its ISO week (idempotent)."""
    records = read_records(ledger)
    sessions = sorted({r["session"] for r in records})
    iso = session.isoformat()
    backtest = backtest_families(backtest_source)
    earlier = [s for s in sessions if s < iso][-EARLIER_SESSIONS:]
    daily = summary(records, [iso], earlier, "daily", iso, iso, backtest, cfg)
    label, monday = week_of(session)
    week = [s for s in sessions if monday.isoformat() <= s <= iso] or [iso]
    prev_label, prev_monday = week_of(monday - timedelta(days=7))
    prev = [s for s in sessions if prev_monday.isoformat() <= s < monday.isoformat()]
    weekly = summary(records, week, prev, "weekly", label, iso, backtest, cfg)
    with ledger.connect() as conn:
        ensure_schema(conn)
        for body in (daily, weekly):
            conn.execute("INSERT OR REPLACE INTO research_summaries (kind, period, session, built_at, body_json) "
                         "VALUES (?,?,?,?,?)", (body["kind"], body["period"], iso, body["built_at"],
                                                json.dumps(body, sort_keys=True, default=str)))
    return {"daily": daily, "weekly": weekly}


def summary_view(ledger: PaperLedger, kind: str = "daily", period: str | None = None) -> dict:
    """GET /api/ideas/performance/summary: the stored summary (``period`` = session or ISO week; default latest)."""
    base = {"schema": SCHEMA, "label": LABEL, "kind": kind}
    if not ledger.exists():
        return {**base, "status": "UNAVAILABLE", "reason": "the paper ledger has not been built yet"}
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_summaries'").fetchone():
            return {**base, "status": "UNAVAILABLE", "reason": "no research summary yet (nightly job outcome_records)"}
        sql = "SELECT body_json FROM research_summaries WHERE kind=?" + (" AND period=?" if period else "") + \
              " ORDER BY session DESC, period DESC LIMIT 1"
        row = conn.execute(sql, (kind, period) if period else (kind,)).fetchone()
        periods = [r[0] for r in conn.execute("SELECT period FROM research_summaries WHERE kind=? ORDER BY session DESC,"
                                              " period DESC LIMIT 30", (kind,))]
    if row is None:
        return {**base, "status": "UNAVAILABLE", "reason": f"no {kind} summary stored" + (f" for {period}" if period else ""),
                "periods": periods}
    body = json.loads(row[0])
    # T-2733: the morning research report of the research loop (same file, table research_loop), beside the summary
    if kind == "daily":
        from ideas.research_loop import body_of, current_proof, with_current_proof
        night = body_of(ledger, body.get("session") or "")
        # T-2878: the stored report's readiness is re-read with today's one proof verdict (card_readiness.type_proof)
        body["research_loop"] = with_current_proof((night or {}).get("report"), current_proof(ledger))
    return {**base, "status": "OK", "periods": periods, **body}
