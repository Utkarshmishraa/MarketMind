"""Today's picks: what one setup is worth (R-093, T-324 / T-325). Pure functions, no state, no I/O except the read-only
backtest lookup: the pick's source from a scan row, its score components and composite score (docs/designs/T-324-picks.md),
the market context, its R-094 backtest evidence and the inbox decision it shows. Split out of picks.py (17 Nov 2026,
one role per module). DECISION SUPPORT ONLY."""
from __future__ import annotations

from typing import Callable

from shared.contracts.money import rupees
from ideas import reward_risk
from shared.contracts.numeric import finite_number


COMPONENTS = ("momentum", "proximity", "rvol", "market", "rr", "liquidity", "compression")
NO_BACKTEST = "NO_BACKTEST_EVIDENCE"   # R-094: flagged in blocked_by, shown, but never stops a pick (informational)
MISSING_BACKTEST = {"verdict": None, "n": None, "hit_rate": None, "hit_rate_ci": None, "mean_r_after_costs": None,
                    "window": None, "source": None, "status": "MISSING", "reason": "no cached backtest evidence"}
NO_ACK = {"state": "NONE", "at": None, "by": None}


# --------------------------------------------------------------------------------------------- score components
def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def side_sign(side: str) -> int:
    return 1 if side == "BUY" else -1


def trigger_kind(side: str, family: str, lookback: int) -> str:
    """BREAKOUT family = the 20-session extreme; PULLBACK family = the previous session's high / low."""
    if family == "BREAKOUT":
        return {"BUY": "20D_HIGH", "SELL": "20D_LOW"}[side] if lookback == 20 else "OTHER"
    if family == "PULLBACK":
        return "PDH" if side == "BUY" else "PDL"
    return "OTHER"


def trigger_level(entry: float, side: str, buffer_pct: float) -> float:
    """The price that counts as 'crossed': the same entry buffer the idea engine uses (equity.entry_buffer_pct)."""
    return round(entry * (1 + side_sign(side) * buffer_pct / 100), 4)


def with_rr(levels: dict, basis: str) -> dict:
    """T-1522: the levels plus reward:risk on the gate's basis (risk.yaml entry.rr_basis) from the one helper, so a
    pick shows and is judged on the same figure as the idea card (`rr` and the target it used, `rr_used`)."""
    m = reward_risk.measure(levels.get("entry"), levels.get("stop"), levels.get("targets"), basis)
    return {**levels, "rr": m["value"], "rr_used": m["used"]}


def _rr_words(levels: dict) -> str:
    used = levels.get("rr_used")
    return f"reward:risk {levels['rr']:.2f} " + ("(mean of the targets)" if used == "blended" else f"to {used}")


def distance_atr_to(side: str, level: float, ltp: float | None, atr: float | None) -> float | None:
    if ltp is None or not atr:
        return None
    return round(max(0.0, side_sign(side) * (level - ltp)) / atr, 2)


