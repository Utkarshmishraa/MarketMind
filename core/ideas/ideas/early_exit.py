"""T-331 (R-096) early-exit warnings: "consider exiting BEFORE the stop" for an open position or an activated idea.

User, 6 Oct 2026: "the system should avoid hitting stop-loss scenarios and try to alert the user to exit BEFORE if any
such signal appears." Design: docs/designs/T-331-early-exit.md. Values: config/early_exit.yaml (UNCALIBRATED defaults,
registered in config/settings_registry.yaml). Evidence of usefulness: docs/reviews/2026-10/14-early-exit-study.md.

T-363/T-366 (audit M-002, X1): evaluation runs in a server-side periodic worker (``worker`` below, spawned by the Orchestrator
supervisor) so a warning no longer needs an open browser; GET /monitor is read-only (``persist=False``). The ledger row and
the alert are written in ONE transaction. A position whose quote is stale, or whose bars are older than
``max_bar_age_bars`` bars, is reported "not evaluated: stale data" and never fires.

Decision support only. A warning never moves, tightens or replaces a stop (R-083: the technical rule stop stays the one
exit level), never places, modifies or cancels an order and never approves anything. ``evaluate`` is pure (no I/O, no
clock, no database); the persistence and alert emission below it are bookkeeping. Each cause fires ONCE per position per
cause (a persisted row, an idempotent migration that never deletes), is filed as an ACTION-tier alert (grouped by
alert_budget) and is merged with the Tracker's STOP_NEAR instead of duplicating it. Fail closed: an invalid config or
missing bars switch a cause off with a visible reason; nothing is invented.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from shared.contracts.indicators import ema
from ideas.ideas.series import session_vwap
from shared.session import IST
from shared.contracts.bar import Bar
from ideas import clock as clk

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "early_exit.yaml"
EVENT_TYPE = "EARLY_EXIT_WARNING"
UNDERLYING_INVALIDATION = "UNDERLYING_INVALIDATION"
VWAP_EMA = "VWAP_EMA_RECLAIM_AGAINST"
MOMENTUM = "MOMENTUM_REVERSAL"
INDEX_AGAINST = "INDEX_TURNED_AGAINST"
TIME_STOP = "TIME_STOP_APPROACHING"
NEAR_STOP = "NEAR_STOP_ADVERSE_MOMENTUM"
CAUSES = (UNDERLYING_INVALIDATION, VWAP_EMA, MOMENTUM, INDEX_AGAINST, TIME_STOP, NEAR_STOP)
SEVERITIES = ("high", "medium", "low")
PREFIX = "Your position (personal trade) — rule levels, decision support only, no orders placed"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS early_exit_warnings (
  position_key TEXT NOT NULL, cause TEXT NOT NULL, session TEXT NOT NULL, fired_at TEXT NOT NULL,
  severity TEXT NOT NULL, reason TEXT NOT NULL, price REAL, r_lost REAL, evidence_json TEXT NOT NULL,
  merged_stop_near INTEGER NOT NULL DEFAULT 0, event_id TEXT, PRIMARY KEY (position_key, cause));
CREATE INDEX IF NOT EXISTS early_exit_session ON early_exit_warnings(session);
"""


class EarlyExitConfigError(ValueError):
    """config/early_exit.yaml is missing or invalid: the feature is off and the monitor says why."""


# ── config ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _number(block: dict, key: str, name: str, *, integer: bool = False, minimum: float = 0.0, strict: bool = True) -> float:
    value = block.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EarlyExitConfigError(f"{name}.{key} must be a number, got {value!r}")
    if value < minimum or (strict and value == minimum) or (integer and int(value) != value):
        raise EarlyExitConfigError(f"{name}.{key} out of range: {value!r}")
    return int(value) if integer else float(value)


