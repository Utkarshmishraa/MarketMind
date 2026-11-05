"""Desk watch (user 9 Oct 2026, live client demo): a stable NIFTY bias, the staged rule's contract for that side, the
Market Insight cross-check, truth checks, and the morning watchlist of today's staged rows. READ-ONLY, presentation.

What this is and is not
* The NIFTY bias is CONTEXT, NOT A SIGNAL. It is the existing T-409 NIFTY context direction (decision["nifty_context"]
  summary.bias, docs/designs/T-409-nifty-engine-design.md section 2 rec. 2) with HYSTERESIS so it does not flip on noise.
  The staged ideas engine stays the only alert source (T-409 U1). Nothing here approves, ranks, gates, sizes, orders or
  sounds anything.
* Hysteresis (pure, ``stable_bias``): one reading per closed 5-minute bucket (the last decision cycle's context in that
  bucket; the context is computed from closed Kite 5-minute bars, T-361). The shown side changes only when the new side
  is read on ``confirm_bars`` consecutive buckets AND, for calls / puts, the close has moved at least ``band_atr`` x
  ATR(5m, 14) (Wilder; the context's levels.atr_5m) beyond the close at which the shown side was set. "No clear side"
  needs the bars only. A reading whose data-integrity status is not PASS breaks a confirmation run (fail closed: an
  unverified bar never confirms a flip). Constants in config/alerts.yaml ``desk_watch`` (UNCALIBRATED).
* The rule's contract: ``ideas.ideas.staged.choose_staged_contract`` (the staged engine's own chooser: index =
  nearest 100-strike on the in-the-money side, ``index_min_sessions_to_expiry``) on the Kite instrument list the
  Orchestrator already holds (WatchMarket.snapshot, no Kite call), with the same hysteresis: the strike changes only
  when the bias changes or the chooser names another strike on ``rule_contract.confirm_bars`` consecutive buckets.
  Levels / risk: ``staged_levels`` (the engine's own pricing). Rule-based (UNPROVEN), not advice. T-872: the staged
  rule's basis is stated as a fact, never as a justification: its values were fitted to an external app's alerts
  (config/ideas.yaml staged) and the replay shows no edge over chance for its entries (T-557 / T-869;
  config/family_basis.yaml, GET /api/ideas/family-evidence).
* Market Insight cross-check: PCR, writer pressure, OI build-up on the side, max pain, the wall ahead, confluence from
  ideas/market_context.py (Insight :8004). Kite-derived, NOT an independent source (D-002 / U2). Per item
  AGREES / DISAGREES / NEUTRAL / UNAVAILABLE with the value; a stale or non-live Insight answer is UNAVAILABLE.
* Truth checks (fail closed): the contract is in today's Kite instrument list (contract_validity.contract_check VALID),
  the expiry is valid for the rule, the lot size comes from Kite (and matches the quote's), the premium is a fresh live
  quote (age <= ideas.yaml monitoring.quote_stale_seconds), bid / ask are two-sided and not crossed, and the NIFTY spot
  is fresh (<= the Orchestrator freshness limit). Any failure: the contract is shown "not verified: reason" and no R
  figure is computed. Unverified data is never presented as live.
* T-540: why there is no index idea today (an inside day / no close beyond the previous-day levels).
T-1348 (owner 22 Oct ~15:00): the morning watchlist rows and "Options to watch" were retired (their contracts are the
Desk's Ideas cards).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

from config_cache import load_yaml
from ideas.clock import IST, ist_hhmm   # the one IST zone (was a second fixed-offset constant here)
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "alerts.yaml"
CALLS, PUTS, NONE = "CALLS", "PUTS", "NONE"
SIDE_WORDS = {CALLS: "calls side", PUTS: "puts side", NONE: "no clear side"}
SIDE_OPTION = {CALLS: "CE", PUTS: "PE"}
SIDE_DIRECTION = {CALLS: "BULLISH", PUTS: "BEARISH"}
AGREES, DISAGREES, NEUTRAL, UNAVAILABLE = "AGREES", "DISAGREES", "NEUTRAL", "UNAVAILABLE"
PASS, FAIL = "PASS", "FAIL"
INSIGHT_LABEL = "Kite-derived (not independent): Market Insight computes these from the same Kite data"
RULE_LABEL = ("Rule-based (UNPROVEN: fitted to an external app's alerts; the replay shows no edge), not advice: the "
              "staged ideas engine still decides alerts; check the setup before acting")
BIAS_WHY = ("Context, not a signal: the staged ideas are the alert source. The side is the NIFTY context direction "
            "(T-409) and changes only on a confirmed move")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DEFAULTS = {"nifty_bias": {"confirm_bars": 3, "band_atr": 1.0, "bar_minutes": 5},
            "rule_contract": {"confirm_bars": 3}, "watchlist": {"show_from": "08:00", "max_rows": 12}}


# T-905 / SSOT-02: every alias form from the one index-name home ("NIFTY FIN SERVICE" read as a stock before)
from shared.contracts.kite_names import INDEX_ALIASES as INDEX_SYMBOLS  # noqa: E402
from shared.contracts.money import rupee_price  # noqa: E402


def _real(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ── config ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def load_config(path: Path | None = None) -> dict:
    """alerts.yaml ``desk_watch`` validated; ``valid`` False with the reason (the defaults are then NOT used: the bias
    is UNAVAILABLE, so a config error never shows a side computed from guessed constants)."""
    out = {"valid": False, "reason": None, "source": "config/alerts.yaml desk_watch (UNCALIBRATED)"}
    try:
        raw = (load_yaml(path or CONFIG_PATH) or {}).get("desk_watch")   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError) as exc:
        out["reason"] = f"alerts.yaml unreadable ({type(exc).__name__})"
        return out
    if not isinstance(raw, dict):
        out["reason"] = "alerts.yaml desk_watch block missing"
        return out
    problems = []
    try:
        bias, rule, watch = raw["nifty_bias"], raw["rule_contract"], raw["watchlist"]
        cfg = {"confirm_bars": bias["confirm_bars"], "band_atr": bias["band_atr"], "bar_minutes": bias["bar_minutes"],
               "contract_confirm_bars": rule["confirm_bars"], "show_from": watch["show_from"],
               "max_rows": watch["max_rows"]}
    except (KeyError, TypeError) as exc:
        out["reason"] = f"alerts.yaml desk_watch incomplete ({exc!r})"
        return out
    for key in ("confirm_bars", "bar_minutes", "contract_confirm_bars", "max_rows"):
        if not (isinstance(cfg[key], int) and not isinstance(cfg[key], bool) and cfg[key] >= 1):
            problems.append(f"{key} must be a whole number >= 1")
    if not (_real(cfg["band_atr"]) and cfg["band_atr"] >= 0):
        problems.append("band_atr must be a number >= 0")
    if not (isinstance(cfg["show_from"], str) and HHMM.match(cfg["show_from"])):
        problems.append("watchlist.show_from must be HH:MM IST")
    if problems:
        out["reason"] = "; ".join(problems)
        return out
    out.update(cfg, valid=True)
    return out


# ── readings + hysteresis (pure) ─────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Reading:
    at: datetime          # bucket end (the closed 5-minute bar the reading stands for)
    side: str             # CALLS | PUTS | NONE
    close: float | None
    atr: float | None
    ok: bool              # data-integrity PASS
    as_of: datetime


def side_of(bias: Any) -> str:
    return {"BULLISH": CALLS, "BEARISH": PUTS}.get(str(bias or "").upper(), NONE)


def reading_from_context(context: Any, bar_minutes: int) -> Reading | None:
    if not isinstance(context, dict):
        return None
    as_of = _parse(context.get("as_of"))
    if as_of is None:
        return None
    summary, levels = context.get("summary") or {}, context.get("levels") or {}
    minute = (as_of.minute // bar_minutes) * bar_minutes
    start = as_of.replace(minute=minute, second=0, microsecond=0)
    close, atr = summary.get("close"), levels.get("atr_5m")
    return Reading(at=start + timedelta(minutes=bar_minutes), side=side_of(summary.get("bias")),
                   close=float(close) if _real(close) else None, atr=float(atr) if _real(atr) and atr > 0 else None,
                   ok=(context.get("integrity") or {}).get("status") == "PASS", as_of=as_of)


def bucket_readings(contexts: Iterable[Any], bar_minutes: int, day: date | None = None) -> list[Reading]:
    """One reading per 5-minute bucket (the newest context in it), oldest first; only ``day`` (IST) when given."""
    by_bucket: dict[datetime, Reading] = {}
    for ctx in contexts:
        r = reading_from_context(ctx, bar_minutes)
        if r is None or (day is not None and r.as_of.astimezone(IST).date() != day):
            continue
        if r.at not in by_bucket or r.as_of > by_bucket[r.at].as_of:
            by_bucket[r.at] = r
    return [by_bucket[k] for k in sorted(by_bucket)]


def stable_bias(readings: list[Reading], confirm_bars: int, band_atr: float) -> dict:
    """The shown side with hysteresis. Returns {side, since, anchor, pending, changes, readings, last}."""
    side, since, anchor = NONE, None, None
    run_side, run = None, 0
    changes = 0
    pending = None
    for r in readings:
        if not r.ok or r.close is None:
            run_side, run, pending = None, 0, None
            continue
        if since is None:
            since, anchor = r.at, r.close
        if r.side == side:
            run_side, run, pending = None, 0, None
            continue
        run = run + 1 if r.side == run_side else 1
        run_side = r.side
        moved = None
        if r.side != NONE:
            sign = 1 if r.side == CALLS else -1
            moved = (r.close - anchor) * sign if anchor is not None else None
        need_move = band_atr * r.atr if r.side != NONE and r.atr is not None else None
        band_ok = r.side == NONE or (moved is not None and need_move is not None and moved >= need_move)
        pending = {"side": r.side, "bars": run, "needed": confirm_bars, "band_ok": band_ok,
                   "moved_points": round(moved, 2) if moved is not None else None,
                   "needed_points": round(need_move, 2) if need_move is not None else None,
                   "atr_missing": r.side != NONE and r.atr is None}
        if run >= confirm_bars and band_ok:
            side, since, anchor = r.side, r.at, r.close
            run_side, run, pending = None, 0, None
            changes += 1
    return {"side": side, "since": since, "anchor": anchor, "pending": pending, "changes": changes,
            "readings": len(readings), "last": readings[-1] if readings else None}


def contract_with_hysteresis(readings: list[Reading], since: datetime | None, pick: Callable[[float], Any],
                             confirm_bars: int, key: Callable[[Any], Any] = lambda c: getattr(c, "tradingsymbol", c)):
    """The rule's contract for the shown side: the chooser's answer at the first good reading since the side was set,
    changed only when the chooser names another contract on ``confirm_bars`` consecutive good readings."""
    current, cand, run = None, None, 0
    for r in readings:
        if since is not None and r.at < since:
            continue
        if not r.ok or r.close is None:
            cand, run = None, 0
            continue
        choice = pick(r.close)
        if choice is None:
            continue
        if current is None:
            current = choice
            continue
        if key(choice) == key(current):
            cand, run = None, 0
            continue
        run = run + 1 if cand is not None and key(choice) == key(cand) else 1
        cand = choice
        if run >= confirm_bars:
            current, cand, run = choice, None, 0
    return current


def bias_block(readings: list[Reading], cfg: dict, now: datetime, fresh_seconds: float) -> dict:
    """What the desk shows for the NIFTY bias. UNAVAILABLE (with the reason) when the config is invalid, nothing was
    read today, or the newest reading is stale / not PASS (the last confirmed side is still named, marked so)."""
    base = {"why": BIAS_WHY, "source": "T-409 NIFTY context direction (decision cycle, closed Kite 5-minute bars)",
            "constants": None, "information_only": True}
    if not cfg.get("valid"):
        return {**base, "state": UNAVAILABLE, "side": None, "text": "NIFTY bias unavailable",
                "reason": f"config: {cfg.get('reason')}"}
    base["constants"] = {"confirm_bars": cfg["confirm_bars"], "band_atr": cfg["band_atr"],
                         "bar_minutes": cfg["bar_minutes"], "status": "UNCALIBRATED", "source": cfg["source"]}
    if not readings:
        return {**base, "state": UNAVAILABLE, "side": None, "text": "NIFTY bias unavailable",
                "reason": "no NIFTY context recorded today yet (the decision cycle publishes one each run in session)"}
    st = stable_bias(readings, cfg["confirm_bars"], cfg["band_atr"])
    last: Reading = st["last"]
    age = (now - last.as_of).total_seconds()
    since = ist_hhmm(st["since"])
    out = {**base, "side": st["side"], "since": st["since"].isoformat() if st["since"] else None, "since_ist": since,
           "anchor": st["anchor"], "pending": st["pending"], "changes_today": st["changes"],
           "age_seconds": round(age, 1), "readings_today": st["readings"]}
    word = SIDE_WORDS[st["side"]]
    if st["since"] is None:
        return {**out, "state": UNAVAILABLE, "side": None, "text": "NIFTY bias unavailable",
                "reason": "no reading with data integrity PASS today yet"}
    if age > fresh_seconds or not last.ok:
        why = f"the NIFTY context is {age:.0f} s old (limit {fresh_seconds:.0f} s)" if age > fresh_seconds \
            else "the newest NIFTY context failed its data checks"
        return {**out, "state": "STALE", "text": f"NIFTY bias: last {word} since {since} (not current)",
                "reason": why}
    text = f"NIFTY bias: {word} since {since}"
    p = st["pending"]
    if p and p["side"] != st["side"]:
        bits = [f"{p['bars']}/{p['needed']} bars"]
        if p["side"] != NONE:
            bits.append("ATR unavailable" if p["atr_missing"] else
                        f"move {p['moved_points']:+.1f} of {p['needed_points']:.1f} pts")
        out["pending_text"] = f"watching for {SIDE_WORDS[p['side']]}: " + ", ".join(bits)
    return {**out, "state": "OK", "text": text, "reason": None}


# ── rule's contract: expiry kind, truth checks, Insight cross-check, risk (pure) ─────────────────────────────────────

def expiry_kind(expiry: date, all_expiries: Iterable[date]) -> str:
    """monthly = the last listed expiry of that calendar month among the underlying's Kite contracts, else weekly."""
    same = [e for e in set(all_expiries) if e.year == expiry.year and e.month == expiry.month]
    return "monthly" if same and expiry == max(same) else "weekly"


