"""Owner 5 Nov 2026 13:05 ("NIFTY NOV 24500 CE: the target levels are not updated in real time, showing old targets
already passed long back"): a held leg whose every target is reached gets next targets instead of a frozen plan.

The rule (config/ideas.yaml exits.extend_targets, UNCALIBRATED):
  * when every target of the leg is recorded reached and its stop was not hit, the plan extends on a fixed grid of
    ``step_r`` x R beyond the last target (T4 = T3 + 1 R, T5 = T3 + 2 R, ...), up to the first ``count`` grid targets
    still ahead of the price. A grid target the price is already beyond when the plan extends is reached at once and
    recorded like any target (the same as a gap through T1-T3), so the target ladder (ideas levels.trailing_step) moves
    the stop to the rung below the highest one reached; the stop is never loosened and your plan / GTT stop wins;
  * R is the trade's own risk at its FIRST entry: first entry (anchor_entry) - the stop recorded at entry. An add moves
    the average, never R (the same R the trail uses);
  * labelled as the rule's extension, never a signal. While a MarketMind signal on the contract is followed (T-2792)
    nothing is extended; a signal appearing later replaces the extended targets (trades.signal_levels).
Pure functions; the Tracker asks, records the TARGETS_EXTENDED event once per extension and saves. Decision support
only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from shared.contracts.session_date import IST
from trades.personal_rules import _iso
from shared.contracts.numeric import parse_number

TARGETS_EXTENDED = "TARGETS_EXTENDED"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "ideas.yaml"
MAX_NEW = 40          # a runaway guard (a tiny R against a big move): never more grid targets in one extension
TICK = 0.05           # option premium tick (exits.trailing.tick when readable)
log = logging.getLogger(__name__)


def load_config(path: Path | str | None = None) -> dict | None:
    """exits.extend_targets {step_r, count} (+ the premium tick of exits.trailing); None when missing or invalid
    (nothing is extended then, logged once per call site)."""
    from config_cache import load_yaml_view
    try:
        exits = (load_yaml_view(path or CONFIG_PATH) or {}).get("exits") or {}
    except (OSError, ValueError) as exc:
        log.warning("extend_targets config unreadable (no target extension): %s", exc)
        return None
    raw = exits.get("extend_targets") or {}
    step, count = parse_number(raw.get("step_r")), raw.get("count")
    if step is None or step <= 0 or not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 10:
        log.warning("extend_targets config invalid (no target extension): step_r=%r count=%r", raw.get("step_r"), count)
        return None
    tick = parse_number((exits.get("trailing") or {}).get("tick"))
    return {"step_r": float(step), "count": count, "tick": tick if tick and tick > 0 else TICK}


def entry_r(pos: dict) -> float | None:
    """R of the extension: |first entry - stop recorded at entry| (levels_at_entry, else the levels' own stop, which is
    never rewritten). None when either is unknown or they are equal."""
    entry = parse_number(pos.get("anchor_entry"))
    stop = parse_number((pos.get("levels_at_entry") or {}).get("stop"))
    if stop is None:
        stop = parse_number((pos.get("levels") or {}).get("stop"))
    if entry is None or stop is None or entry == stop:
        return None
    return abs(entry - stop)


def _following_signal(pos: dict) -> bool:
    src = pos.get("levels_source") or {}
    return src.get("kind") == "SIGNAL" and not src.get("ended_at")


def _on_tick(value: float, tick: float) -> float:
    return round(round(value / tick) * tick, 2)


def _fmt(value: float) -> str:
    return f"{value:,.2f}"


def extend(pos: dict, ltp: float | None, now: datetime, cfg: dict | None) -> dict | None:
    """The extension due now, or None. {"targets": the full new target list, "extended": the levels' extension block,
    "key": the event discriminator, "text": the event message, "extra": the event payload keys}. Pure."""
    levels = pos.get("levels") or {}
    targets = [t for t in (parse_number(v) for v in levels.get("targets") or []) if t is not None]
    ltp = parse_number(ltp)
    if cfg is None or ltp is None or levels.get("status") != "AVAILABLE" or not targets or _following_signal(pos):
        return None
    if int(pos.get("targets_hit") or 0) < len(targets):
        return None
    block = levels.get("extended") or {}
    r = parse_number(block.get("r")) or entry_r(pos)
    if r is None:
        return None
    sign = 1 if pos.get("side") == "BUY" else -1
    step = cfg["step_r"] * r
    last = targets[-1]
    new: list[float] = []
    ahead = 0
    for k in range(1, MAX_NEW + 1):
        rung = _on_tick(last + sign * k * step, cfg["tick"])
        if rung <= 0:
            break   # a premium target at or below zero (a short leg) is no target
        new.append(rung)
        if sign * (rung - ltp) > 0:
            ahead += 1
            if ahead >= cfg["count"]:
                break
    if not new or ahead == 0:
        return None
    first_n = len(targets) + 1
    numbered = list(enumerate(new, start=first_n))
    passed = [(n, t) for n, t in numbered if sign * (ltp - t) >= 0]
    live = [(n, t) for n, t in numbered if sign * (ltp - t) < 0]
    hm = now.astimezone(IST).strftime("%H:%M")
    words = []
    if passed:
        lo, hi = passed[0], passed[-1]
        words.append(f"T{lo[0]} {_fmt(lo[1])} already passed" if lo is hi
                     else f"T{lo[0]}–T{hi[0]} {_fmt(lo[1])}–{_fmt(hi[1])} already passed")
    words += [f"T{n} {_fmt(t)}" for n, t in live]
    summary = f"Targets extended {hm} · {' · '.join(words)}"
    step_words = f"+{cfg['step_r']:g} R steps"
    anchor = parse_number(block.get("anchor_target"))
    out_block = {"from_n": int(block.get("from_n") or first_n), "anchor_target": anchor if anchor is not None else last,
                 "step_r": cfg["step_r"], "r": round(r, 2),
                 "r_basis": "the trade's risk at its first entry: first entry - stop at entry (an add never changes it)",
                 "first_at": block.get("first_at") or _iso(now), "last_at": _iso(now),
                 "label": f"extended ({step_words} after the last target)",
                 "source": "the rule's extension after every target was reached, not a signal"}
    text = (f"{pos.get('tradingsymbol')}: every target reached (T{len(targets)} {_fmt(last)}); the plan extends in "
            f"{step_words} of ₹{_fmt(r)} (R at the first entry): {' · '.join(words)}. The rule's extension, not a "
            "signal.")
    extra = {"summary": summary, "previous_targets": targets, "new_targets": new, "r": round(r, 2),
             "step_r": cfg["step_r"], "first_new": first_n}
    return {"targets": targets + new, "extended": out_block, "key": f"T{first_n}|{_fmt(new[0])}", "text": text,
            "extra": extra}


def planned(pos: dict, cfg: dict | None) -> dict | None:
    """Owner 12 Nov 2026 ("Nifty fut targets are not available": NIFTY JAN FUT showed T1 only, T2 / T3 blank, while a
    leg past its T1 showed T2-T4): the targets this same rule WILL add once every target is reached, known from the
    start: ``count`` grid targets of ``step_r`` x R beyond the last target (the extension's own grid, R and tick), labelled
    planned. None once the plan has extended (the real targets then), while a signal is followed (nothing extends), or
    when the rule, the levels or R are not known. Pure."""
    levels = pos.get("levels") or {}
    targets = [t for t in (parse_number(v) for v in levels.get("targets") or []) if t is not None]
    if (cfg is None or levels.get("status") != "AVAILABLE" or not targets or levels.get("extended")
            or _following_signal(pos)):
        return None
    r = entry_r(pos)
    if r is None:
        return None
    sign = 1 if pos.get("side") == "BUY" else -1
    grid = [_on_tick(targets[-1] + sign * k * cfg["step_r"] * r, cfg["tick"]) for k in range(1, cfg["count"] + 1)]
    grid = [t for t in grid if t > 0]   # a premium target at or below zero (a short leg) is no target
    if not grid:
        return None
    return {"targets": grid, "from_n": len(targets) + 1, "step_r": cfg["step_r"], "r": round(r, 2),
            "label": f"planned: after T{len(targets)}, +{cfg['step_r']:g} R steps (the rule's extension, not yet set)"}


def is_extended(levels: dict | None, n: int) -> bool:
    """Target number ``n`` (1-based) of these levels is an extended one."""
    block = (levels or {}).get("extended") or {}
    start = block.get("from_n")
    return isinstance(start, int) and n >= start
