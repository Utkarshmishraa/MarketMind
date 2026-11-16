"""The certification rule of a multi-leg Strategy idea family (owner 16 Nov 2026): Not certified -> Paper record ->
Certifiable -> Certified (the owner approves) -> Takeable. Decision support only: nothing here places, sizes or orders.

A family is one research template on one index (gate-store family ``MULTILEG_<TEMPLATE>``, side = the index, market
type ALL, layer ``certification.layer``). Its evidence is the LIVE paper record (ideas.paper_multileg: every Strategy
idea the Desk showed, followed on its recorded quotes by backtest.multileg_quotes) and, owner 16 Nov 2026 night ("see
if you can expedite it"), at most ``replayed_share_max`` of the required sessions and trades from the set "replayed from
recorded quotes" (backtest.multileg_retro: the live proposer code on past sessions' quote tapes, its own table, rows
with provenance ``REPLAYED``), newest sessions first; never a model. The window is read on the LIVE rows only.

The rule (config/multileg_certification.yaml ``certification``, UNCALIBRATED), on the stress-cost net of closed trades:

* development = the paper sessions before the frozen out-of-sample window (forward rows plus the counted replayed
  rows): at least ``min_sessions`` sessions and
  ``min_trades`` closed trades; mean net per trade above 0 with a session-clustered t at least the Bonferroni bound of
  ``alpha`` over the variants tried (grade PROVEN; SMALL EDGE below it with t >= ``small_edge_t``; else NO EDGE); max
  drawdown and worst single loss within their shares of the mean margin blocked;
* the window ``holdout_from`` .. ``holdout_to`` is read ONCE, after its last day once every trade decided in it has
  closed (an open one would be lost to the read), and only when development passes: the
  read is appended to the holdout ledger (backtest.core.holdout_once.record_read) and recorded as the family's
  certification in the gate store (CERTIFIED when the window's mean stress net is above 0 on at least
  ``holdout_min_trades`` trades, else NOT_CERTIFIED). A family with any earlier certification is never read again;
* the system says "certifiable" only. The family becomes takeable when the owner approves that CERTIFIED record through
  the existing owner go-live press (``approve`` / ``withdraw`` below call backtest.core.go_live.press, the button's own
  path: approvals.approve_cell / act, every press recorded). ``switch`` reads it (manifest.go_live_switch); the nightly
  report and every press write it into the report the Desk reads (the live pass never imports backtest).

Research outputs beside the rule (labelled SIMULATED / MODEL, never part of it): Monte Carlo risk of the paper outcomes
(backtest.quant.montecarlo + risk) and, for a credit structure, its implied against forecast variance
(backtest.quant.volatility).

    python -m backtest.multileg_certify show       # each family's state, what it still needs, its earliest date
    python -m backtest.multileg_certify register   # the window as every family's candidate window (refused if read)
    python -m backtest.multileg_certify approve IRON_CONDOR NIFTY --who owner
    python -m backtest.multileg_certify withdraw IRON_CONDOR NIFTY --who owner
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist

from shared.contracts.session_date import ist_today

from backtest import multileg_quotes as mq

_log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

FAMILY_PREFIX = "MULTILEG_"
REPORT = Path("backtest") / "multileg_quotes" / "certification.json"   # under the backtest data root
NOT_CERTIFIED, PAPER, WAITS, CERTIFIABLE, FAILED, TAKEABLE, HELD = (
    "NOT_CERTIFIED", "PAPER_RECORD", "WAITS_FOR_HOLDOUT", "CERTIFIABLE", "FAILED_HOLDOUT", "TAKEABLE", "APPROVAL_HELD")
PROVEN, SMALL_EDGE, NO_EDGE = "PROVEN", "SMALL EDGE", "NO EDGE"
LIVE, REPLAYED = "LIVE", "REPLAYED"   # a row's provenance: the forward paper record, or replayed from recorded quotes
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
              and int(c["holdout_min_trades"]) >= 1 and str(c["layer"])
              and 0 <= float(c.get("replayed_share_max", 0)) < 1)
    except (KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise mq.ConfigError("certification: min_sessions, min_trades, alpha in (0, 1), the two margin shares, "
                             "holdout_from <= holdout_to, holdout_min_trades, layer and replayed_share_max in [0, 1) are required")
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


def provenance(row: dict) -> str:
    return REPLAYED if str(row.get("provenance") or "").upper().startswith(REPLAYED) else LIVE


def caps(cfg: dict) -> tuple[int, int]:
    """(sessions, trades) the replayed set may supply at most: ``replayed_share_max`` of each minimum, rounded down."""
    c = cfg["certification"]
    share = float(c.get("replayed_share_max", 0))
    return int(math.floor(int(c["min_sessions"]) * share)), int(math.floor(int(c["min_trades"]) * share))


def counted_replayed(rows: list[dict], cfg: dict) -> list[dict]:
    """The replayed development rows that count: whole sessions, newest first, while both caps hold."""
    cap_s, cap_t = caps(cfg)
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(_day(r), []).append(r)
    out, sessions = [], 0
    for day in sorted(by, reverse=True):
        if sessions + 1 > cap_s or len(out) + len(by[day]) > cap_t:
            break
        out += by[day]
        sessions += 1
    return out


def evaluate(rows: list[dict], cfg: dict, *, today: date, variants: int) -> dict:
    """The development reading of one family's paper rows (closed, stress net known): {state, grade, checks, dev,
    holdout_due, words}. Never reads the holdout window (``read_holdout`` does, once). Replayed rows count up to the
    caps (``counted_replayed``); ``sources`` says what each set holds and what counted."""
    c = cfg["certification"]
    h_from, h_to = date.fromisoformat(str(c["holdout_from"])), date.fromisoformat(str(c["holdout_to"]))
    closed = [r for r in rows if r.get("outcome") in mq.CLOSED and isinstance(r.get("net_stress"), (int, float))]
    before = [r for r in closed if _day(r) and date.fromisoformat(_day(r)) < h_from]
    forward = [r for r in before if provenance(r) == LIVE]
    replayed = [r for r in before if provenance(r) == REPLAYED]
    counted = counted_replayed(replayed, cfg)
    dev = forward + counted
    s = _stats(dev)
    f, rp = _stats(forward), _stats(replayed)
    sources = {"forward": {"sessions": f["sessions"], "trades": f["trades"], "total": f["total"]},
               "replayed": {"sessions": rp["sessions"], "trades": rp["trades"], "total": rp["total"],
                            "counted_sessions": len({_day(r) for r in counted}), "counted_trades": len(counted),
                            "cap_sessions": caps(cfg)[0], "cap_trades": caps(cfg)[1]}}
    need = required_t(c["alpha"], variants)
    g = grade(s["mean"], s["t_raw"], need, float(c["small_edge_t"]))
    margin = s["margin"]
    split = (f" ({sources['forward']['sessions']} forward, {sources['replayed']['counted_sessions']} replayed from "
             "recorded quotes)")
    checks = [
        ("sessions", s["sessions"] >= int(c["min_sessions"]), f"{s['sessions']} of {c['min_sessions']} sessions{split}"),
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
    is_open = [r for r in rows if r.get("state") == mq.FORMED and r.get("outcome") not in mq.CLOSED]
    window_open = sum(1 for r in is_open if provenance(r) == LIVE and str(h_from) <= _day(r) <= str(h_to))
    return {"state": state, "grade": g, "required_t": round(need, 3), "variants": variants, "dev": s,
            "sources": sources, "open_forward_before_window": sum(1 for r in is_open if provenance(r) == LIVE
                                                                  and _day(r) and _day(r) < str(h_from)),
            "checks": [{"name": n, "ok": bool(ok), "words": w} for n, ok, w in checks], "development_passes": passed,
            "holdout_window": [h_from.isoformat(), h_to.isoformat()], "window_open_trades": window_open,
            "holdout_due": passed and today > h_to and window_open == 0,
            "open": len(is_open), "not_formed": sum(1 for r in rows if r.get("state") == mq.NOT_FORMED)}


def _sessions_between(after: date, before: date, schedule) -> tuple[list[date], bool]:
    """(the trading sessions d with after < d < before, every day in between verified by the calendar)."""
    out, d = [], after + timedelta(days=1)
    while d < before:
        state = schedule.is_trading_day(d)
        if state is None:
            return out, False
        if state:
            out.append(d)
        d += timedelta(days=1)
    return out, True


def next_session(after: date, schedule, limit: int = 15) -> date | None:
    """The first trading session after ``after`` (None: the calendar does not verify the days to it)."""
    got, _known = _sessions_between(after, after + timedelta(days=limit), schedule)
    return got[0] if got else None


def status(reading: dict, cfg: dict, *, today: date, schedule=None) -> dict:
    """The certification status read of one family (owner 16 Nov 2026 night): sessions and trades so far (forward /
    replayed, what counted), net after the stress costs, what is still missing and the EARLIEST date it could become
    certifiable. The arithmetic: one Strategy idea per family per session (strategy_ideas.post), so each forward
    session left before the window adds at most one trade; an open forward trade counts as one that may still close.
    When the sessions left are enough (or development already passes) and the window holds at least
    ``holdout_min_trades`` sessions, the earliest date is the first session after the window ends (the read also waits
    for the window's trades to close); else not in this window. Days the trading calendar (shared.session) does not
    verify are never counted (fails closed)."""
    import shared.session
    sched = schedule or shared.session.load()
    c = cfg["certification"]
    h_from, h_to = (date.fromisoformat(x) for x in reading["holdout_window"])
    src = reading.get("sources") or {}
    fw, rp = src.get("forward") or {}, src.get("replayed") or {}
    counted_s, counted_t = int(rp.get("counted_sessions") or 0), int(rp.get("counted_trades") or 0)
    need_s = max(int(c["min_sessions"]) - int(fw.get("sessions") or 0) - counted_s, 0)
    need_t = max(int(c["min_trades"]) - int(fw.get("trades") or 0) - counted_t
                 - int(reading.get("open_forward_before_window") or 0), 0)
    more = max(need_s, need_t)
    left, _known = _sessions_between(today, h_from, sched)
    window, window_known = _sessions_between(h_from - timedelta(days=1), h_to + timedelta(days=1), sched)
    out = {"forward": fw, "replayed": rp, "net_after_stress": (reading.get("dev") or {}).get("total"),
           "missing": [ch["words"] for ch in reading.get("checks") or [] if not ch["ok"]],
           "more_forward_sessions": more, "sessions_left_before_window": len(left), "window_sessions": len(window),
           "earliest": None}
    if not (reading.get("development_passes") or more <= len(left)):
        out["earliest_words"] = (f"not in this window: {more} more forward sessions needed, {len(left)} left before "
                                 f"{_d(h_from.isoformat())}")
        return out
    if not window_known or len(window) < int(c["holdout_min_trades"]):
        out["earliest_words"] = (f"not in this window: {_d(h_from.isoformat())} to {_d(h_to.isoformat())} holds "
                                 f"{len(window)} verified sessions, fewer than {c['holdout_min_trades']} trades")
        return out
    first = next_session(h_to, sched)
    out["dev_complete_by"] = left[more - 1].isoformat() if more else today.isoformat()
    out["earliest"] = first.isoformat() if first else None
    out["earliest_words"] = (f"certifiable {_d(first.isoformat())} at the earliest, if every check passes and the "
                             "window's trades have closed" if first else
                             f"certifiable after {_d(h_to.isoformat())} at the earliest, once the next trading "
                             "calendar is loaded")
    return out


def holdout_reading(rows: list[dict], cfg: dict) -> dict:
    """The out-of-sample window's figures (only ever computed by ``read_holdout``)."""
    c = cfg["certification"]
    lo, hi = str(c["holdout_from"]), str(c["holdout_to"])
    inside = [r for r in rows if r.get("outcome") in mq.CLOSED and isinstance(r.get("net_stress"), (int, float))
              and lo <= _day(r) <= hi and provenance(r) == LIVE]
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
    window = window_of(template, underlying, cfg)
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


def window_of(template: str, underlying: str, cfg: dict) -> str:
    """The holdout ledger's name of one family's window (its first session is recorded beside it)."""
    return f"MULTILEG {family_of(template)} {underlying} {cfg['certification']['layer']}"


def proposer_cells(path: Path | None = None) -> list[tuple[str, str]]:
    """Every family the Desk proposes: (template, index) of config/strategy_ideas.yaml ``proposer``."""
    from config_cache import load_yaml
    raw = load_yaml(path or Path(__file__).resolve().parents[1] / "config" / "strategy_ideas.yaml") or {}
    block = raw.get("proposer") if isinstance(raw, dict) else None
    block = block if isinstance(block, dict) else {}
    return [(t, u) for t in block.get("templates") or [] for u in block.get("underlyings") or []]


def register_windows(cells: list[tuple[str, str]], cfg: dict, ver: str, ledger: Path | None = None) -> list[dict]:
    """Owner 16 Nov 2026 night (workstream A, the one-time holdout ledger): record ``holdout_from`` .. ``holdout_to`` as
    each family's CANDIDATE window for certification version ``ver`` (holdout_once.record_candidate), refused for a
    family whose window any analysis has already read (holdout_once.window_spent). One row per family and answer."""
    from backtest.core import holdout_once
    c = cfg["certification"]
    out = []
    for template, underlying in cells:
        window = window_of(template, underlying, cfg)
        if holdout_once.window_spent(window, str(c["holdout_from"]), ledger=ledger):
            out.append({"window": window, "state": "REFUSED", "why": "this window was already read"})
            continue
        row = holdout_once.record_candidate(window, ver, str(c["holdout_from"]),
                                            f"multi-leg certification window {c['holdout_from']} to {c['holdout_to']}, "
                                            "read once after it ends (backtest.multileg_certify)", ledger=ledger)
        out.append({"window": window, "state": "REGISTERED" if row else "ALREADY_REGISTERED"})
    return out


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
    rp = ((state.get("sources") or {}).get("replayed") or {}).get("counted_sessions") or 0
    record = (f"Paper record: {dev.get('sessions', 0)} of {c['min_sessions']} sessions"
              + (f" ({rp} replayed from recorded quotes)" if rp else "")
              + f", {dev.get('trades', 0)} trades, net {_rupees(dev.get('total'))} after costs")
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
    elif out.get("state") in (TAKEABLE, HELD, CERTIFIABLE):
        out["state"] = PAPER   # no certification of this version (a changed rule): certify again, never carried over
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
           ideas: dict | None = None, closes: dict | None = None, ledger: Path | None = None,
           schedule=None) -> dict:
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
        state["status"] = status(reading, cfg, today=now.date(), schedule=schedule)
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