def truth_checks(*, contract: dict | None, listed: dict | None, today: date, min_days: int, quote: dict | None,
                 quote_stale_seconds: float | None, spot_age_seconds: float | None, spot_limit_seconds: float,
                 now: datetime, quote_stale_error: str | None = None) -> dict:
    """Each check PASS / FAIL with the detail; ``verified`` only when every check passes. T-2520: no quote stale limit
    (``quote_stale_seconds`` None, ``quote_stale_error`` says why) fails QUOTE_FRESH: a quote is never fresh against
    a limit nobody configured."""
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": detail})
    c = contract or {}
    state = (listed or {}).get("state")
    add("CONTRACT_LISTED", state == "VALID",
        (listed or {}).get("reason") or "no contract check (instrument list not loaded)")
    try:
        exp = date.fromisoformat(str(c.get("expiry"))[:10])
    except ValueError:
        exp = None
    add("EXPIRY_VALID", exp is not None and (exp - today).days >= min_days,
        f"expiry {exp.isoformat()} is {(exp - today).days} day(s) away (rule needs >= {min_days})" if exp
        else "expiry missing or invalid")
    lot = c.get("lot_size")
    q = quote or {}
    q_lot = q.get("lot_size")
    lot_ok = isinstance(lot, int) and not isinstance(lot, bool) and lot > 0 and (q_lot in (None, lot))
    add("LOT_SIZE_KITE", lot_ok, f"lot {lot} from today's Kite instrument list" + (
        "" if q_lot in (None, lot) else f"; the quote says {q_lot}") if lot else "lot size missing")
    as_of = _parse(q.get("as_of"))
    age = (now - as_of).total_seconds() if as_of else None
    live = str(q.get("source") or "") in ("KITE_LIVE", "NSE_LIVE", "FYERS_LIVE")
    limit = quote_stale_seconds
    fresh = age is not None and limit is not None and -5 <= age <= limit and live and _real(q.get("ltp"))
    add("QUOTE_FRESH", fresh,
        (f"quote stale limit not read ({quote_stale_error or 'not configured'})" if limit is None
         else f"live quote {age:.0f} s old (limit {limit:.0f} s), source {q.get('source')}" if age is not None
         else "no live quote") + ("" if _real(q.get("ltp")) else "; no last price") +
        ("" if live or not q else " (not a live feed)") +
        ("" if fresh or not q.get("reasons") else f": {'; '.join(q.get('reasons') or [])}"))
    bid, ask = q.get("bid"), q.get("ask")
    sane = _real(bid) and _real(ask) and bid > 0 and ask >= bid
    spread = round((ask - bid) / ((ask + bid) / 2) * 100, 2) if sane else None
    add("BID_ASK_SANE", sane, f"bid {rupee_price(bid, unknown='—')} / ask {rupee_price(ask, unknown='—')} · spread {spread:.2f}%" if sane
        else "no two-sided bid/ask (empty or crossed)")
    add("SPOT_FRESH", spot_age_seconds is not None and spot_age_seconds <= spot_limit_seconds,
        f"NIFTY spot {spot_age_seconds:.0f} s old (limit {spot_limit_seconds:.0f} s)" if spot_age_seconds is not None
        else "NIFTY spot unavailable")
    failed = [ch for ch in checks if ch["status"] == FAIL]
    return {"verified": not failed, "checks": checks, "spread_pct": spread, "quote_age_seconds": age,
            "reason": "; ".join(f"{ch['name']}: {ch['detail']}" for ch in failed) or None}


