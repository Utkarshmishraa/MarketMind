"""Personal guardrails: ADVISORY ONLY (T-362, decision D-006, 6 Oct 2026).

The system creates alerts and tracks the user's trades; how many trades the user takes does not matter to it. The
user's personal limits are therefore never a gate. T-400 (8 Oct 2026): the per-trade and daily RUPEE rows are removed
with the old test values. T-882 (owner 16 Oct 2026): switched off. T-1320 / T-1321 (owner 22 Oct 2026, DECISIONS.md):
switched back on as four advisory loss WARNINGS only (cool-down after losses, losing streak, flip to the opposite side
after a loss, weak entry); the values are the owner's preferences, not market rules.
When `config/guardrails.yaml` has `enabled: true`, each entry card carries this advisory block (`evaluate`) and the
risk-day read carries the day pattern (`day_pattern`): plain facts computed from the user's OWN tracked trades (Trade
Tracker personal positions, fills basis, today in IST). Nothing here blocks, approves, sizes or places anything;
`blocking` is always False. An unreadable source is UNKNOWN, never a clean day.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from config_cache import load_yaml

from orchestrator.numeric import finite_number as _num

CONFIG = Path(__file__).resolve().parents[1] / "config" / "guardrails.yaml"
IST = timezone(timedelta(hours=5, minutes=30))
LABEL = "ADVISORY personal guardrails (warn only, never block)"
PATTERN_LABEL = "ADVISORY loss warnings from your own trades today (warn only, never block)"
SOURCE = "Trade Tracker personal positions (your own trades, fills basis)"
OK, WARN, UNKNOWN, OFF = "OK", "WARN", "UNKNOWN", "OFF"
FACT_KEYS = ("trades_today", "wins", "losses", "losses_in_a_row", "realised_net", "last_loss_at",
             "minutes_since_last_loss")


def load(path: Path | None = None) -> dict:
    """guardrails.yaml; {"enabled": False, "error": ...} when unreadable (advisory: off is the safe reading)."""
    try:
        data = load_yaml(path or CONFIG) or {}   # T-1515: parsed once per file content
        return data if isinstance(data, dict) else {"enabled": False, "error": "guardrails.yaml is not a mapping"}
    except (OSError, yaml.YAMLError) as exc:
        return {"enabled": False, "error": f"guardrails.yaml unreadable ({type(exc).__name__})"}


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


def _rs(value: float) -> str:
    """Signed rupees with Indian digit grouping: -132900 -> '-Rs 1,32,900'."""
    sign, n = ("-" if value < 0 else ""), f"{abs(value):.0f}"
    if len(n) > 3:
        head, parts = n[:-3], [n[-3:]]
        while len(head) > 2:
            head, parts = head[:-2], [head[-2:], *parts]
        n = ",".join([head, *parts] if head else parts)
    return f"{sign}Rs {n}"


def _mins(a: datetime, b: datetime) -> float:
    return round((a - b).total_seconds() / 60, 1)


# ── the day's closes ─────────────────────────────────────────────────────────────────────────────────────────────────
def _day(positions: dict | None, now: datetime, source_reason: str | None) -> dict:
    """Today's closed and open legs from the Tracker body, or {"reason": ...} when they cannot be read. A closed leg
    with no readable close time or realised P&L makes the day unreadable (never counted as a clean day)."""
    if not isinstance(positions, dict) or not isinstance(positions.get("items"), list):
        return {"reason": source_reason or "your tracked trades could not be read"}
    today = now.astimezone(IST).date()
    items = [i for i in positions["items"] if isinstance(i, dict)]
    closes, bad = [], []
    for i in (i for i in items if i.get("status") == "CLOSED"):
        at, realised = _at(i.get("closed_at")), _num(i.get("realised"))
        if at is None or realised is None:
            bad.append(str(i.get("tradingsymbol") or i.get("name") or "a closed trade"))
        elif at.astimezone(IST).date() == today:
            closes.append((at, realised, i))
    if bad:
        return {"reason": f"close time or realised P&L unknown on {', '.join(bad[:3])}"}
    closes.sort(key=lambda c: c[0])
    opens = [i for i in items if i.get("status") == "OPEN"]
    return {"closes": closes, "opens": opens, "day": positions.get("day") if isinstance(positions.get("day"), dict) else {}}


def _streak(closes: list) -> int:
    """Consecutive losing closes counted back from the most recent close (a win or breakeven ends it)."""
    n = 0
    for _, realised, _ in reversed(closes):
        if realised >= 0:
            break
        n += 1
    return n


def _net(d: dict) -> float | None:
    """Today's realised net of closed legs: the Tracker's own closed_net, else realised - costs when every leg has both."""
    net = _num((d.get("day") or {}).get("closed_net"))
    if net is not None:
        return net
    parts = [(r, _num(i.get("costs"))) for _, r, i in d["closes"]]
    return None if any(c is None for _, c in parts) else round(sum(r - c for r, c in parts), 2)


def _facts(d: dict, now: datetime) -> dict:
    if "reason" in d:
        return {k: None for k in FACT_KEYS}
    closes = d["closes"]
    losses = [at for at, r, _ in closes if r < 0]
    last = max(losses) if losses else None
    return {"trades_today": len(closes), "wins": sum(1 for _, r, _ in closes if r > 0), "losses": len(losses),
            "losses_in_a_row": _streak(closes), "realised_net": _net(d),
            "last_loss_at": last.isoformat() if last else None,
            "minutes_since_last_loss": _mins(now, last) if last else None}


# ── checks ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _streak_row(cfg: dict, d: dict, facts: dict) -> dict | None:
    limit = _limit(cfg, "losses_in_a_row")
    if limit is None:
        return None
    label = "Losing trades in a row today"
    if "reason" in d:
        return _row("loss_streak", label, UNKNOWN, None, limit, f"unknown: {d['reason']}")
    n, net = facts["losses_in_a_row"], facts["realised_net"]
    net_txt = f"net {_rs(net)}" if net is not None else "net unknown (charges not read)"
    if n >= limit:
        return _row("loss_streak", label, WARN, n, limit, f"{n} losing trades in a row today, {net_txt}.")
    return _row("loss_streak", label, OK, n, limit,
                f"{n} losing trade(s) in a row today (your preference warns at {limit:g}), {net_txt}.")


def _cooldown_row(cfg: dict, d: dict, now: datetime) -> dict | None:
    limit = _limit(cfg, "cooldown_after_loss_minutes")
    if limit is None:
        return None
    label = "Since your last losing trade"
    if "reason" in d:
        return _row("cooldown", label, UNKNOWN, None, limit, f"unknown: {d['reason']}")
    stops = [at for at, r, _ in d["closes"] if r < 0]
    if not stops:
        return _row("cooldown", label, OK, None, limit, "no losing trade closed today")
    since = _mins(now, max(stops))
    status = WARN if since < limit else OK
    return _row("cooldown", label, status, since, limit,
                f"Your cool-down preference is {limit:g} min; the last loss closed {since:g} min ago.")


def _side(subject: dict) -> tuple[str | None, str | None]:
    """(underlying, side): side is the option type CE/PE, or LONG/SHORT for an equity position."""
    contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else {}
    payload = subject.get("payload") if isinstance(subject.get("payload"), dict) else {}
    pay_contract = payload.get("contract") if isinstance(payload.get("contract"), dict) else {}
    underlying = (subject.get("underlying") or contract.get("underlying") or pay_contract.get("underlying")
                  or subject.get("symbol") or payload.get("symbol"))
    option = str(subject.get("option_type") or contract.get("option_type") or pay_contract.get("option_type") or "").upper()
    if option in ("CE", "PE"):
        return (str(underlying).upper() if underlying else None), option
    raw = str(subject.get("side") or payload.get("side") or "").upper()
    side = "LONG" if raw in ("BUY", "LONG") else "SHORT" if raw in ("SELL", "SHORT") else None
    return (str(underlying).upper() if underlying else None), side


OPPOSITE = {"CE": "PE", "PE": "CE", "LONG": "SHORT", "SHORT": "LONG"}


def _flip_row(cfg: dict, d: dict, subject: dict | None, at: datetime, what: str) -> dict | None:
    """WARN when a losing close on the same underlying with the opposite side closed within flip_window_minutes
    before `at` (the card's read time, or when the open position was opened)."""
    window = _limit(cfg, "flip_window_minutes")
    if window is None:
        return None
    label = "Opposite side soon after a loss"
    if "reason" in d:
        return _row("flip", label, UNKNOWN, None, window, f"unknown: {d['reason']}")
    if subject is None:
        return _row("flip", label, OK, None, window, f"no {what}")
    underlying, side = _side(subject)
    if not underlying or side is None:
        return _row("flip", label, UNKNOWN, None, window, f"unknown: the {what} names no underlying and side")
    hits = []
    for closed_at, realised, leg in d["closes"]:
        leg_u, leg_side = _side(leg)
        if realised < 0 and leg_u == underlying and leg_side == OPPOSITE[side] and closed_at <= at:
            gap = _mins(at, closed_at)
            if gap <= window:
                hits.append((gap, leg_side))
    if not hits:
        return _row("flip", label, OK, None, window,
                    f"no losing {underlying} {OPPOSITE[side]} closed in the {window:g} min before this {what}")
    gap, leg_side = min(hits)
    return _row("flip", label, WARN, gap, window,
                f"Opposite side on {underlying} {gap:g} min after a losing {underlying} {leg_side} closed")


def _weak_entry_row(card: dict) -> dict | None:
    """The card's own reward:risk check (risk gate check `risk_reward`) restated as a warning when it FAILed."""
    gate = card.get("risk_gate") if isinstance(card.get("risk_gate"), dict) else {}
    checks = gate.get("checks") if isinstance(gate.get("checks"), list) else card.get("checks")
    check = next((c for c in checks or [] if isinstance(c, dict) and c.get("name") == "risk_reward"), None)
    if check is None:
        return None
    value, limit, label = _num(check.get("value")), _num(check.get("limit")), "Reward : risk at entry"
    if check.get("status") == "FAIL" and value is not None and limit is not None:
        return _row("weak_entry", label, WARN, value, limit,
                    f"Weak entry: reward:risk {value:.2f} is below the {limit:g} minimum")
    if check.get("status") == "PASS":
        return _row("weak_entry", label, OK, value, limit, f"reward:risk {value:.2f} meets the {limit:g} minimum"
                    if value is not None and limit is not None else "reward:risk meets the minimum")
    return _row("weak_entry", label, UNKNOWN, value, limit,
                f"unknown: {check.get('reason') or 'reward:risk could not be measured on this card'}")


def _day_loss_row(cfg: dict, d: dict, facts: dict) -> dict | None:
    limit = _limit(cfg, "day_loss_rupees")
    if limit is None:
        return None
    label = "Realised net today"
    if "reason" in d or facts["realised_net"] is None:
        return _row("day_loss", label, UNKNOWN, None, limit, f"unknown: {d.get('reason') or 'charges not read'}")
    net = facts["realised_net"]
    status = WARN if net <= -limit else OK
    return _row("day_loss", label, status, net, limit,
                f"Realised net today {_rs(net)}; your day-loss preference is {_rs(limit)}.")


def _trades_row(cfg: dict, d: dict) -> dict | None:
    limit = _limit(cfg, "trades_per_day")
    if limit is None:
        return None
    if "reason" in d:
        return _row("trades_today", "Trades today", UNKNOWN, None, limit, f"unknown: {d['reason']}")
    entries = (d.get("day") or {}).get("entries_today")
    if not isinstance(entries, int) or isinstance(entries, bool):
        return _row("trades_today", "Trades today", UNKNOWN, None, limit, "unknown: entries today not reported")
    hit = entries >= limit
    return _row("trades_today", "Trades today", WARN if hit else OK, entries, limit,
                f"{entries} position(s) opened today {'has reached' if hit else 'is below'} your guardrail of {limit:g}")


def _status(checks: list[dict]) -> str:
    statuses = {c["status"] for c in checks}
    return WARN if WARN in statuses else UNKNOWN if UNKNOWN in statuses else OK


# ── public ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def evaluate(cfg: dict, positions: dict | None, now: datetime, source_reason: str | None = None,
             card: dict | None = None) -> dict:
    """The advisory block for one card. `positions` = the Tracker /api/tracker/personal/positions?status=all body
    (None when it could not be read, with `source_reason`). `card` = the inbox item (underlying + option type or
    equity side, and its risk gate checks); without it there is no flip or weak-entry row."""
    base = {"label": LABEL, "enforcement": "ADVISORY", "blocking": False, "enabled": cfg.get("enabled") is True,
            "source": SOURCE, "checks": [], "warnings": []}
    if not base["enabled"]:
        return {**base, "note": cfg.get("error") or "personal guardrails are off (config/guardrails.yaml)"}
    d = _day(positions, now, source_reason)
    facts = _facts(d, now)
    rows = [_trades_row(cfg, d), _streak_row(cfg, d, facts), _cooldown_row(cfg, d, now),
            _day_loss_row(cfg, d, facts)]
    if isinstance(card, dict):
        rows += [_flip_row(cfg, d, card, now, "card"), _weak_entry_row(card)]
    checks = [r for r in rows if r is not None]
    return {**base, "checks": checks, "warnings": [c["text"] for c in checks if c["status"] == WARN]}