def refresh_switch(body: dict, store, template: str, underlying: str, cfg: dict, templates: dict) -> dict:
    """The report with one family's owner switch read again from the gate store (an owner press counts at once on the
    Desk, which reads only this jobs-written report). Fails closed: an unreadable switch is OFF."""
    key = cell_key(template, underlying)
    cell = dict((body.get("cells") or {}).get(key) or evaluate([], cfg, today=ist_today(), variants=1))
    ver = version(cfg, templates)
    from backtest.core.gate_rules import ALL_MARKETS
    try:
        cert = store.certification(family_of(template), underlying, ALL_MARKETS, str(cfg["certification"]["layer"]), ver)
        sw = switch(store, template, underlying, cfg, ver)
    except Exception as exc:   # noqa: BLE001 - fails closed: OFF, said in the log
        _log.warning("multileg_switch_unreadable template=%s underlying=%s error=%s", template, underlying,
                     type(exc).__name__)
        cert, sw = None, {"switch": "OFF", "missing": "the gate store could not be read"}
    state = final_state({k: v for k, v in cell.items() if k not in ("takeable", "switch", "words")}, cert, sw)
    state["words"] = words(state, cfg)
    return {**body, "cells": {**(body.get("cells") or {}), key: state}, "version": body.get("version") or ver}


