"""T-3770 slice (roadmap Phase 1, design V-16): behaviour notices from your OWN record, at the moment they apply.

ADVISORY ONLY (D-006): a notice is one plain line shown beside an entry, an open position or a just-closed trade, with the
count of your own trades and the rupees behind it. It never blocks, gates, sizes or approves anything and nothing here is
read by a gate. At most ONE notice at a time (the first that applies, in the order of ``ENTRY_ORDER``). Every threshold is
config/behaviour_notices.yaml, UNCALIBRATED (the owner's own-trades report), never a literal here.

Built (pure functions; the caller passes the clock-free facts, so a fixed-clock test needs no clock):
  * ``while_open``   early adverse move: the underlying moved against the position by the config percent within the config
                     minutes of its entry;
  * ``at_entry``     oversize (more than 3x the median of your last 30 trades), a stock put while NIFTY's day and week trend
                     up, the first entry of the session (the order they are checked in: ENTRY_ORDER);
  * ``after_exit``   a very short hold (exit inside the config minutes), with what your trades closed that fast made on average.
Not built here (left, named in the ticket): the quick re-entry within 15 minutes of a losing exit is the cool-down advisory
that already exists (trades/keep_gains.advisories, guardrails cooldown_after_loss_minutes); folding it into this one place,
storing each notice with what the trader did next, and showing it in the co-pilot, the pre-trade check and the post-market
review are the next slices.

``history``: your closed trades, newest last, each {session, entry_at, exit_at, hold_minutes, net, lots, contract}. A line that
quotes your record says its n; under ``min_record_trades`` it says there are not enough trades yet and quotes no rupees."""
from __future__ import annotations

from pathlib import Path
from statistics import median
from typing import Any, Callable

from shared.contracts.money import rupees
from shared.contracts.numeric import parse_number

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "behaviour_notices.yaml"
LABEL = "From your own record; advice only, never an order"
ENTRY_ORDER = ("OVERSIZE", "STOCK_PUT_IN_UPTREND", "FIRST_ENTRY")   # at most one notice: the first that applies


def load_config(path: Path | str | None = None) -> dict[str, Any] | None:
    """config/behaviour_notices.yaml ``behaviour_notices``; None when missing, switched off or invalid (no notice then)."""
    from config_cache import load_yaml_view
    try:
        raw = (load_yaml_view(path or CONFIG_PATH) or {}).get("behaviour_notices") or {}
    except (OSError, ValueError):
        return None
    keys = ("early_adverse_minutes", "early_adverse_pct_index", "early_adverse_pct_stock", "oversize_multiple",
            "oversize_history_trades", "short_hold_minutes", "min_record_trades")
    values = {k: parse_number(raw.get(k)) for k in keys}
    if raw.get("enabled") is not True or any(v is None or v <= 0 for v in values.values()):
        return None
    return values


def _notice(kind: str, text: str, n: int | None = None, avg_net: float | None = None) -> dict[str, Any]:
    return {"kind": kind, "text": text, "n": n, "avg_net": avg_net, "label": LABEL, "advisory": True}


def _record(trades: list[dict], minimum: int) -> tuple[int, float | None]:
    """(n, average net) of ``trades`` that have a net; the average only from ``minimum`` of them."""
    nets = [parse_number(t.get("net")) for t in trades]
    nets = [x for x in nets if x is not None]
    return len(nets), (round(sum(nets) / len(nets), 2) if len(nets) >= minimum else None)


def _quote(n: int, avg: float | None, what: str, minimum: int) -> str:
    """'your trades closed inside 30 min lost 690 on average, 123 trades', or that there are too few of them."""
    if avg is None:
        return f"{what}: {n} of your trades so far, too few to say what they made (from {minimum})"
    verb = "made" if avg > 0 else "lost" if avg < 0 else "broke even"
    amount = "" if avg == 0 else f" {rupees(abs(avg))}"
    return f"{what} {verb}{amount} on average, {n} trades"