def _item(name: str, status: str, value: str, why: str) -> dict:
    return {"name": name, "status": status, "value": value, "why": why}


def insight_checks(side: str, ctx: dict | None, strike: float | None, near_wall_pct: float | None) -> dict:
    """Per-item AGREES / DISAGREES / NEUTRAL / UNAVAILABLE of Market Insight with the shown side."""
    out = {"label": INSIGHT_LABEL, "items": [], "as_of": None, "summary": UNAVAILABLE}
    if side not in (CALLS, PUTS):
        out["reason"] = "no side to check"
        return out
    ctx = ctx or {}
    want = SIDE_DIRECTION[side]
    if not ctx.get("available"):
        out["reason"] = f"Market Insight unavailable ({ctx.get('reason') or 'no answer'})"
        return out
    out["as_of"] = ctx.get("as_of")
    if ctx.get("market_closed"):   # G7 #14: off-market the last close data is used, labelled (market_context.freshness)
        out["closed_label"] = ctx.get("closed_label")
    elif ctx.get("stale") or not ctx.get("live"):
        out["reason"] = (f"Market Insight is {'stale' if ctx.get('stale') else 'not live'} "
                         f"(source {ctx.get('source')}, {ctx.get('age_seconds')} s old): not used")
        return out

    def vs(bias: str | None) -> str:
        if bias in (None, ""):
            return UNAVAILABLE
        if bias == "NEUTRAL":
            return NEUTRAL
        return AGREES if bias == want else DISAGREES
    word = SIDE_WORDS[side]
    items = out["items"]
    pcr = ctx.get("pcr")
    if isinstance(pcr, dict) and _real(pcr.get("value")):
        band = str(pcr.get("band") or "").lower().replace("_", "-")
        st = vs(pcr.get("bias"))
        items.append(_item("PCR", st, f"PCR {pcr['value']:.2f} {band}",
                           f"{st.lower()} with {word}" if st in (AGREES, DISAGREES) else "neither side"))
    else:
        items.append(_item("PCR", UNAVAILABLE, "PCR —", "not in the Insight answer"))
    wp = ctx.get("writer_pressure")
    if isinstance(wp, dict) and wp.get("bias"):
        st = vs(wp.get("bias"))
        items.append(_item("WRITERS", st, f"writers {str(wp.get('dominant') or '').lower().replace('_', ' ')} "
                                          f"(calls {wp.get('call_pct')}% / puts {wp.get('put_pct')}%)",
                           f"{st.lower()} with {word}" if st in (AGREES, DISAGREES) else "balanced"))
    else:
        items.append(_item("WRITERS", UNAVAILABLE, "writer pressure —", "not in the Insight answer"))
    bu = (ctx.get("buildup") or {}).get(SIDE_OPTION[side].lower()) if isinstance(ctx.get("buildup"), dict) else None
    if isinstance(bu, dict) and bu.get("class"):
        st = vs(bu.get("bias"))
        items.append(_item("OI_BUILDUP", st, f"{SIDE_OPTION[side]} near ATM: {bu.get('label') or bu['class']}"
                                             f" (OI {bu.get('oi_change'):+,})" if _real(bu.get("oi_change")) else
                           f"{SIDE_OPTION[side]} near ATM: {bu.get('label') or bu['class']}",
                           f"{st.lower()} with {word}" if st in (AGREES, DISAGREES) else "neither side"))
    else:
        items.append(_item("OI_BUILDUP", UNAVAILABLE, f"{SIDE_OPTION[side]} build-up —", "not in the Insight answer"))
    mp, spot = ctx.get("max_pain"), ctx.get("spot")
    if isinstance(mp, dict) and _real(mp.get("strike")) and _real(spot):
        pull = "BULLISH" if mp["strike"] > spot else "BEARISH" if mp["strike"] < spot else "NEUTRAL"
        st = vs(pull)
        items.append(_item("MAX_PAIN", st, f"max pain {mp['strike']:,.0f} vs spot {spot:,.2f}",
                           f"{st.lower()} with {word}" if st in (AGREES, DISAGREES) else "at spot"))
    else:
        items.append(_item("MAX_PAIN", UNAVAILABLE, "max pain —", "not in the Insight answer"))
    walls = ctx.get("walls") or {}
    wall = walls.get("resistance" if side == CALLS else "support")
    name = "call wall" if side == CALLS else "put wall"
    if isinstance(wall, dict) and _real(wall.get("strike")) and _real(wall.get("distance_pct")):
        dist = wall["distance_pct"] * (1 if side == CALLS else -1)   # room left in the side's direction
        beyond = _real(strike) and ((side == CALLS and strike > wall["strike"]) or (side == PUTS and strike < wall["strike"]))
        if beyond:
            st, why = DISAGREES, f"the rule's strike lies beyond the {name}"
        elif dist <= 0:
            st, why = AGREES, f"spot is through the {name}"
        elif _real(near_wall_pct) and dist <= near_wall_pct:
            st, why = DISAGREES, f"spot within {near_wall_pct}% of the {name}: writers defend it"
        else:
            st, why = AGREES, f"room to the {name}"
        items.append(_item("WALL", st, f"{name} {wall['strike']:,.0f} ({dist:+.2f}%)", why))
    else:
        items.append(_item("WALL", UNAVAILABLE, f"{name} —", "not in the Insight answer"))
    conf = ctx.get("confluence")
    if isinstance(conf, dict) and conf.get("bias"):
        st = vs(str(conf["bias"]).upper())
        items.append(_item("CONFLUENCE", st, f"confluence {str(conf['bias']).lower()}",
                           f"{st.lower()} with {word}" if st in (AGREES, DISAGREES) else "neither side"))
    counts = {k: sum(1 for i in items if i["status"] == k) for k in (AGREES, DISAGREES, NEUTRAL, UNAVAILABLE)}
    out["counts"] = counts
    out["summary"] = (UNAVAILABLE if counts[AGREES] + counts[DISAGREES] == 0 else
                      AGREES if counts[AGREES] > counts[DISAGREES] else
                      DISAGREES if counts[DISAGREES] > counts[AGREES] else NEUTRAL)
    return out