def for_list(block: dict) -> dict:
    """The list-read shape of an evaluate() block (22 Oct, T-566 diet: the full block was ~950 B on every one of 60
    cards, mostly the same day-level text): only the WARN rows, which are what the card shows; an empty list keeps the
    advisory, never-blocking marker on every card. UNKNOWN / OK rows and the day facts are once per read in GET
    /risk-day `pattern`; the detail read keeps the full block."""
    # weak_entry only repeats the card's own risk_gate risk_reward FAIL (the Desk reads that check directly)
    checks = [c for c in block.get("checks") or [] if c.get("status") == WARN and c.get("name") != "weak_entry"]
    return {"enforcement": "ADVISORY", "blocking": False, "enabled": block.get("enabled") is True, "view": "list",
            "checks": checks, "warnings": [c["text"] for c in checks]}


def day_pattern(cfg: dict, positions: dict | None, now: datetime, source_reason: str | None = None) -> dict:
    """The Desk-wide loss pattern for today (served as `pattern` on GET /api/orchestrator/risk-day): the day facts,
    the losing-streak and cool-down rows, and the flip row for the latest open personal position against earlier
    losing closes. Status WARN | OK | UNKNOWN | OFF. Advisory only: `blocking` is always False."""
    enabled = cfg.get("enabled") is True
    d = _day(positions, now, source_reason)
    facts = _facts(d, now)
    base = {"label": PATTERN_LABEL, "enforcement": "ADVISORY", "blocking": False, "enabled": enabled,
            "source": SOURCE, "facts": facts, "checks": [], "warnings": []}
    if "reason" in d:
        base["reason"] = d["reason"]
    if not enabled:
        return {**base, "status": OFF, "note": cfg.get("error") or "personal guardrails are off (config/guardrails.yaml)"}
    latest = None
    if "reason" not in d:
        opened = [(o, _at(o.get("opened_at"))) for o in d["opens"]]
        opened = [(o, at) for o, at in opened if at is not None]
        latest = max(opened, key=lambda p: p[1]) if opened else None
    flip = _flip_row(cfg, d, latest[0] if latest else None, latest[1] if latest else now, "open personal position")
    rows = [_streak_row(cfg, d, facts), _cooldown_row(cfg, d, now), flip, _day_loss_row(cfg, d, facts)]
    checks = [r for r in rows if r is not None]
    status = UNKNOWN if "reason" in d else _status(checks)
    return {**base, "status": status, "checks": checks,
            "warnings": [c["text"] for c in checks if c["status"] == WARN]}