def while_open(position: dict, move: dict, cfg: dict | None) -> dict | None:
    """Early adverse move (an open position). ``position``: {side: BUY|SELL as the position's direction on the underlying
    ("up" when it gains if the underlying rises), underlying_kind: index|stock, minutes_since_entry}; ``move``: {pct: the
    underlying's move since the entry in percent, signed}. A notice only inside the early window and at or past the
    config percent against the position."""
    if cfg is None:
        return None
    minutes = parse_number(position.get("minutes_since_entry"))
    pct = parse_number(move.get("pct"))
    if minutes is None or pct is None or minutes > cfg["early_adverse_minutes"]:
        return None
    gain_dir = 1 if position.get("gains_when") == "rises" else -1
    against = -gain_dir * pct          # positive when the underlying moves against the position
    limit = cfg["early_adverse_pct_index" if position.get("underlying_kind") == "index" else "early_adverse_pct_stock"]
    if against < limit:
        return None
    return _notice("EARLY_ADVERSE", f"The {position.get('underlying_kind', 'underlying')} moved {against:.2f}% against you "
                   f"in the first {int(minutes)} minutes (a notice from {limit:g}% inside {int(cfg['early_adverse_minutes'])} minutes).")


def at_entry(entry: dict, history: list[dict], market: dict, cfg: dict | None) -> dict | None:
    """The one notice of an entry about to be taken or just filled. ``entry``: {session, lots, underlying_kind: index|stock,
    option_type: CE|PE|None, contract}; ``market``: {nifty_day_up: bool|None, nifty_week_up: bool|None} (None = unknown: no
    notice from it). The checks run in ENTRY_ORDER; the first that applies is the notice."""
    if cfg is None:
        return None
    checks: dict[str, Callable[[], dict | None]] = {
        "OVERSIZE": lambda: _oversize(entry, history, cfg),
        "STOCK_PUT_IN_UPTREND": lambda: _stock_put(entry, market),
        "FIRST_ENTRY": lambda: _first_entry(entry, history),
    }
    for kind in ENTRY_ORDER:
        found = checks[kind]()
        if found:
            return found
    return None


def _oversize(entry: dict, history: list[dict], cfg: dict) -> dict | None:
    lots = parse_number(entry.get("lots"))
    last = [parse_number(t.get("lots")) for t in history[-int(cfg["oversize_history_trades"]):]]
    last = [x for x in last if x is not None and x > 0]
    if lots is None or len(last) < cfg["min_record_trades"]:
        return None
    usual = median(last)
    if lots <= cfg["oversize_multiple"] * usual:
        return None
    return _notice("OVERSIZE", f"{lots:g} lots is more than {cfg['oversize_multiple']:g} times your usual {usual:g} "
                   f"(the median of your last {len(last)} trades).", len(last))


def _stock_put(entry: dict, market: dict) -> dict | None:
    if entry.get("underlying_kind") != "stock" or str(entry.get("option_type") or "").upper() != "PE":
        return None
    if market.get("nifty_day_up") is True and market.get("nifty_week_up") is True:
        return _notice("STOCK_PUT_IN_UPTREND", "A stock put while NIFTY is up on the day and on the week.")
    return None


def _first_entry(entry: dict, history: list[dict]) -> dict | None:
    session = entry.get("session")
    if session and not any(t.get("session") == session for t in history):
        return _notice("FIRST_ENTRY", "This is your first entry of the session.")
    return None


def after_exit(trade: dict, history: list[dict], cfg: dict | None) -> dict | None:
    """A very short hold, said on the post-trade line: ``trade`` {hold_minutes}; ``history`` your closed trades BEFORE this one."""
    if cfg is None:
        return None
    held = parse_number(trade.get("hold_minutes"))
    limit = cfg["short_hold_minutes"]
    if held is None or held >= limit:
        return None
    quick = [t for t in history if (parse_number(t.get("hold_minutes")) or limit) < limit]
    n, avg = _record(quick, int(cfg["min_record_trades"]))
    what = f"Held {held:g} minutes. Your trades closed inside {int(limit)} minutes"
    return _notice("SHORT_HOLD", _quote(n, avg, what, int(cfg["min_record_trades"])) + ".", n, avg)