def component_values(row: dict, live: dict, index: dict | None, cfg: dict) -> tuple[dict, list[str]]:
    """Each component 0..1 or None (unknown), plus the human reasons. Pure; rationale in docs/designs/T-324-picks.md."""
    c, why = cfg["comp"], []
    out: dict[str, float | None] = {}
    side, src = row["side"], row["src"]
    # (a) momentum: the existing daily-scan score
    scan_score = src.get("scan_score")
    out["momentum"] = None if scan_score is None else clamp(scan_score / c["momentum_full"])
    if scan_score is not None:
        why.append(f"daily-scan score {scan_score:g} (trend stack, RSI, relative strength, volume)")
    # (b) proximity: live distance in ATR when a live price exists, else the daily scan's distance
    dist = row.get("distance_atr")
    out["proximity"] = None if dist is None else clamp(1 - dist / c["proximity_cap_atr"])
    if dist is not None:
        why.append(f"{dist:.2f} ATR from the {row['trigger']['kind']} trigger {row['trigger']['level']:g}"
                   + ("" if live.get("ltp") is not None else " (as of the last close)"))
    # (c) relative volume, time of day (stocks in play)
    rv = live.get("rel_volume")
    out["rvol"] = None if rv is None else clamp((rv - c["rvol_zero"]) / (c["rvol_full"] - c["rvol_zero"]))
    if rv is not None:
        why.append(f"relative volume {rv:.1f}x at this time of day")
    # (d) market alignment: neutral when unknown
    chg = None if not index else index.get("change_pct")
    if chg is None:
        out["market"] = float(c["market_unknown"])
        why.append("index trend unknown: market alignment neutral")
    else:
        out["market"] = clamp(0.5 + 0.5 * side_sign(side) * chg / c["market_full_pct"])
        word = "agrees with" if side_sign(side) * chg > 0 else ("is flat against" if chg == 0 else "disagrees with")
        why.append(f"index {chg:+.2f}% vs previous close {word} the {side} side")
    # (e) reward:risk on the gate's basis
    rr = row["levels"].get("rr")
    out["rr"] = None if rr is None else clamp(rr / c["rr_full"])
    if rr is not None:
        why.append(_rr_words(row["levels"]))
    # (f) liquidity
    tv = src.get("turnover_cr")
    out["liquidity"] = None if not tv else clamp(tv / c["liquidity_full_cr"])
    if tv:
        why.append(f"average turnover {rupees(tv)} crore")
    # (g) volatility compression
    comp = src.get("compression")
    out["compression"] = None if comp is None else clamp(comp / c["compression_full"])
    if comp is not None and comp > 0:
        why.append(f"range contracted {comp * 100:.0f}% (5 vs 20 sessions) before the level")
    return out, why


def score_row(values: dict, cfg: dict) -> tuple[float, dict]:
    """(score 0..100, score_parts): each part is weight x component in points, None when unknown (never faked)."""
    parts, total = {}, 0.0
    for name in COMPONENTS:
        v = values.get(name)
        parts[name] = None if v is None else round(cfg["weights"][name] * v, 2)
        total += parts[name] or 0.0
    return round(total, 1), parts


# --------------------------------------------------------------------------------------------- sources
def build_source(scan_row: dict, side: str, member_name: str | None, bars: list, cfg: dict) -> dict | None:
    """Static facts of one candidate from the daily scan row (levels reused as scanned) and stored daily bars."""
    lv = scan_row.get("levels_if_triggered") or {}
    entry, stop, target = finite_number(lv.get("entry")), finite_number(lv.get("stop")), finite_number(lv.get("target"))
    # T375-F3: a share price (and so a stop level) of 0 or below is impossible: no source on it
    if entry is None or stop is None or entry <= 0 or stop <= 0 or side_sign(side) * (entry - stop) <= 0:
        return None
    atr = abs(entry - stop) / cfg["flash_stop_atr"] if cfg["flash_stop_atr"] else None
    turnover = compression = None
    if bars:
        last = bars[-20:]
        if len(last) >= 20:
            turnover = round(sum(b.close * b.volume for b in last) / len(last) / 1e7, 2)
        if len(bars) >= int(cfg["comp"]["compression_min_sessions"]):
            ranges = [b.high - b.low for b in bars[-20:]]
            long_mean, short_mean = sum(ranges) / len(ranges), sum(ranges[-5:]) / 5
            compression = round(max(0.0, 1 - short_mean / long_mean), 3) if long_mean > 0 else None
    return {
        "symbol": scan_row["symbol"], "name": scan_row.get("company") or scan_row["symbol"], "side": side,
        "family": scan_row.get("family"), "fno": bool(scan_row.get("fno")),
        "trigger": {"kind": trigger_kind(side, scan_row.get("family") or "", cfg["lookback"]), "level": entry},
        "levels": {"entry": entry, "stop": stop, "targets": [target, None, None]},
        "atr": None if atr is None else round(atr, 4),
        "scan_score": finite_number(scan_row.get("score")), "scan_distance_atr": finite_number(scan_row.get("distance_atr")),
        "scan_distance_pct": finite_number(scan_row.get("distance_pct")), "scan_rank": scan_row.get("rank"),
        "scan_reasons": list(scan_row.get("reasons") or [])[:3],
        "turnover_cr": turnover, "compression": compression,
        "contract_to_watch": scan_row.get("contract_to_watch"),
    }