def load_config(path: Path | None = None) -> dict:
    """The validated early-exit config. Raises EarlyExitConfigError (never guesses)."""
    from config_cache import load_yaml
    try:
        raw = load_yaml(path or CONFIG_PATH) or {}   # T-1515: parsed once per file content
    except (OSError, ValueError) as exc:
        raise EarlyExitConfigError(f"early-exit config unreadable: {exc}") from exc
    if not isinstance(raw, dict):
        raise EarlyExitConfigError("early-exit config is not a mapping")
    try:
        severity = {str(k): str(v).lower() for k, v in raw["severity"].items()}
        for cause in CAUSES:
            if severity.get(cause) not in SEVERITIES:
                raise EarlyExitConfigError(f"severity.{cause} must be one of {SEVERITIES}")
        flag = lambda block: bool(raw[block]["enabled"])   # noqa: E731
        cfg = {
            "enabled": bool(raw["enabled"]), "severity": severity,
            "bar_minutes": _number(raw, "bar_minutes", "early_exit", integer=True),
            "invalidation": {"enabled": flag("underlying_invalidation")},
            "vwap_ema": {"enabled": flag("vwap_ema"),
                         "ema_period": _number(raw["vwap_ema"], "ema_period", "vwap_ema", integer=True),
                         "min_bars": _number(raw["vwap_ema"], "min_bars", "vwap_ema", integer=True)},
            "momentum": {"enabled": flag("momentum_reversal"),
                         "consecutive_bars": _number(raw["momentum_reversal"], "consecutive_bars", "momentum_reversal",
                                                     integer=True),
                         "volume_ratio_min": _number(raw["momentum_reversal"], "volume_ratio_min", "momentum_reversal"),
                         "volume_lookback_bars": _number(raw["momentum_reversal"], "volume_lookback_bars",
                                                         "momentum_reversal", integer=True)},
            "index": {"enabled": flag("index_alignment"),
                      "confirm_bars": _number(raw["index_alignment"], "confirm_bars", "index_alignment", integer=True)},
            "time_stop": {"enabled": flag("time_stop"),
                          # T-873: 'HH:MM' or a session-schedule anchor ('INDEX.close'), resolved per day
                          "last_exit": last_exit_on(raw["time_stop"]["last_exit_ist"], clk.now(IST).date()),
                          "last_exit_spec": raw["time_stop"]["last_exit_ist"],
                          "minutes_before": _number(raw["time_stop"], "minutes_before", "time_stop")},
            "near_stop": {"enabled": flag("near_stop"),
                          "within_pct": _number(raw["near_stop"], "within_pct_of_risk", "near_stop"),
                          "adverse_closes": _number(raw["near_stop"], "adverse_closes", "near_stop", integer=True)},
            "quiet_stop_within_pct": _number(raw["opening_quiet"], "stop_within_pct_of_risk", "opening_quiet",
                                             minimum=0.0, strict=False),
            # T-366 (X1b): bar-based causes are not evaluated when the newest closed bar is older than this many bars
            "max_bar_age_bars": _number(raw, "max_bar_age_bars", "early_exit", integer=True) if "max_bar_age_bars" in raw else 3,
            "worker_interval_seconds": (_number(raw, "worker_interval_seconds", "early_exit")
                                        if "worker_interval_seconds" in raw else 30.0),
        }
    except EarlyExitConfigError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise EarlyExitConfigError(f"early-exit config incomplete or invalid: {exc!r}") from exc
    return cfg


# ── small helpers ───────────────────────────────────────────────────────────────────────────────────────────────────

def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.2f}"


def closed_session_bars(bars: list[Bar] | None, day: date, now: datetime, minutes: int) -> list[Bar]:
    """Closed bars (open time + size <= now) of one IST session, oldest first, de-duplicated by open time."""
    step, unique = timedelta(minutes=minutes), {}
    for bar in bars or []:
        if bar.ts + step <= now and bar.ts.astimezone(IST).date() == day:
            unique[bar.ts] = bar
    return [unique[ts] for ts in sorted(unique)]


# ── the trade under watch ───────────────────────────────────────────────────────────────────────────────────────────

def trade_from(subject: dict, raw: dict | None = None) -> dict | None:
    """Normalise a /monitor position row (with the raw Tracker position as ``raw``) or an idea dict. None when the
    entry, the stop or the entry time are unknown: nothing is inferred."""
    raw = raw or {}
    idea = subject.get("idea") if isinstance(subject.get("idea"), dict) else {}
    is_position = "position_id" in subject or "avg_price" in subject
    if is_position:
        entry = _num(subject.get("anchor_entry")) or _num(subject.get("avg_price"))
        initial = _num(subject.get("stop"))
        stop = _num(subject.get("current_stop")) or initial
        trail = _num(subject.get("trailing_stop"))
        quantity = _num(subject.get("quantity"))
        short = (quantity is not None and quantity < 0) or (initial is not None and entry is not None and initial > entry)
        sign = -1 if short else 1
        if stop is not None and trail is not None and sign * (trail - stop) > 0:
            stop = trail
        entry_at = _time(subject.get("opened_at"))
        key = str(subject.get("position_id") or subject.get("key") or "")
        kind, name = "position", subject.get("name") or subject.get("tradingsymbol")
        option_type = raw.get("option_type") or (idea.get("contract") or {}).get("option_type")
        invalidation = _num(idea.get("underlying_invalidation"))
        underlying = subject.get("underlying")
        token, ltp = subject.get("instrument_token"), _num(subject.get("ltp"))
        is_option = subject.get("kind") == "OPTION"
        # T-2100: the Tracker's answer of the one plan-exit rule (time_facts.plan_exit_applies); the inputs as fallback
        applies = (subject.get("time_facts") or {}).get("plan_exit_applies")
        plan = {"applies": applies if isinstance(applies, bool) else None, "product": subject.get("product"),
                "expiry": subject.get("expiry") or raw.get("expiry"),
                "horizon": (raw.get("levels") or {}).get("horizon") or idea.get("horizon")}
    else:
        contract = subject.get("contract") or {}
        entry, initial = _num(subject.get("entry")), _num(subject.get("stop"))
        stop, sign = initial, (-1 if str(subject.get("side") or "BUY").upper() == "SELL" else 1)
        entry_at = _time(subject.get("entry_at"))
        key = str(subject.get("idea_id") or "")
        kind, name = "idea", contract.get("display_name") or subject.get("symbol")
        option_type, invalidation = contract.get("option_type"), _num(subject.get("underlying_invalidation"))
        underlying, token, ltp = subject.get("symbol"), contract.get("instrument_token"), _num(subject.get("ltp"))
        is_option = bool(contract)
        plan = {"applies": None, "product": None, "expiry": contract.get("expiry"), "horizon": subject.get("horizon")}
    if not key or entry is None or initial is None or stop is None or entry_at is None or entry == initial:
        return None
    if is_option:   # a long option moves with the underlying for CE and against it for PE
        usign = (sign if option_type == "CE" else -sign if option_type == "PE" else None)
    else:
        usign = sign
    return {"key": key, "kind": kind, "name": name, "entry": entry, "initial_stop": initial, "stop": stop,
            "risk": abs(entry - initial), "ltp": ltp, "entry_at": entry_at, "sign": sign, "usign": usign,
            "invalidation": invalidation, "underlying": underlying, "instrument_token": token,
            "quote_stale": bool(subject.get("quote_stale")) if is_position else False, "plan": plan}


