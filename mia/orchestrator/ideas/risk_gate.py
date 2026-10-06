"""T-181 idea risk gate (phase 1: annotate, never hide).

Pure functions: every entry-type idea event is checked against `config/risk.yaml`. Each check reads its limit
from config; a missing limit, level or input makes that check UNAVAILABLE, never PASS. Exit and update events
get verdict N/A. Decision support only: nothing here sizes, places or routes an order.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from orchestrator import reward_risk
from orchestrator.ideas.series import IST
from orchestrator.risk import _RISK_CONFIG as RISK_CONFIG  # one path for the RiskEngine and the idea gate

CLOSE_EVENTS = {"STOP_HIT", "TRAILING_STOP_HIT", "EXPIRY_EXIT", "TIME_EXIT"}
LABELS = {"risk_reward": "Reward : risk", "per_trade_risk": "Risk per trade", "daily_loss_remaining":
          "Daily loss left", "last_entry_time": "Last entry time", "trades_per_day": "Trades today",
          "cooldown_after_stop": "Cooldown after stop", "opening_window": "Opening window",
          "bid_ask_spread": "Bid-ask spread", "option_volume": "Option volume", "option_oi": "Open interest",
          "premium_chase": "Premium chase", "historical_expectancy": "Backtest expectancy",
          "fo_ban": "F&O ban list"}
QUOTE_REASON = "needs a live quote at approval"


def load_config(path: Path | None = None) -> tuple[dict, str | None]:
    """risk.yaml and a short content hash; ({}, None) when unreadable (every check then reports UNAVAILABLE)."""
    try:
        raw = Path(path or RISK_CONFIG).read_bytes()
        data = yaml.safe_load(raw) or {}
        return (data if isinstance(data, dict) else {}), sha256(raw).hexdigest()[:12]
    except (OSError, yaml.YAMLError):
        return {}, None


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _hhmm(value) -> time | None:
    try:
        return time.fromisoformat(str(value)) if value is not None else None
    except ValueError:
        return None


def event_time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(IST) if value.tzinfo else None
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(IST) if parsed.tzinfo else None


def subject_from_item(item: dict, idea: dict | None = None) -> dict:
    """The event an inbox item announces, with levels from its payload (falling back to the stored idea)."""
    pay = item.get("payload") or {}
    detail = pay.get("detail") or {}
    idea = idea or {}
    targets = detail.get("targets") if detail.get("targets") is not None else idea.get("targets") or []
    return {"idea_id": pay.get("idea_id"), "event_type": pay.get("event_type"), "kind": pay.get("kind") or idea.get("kind"),
            "entry": _num(pay.get("price")) if pay.get("event_type") != "WATCHLIST" else None,
            "stop": _num(detail.get("stop", idea.get("stop"))), "targets": list(targets),
            "contract": pay.get("contract") or idea.get("contract"),
            "at": item.get("event_at") or next((e["at"] for e in idea.get("events", [])
                                                if e.get("event_id") == item.get("event_id")), None)}


def _check(name: str, status: str, value=None, limit=None, unit: str = "", reason: str = "") -> dict:
    return {"name": name, "label": LABELS.get(name, name), "status": status,
            "passed": True if status == "PASS" else False if status == "FAIL" else None,
            "value": value, "limit": limit, "unit": unit, "reason": reason}


def _missing(name: str, key: str) -> dict:
    return _check(name, "UNAVAILABLE", reason=f"limit {key} not configured in risk.yaml")


def _notified(idea: dict, event: dict, only_notified: bool) -> bool:
    return not only_notified or (idea.get("notify", True) and event["event_id"] not in set(idea.get("silent_events") or []))


def _day_events(subject: dict, context: dict, gate: dict, types: set[str]) -> list[tuple[datetime, dict, dict]]:
    """Same-kind events of `types` on the subject's IST day strictly before it (point in time), other ideas only."""
    at = event_time(subject["at"])
    out = []
    for idea in context.get("day_ideas") or []:
        if idea.get("kind") != subject["kind"] or idea.get("idea_id") == subject["idea_id"]:
            continue
        for event in idea.get("events") or []:
            when = event_time(event.get("at"))
            if (event.get("type") in types and when is not None and when.date() == at.date() and when < at
                    and _notified(idea, event, gate.get("count_only_notified", True))):
                out.append((when, idea, event))
    return out