def risk_block(verified: bool, entry: float | None, stop: float | None, lot: int | None, one_r: float | None,
               one_r_reason: str | None = None) -> dict:
    """What 1 lot risks at the rule's stop (premium entry - stop) x lot, and in R. Only for a verified contract."""
    if not verified:
        return {"available": False, "reason": "contract not verified: no R figure"}
    if not (_real(entry) and _real(stop) and stop < entry and isinstance(lot, int) and lot > 0):
        return {"available": False, "reason": "the rule's levels could not be priced (staged_levels gave none)"}
    per_lot = round((entry - stop) * lot, 2)
    r = round(per_lot / one_r, 2) if _real(one_r) and one_r > 0 else None
    return {"available": True, "entry": entry, "stop": stop, "lot_size": lot, "risk_per_lot": per_lot, "r": r,
            "one_r": one_r, "r_reason": None if r is not None else (one_r_reason or "1R unavailable"),
            "basis": "(premium now - the rule's stop) x lot; staged_levels prices the stop at stop_atr x daily ATR "
                     "on the underlying with the entry's implied volatility. Costs and slippage are not included."}


NIFTY_TOKEN = 256265
INDEX_RULE = ("staged previous-day breakout (config/ideas.yaml staged): an index idea (staged.index_targets: NIFTY, "
              "BANKNIFTY) needs a 1-minute close beyond the previous-day high (calls) or low (puts), held watch_hold_minutes, between earliest and latest_watch")