def r_now(trade: dict, price: float) -> float:
    """Signed R at ``price``: negative is a loss in multiples of the initial risk."""
    return round(trade["sign"] * (price - trade["entry"]) / trade["risk"], 2)


# ── the causes (each returns a warning dict, or None, or a skip reason string) ──────────────────────────────────────

def _cause_invalidation(trade, bars, ctx):
    level, usign = trade["invalidation"], trade["usign"]
    if level is None or usign is None:
        return "no rule stop on the underlying or no direction"
    sess = ctx["underlying"]
    if not sess:
        return "no closed underlying bars"
    last = sess[-1]
    if last.ts + ctx["step"] <= trade["entry_at"]:
        return "no underlying bar has closed since entry"
    if usign * (last.close - level) > 0:
        return None
    name = trade["underlying"] or "Underlying"
    word = "below" if usign > 0 else "above"
    return {"reason": f"{name} closed {_fmt(last.close)} {word} the rule stop on the underlying {_fmt(level)} "
                      f"(5m bar {clk.ist_hhmm(last.ts)}): the level your idea depended on has failed on a closed bar.",
            "evidence": {"underlying_close": last.close, "invalidation": level, "bar_time": last.ts.isoformat()}}


def _cause_vwap_ema(trade, bars, ctx):
    cfg, sess, sign = ctx["cfg"]["vwap_ema"], ctx["bars"], trade["sign"]
    if len(sess) < cfg["min_bars"]:
        return f"fewer than {cfg['min_bars']} closed bars"
    last = len(sess) - 1
    after = {i for i, b in enumerate(sess) if b.ts + ctx["step"] > trade["entry_at"]}
    if last not in after:
        return "no bar has closed since entry"
    levels = (("VWAP", session_vwap(sess)),   # T-962: the one session VWAP (resets each IST session)
              (f"EMA{cfg['ema_period']}", ema([b.close for b in sess], cfg["ema_period"])))
    hit = []
    for name, series in levels:
        adverse = lambda i: series[i] is not None and sign * (sess[i].close - series[i]) < 0   # noqa: E731
        if not adverse(last):
            continue
        start = last
        while start > 0 and adverse(start - 1):
            start -= 1
        # back THROUGH the level: the bar before the adverse run closed on the right side of it, the run began after entry
        if start >= 1 and start in after and series[start - 1] is not None and sign * (sess[start - 1].close - series[start - 1]) >= 0:
            hit.append({"level": name, "value": round(series[last], 2), "crossed_at": sess[start].ts.isoformat(),
                        "bars_against": last - start + 1})
    if not hit:
        return None
    names = " and ".join(f"{h['level']} {_fmt(h['value'])}" for h in hit)
    word = "below" if sign > 0 else "above"
    return {"reason": f"A closed 5m bar ({clk.ist_hhmm(sess[last].ts)}) closed at {_fmt(sess[last].close)}, back {word} {names} "
                      f"after your entry.",
            "evidence": {"close": sess[last].close, "bar_time": sess[last].ts.isoformat(), "levels": hit}}


def _adverse(bar: Bar, sign: int) -> bool:
    return sign * (bar.close - bar.open) < 0