def realised_loss_from_ideas(subject: dict, context: dict, gate: dict, lots: float) -> float | None:
    """Net realised loss (rupees, >= 0) of the day's closed option ideas before the subject event."""
    at = event_time(subject["at"])
    net = 0.0
    for idea in context.get("day_ideas") or []:
        if idea.get("kind") != "OPTION" or idea.get("idea_id") == subject["idea_id"]:
            continue
        lot = _num((idea.get("contract") or {}).get("lot_size"))
        entry = _num(idea.get("entry"))
        for event in idea.get("events") or []:
            when = event_time(event.get("at"))
            final = event.get("type") in CLOSE_EVENTS or (str(event.get("type", "")).startswith("TARGET_")
                                                          and (event.get("detail") or {}).get("final"))
            if (final and when is not None and when.date() == at.date() and when < at
                    and _notified(idea, event, gate.get("count_only_notified", True))):
                if lot is None or entry is None or _num(event.get("price")) is None:
                    return None
                net += (event["price"] - entry) * lot * lots
                break
    return round(max(0.0, -net), 2)


def evaluate(item_or_idea: dict, context: dict | None, config: dict | None) -> dict:
    """Gate verdict for one inbox item (or a prepared subject dict with event_type/entry/stop/targets/at)."""
    context, config = context or {}, config or {}
    subject = (subject_from_item(item_or_idea, context.get("idea")) if "payload" in item_or_idea else item_or_idea)
    gate = config.get("idea_gate") if isinstance(config.get("idea_gate"), dict) else None
    source = {"file": "config/risk.yaml", "version": context.get("config_version"),
              "mode": (gate or {}).get("mode")}
    result = {"verdict": "N/A", "checks": [], "reasons": [], "config_source": source,
              "event_type": subject.get("event_type")}
    if gate is None:
        return {**result, "verdict": "UNAVAILABLE", "reasons": ["idea_gate is not configured in risk.yaml"]}
    if subject.get("event_type") not in set(gate.get("entry_events") or []):
        return {**result, "reasons": ["exit / update event: the entry gate does not apply"]}
    names = (gate.get("checks") or {}).get(subject.get("kind")) or []
    if not names:
        return {**result, "verdict": "UNAVAILABLE",
                "reasons": [f"no idea_gate checks configured for {subject.get('kind') or 'unknown'} ideas"]}
    checks = [_run(name, subject, context, config, gate) for name in names]
    advisory = set(gate.get("advisory_checks") or [])
    # non_blocking_checks (T-190 historical_expectancy, phase 1): shown on the card, never decide the verdict.
    informational = set(gate.get("non_blocking_checks") or [])
    for c in checks:
        if c["name"] in informational:
            c["non_blocking"] = True
    failed = [c for c in checks if c["status"] == "FAIL" and c["name"] not in informational]
    missing = [c for c in checks if c["status"] == "UNAVAILABLE" and c["name"] not in advisory | informational]
    verdict = "BLOCK" if failed else "UNAVAILABLE" if missing else "PASS"
    return {**result, "verdict": verdict, "checks": checks,
            "reasons": [f"{c['label']}: {c['reason']}" for c in failed + missing]}


def _run(name: str, subject: dict, context: dict, config: dict, gate: dict) -> dict:
    if name not in CHECKS:
        return _check(name, "UNAVAILABLE", reason="unknown check name in idea_gate.checks")
    try:
        return CHECKS[name](subject, context, config, gate)
    except Exception as exc:  # a broken check reports UNAVAILABLE; it never breaks the inbox
        return _check(name, "UNAVAILABLE", reason=f"check could not be evaluated ({type(exc).__name__})")


def _levels(subject: dict, name: str) -> tuple[float, float] | dict:
    entry, stop = _num(subject.get("entry")), _num(subject.get("stop"))
    if entry is None or stop is None or entry == stop:
        if subject.get("event_type") == "WATCHLIST":
            return _check(name, "N/A", reason="a watch has no entry or stop yet")
        return _check(name, "UNAVAILABLE", reason="entry or stop missing on this event")
    return entry, stop


def _lot_risk(subject: dict, name: str, gate: dict) -> float | dict:
    levels = _levels(subject, name)
    if isinstance(levels, dict):
        return levels
    lot, lots = _num((subject.get("contract") or {}).get("lot_size")), _num(gate.get("lots"))
    if lot is None:
        return _check(name, "UNAVAILABLE", reason="contract lot size missing")
    if lots is None:
        return _missing(name, "idea_gate.lots")
    return round(abs(levels[0] - levels[1]) * lot * lots, 2)