# ── command line (owner only, never run by a job) ─────────────────────────────────────────────────────────────────
def store_and_root():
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
    parser.add_argument("command", choices=["show", "register", "approve", "withdraw"])
    parser.add_argument("template", nargs="?")
    parser.add_argument("underlying", nargs="?")
    parser.add_argument("--who", default="owner", help="approve / withdraw: who presses (recorded on the press row)")
    args = parser.parse_args(argv)
    from backtest.core import approvals, go_live, multileg
    if args.command == "register":   # the committed holdout ledger only: no data root needed
        cfg = load_config()
        ver = version(cfg, dict(multileg.load_config().get("templates") or {}))
        rows = register_windows(proposer_cells(), cfg, ver)
        for r in rows:
            print(f"{r['window']}: {r['state']}" + (f" ({r['why']})" if r.get("why") else ""))
        return 1 if any(r["state"] == "REFUSED" for r in rows) else 0
    store, root = store_and_root()
    if store is None:
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        return 2
    cfg = load_config()
    templates = dict(multileg.load_config().get("templates") or {})
    if args.command == "show":
        body = read_report(root) or {}
        for key, state in sorted((body.get("cells") or {}).items()):
            st = state.get("status") or {}
            print(f"{key}: {state.get('words')}" + (f"; {st['earliest_words']}" if st.get("earliest_words") else ""))
        return 0
    if not (args.template and args.underlying):
        print("give the TEMPLATE and the INDEX", file=sys.stderr)
        return 2
    template, side = args.template.upper(), args.underlying.upper()
    layer = str(cfg["certification"]["layer"])
    try:   # the owner go-live press: the one approval write (approvals.approve_cell / act), every press recorded
        out = go_live.press(store, [layer], family_of(template), side, args.command.upper(), args.who,
                            version(cfg, templates), approvals.ledger_path(root))
    except go_live.Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    write_report(root, refresh_switch(read_report(root) or {"cells": {}}, store, template, side, cfg, templates))
    print(f"{args.command} {family_of(template)} {side}: {out['press']['reference']}; switch "
          f"{out['owner_go_live']['switch']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