def _pair(a: float, b: float) -> tuple[str, str]:
    """Whole points like the T-538 report; two decimals only when whole points would read as equal."""
    whole = (f"{a:,.0f}", f"{b:,.0f}")
    return whole if whole[0] != whole[1] else (f"{a:,.2f}", f"{b:,.2f}")


def index_why_none(prev: Any, bars: Iterable[Any] | None, now: datetime, gap_level: str = "prev_day",
                   index_ideas: int = 0, symbol: str = "NIFTY") -> dict:
    """The staged rule's own NIFTY levels against today's closed 1-minute bars (read-only, never a signal).

    ``prev`` is the rule's previous-day context (IdeasService._prev_context: .high / .low / .session); ``bars`` today's
    NIFTY 1-minute bars (bar open times). The trigger levels follow ideas/staged.find_watch: the previous-day high / low,
    or the opening-range extreme on a gap when gap_level is 'opening_range'. ``text`` is set only when no 1-minute close
    went beyond either trigger and no NIFTY idea exists today; a breakout day or an existing idea gives text None.
    ``symbol`` (T-591): the index the levels belong to (NIFTY, BANKNIFTY); only the wording changes."""
    base: dict[str, Any] = {"symbol": symbol, "information_only": True, "rule": INDEX_RULE, "text": None}
    if index_ideas:
        return {**base, "state": "IDEA", "reason": f"{index_ideas} {symbol} idea(s) today: nothing to explain"}
    if prev is None or not _real(getattr(prev, "high", None)) or not _real(getattr(prev, "low", None)):
        return {**base, "state": UNAVAILABLE, "reason": f"the rule's previous-day {symbol} levels are not loaded"}
    today = now.astimezone(IST).date()
    closed = sorted((b for b in (bars or []) if b.ts.astimezone(IST).date() == today
                     and b.ts + timedelta(minutes=1) <= now), key=lambda b: b.ts)
    if not closed:
        return {**base, "state": UNAVAILABLE, "reason": f"no closed {symbol} 1-minute bar today yet"}
    hi_trig, lo_trig = float(prev.high), float(prev.low)
    if gap_level == "opening_range":
        from ideas.ideas.staged import opening_range_end   # the rule's one opening-range definition
        end = opening_range_end(today)
        opening = [b for b in closed if end is not None and b.ts < end]
        if opening and closed[0].open > hi_trig:
            hi_trig = max(b.high for b in opening)
        if opening and closed[0].open < lo_trig:
            lo_trig = min(b.low for b in opening)
    hi, lo = max(b.high for b in closed), min(b.low for b in closed)
    out = {**base, "trigger_high": round(hi_trig, 2), "trigger_low": round(lo_trig, 2), "session_high": round(hi, 2),
           "session_low": round(lo, 2), "prev_session": str(getattr(prev, "session", "") or "") or None,
           "as_of": (closed[-1].ts + timedelta(minutes=1)).isoformat(), "gap_level": gap_level}
    if any(b.close > hi_trig or b.close < lo_trig for b in closed):
        return {**out, "state": "BROKEN", "reason": "a 1-minute close went beyond the previous-day range: the staged "
                                                    "rule decides (hold, window, contract)"}
    h, ht = _pair(hi, hi_trig)
    low, lt = _pair(lo, lo_trig)
    inside = hi <= hi_trig and lo >= lo_trig
    where = "inside yesterday's range" if inside else "no 1-minute close beyond yesterday's range"
    return {**out, "state": "INSIDE" if inside else "NO_CLOSE_BEYOND",
            "text": f"No index idea today: {symbol} {where} (high {h} vs trigger {ht}; low {low} vs {lt})"}