def _risk_reward(subject, context, config, gate):
    entry_cfg = config.get("entry") or {}
    limit = _num(entry_cfg.get("min_risk_reward"))
    if limit is None:
        return _missing("risk_reward", "entry.min_risk_reward")
    levels = _levels(subject, "risk_reward")
    if isinstance(levels, dict):
        return levels
    m = reward_risk.measure(levels[0], levels[1], subject.get("targets"), reward_risk.basis_of(entry_cfg), limit)
    if m["status"] != "OK":
        return _check("risk_reward", "UNAVAILABLE", limit=limit, reason=m["reason"])
    rr = m["value"]
    ok = rr >= limit
    return _check("risk_reward", "PASS" if ok else "FAIL", rr, limit, "ratio",
                  f"R:R {m['shown']}; gate uses {m['used']}{m['note']}: {rr:.2f} {'meets' if ok else 'is below'} the minimum {limit:g}")


def _per_trade_risk(subject, context, config, gate):
    limit = _num((config.get("trading") or {}).get("max_risk_per_trade_rupees"))
    if limit is None:
        return _missing("per_trade_risk", "trading.max_risk_per_trade_rupees")
    risk = _lot_risk(subject, "per_trade_risk", gate)
    if isinstance(risk, dict):
        return risk
    ok = risk <= limit
    return _check("per_trade_risk", "PASS" if ok else "FAIL", risk, limit, "rupees",
                  f"Rs {risk:,.0f} for {gate.get('lots')} lot {'within' if ok else 'exceeds'} the Rs {limit:,.0f} per-trade limit")


def _daily_loss_remaining(subject, context, config, gate):
    limit = _num((config.get("trading") or {}).get("max_daily_loss_rupees"))
    if limit is None:
        return _missing("daily_loss_remaining", "trading.max_daily_loss_rupees")
    risk = _lot_risk(subject, "daily_loss_remaining", gate)
    if isinstance(risk, dict):
        return risk
    state = context.get("day_state")
    if state is None:
        return _check("daily_loss_remaining", "UNAVAILABLE", risk, limit, "rupees",
                      context.get("day_state_reason") or "today's realised loss is unknown")
    loss = _num(state.get("daily_loss_rupees"))
    if loss is None:
        return _check("daily_loss_remaining", "UNAVAILABLE", risk, limit, "rupees", "realised loss missing in day state")
    remaining = round(limit - loss, 2)
    ok = risk <= remaining
    return _check("daily_loss_remaining", "PASS" if ok else "FAIL", risk, remaining, "rupees",
                  f"Rs {risk:,.0f} at risk vs Rs {remaining:,.0f} left of the Rs {limit:,.0f} daily limit "
                  f"(realised loss Rs {loss:,.0f}, {state.get('source', 'unknown source')})")


def _subject_time(subject: dict, name: str) -> datetime | dict:
    at = event_time(subject.get("at"))
    return at if at is not None else _check(name, "UNAVAILABLE", reason="event time missing")


def _last_entry_time(subject, context, config, gate):
    cutoff = _hhmm((config.get("entry") or {}).get("last_new_entry_time_ist"))
    if cutoff is None:
        return _missing("last_entry_time", "entry.last_new_entry_time_ist")
    at = _subject_time(subject, "last_entry_time")
    if isinstance(at, dict):
        return at
    ok = at.time() <= cutoff
    return _check("last_entry_time", "PASS" if ok else "FAIL", at.strftime("%H:%M"), cutoff.strftime("%H:%M"), "IST",
                  f"event at {at:%H:%M} IST {'before' if ok else 'after'} the {cutoff:%H:%M} cut-off")


def _opening_window(subject, context, config, gate):
    minutes = _num((config.get("session_rules") or {}).get("opening_session_no_trade_minutes"))
    if minutes is None:
        return _missing("opening_window", "session_rules.opening_session_no_trade_minutes")
    start = _hhmm(gate.get("market_open_ist"))
    if start is None:
        return _missing("opening_window", "idea_gate.market_open_ist")
    at = _subject_time(subject, "opening_window")
    if isinstance(at, dict):
        return at
    opens = datetime.combine(at.date(), start, IST) + timedelta(minutes=minutes)
    ok = at >= opens
    return _check("opening_window", "PASS" if ok else "FAIL", at.strftime("%H:%M"), opens.strftime("%H:%M"), "IST",
                  f"event at {at:%H:%M} IST {'after' if ok else 'inside'} the first {minutes:g} minutes "
                  f"(no new entries before {opens:%H:%M})")