def _cause_momentum(trade, bars, ctx):
    cfg, sess, sign, step = ctx["cfg"]["momentum"], ctx["bars"], trade["sign"], ctx["step"]
    n = cfg["consecutive_bars"]
    if len(sess) < n + 1:
        return f"fewer than {n + 1} closed bars"
    tail, before = sess[-n:], sess[:-n]
    if any(b.ts + step <= trade["entry_at"] for b in tail):
        return "the last bars include one that closed before entry"
    pool = [b.volume for b in before[-cfg["volume_lookback_bars"]:]]
    if len(pool) < 3 or sum(pool) <= 0:
        return "no volume history to compare with"
    average = sum(pool) / len(pool)
    if not all(_adverse(b, sign) for b in tail):
        return None
    ranges = [b.high - b.low for b in sess[-n - 1:]]
    if not all(ranges[i + 1] > ranges[i] for i in range(n)):
        return None
    if not all(b.volume > cfg["volume_ratio_min"] * average for b in tail):
        return None
    return {"reason": f"{n} consecutive adverse 5m closes ending {clk.ist_hhmm(tail[-1].ts)}, each with a wider range than the "
                      f"bar before and volume above the {len(pool)}-bar average ({average:,.0f}).",
            "evidence": {"bars": [{"time": b.ts.isoformat(), "open": b.open, "close": b.close,
                                   "range": round(b.high - b.low, 4), "volume": b.volume} for b in tail],
                         "average_volume": round(average, 1), "volume_ratio_min": cfg["volume_ratio_min"]}}


def _cause_index(trade, bars, ctx):
    cfg, usign, step = ctx["cfg"]["index"], trade["usign"], ctx["step"]
    sess = ctx["index"]
    if usign is None:
        return "trade direction against the index unknown"
    n = cfg["confirm_bars"]
    if len(sess) < n + 1:
        return "no closed index bars"
    vw = session_vwap(sess)   # T-962: the one session VWAP
    side = lambda i: None if vw[i] is None else usign * (sess[i].close - vw[i])   # noqa: E731
    at_entry = [i for i, b in enumerate(sess) if b.ts + step <= trade["entry_at"]]
    if not at_entry or side(at_entry[-1]) is None:
        return "index alignment at entry is unknown"
    if side(at_entry[-1]) < 0:
        return None   # it was already against the trade at entry: not a flip
    tail = range(len(sess) - n, len(sess))
    if any(sess[i].ts + step <= trade["entry_at"] or side(i) is None or side(i) >= 0 for i in tail):
        return None
    last = len(sess) - 1
    return {"reason": f"NIFTY was with your trade at entry and has now closed {n} bars on the wrong side of its VWAP "
                      f"({_fmt(sess[last].close)} vs {_fmt(vw[last])}).",
            "evidence": {"index_close": sess[last].close, "index_vwap": round(vw[last], 2), "bars_against": n,
                         "bar_time": sess[last].ts.isoformat()}}


def last_exit_on(spec, day) -> time:
    """T-873: the plan's last-exit time on ``day``: a schedule anchor (config/session_schedule.yaml, NSE circulars) or
    an 'HH:MM' policy literal. Raises when the schedule has no such anchor for the day (callers fail closed)."""
    import shared.session
    resolved = shared.session.resolve_time(spec, day)
    if resolved is None:
        raise ValueError(f"time_stop.last_exit_ist {spec!r}: no schedule anchor for {day}")
    return resolved


def plan_exit_applies(trade: dict, day: date) -> bool:
    """T-2100: the time stop is for intraday plans only (option_facts.plan_exit_rule, the one rule): the Tracker's own
    answer for a position, else the rule on the trade's product, expiry and horizon. A trade without plan facts (an
    older caller) keeps the reminder (fail closed)."""
    plan = trade.get("plan") or {}
    if isinstance(plan.get("applies"), bool):
        return plan["applies"]
    from shared.contracts import option_facts
    try:
        expiry = date.fromisoformat(str(plan["expiry"])[:10]) if plan.get("expiry") else None
    except ValueError:
        expiry = None
    return option_facts.plan_exit_rule(product=plan.get("product"), expiry=expiry, today=day,
                                       horizon=plan.get("horizon"))["applies"]


def _cause_time(trade, bars, ctx):
    cfg, now = ctx["cfg"]["time_stop"], ctx["now"]
    day = now.astimezone(IST).date()
    if not plan_exit_applies(trade, day):
        return None   # T-2100: a carried plan (NRML / CNC, expiry after today) gets no 15:15 exit instruction
    exit_t = last_exit_on(cfg["last_exit_spec"], day) if cfg.get("last_exit_spec") is not None else cfg["last_exit"]
    cfg = {**cfg, "last_exit": exit_t}
    last_exit = datetime.combine(day, exit_t, IST)
    if not last_exit - timedelta(minutes=cfg["minutes_before"]) <= now < last_exit:
        return None
    left = round((last_exit - now).total_seconds() / 60, 1)
    return {"reason": f"{left:g} minutes to the last-exit time {cfg['last_exit'].strftime('%H:%M')}: do not carry the "
                      f"trade past it by accident (your broker may square off an MIS position for a fee).",
            "evidence": {"minutes_left": left, "last_exit_ist": cfg["last_exit"].strftime("%H:%M")}}