def combine_index_why_none(results: list[dict]) -> dict:
    """T-591: one desk line for every staged index target (NIFTY, BANKNIFTY), from ``index_why_none`` per index.

    "No index idea today" is said only when it is true for all of them: an index with an idea today or a 1-minute close
    beyond its range gives no text (the staged rule decides). An index whose levels are UNAVAILABLE has no idea today
    (ideas are counted first), so it does not suppress the line; it is only left out of it. ``indices`` keeps each
    result. With one result the output is that result (the NIFTY-only payload exactly)."""
    results = [r for r in results if isinstance(r, dict)]
    if not results:
        return {"state": UNAVAILABLE, "text": None, "information_only": True, "rule": INDEX_RULE,
                "reason": "no index target configured", "indices": []}
    if len(results) == 1:
        return {**results[0], "indices": results}
    first = results[0]
    blocking = next((r for r in results if r.get("state") in ("IDEA", "BROKEN")), None)
    if blocking is not None:
        return {**first, "state": blocking["state"], "text": None, "symbol": blocking.get("symbol"),
                "reason": f"{blocking.get('symbol')}: {blocking.get('reason')}", "indices": results}
    explained = [r for r in results if r.get("text")]
    if not explained:
        return {**first, "text": None, "indices": results}
    lead = explained[0]
    parts = [str(r["text"]).replace("No index idea today: ", "", 1) for r in explained]
    state = "INSIDE" if all(r.get("state") == "INSIDE" for r in explained) else "NO_CLOSE_BEYOND"
    return {**lead, "state": state, "symbol": ", ".join(str(r.get("symbol")) for r in explained),
            "text": "No index idea today: " + "; ".join(parts),
            "as_of": min(str(r.get("as_of")) for r in explained), "indices": results}