def _trades_per_day(subject, context, config, gate):
    limit = _num((config.get("trading") or {}).get("max_trades_per_day"))
    if limit is None:
        return _missing("trades_per_day", "trading.max_trades_per_day")
    if event_time(subject.get("at")) is None:
        return _check("trades_per_day", "UNAVAILABLE", limit=limit, reason="event time missing")
    if context.get("day_ideas") is None:
        return _check("trades_per_day", "UNAVAILABLE", limit=limit, reason="today's ideas could not be read")
    taken = len({i["idea_id"] for _, i, _ in _day_events(subject, context, gate, set(gate.get("activation_events") or []))})
    ok = taken < limit
    return _check("trades_per_day", "PASS" if ok else "FAIL", taken, limit, "trades",
                  f"{taken} idea(s) already activated today; limit {limit:g} per day")


def _cooldown_after_stop(subject, context, config, gate):
    minutes = _num((config.get("trading") or {}).get("cooldown_after_stop_minutes"))
    if minutes is None:
        return _missing("cooldown_after_stop", "trading.cooldown_after_stop_minutes")
    at = _subject_time(subject, "cooldown_after_stop")
    if isinstance(at, dict):
        return at
    if context.get("day_ideas") is None:
        return _check("cooldown_after_stop", "UNAVAILABLE", limit=minutes, reason="today's ideas could not be read")
    stops = _day_events(subject, context, gate, set(gate.get("stop_events") or []))
    if not stops:
        return _check("cooldown_after_stop", "PASS", None, minutes, "minutes", "no stop hit earlier today")
    when, idea, _ = max(stops, key=lambda s: s[0])
    since = round((at - when).total_seconds() / 60, 1)
    ok = since >= minutes
    return _check("cooldown_after_stop", "PASS" if ok else "FAIL", since, minutes, "minutes",
                  f"{since:g} min since {idea.get('symbol')} stop at {when:%H:%M}; cooldown {minutes:g} min")


def _bid_ask_spread(subject, context, config, gate):
    limit = _num((config.get("option_quality") or {}).get("max_bid_ask_spread_percent"))
    if limit is None:
        return _missing("bid_ask_spread", "option_quality.max_bid_ask_spread_percent")
    quote = context.get("quote") if isinstance(context.get("quote"), dict) else None
    bid, ask = (_num(quote.get("bid")), _num(quote.get("ask"))) if quote else (None, None)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return _check("bid_ask_spread", "UNAVAILABLE", limit=limit, unit="percent", reason=QUOTE_REASON)
    spread = round((ask - bid) / ((ask + bid) / 2) * 100, 2)
    ok = spread <= limit
    return _check("bid_ask_spread", "PASS" if ok else "FAIL", spread, limit, "percent",
                  f"spread {spread:g}% vs maximum {limit:g}%")


def _minimum(name: str, key: str, quote_key: str, word: str):
    def check(subject, context, config, gate):
        limit = _num((config.get("option_quality") or {}).get(key))
        if limit is None:
            return _missing(name, f"option_quality.{key}")
        quote = context.get("quote") if isinstance(context.get("quote"), dict) else None
        value = _num(quote.get(quote_key)) if quote else None
        if value is None:
            return _check(name, "UNAVAILABLE", limit=limit, unit="contracts", reason=QUOTE_REASON)
        ok = value >= limit
        return _check(name, "PASS" if ok else "FAIL", value, limit, "contracts",
                      f"{word} {value:,.0f} vs minimum {limit:,.0f}")
    return check


def _premium_chase(subject, context, config, gate):
    limit = _num((config.get("entry") or {}).get("max_premium_chase_percent"))
    if limit is None:
        return _missing("premium_chase", "entry.max_premium_chase_percent")
    quote = context.get("quote") if isinstance(context.get("quote"), dict) else None
    ltp, entry = (_num(quote.get("ltp")) if quote else None), _num(subject.get("entry"))
    if ltp is None or entry is None or entry <= 0:
        return _check("premium_chase", "UNAVAILABLE", limit=limit, unit="percent", reason=QUOTE_REASON)
    chase = round((ltp - entry) / entry * 100, 2)
    ok = chase <= limit
    return _check("premium_chase", "PASS" if ok else "FAIL", chase, limit, "percent",
                  f"premium {chase:+g}% from the idea entry vs maximum {limit:g}%")