def _cause_near_stop(trade, bars, ctx):
    cfg, sess, sign = ctx["cfg"]["near_stop"], ctx["bars"], trade["sign"]
    price, stop, risk = ctx["price"], trade["stop"], trade["risk"]
    distance = sign * (price - stop)
    if distance > risk * cfg["within_pct"] / 100:
        return None
    k = cfg["adverse_closes"]
    if len(sess) < k + 1:
        return f"fewer than {k + 1} closed bars to judge momentum"
    closes = [b.close for b in sess[-k - 1:]]
    if not all(sign * (closes[i + 1] - closes[i]) < 0 for i in range(k)):
        return None
    pct = round(100 * distance / risk, 1)
    side = "above" if sign > 0 else "below"
    return {"reason": f"Price {_fmt(price)} is {pct:g}% of the initial risk {side} the stop {_fmt(stop)} and the last {k} "
                      f"5m closes were all against you.",
            "evidence": {"price": price, "stop": stop, "distance_pct_of_risk": pct, "closes": closes,
                         "stop_near_seen": bool(ctx.get("stop_near_seen"))}}


_CAUSE_FUNCTIONS = ((UNDERLYING_INVALIDATION, "invalidation", _cause_invalidation), (VWAP_EMA, "vwap_ema", _cause_vwap_ema),
                    (MOMENTUM, "momentum", _cause_momentum), (INDEX_AGAINST, "index", _cause_index),
                    (TIME_STOP, "time_stop", _cause_time), (NEAR_STOP, "near_stop", _cause_near_stop))


def evaluate_detailed(trade_or_subject: dict, bars: list[Bar] | None, context: dict | None = None) -> tuple[list[dict], dict]:
    """(warnings, not_evaluated) for one open trade at ``context['now']``.

    ``bars``: the traded instrument's 5m bars (closed ones are used; an open bar is ignored). ``context``: ``now``
    (aware datetime), ``cfg`` (load_config(); loaded when absent), ``underlying_bars`` and ``index_bars`` (5m),
    ``stop_near_seen`` (the Tracker already raised STOP_NEAR), ``quiet`` (inside the opening quiet window; computed from
    config/alerts.yaml + risk.yaml when absent) and ``raw`` (the raw Tracker position for a monitor row).
    Each warning: id, severity, reason, evidence, r_lost (R lost so far, 0 when in profit), r_now, price, at.
    ``not_evaluated`` maps a cause id to why it could not be judged (no bars, no level): never silently "no warning"."""
    context = context or {}
    cfg = context.get("cfg") or load_config()
    now = _time(context.get("now")) or clk.now()
    trade = trade_or_subject if "sign" in trade_or_subject and "risk" in trade_or_subject \
        else trade_from(trade_or_subject, context.get("raw"))
    if not cfg["enabled"] or trade is None:
        return [], {} if trade is not None else {"*": "entry, stop or entry time unknown"}
    if trade.get("quote_stale") or context.get("quote_stale"):   # T-366 (X1a): a stale quote is never evaluated, never fired on
        return [], {"*": "not evaluated: stale data (the price quote for this position is stale)"}
    day = trade["entry_at"].astimezone(IST).date()
    step_minutes = cfg["bar_minutes"]
    sess = closed_session_bars(bars, day, now, step_minutes)
    price = trade["ltp"] if trade["ltp"] is not None else (sess[-1].close if sess else None)
    if price is None:
        return [], {"*": "no price"}
    if trade["sign"] * (price - trade["stop"]) <= 0:
        return [], {"*": "price is at or through the stop: the verdict is EXIT, not an early warning"}
    ctx = {"cfg": cfg, "now": now, "step": timedelta(minutes=step_minutes), "bars": sess, "price": price,
           "underlying": closed_session_bars(context.get("underlying_bars"), day, now, step_minutes),
           "index": closed_session_bars(context.get("index_bars"), day, now, step_minutes),
           "stop_near_seen": context.get("stop_near_seen")}
    quiet = context.get("quiet")
    if quiet is None:
        quiet = in_quiet_window(now)
    near_enough = trade["sign"] * (price - trade["stop"]) <= trade["risk"] * cfg["quiet_stop_within_pct"] / 100
    now_r = r_now(trade, price)
    warnings, skipped = [], {}
    max_age = timedelta(minutes=step_minutes * cfg.get("max_bar_age_bars", 3))
    series_of = {UNDERLYING_INVALIDATION: ctx["underlying"], VWAP_EMA: sess, MOMENTUM: sess, INDEX_AGAINST: ctx["index"], NEAR_STOP: sess}
    for cause, block, function in _CAUSE_FUNCTIONS:
        if not cfg[block]["enabled"]:
            continue
        series = series_of.get(cause)
        if series and now - (series[-1].ts + ctx["step"]) > max_age:   # T-366 (X1b): the feed behind this cause is frozen
            skipped[cause] = (f"not evaluated: stale data (newest closed bar {clk.ist_hhmm(series[-1].ts)} is more than "
                              f"{cfg.get('max_bar_age_bars', 3)} bars old)")
            continue
        try:
            found = function(trade, sess, ctx)
        except (ArithmeticError, IndexError, KeyError, TypeError, ValueError) as exc:   # a bad bar never raises out
            _log.warning("early_exit_cause_failed cause=%s error=%r", cause, exc)
            found = f"evaluation error ({type(exc).__name__})"
        if isinstance(found, str):
            skipped[cause] = found
        elif found is not None:
            if quiet and not near_enough:
                skipped[cause] = "opening quiet window and the stop is not close"
                continue
            warnings.append({"id": cause, "severity": cfg["severity"][cause], "reason": found["reason"],
                             "evidence": found["evidence"], "r_lost": max(0.0, -now_r), "r_now": now_r,
                             "price": price, "at": now.isoformat(),
                             "merges_stop_near": cause == NEAR_STOP and bool(ctx["stop_near_seen"])})
    return warnings, skipped


