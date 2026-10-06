"""Personal guardrails: ADVISORY ONLY (T-362, decision D-006, 6 Oct 2026).

The system creates alerts and tracks the user's trades; how many trades the user takes does not matter to it. The
user's personal limits (loss per trade, loss per day, trades per day, cooldown after a loss) are therefore never a
gate. When `config/guardrails.yaml` has `enabled: true`, each entry card carries this advisory block: warnings
computed from the user's OWN tracked trades (Trade Tracker personal positions, fills basis, today in IST). Nothing
here blocks, approves, sizes or places anything; `blocking` is always False. An unreadable source is UNKNOWN, never
a clean day.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config" / "guardrails.yaml"
IST = timezone(timedelta(hours=5, minutes=30))
LABEL = "ADVISORY personal guardrails (warn only, never block)"
OK, WARN, UNKNOWN = "OK", "WARN", "UNKNOWN"


def load(path: Path | None = None) -> dict:
    """guardrails.yaml; {"enabled": False, "error": ...} when unreadable (advisory: off is the safe reading)."""
    try:
        data = yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {"enabled": False, "error": "guardrails.yaml is not a mapping"}
    except (OSError, yaml.YAMLError) as exc:
        return {"enabled": False, "error": f"guardrails.yaml unreadable ({type(exc).__name__})"}


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _limit(cfg: dict, key: str) -> float | None:
    value = _num(cfg.get(key))
    return value if value is not None and value > 0 else None


def _at(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else None


def _row(name: str, label: str, status: str, value, limit, text: str) -> dict:
    return {"name": name, "label": label, "status": status, "value": value, "limit": limit, "text": text}


def evaluate(cfg: dict, positions: dict | None, now: datetime, card_one_lot_risk: float | None = None,
             source_reason: str | None = None) -> dict:
    """The advisory block for one card. `positions` = the Tracker /api/tracker/personal/positions?status=all body
    (None when it could not be read, with `source_reason`)."""
    base = {"label": LABEL, "enforcement": "ADVISORY", "blocking": False, "enabled": cfg.get("enabled") is True,
            "source": "Trade Tracker personal positions (your own trades, fills basis)", "checks": [], "warnings": []}
    if not base["enabled"]:
        return {**base, "note": cfg.get("error") or "personal guardrails are off (config/guardrails.yaml)"}
    now_ist = now.astimezone(IST)
    today = now_ist.date()
    per_trade, daily = _limit(cfg, "per_trade_loss_rupees"), _limit(cfg, "daily_loss_rupees")
    trades_max, cooldown = _limit(cfg, "trades_per_day"), _limit(cfg, "cooldown_after_loss_minutes")
    checks = []
    if card_one_lot_risk is not None and per_trade is not None:
        over = card_one_lot_risk > per_trade
        checks.append(_row("card_risk", "This card, one lot", WARN if over else OK, round(card_one_lot_risk, 2), per_trade,
                           f"Rs {card_one_lot_risk:,.0f} to the stop for one lot "
                           f"{'is above' if over else 'is within'} your Rs {per_trade:,.0f} per-trade guardrail"))
    if not isinstance(positions, dict):
        why = source_reason or "your tracked trades could not be read"
        for name, label, limit in (("daily_loss", "Loss today", daily), ("trades_today", "Trades today", trades_max),
                                   ("trade_loss", "Largest loss on one trade today", per_trade),
                                   ("cooldown", "Since your last losing trade", cooldown)):
            if limit is not None:
                checks.append(_row(name, label, UNKNOWN, None, limit, f"unknown: {why}"))
        return {**base, "checks": checks, "warnings": [c["text"] for c in checks if c["status"] == WARN]}
    day = positions.get("day") if isinstance(positions.get("day"), dict) else {}
    items = [i for i in positions.get("items") or [] if isinstance(i, dict)]
    closed_today = [i for i in items if i.get("status") == "CLOSED" and (_at(i.get("closed_at")) or now).astimezone(IST).date() == today]
    if daily is not None:
        realised = _num(day.get("realised"))
        if realised is None:
            checks.append(_row("daily_loss", "Loss today", UNKNOWN, None, daily, "unknown: a closed leg has no realised figure"))
        else:
            loss = max(0.0, -realised)
            hit = loss >= daily
            checks.append(_row("daily_loss", "Loss today", WARN if hit else OK, round(loss, 2), daily,
                               f"realised loss today Rs {loss:,.0f} {'has reached' if hit else 'is below'} your Rs {daily:,.0f} daily guardrail"))
    if trades_max is not None:
        entries = day.get("entries_today")
        if not isinstance(entries, int) or isinstance(entries, bool):
            checks.append(_row("trades_today", "Trades today", UNKNOWN, None, trades_max, "unknown: entries today not reported"))
        else:
            hit = entries >= trades_max
            checks.append(_row("trades_today", "Trades today", WARN if hit else OK, entries, trades_max,
                               f"{entries} position(s) opened today {'has reached' if hit else 'is below'} your guardrail of {trades_max:g}"))
    if per_trade is not None:
        losses = [-_num(i.get("realised")) for i in closed_today if _num(i.get("realised")) is not None and i["realised"] < 0]
        worst = max(losses, default=0.0)
        hit = worst > per_trade
        checks.append(_row("trade_loss", "Largest loss on one trade today", WARN if hit else OK, round(worst, 2), per_trade,
                           f"largest single-trade loss today Rs {worst:,.0f} {'is above' if hit else 'is within'} your Rs {per_trade:,.0f} guardrail"))
    if cooldown is not None:
        stops = [_at(i.get("closed_at")) for i in closed_today
                 if _num(i.get("realised")) is not None and i["realised"] < 0 and _at(i.get("closed_at"))]
        if not stops:
            checks.append(_row("cooldown", "Since your last losing trade", OK, None, cooldown, "no losing trade closed today"))
        else:
            since = round((now - max(stops)).total_seconds() / 60, 1)
            hit = since < cooldown
            checks.append(_row("cooldown", "Since your last losing trade", WARN if hit else OK, since, cooldown,
                               f"{since:g} min since your last losing trade closed; your cooldown guardrail is {cooldown:g} min"))
    return {**base, "checks": checks, "warnings": [c["text"] for c in checks if c["status"] == WARN]}