def _historical_expectancy(subject, context, config, gate):
    """T-190: expectancy (rupees per lot after costs, development sessions) of this idea's symbol + family in the
    precomputed backtest, from the first layer in `backtest_layer_order` with enough trades. Non-blocking."""
    min_trades = _num(gate.get("min_backtest_trades"))
    min_exp = _num(gate.get("min_backtest_expectancy_rupees"))
    if min_trades is None:
        return _missing("historical_expectancy", "idea_gate.min_backtest_trades")
    if min_exp is None:
        return _missing("historical_expectancy", "idea_gate.min_backtest_expectancy_rupees")
    backtest = context.get("backtest") if isinstance(context.get("backtest"), dict) else None
    if not backtest or backtest.get("status") not in {"OK", "STALE"}:
        return _check("historical_expectancy", "UNAVAILABLE", limit=min_exp, unit="rupees",
                      reason=(backtest or {}).get("reason") or "no backtest for this idea")
    layers = backtest.get("layers") or {}
    order = gate.get("backtest_layer_order") or list(layers)
    best = None
    for key in order:
        dev = ((layers.get(key) or {}).get("symbol") or {}).get("development") or {}
        n = dev.get("n") or 0
        if best is None or n > best[1].get("n", 0):
            best = (key, dev)
        if n >= min_trades and _num(dev.get("expectancy_rupees")) is not None:
            value = round(dev["expectancy_rupees"], 2)
            ok = value >= min_exp
            return _check("historical_expectancy", "PASS" if ok else "FAIL", value, min_exp, "rupees",
                          f"{key.replace('|', ' ')}: {n} trades {dev.get('from')}..{dev.get('to')}, T1 rate "
                          f"{(dev.get('t1_rate') or 0) * 100:.0f}%, Rs {value:,.0f}/lot after costs "
                          f"{'meets' if ok else 'is below'} the Rs {min_exp:,.0f} minimum (advisory)")
    n = best[1].get("n", 0) if best else 0
    return _check("historical_expectancy", "UNAVAILABLE", n, min_trades, "trades",
                  f"only {n} backtested trades for this symbol and family (minimum {min_trades:g})")


def _fo_ban(subject, context, config, gate):
    """Exchange F&O ban period: no new positions in a banned stock. A list not loaded for the event's day is
    UNKNOWN, never 'not banned' (committee 5 Oct: the nightly NSE download had failed and the list was empty)."""
    ban = context.get("ban")
    contract = subject.get("contract") or {}
    symbol = str(contract.get("underlying") or contract.get("name") or "").upper()
    if not symbol:
        return _check("fo_ban", "UNAVAILABLE", reason="underlying symbol unknown")
    if symbol in {str(s).upper() for s in gate.get("ban_exempt_underlyings") or []}:
        return _check("fo_ban", "PASS", symbol, None, "", f"{symbol} is an index; indices are never in the ban list")
    if not ban or not ban.get("loaded"):
        return _check("fo_ban", "UNAVAILABLE", symbol, None, "",
                      f"F&O ban list for {ban.get('date') if ban else 'this day'} not loaded — ban status unknown")
    banned = symbol in ban.get("symbols", set())
    return _check("fo_ban", "FAIL" if banned else "PASS", symbol, None, "",
                  f"{symbol} is in the F&O ban period (no new positions)" if banned
                  else f"{symbol} not in the {ban.get('date')} ban list")


CHECKS = {"risk_reward": _risk_reward, "fo_ban": _fo_ban, "per_trade_risk": _per_trade_risk,
          "daily_loss_remaining": _daily_loss_remaining, "last_entry_time": _last_entry_time,
          "opening_window": _opening_window, "trades_per_day": _trades_per_day,
          "cooldown_after_stop": _cooldown_after_stop, "bid_ask_spread": _bid_ask_spread,
          "option_volume": _minimum("option_volume", "min_option_volume", "volume", "volume"),
          "option_oi": _minimum("option_oi", "min_option_oi", "oi", "open interest"),
          "premium_chase": _premium_chase, "historical_expectancy": _historical_expectancy}


def day_state_from_tracker(state: Any, day: date) -> tuple[dict | None, str | None]:
    """Validate a Tracker /api/tracker/risk-day body for `day`: (state, None) or (None, reason)."""
    if not isinstance(state, dict):
        return None, "Trade Tracker day state unavailable"
    if state.get("trade_date") != day.isoformat():
        return None, "Trade Tracker day state covers today only"
    loss = _num(state.get("daily_loss_rupees"))
    if loss is None or loss < 0:
        return None, "Trade Tracker day state has no valid realised loss"
    return {"daily_loss_rupees": loss, "source": "Trade Tracker"}, None