def evaluate(position_or_idea: dict, bars: list[Bar] | None, context: dict | None = None) -> list[dict]:
    """The warning causes now true for one open position (monitor row) or activated idea. See evaluate_detailed."""
    return evaluate_detailed(position_or_idea, bars, context)[0]


def in_quiet_window(now: datetime) -> bool:
    """Inside the opening quiet window of config/alerts.yaml (length from risk.yaml). False when it cannot be read."""
    from ideas import alert_budget
    try:
        return alert_budget.in_quiet_window(now, alert_budget.load_config())
    except alert_budget.AlertConfigError:
        return False


# ── persistence (orchestrator database; idempotent, never deletes) ──────────────────────────────────────────────────

def ensure_schema(store) -> None:
    """Idempotent migration: the once-per-cause ledger. Safe to call on every read; nothing is ever dropped or rewritten."""
    with store.connect() as conn:   # IdeaStore.connect sets WAL + busy_timeout
        conn.executescript(_SCHEMA)


def history(store, key: str) -> list[dict]:
    try:
        with store.connect() as conn:
            rows = conn.execute("SELECT * FROM early_exit_warnings WHERE position_key=? ORDER BY fired_at, cause",
                                (key,)).fetchall()
    except sqlite3.OperationalError:   # the read-only GET path may run before the worker created the ledger
        return []
    return [{"id": r["cause"], "severity": r["severity"], "reason": r["reason"], "fired_at": r["fired_at"],
             "price": r["price"], "r_lost": r["r_lost"], "evidence": json.loads(r["evidence_json"]),
             "merged_with_stop_near": bool(r["merged_stop_near"])} for r in rows]


def record(store, trade: dict, warning: dict, now: datetime) -> bool:
    """Persist the first firing of this cause for this position; True only the first time. A cause merged with an
    existing STOP_NEAR is recorded but files no second alert. T-366 (M-002b): the ledger row and the alert are written
    in ONE transaction: if filing the alert fails for any reason except a same-id content conflict, the ledger row rolls
    back too and the next pass retries, so a warning can never be marked fired without its alert."""
    event_id = f"EARLYEXIT-{trade['key']}-{warning['id']}"
    merged = bool(warning.get("merges_stop_near"))
    with store.connect() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO early_exit_warnings (position_key, cause, session, fired_at, severity, reason, price,"
            " r_lost, evidence_json, merged_stop_near, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (trade["key"], warning["id"], now.astimezone(IST).date().isoformat(), now.isoformat(), warning["severity"],
             warning["reason"], warning["price"], warning["r_lost"],
             json.dumps(warning["evidence"], sort_keys=True, default=str, allow_nan=False), int(merged),
             None if merged else event_id))
        first = cursor.rowcount == 1
        if first and not merged:
            _file_alert(store, trade, warning, now, event_id, conn)
    return first


def _file_alert(store, trade: dict, warning: dict, now: datetime, event_id: str, conn) -> None:
    """ACTION-tier alert in the alerts feed (ALERT_ONLY: never pending, never approvable, never forwarded). Held-position
    category + position_id make alert_budget tier it ACTION; repeats within the grouping window fold with a count."""
    from ideas.inbox import ALERT_ONLY
    name = trade.get("name") or trade["key"]
    message = (f"{PREFIX}. Early-exit warning for {name}: {warning['reason']} "
               f"(severity {warning['severity']}, R now {warning['r_now']:+.2f}). Uncalibrated: acting on every such warning lost R in the system's own study. "
               "The rule stop is unchanged. This is a rule-based prompt, not a prediction. Your decision.")
    payload = {"event_type": EVENT_TYPE, "cause": warning["id"], "severity": warning["severity"],
               "position_id": trade["key"] if trade["kind"] == "position" else None,
               "idea_id": trade["key"] if trade["kind"] == "idea" else None,
               "tradingsymbol": name, "display_name": name, "reason": warning["reason"], "r_now": warning["r_now"],
               "r_lost": warning["r_lost"], "evidence": warning["evidence"], "price": warning["price"],
               "category": "PERSONAL_TRADE", "source": "ORCHESTRATOR"}
    try:
        store.inbox.accept_in(conn, event_id=event_id, source="ORCHESTRATOR", category="PERSONAL_TRADE",
                              title=f"{EVENT_TYPE} · {name} · {warning['id']}", message=message, payload=payload,
                              symbol=trade.get("underlying"), event_at=now.isoformat(), status=ALERT_ONLY)
    except ValueError as exc:   # same id with different content: keep the first, never raise into the monitor
        _log.warning("early_exit_alert_conflict event_id=%s error=%s", event_id, exc)