def index_context(scanner: dict | None, cfg: dict) -> dict | None:
    for row in (scanner or {}).get("context") or []:
        if row.get("symbol") in cfg["index_symbols"]:
            return row
    return None


# --------------------------------------------------------------------------------------------- R-094 evidence
def wilson(successes: float, n: int, z: float = 1.96) -> list[float] | None:
    """Wilson score interval for a hit rate (95%)."""
    if not n or n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def backtest_evidence(symbol: str, family: str | None, side: str, fno: bool, gate_mode: str | None,
                      lookup: Callable[..., dict] | None = None) -> dict:
    """The pick's backtest object, read from the jobs-written lookup view (shared.contracts.backtest_lookup, the
    same read the idea approval card shows). The stored backtest covers option idea families only: an equity-only setup
    is MISSING by construction (never faked). hit_rate = the stored T1 rate; mean R after costs is not stored (null)."""
    missing = dict(MISSING_BACKTEST)
    if not fno:
        return {**missing, "reason": "equity setups are not covered by the stored backtest (option families only)"}
    try:
        if lookup is None:
            from shared.contracts.backtest_lookup import backtest_for as lookup
        found = lookup(symbol, family, "CE" if side == "BUY" else "PE", "OPTION")
    except Exception as exc:   # evidence is optional: never break the board
        return {**missing, "reason": f"backtest lookup failed ({type(exc).__name__})"}
    if not isinstance(found, dict) or found.get("status") not in ("OK", "STALE") or not found.get("primary"):
        return {**missing, "reason": (found or {}).get("reason") if isinstance(found, dict) else missing["reason"]}
    layer = (found.get("layers") or {}).get(found["primary"]) or {}
    dev = (layer.get("symbol") or {}).get("development") or {}
    n, rate = dev.get("n"), dev.get("t1_rate")
    if not n:
        return missing
    window = f"{dev.get('from')} to {dev.get('to')}" if dev.get("from") else None
    hit = None if rate is None else round(float(rate), 3)
    # T-293 (additive): n, no-skill and break-even rates; stored stats from before T-293 carry no geometry, so the
    # block then says "not shown without a no-skill baseline" instead of inventing one.
    # (the lookup view's writer gives a legacy summary its baseline block from the one helper, backtest.baseline)
    block = dev.get("baseline") if isinstance(dev.get("baseline"), dict) else None
    return {"baseline": block, "verdict": None, "n": int(n), "hit_rate": hit, "hit_rate_ci": None if hit is None else wilson(hit * n, int(n)),
            "mean_r_after_costs": None, "window": window,
            "source": f"backtest.core stats {found['primary']} (development, generated {found.get('generated_at')})",
            "status": "SHADOW" if (gate_mode or "off") != "enforce" else "OK", "reason": found.get("reason")}


def ack_from_inbox(rows: list[dict]) -> dict:
    """Read-only: APPROVED / REJECTED from the latest decided inbox row of the idea; otherwise NONE. The inbox has no
    separate 'acknowledged' record, so ACKNOWLEDGED is never produced. Approval stays with the Orchestrator."""
    decided = [r for r in rows if r.get("status") in ("APPROVED", "REJECTED") and r.get("decided_at")]
    if not decided:
        return dict(NO_ACK)
    last = max(decided, key=lambda r: r["decided_at"])
    by = None
    for h in reversed(last.get("history") or []):
        if h.get("to") == last["status"]:
            by = h.get("by")
            break
    return {"state": last["status"], "at": last["decided_at"], "by": by}