# ── bars wiring (read-only; the monitor never fetches from Kite) ────────────────────────────────────────────────────

BarsSource = Callable[[dict], dict]
_bars_source: BarsSource | None = None


def set_bars_source(source: BarsSource | None) -> None:
    """Register ``source(trade) -> {"bars": [...], "underlying_bars": [...], "index_bars": [...]}`` (closed 5m Bar lists).
    Wired once at start-up, see docs/designs/T-331-early-exit.md. Unset: bar-based causes report "no bars"."""
    global _bars_source
    _bars_source = source


def cache_bars_source(cache, underlying_token: Callable[[str | None], int | None] = lambda symbol: None,
                      index_symbol: str = "NIFTY 50") -> BarsSource:
    """A source over the idea passes' BarCache: only what those passes already hold, never a fetch."""
    def source(trade: dict) -> dict:
        start = datetime.combine(trade["entry_at"].astimezone(IST).date(), time(0), IST)

        def get(token) -> list[Bar]:
            try:
                return cache.bars(int(token), "5m", start) if token else []
            except (TypeError, ValueError):
                return []
        return {"bars": get(trade.get("instrument_token")),
                "underlying_bars": get(underlying_token(trade.get("underlying"))),
                "index_bars": get(underlying_token(index_symbol))}
    return source


# ── monitor integration ─────────────────────────────────────────────────────────────────────────────────────────────

def _empty(history_rows: list[dict] | None = None, **extra) -> dict:
    return {"active": [], "history": history_rows or [], **extra}


def annotate_positions(store, rows: list[dict], raw_by_id: dict[str, dict], now: datetime,
                       bars_source: BarsSource | None = None, cfg: dict | None = None, persist: bool = False) -> None:
    """Add ``early_exit: {active, history, ...}`` to each /monitor active row (additive). ``active`` = causes true now;
    ``history`` = every cause that has fired for the position (once each). Never raises into the monitor read.
    ``persist=False`` (the GET /monitor path) is READ-ONLY: nothing is written, no alert is filed. Only the server
    worker (``run_once``) passes ``persist=True``."""
    try:
        cfg = cfg or load_config()
    except EarlyExitConfigError as exc:
        _log.warning("early_exit_disabled reason=%s", exc)
        for row in rows:
            row["early_exit"] = _empty(enabled=False, error=str(exc))
        return
    if not cfg["enabled"]:
        for row in rows:
            row["early_exit"] = _empty(enabled=False)
        return
    source = bars_source or _bars_source
    if persist:
        try:
            ensure_schema(store)
        except Exception as exc:   # noqa: BLE001 - a read model must survive a locked or read-only database
            _log.warning("early_exit_schema_failed error=%r", exc)
            for row in rows:
                row["early_exit"] = _empty(enabled=True, error="warning ledger unavailable")
            return
    for row in rows:
        try:
            row["early_exit"] = _annotate_one(store, row, raw_by_id.get(row.get("position_id")) or {}, now, source, cfg, persist)
        except Exception as exc:   # noqa: BLE001
            _log.warning("early_exit_row_failed key=%s error=%r", row.get("key"), exc)
            row["early_exit"] = _empty(enabled=True, error="evaluation failed")


def _annotate_one(store, row: dict, raw: dict, now: datetime, source: BarsSource | None, cfg: dict,
                  persist: bool = False) -> dict:
    key = str(row.get("position_id") or row.get("key") or "")
    past = history(store, key) if key else []
    if row.get("closing") or row.get("status") != "OPEN":
        return _empty(past, enabled=True)
    trade = trade_from(row, raw)
    if trade is None:
        return _empty(past, enabled=True, not_evaluated={"*": "entry, stop or entry time unknown"})
    inputs = {}
    if source is not None:
        try:
            inputs = source(trade) or {}
        except Exception as exc:   # noqa: BLE001
            _log.warning("early_exit_bars_failed key=%s error=%r", key, exc)
    stop_near = any((e or {}).get("type") == "STOP_NEAR" for e in row.get("alerts") or [])
    context = {"now": now, "cfg": cfg, "raw": raw, "underlying_bars": inputs.get("underlying_bars"),
               "index_bars": inputs.get("index_bars"), "stop_near_seen": stop_near}
    warnings, skipped = evaluate_detailed(trade, inputs.get("bars"), context)
    if source is None:
        skipped = {**skipped, "bars": "no bar source wired: bar-based causes were not evaluated"}
    if persist:
        for warning in warnings:
            try:
                record(store, trade, warning, now)
            except Exception as exc:   # noqa: BLE001 - rolled back as one unit: the next pass retries (M-002b)
                _log.warning("early_exit_record_failed key=%s cause=%s error=%r", key, warning.get("id"), exc)
    return {"active": warnings, "history": history(store, key), "enabled": True, "not_evaluated": skipped,
            "uncalibrated": True}


# -- server-side periodic evaluation (M-002): no browser needed ---------------------------------------------------

_running = False   # single-flight flag (one event loop thread: check-and-set is atomic): a slow pass is never overlapped


LANE_PAYLOAD_KEY = "option_lane"   # = ideas.ideas.option_lane.record.PAYLOAD_KEY (the lane's facts on its inbox rows)


async def annotate_lane_rows(items: list) -> None:
    """T-3658 (live 16 Nov 2026: all 13 options lane alerts of the session were held, never sent, and lapsed 30 min
    later as "Ended"). This worker pass is the only build that drives the alert lifecycle (monitor._stamp_desk ->
    alerts.service.lifecycle_in), and since T-3489 a lane row is TAKE only on this pass's own live quote and premium
    chase check (desk_action._lane_live reads item["liquidity"] and the risk gate). The pass annotated nothing, so every
    lane row was WATCH "no live quote" (a data fault), its held alert never confirmed and never sounded. The pending
    options lane rows now get the Desk's one card annotation (journal's registered annotator: live quote, risk gate),
    the same the Desk GET and the card verdicts use; other rows stay unannotated (this pass does not need them). No
    annotator registered or a failure leaves the rows without a quote: they stay WATCH (fail closed), logged."""
    from ideas.ideas import journal
    annotate = journal.card_annotator()
    rows = [i for i in items or [] if isinstance(i, dict) and i.get("status") == "PENDING_APPROVAL"
            and isinstance((i.get("payload") or {}).get(LANE_PAYLOAD_KEY), dict)]
    if not rows:
        return
    if annotate is None:
        _log.warning("lane_rows_not_annotated reason=no card annotator registered rows=%d", len(rows))
        return
    try:
        await annotate(rows)
    except Exception as exc:   # noqa: BLE001 - the rows keep no quote: WATCH, never TAKE (fail closed)
        _log.warning("lane_rows_not_annotated error=%s rows=%d", type(exc).__name__, len(rows))


async def run_once(store, tracker_url: str | None, now: datetime | None = None, build=None) -> dict:
    """One server-side evaluation pass over the user's open positions: files each warning once (ledger and alert in one
    transaction) exactly as the browser-driven path used to, but without any browser. Single-flight: returns
    ``{"skipped": "busy"}`` if a pass is already running. ``build`` is injectable for tests (default monitor.build_monitor)."""
    global _running
    if _running:
        return {"skipped": "busy"}
    _running = True
    try:
        from ideas.ideas import monitor

        async def lane_annotation(items: list) -> None:
            await annotate_lane_rows(items)
        from ideas.ideas import liquidity
        builder = build or monitor.build_monitor
        try:
            catalogue = store.catalogue_source() if getattr(store, "catalogue_source", None) else (None, None)
        except Exception:   # noqa: BLE001 - no catalogue only means contract checks are skipped, as on the GET path
            catalogue = (None, None)
        # T-1267: this pass refreshes the open legs' option quotes (the waiting read, off the browser path) so the GET,
        # which only reads the cache and never waits, finds them. Display values only: nothing below reads them.
        # G6 #8: while the market is quiet (shared.session.quiet_since) that read sends nothing (no Kite, no Insight):
        # each leg is valued from its last stored quote, labelled "market closed: last close".
        body = await builder(store, tracker_url, catalogue, lane_annotation, None, now, persist_early_exit=True,
                             quotes=liquidity.prefetch_contract_quotes)
        rows = body.get("active") or []
        # owner 10 Nov 2026: the new cards' verdicts are recorded by their own loop (journal.CardRecorder), woken by the
        # new card itself, no longer behind this positions pass
        return {"positions": sum(1 for r in rows if not r.get("closing")),
                "warnings_active": sum(len((r.get("early_exit") or {}).get("active") or []) for r in rows)}
    finally:
        _running = False


async def worker(store, tracker_url: str | None, interval_seconds: float | None = None, sleep=clk.sleep) -> None:
    """Supervised loop (api.py spawns it like the other workers): one pass every ``worker_interval_seconds``. A failing pass
    is logged and retried on the next tick; the supervisor restarts the loop itself if it ever dies."""
    while True:
        try:
            wait = interval_seconds or load_config().get("worker_interval_seconds", 30.0)
        except EarlyExitConfigError:
            wait = interval_seconds or 30.0
        try:
            if getattr(store, "mode", "LIVE") == "LIVE":
                await run_once(store, tracker_url)
        except Exception as exc:   # noqa: BLE001 - one failed pass never stops the loop
            _log.warning("early_exit_pass_failed error=%s", type(exc).__name__)
            from ideas.ideas import monitor   # T-1187: a failed pass is a monitoring failure (in-app alert)
            await asyncio.to_thread(monitor.report_monitoring, store, None, None, clk.now(),
                                    causes=["PASS_FAILED"])
        await sleep(wait)
