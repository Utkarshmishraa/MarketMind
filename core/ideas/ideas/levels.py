"""MIA rule levels for a position the user already holds (personal trades). Decision support only.

No new numbers: options reuse the ATR-to-premium levels (``option_levels.atr_levels`` with
``config/ideas.yaml`` ``option_levels``) and the option exit rules (``lifecycle.manage_exits`` with ``exits``);
equity / futures reuse ``equity.flash_levels``. The risk block reuses the idea risk gate's checks with
``config/risk.yaml``. Missing inputs make the answer UNAVAILABLE with reasons — never a guess. Nothing here
sizes, places or routes an order.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any

import shared.session
from ideas import clock as clk
from ideas import reward_risk
from ideas.ideas import risk_gate
from shared.contracts import risk_rules
from ideas.ideas.equity import daily_contexts, flash_levels
from shared.contracts.daily_context import DailyContext
from ideas.ideas.lifecycle import Idea, manage_exits
from ideas.ideas.options import premium_floor_levels, sessions_to_expiry
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import session_close_at
from ideas.ideas.option_levels import atr_levels, expiry_floor

LABEL = "Rule levels — decision support, not advice"
KINDS = {"OPTION", "FUTURE", "EQUITY"}
log = logging.getLogger(__name__)


def _num(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _when(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def validate(req: dict) -> tuple[dict, list[str]]:
    """Normalised request and the reasons it cannot be answered (empty when complete)."""
    reasons: list[str] = []
    kind = str(req.get("kind") or "").upper()
    side = str(req.get("side") or "").upper()
    if kind not in KINDS:
        reasons.append("kind must be OPTION, FUTURE or EQUITY")
    if side not in {"BUY", "SELL"}:
        reasons.append("side must be BUY or SELL")
    if kind == "OPTION" and side == "SELL":
        reasons.append("The option rules cover bought options only (side BUY); short options have no rule levels")
    entry = _num(req.get("entry_price"))
    if entry is None or entry <= 0:
        reasons.append("entry_price missing or not positive")
    quantity = _num(req.get("quantity"))
    if quantity is None or quantity == 0 or quantity != int(quantity):
        reasons.append("quantity missing or not a whole number")
    lot_size = _num(req.get("lot_size"))
    if kind == "EQUITY":
        lot_size = lot_size or 1.0
    if lot_size is None or lot_size <= 0 or lot_size != int(lot_size):
        reasons.append("lot_size missing (contract lot from the instrument list)")
    underlying = str(req.get("underlying") or (req.get("tradingsymbol") if kind == "EQUITY" else "") or "").upper()
    if not underlying:
        reasons.append("underlying missing")
    opened_at = _when(req.get("opened_at"))
    if req.get("opened_at") and opened_at is None:
        reasons.append("opened_at must be an ISO timestamp with a timezone")
    contract = None
    if kind == "OPTION":
        expiry, strike = req.get("expiry"), _num(req.get("strike"))
        option_type = str(req.get("option_type") or "").upper()
        try:
            expiry_day = date.fromisoformat(str(expiry)[:10]) if expiry else None
        except ValueError:
            expiry_day = None
        if expiry_day is None or strike is None or option_type not in {"CE", "PE"}:
            reasons.append("option contract fields missing (expiry, strike, option_type)")
        elif lot_size:
            contract = Contract(str(req.get("tradingsymbol") or ""), int(req.get("instrument_token") or 0),
                                underlying, expiry_day, strike, option_type, int(lot_size),
                                exchange=str(req.get("exchange") or "").upper() or None)   # T-1256: position's own
    trail = req.get("trail_state") if isinstance(req.get("trail_state"), dict) else None
    return {"kind": kind, "side": side, "entry": entry, "quantity": abs(int(quantity)) if quantity else None,
            "lot_size": int(lot_size) if lot_size else None, "underlying": underlying,
            "tradingsymbol": req.get("tradingsymbol"), "opened_at": opened_at, "contract": contract,
            "trail_state": trail}, reasons


def trailing_step(entry: float, initial_stop: float, targets: list[float], params: dict, state: dict | None,
                  at: datetime) -> dict:
    """One step of the option exit rules at the tracked premium peak: the target ladder of ``lifecycle.step`` for the
    targets the caller has recorded and the trail of ``lifecycle.manage_exits``.

    ``state`` is what the caller stored from the last answer: {peak, stop, trail_level, notices, targets_hit}.
    Underlying invalidation and time stop are not evaluated here (no underlying bar / entry bar is supplied).
    """
    rules = dict(params.get("exits") or {})
    rules.pop("time_stop", None)
    trail = rules.get("trailing") or {}
    state = dict(state or {})
    # owner 5 Nov 2026 (NIFTY NOV 23450 CE: the table's stop at entry 436.10 but the trail was measured from 437.35, a
    # stop recomputed at each trail call from that moment's inputs): R is entry - the stop the trade is TRACKED on.
    # The caller sends the levels it tracks (``initial_stop`` / ``targets``) and those win over a fresh recompute.
    tracked_stop = _num(state.get("initial_stop"))
    tracked_targets = [t for t in (_num(v) for v in state.get("targets") or []) if t is not None]
    if tracked_stop is not None and tracked_stop > 0:
        initial_stop = tracked_stop
    if tracked_targets:
        targets = tracked_targets
    peak = _num(state.get("peak"))
    current = _num(state.get("stop")) or initial_stop
    out = {"mode": trail.get("mode", "off"), "step_r": trail.get("step_r"), "lock_r": trail.get("lock_r"),
           "max_notices": trail.get("max_notices"), "tick": trail.get("tick"), "initial_stop": initial_stop,
           "trailing_stop": current, "moved": False,
           "state": {"peak": peak, "stop": current, "trail_level": state.get("trail_level"),
                     "notices": int(state.get("notices") or 0), "targets_hit": int(state.get("targets_hit") or 0)}}
    if peak is None or peak <= entry:
        return out
    idea = Idea(idea_id="personal", kind="OPTION", symbol="", side="BUY", family="PERSONAL", horizon="OPTION",
                entry=entry, entry_at=at, stop=current, targets=list(targets), reasons=[], opened_session=at.date(),
                targets_hit=min(out["state"]["targets_hit"], len(targets)))
    idea.exit_state = {"initial_stop": initial_stop, "peak": peak, "notices": out["state"]["notices"],
                       **({"trail_level": float(state["trail_level"])} if _num(state.get("trail_level")) else {})}
    # T-2793: lifecycle.step_option on a target hit moves the stop to the ladder rung AND restarts the trail from that
    # target (trail_level = the target; no trail in the bar that hit it). The caller says which targets it already
    # had answered (``targets_answered``); a target reached since then restarts the trail here the same way. Without
    # that key (an older caller) nothing restarts, as before.
    answered = _num(state.get("targets_answered"))
    restart = answered is not None and idea.targets_hit > int(answered) and idea.targets_hit >= 1
    if restart:
        idea.exit_state["trail_level"] = float(targets[idea.targets_hit - 1])
        events = []
    else:
        events = manage_exits(idea, Bar(at, peak, peak, peak, peak, 0.0), at, rules, None)
    moved = [e for e in events if e.type == "STOP_TRAILED"]
    # T-2844 (live 5 Nov 09:15: M&M 3000 CE, NIFTY 24500 CE and 23450 CE gapped through T1-T3 and kept their old stop):
    # the target ladder of lifecycle.step (after T1 the stop goes to the entry, after Tn to T(n-1)) is part of the
    # rule; it was never applied to a tracked leg. A gap through several targets moves the stop to the highest rung
    # reached in ONE move; the trail (exits.trailing) and the ladder are both candidates and the higher wins. Ladder
    # moves are not trailing notices (lifecycle.step counts none), so max_notices never holds a reached target back.
    hit = idea.targets_hit
    ladder = (entry if hit == 1 else targets[hit - 2]) if hit else None
    best = max(idea.stop, ladder) if ladder is not None else idea.stop
    if moved or best > current:
        out.update(trailing_stop=best, moved=True)
        out["state"].update(stop=best, trail_level=idea.exit_state.get("trail_level"),
                            notices=idea.exit_state.get("notices", 0))
    if restart:
        out["state"]["trail_level"] = idea.exit_state["trail_level"]
        out["trail_restarted_at_target"] = idea.targets_hit
    return out


def risk_block(entry: float, stop: float, targets: list[float], quantity: int, lot_size: int, risk: dict,
               version: str | None, one_r: float | None = None, one_r_reason: str | None = None) -> dict:
    """The idea gate's reward:risk check for the whole position and the size FACTS (rupees to the stop for the
    position and for one lot). T-887 (owner 16 Oct 2026: no personal rules): no 1R, lot count or OVER_BUDGET / SKIP_SIZE
    flag exists (T-882 removed the personal 1R); `one_r` / `one_r_reason` are accepted for old callers and ignored."""
    lots = quantity / lot_size
    subject = {"entry": entry, "stop": stop, "targets": targets, "contract": {"lot_size": lot_size}}
    context = {"day_state": None,
               "day_state_reason": "personal trades are not part of the daily risk state (evidence only)"}
    checks = [risk_gate._run("risk_reward", subject, context, risk, {"lots": lots})]
    from ideas import guardrails
    guard = guardrails.load()
    trading = {"max_trades_per_day": guard.get("trades_per_day") if guard.get("enabled") is True else None}
    rupees = round(abs(entry - stop) * quantity, 2)
    # T-1522: the one helper on the gate's basis (risk.yaml entry.rr_basis), the same figure the check above judged
    rr = reward_risk.card_fields(entry, stop, targets, reward_risk.basis_of(risk.get("entry")))
    # R-083 (user, 5 Oct: "it should be all market standard"): sizing is information only and never produces a stop
    # or an exit (docs/reviews/2026-10/05-trading-domain.md decision 3). T-887: facts only, no 1R to measure against.
    one_lot = abs(entry - stop) * lot_size
    return {"risk_at_stop": rupees, "one_lot_risk": round(one_lot, 2),
            "max_trades_per_day": _num(trading.get("max_trades_per_day")),
            "rupees_to_stop": rupees, "rupees_to_stop_per_lot": round(abs(entry - stop) * lot_size, 2),
            "lots": round(lots, 4),
            "reward_risk": rr["reward_risk"], "rr_used": rr["rr_used"], "rr_basis": rr["rr_basis"],
            "min_reward_risk": _num((risk.get("entry") or {}).get("min_risk_reward")),
            "checks": checks, "config": {"file": "config/risk.yaml", "version": version},
            "note": "Whole-position rupees (quantity x points) to the rule stop, gross; the day facts (realised "
                    "net + open risk from your tracked trades) are computed by the Tracker and the ideas service."}


def _is_index(contract: Contract, params: dict) -> bool:
    return contract.underlying.upper() in {str(u).upper() for u in params["option_levels"].get("index_targets") or []}


def near_expiry(contract: Contract | None, at: datetime, params: dict) -> bool:
    """T-2003: True when the option has fewer NSE trading sessions to expiry (from the trade's session) than the
    expiry floor (option_levels.expiry_floor: 3, so E-2, E-1 and expiry day): the ATR levels do not fit."""
    if contract is None:
        return False
    floor = expiry_floor(params["option_levels"], _is_index(contract, params))
    return sessions_to_expiry(at.astimezone(IST).date(), contract.expiry) < floor


def past_cutoff(opened: datetime | None, risk_cfg: dict) -> dict | None:
    """T-2946 (live 5 Nov, BRITANNIA 5050 CE bought 15:26): {"cutoff", "entered", "words"} when the entry is at or after
    risk.yaml entry.last_new_entry_time_ist (the session schedule's anchor, e.g. INDEX.close: the spot the levels use
    freezes then; an entry AT the boundary is outside the window, as risk_gate's check), else None. None too when the
    entry time or the cut-off cannot be read (never a guessed flag). A fact for the trader, never a block."""
    spec = (risk_cfg.get("entry") or {}).get("last_new_entry_time_ist") if isinstance(risk_cfg, dict) else None
    if opened is None or not spec:
        return None
    at = opened.astimezone(IST)
    try:
        cutoff = shared.session.resolve_time(spec, at.date())
    except Exception:  # noqa: BLE001 - an unreadable cut-off gives no flag (the risk gate reports it UNAVAILABLE)
        return None
    if cutoff is None or at.time().replace(tzinfo=None) < cutoff:
        return None
    return {"cutoff": cutoff.strftime("%H:%M"), "entered": at.strftime("%H:%M"),
            "words": f"entered {at:%H:%M}, past the {cutoff:%H:%M} cut-off for new entries"}


def compute(req: dict, *, ctx: DailyContext | None, spot: float | None, spot_source: str | None,
            params: dict | None = None, risk: tuple[dict, str | None] | None = None,
            now: datetime | None = None, one_r: float | None = None, one_r_reason: str | None = None,
            setup_timeframe: str | None = None) -> dict:
    """Pure: levels for one position from its daily context (ATR) and the underlying spot at entry."""
    now = now or clk.now()
    params = params or load_params()
    risk_cfg, risk_version = risk or risk_rules.load_config()
    norm, reasons = validate(req)
    base = {"label": LABEL, "status": "UNAVAILABLE", "kind": norm["kind"] or None, "side": norm["side"] or None,
            "tradingsymbol": norm["tradingsymbol"], "underlying": norm["underlying"] or None,
            "entry_price": norm["entry"], "quantity": norm["quantity"], "lot_size": norm["lot_size"],
            "stop": None, "targets": [], "trailing": None, "underlying_invalidation": None, "method": None,
            "config_version": params.get("config_version"), "risk": None, "reasons": reasons,
            # T-400 (review M2): the bar timeframe the STOP_NEAR / stop-check ATR is read on (never defaulted to 15m)
            "setup_timeframe": setup_timeframe,
            "inputs": {"atr": ctx.atr if ctx else None, "atr_session": ctx.session.isoformat() if ctx else None,
                       "spot": spot, "spot_source": spot_source}, "as_of": now.isoformat()}
    if ctx is None or not ctx.atr or ctx.atr <= 0:
        reasons.append("underlying daily ATR unavailable (no daily bars before the entry session)")
    if norm["kind"] == "OPTION" and spot is None:
        reasons.append("underlying spot at entry unavailable (needed for the entry implied volatility)")
    late = past_cutoff(norm["opened_at"], risk_cfg) if norm["entry"] else None
    base["past_cutoff"] = late
    if (reasons and late is not None and norm["kind"] == "OPTION" and norm["contract"] is not None
            and norm["quantity"] and norm["lot_size"]
            and all(r.startswith(("underlying daily ATR unavailable", "underlying spot at entry unavailable"))
                    for r in reasons)):
        # T-2946: a buy past the cut-off (the underlying spot froze at it, so the ATR levels cannot be priced) still
        # gets the intraday option rule's same-day premium levels (options.premium_floor_levels), never no stop
        result = premium_floor_levels(norm["entry"], norm["contract"], params)
        if result is not None:
            stop, targets = result[0], list(result[1])
            reasons.clear()
            base.update(stop=stop, targets=targets, underlying_invalidation=None, horizon="SAME_DAY",
                        trailing=trailing_step(norm["entry"], stop, targets, params, norm["trail_state"], now),
                        method=f"same-day premium levels ({late['words']}: the underlying spot the ATR levels "
                               "need froze at the cut-off): stop ideas.yaml options.min_risk_pct below entry, targets "
                               "options.targets_r x R; trailing = exits.trailing (lifecycle.manage_exits)")
            base["risk"] = risk_block(norm["entry"], stop, targets, norm["quantity"], norm["lot_size"], risk_cfg,
                                      risk_version, one_r, one_r_reason)
            base["risk_config_version"] = risk_version
            base["status"] = "AVAILABLE"
            return base
    if reasons:
        return base
    entry, at = norm["entry"], norm["opened_at"] or now
    if norm["kind"] == "OPTION" and near_expiry(norm["contract"], at, params):
        # T-2003 (26 Oct NIFTY 22700PE, expiry next day: the 2-session ATR stop sat 42 % below entry, -4,374 Rs with
        # no warning): a contract inside the expiry floor is outside the ATR levels' horizon; it gets the
        # intraday option rule's same-day premium levels instead (options.premium_floor_levels)
        atr = atr_levels(entry, spot, norm["contract"], at, ctx.atr, params["option_levels"])
        result = premium_floor_levels(entry, norm["contract"], params, atr[0] if atr else None)
        if result is None:
            reasons.append("same-day premium stop not below entry (options.premium_floor_levels)")
            return base
        stop, targets = result[0], list(result[1])
        trailing = trailing_step(entry, stop, targets, params, norm["trail_state"], now)
        base.update(stop=stop, targets=targets, underlying_invalidation=None, trailing=trailing, horizon="SAME_DAY",
                    method="same-day premium levels (expiry inside the expiry floor of "
                           f"{expiry_floor(params['option_levels'], _is_index(norm['contract'], params))} sessions): stop at most "
                           "ideas.yaml options.min_risk_pct below entry (the ATR stop when nearer), targets "
                           "options.targets_r x R; trailing = exits.trailing (lifecycle.manage_exits)")
    elif norm["kind"] == "OPTION":
        result = atr_levels(entry, spot, norm["contract"], at, ctx.atr, params["option_levels"])
        if result is None:
            reasons.append("implied volatility could not be solved from the entry premium and spot, or the levels "
                           "were not ordered stop < entry < T1 < T2 < T3")
            return base
        stop, targets, vol, invalidation = result
        targets = list(targets)
        trailing = trailing_step(entry, stop, targets, params, norm["trail_state"], now)
        base.update(stop=stop, targets=targets, underlying_invalidation=invalidation, trailing=trailing,
                    method="ATR levels: stop = ideas.yaml option_levels.stop_atr underlying move priced with the "
                           "entry implied volatility; targets = option_levels.targets_r x the premium risk ("
                           "target_atr when targets_r is unset); trailing = exits.trailing (lifecycle.manage_exits)")
        base["inputs"]["implied_vol"] = vol
    else:
        target, stop = flash_levels(norm["side"], entry, ctx, params)
        targets = [target]
        base.update(stop=stop, targets=targets,
                    trailing={"mode": "not_applicable", "trailing_stop": None,
                              "reason": "exits.trailing applies to option ideas only"},
                    method="equity.flash_levels: ideas.yaml equity.flash target_atr / min_target_pct / stop_atr"
                           + (" on the futures price with the underlying's daily ATR" if norm["kind"] == "FUTURE"
                              else ""))
    base["risk"] = risk_block(entry, base["stop"], targets, norm["quantity"], norm["lot_size"], risk_cfg,
                              risk_version, one_r, one_r_reason)
    base["risk_config_version"] = risk_version
    base["status"] = "AVAILABLE"
    return base


# ── data gathering through the Orchestrator's own Kite paths (no server imports) ─────────────────────────────

# T-905 / SSOT-02: the store key of an index from the one index-name home ("NIFTY 50" -> NIFTY_50, "NIFTY BANK" ->
# BANKNIFTY, the key the daily scan writes; the old NIFTY-only map read "NIFTY BANK" bars that nothing stores)
from shared.contracts.kite_names import index_daily_key  # noqa: E402


ENTRY_SPOTS_KEPT = 512   # a load bound: a day's legs never reach it


async def _spot_at_entry(service, token: int, opened: datetime, now: datetime) -> float | None:
    """The underlying's last closed 1-minute close at an entry. T-3024 (live 6 Nov: the Tracker's level rechecks of 8 legs,
    126-157 history reads an hour before the open, every one for the same closed minutes): a settled answer is kept for
    the IST day (shared.session.BAR_SETTLE_SECONDS; a later day reads again, Kite re-adjusts history on an ex-date), so
    the rechecks read nothing. A bar still inside the settle time, or no bar, is asked again as before."""
    memo = getattr(service, "_entry_spots", None)
    key = (token, opened, now.astimezone(IST).date())
    if memo is not None and key in memo:
        return memo[key]
    bars = await service._history(token, "1m", opened - timedelta(minutes=10), opened + timedelta(minutes=1))
    known = [b for b in bars if b.ts + timedelta(minutes=1) <= opened + timedelta(seconds=59)]
    spot = known[-1].close if known else None
    settled = (now - opened).total_seconds() >= 60 + shared.session.BAR_SETTLE_SECONDS
    if memo is not None and spot is not None and settled:
        if len(memo) >= ENTRY_SPOTS_KEPT:
            memo.clear()
        memo[key] = spot
    return spot


async def gather(service, req: dict, now: datetime | None = None) -> tuple[DailyContext | None, float | None,
                                                                             str | None, list[str]]:
    """Daily context before the entry session and the underlying spot at entry (else the current quote)."""
    from ideas.watch_market import related_instruments
    now = now or clk.now()
    notes: list[str] = []
    norm, _ = validate(req)
    underlying = norm["underlying"]
    if not underlying:
        return None, None, None, notes
    try:
        rows = await service.watch_market.catalogue()
    except Exception as exc:
        notes.append(f"instrument catalogue unavailable ({type(exc).__name__})")
        return None, None, None, notes
    found = related_instruments({"underlying": underlying, "exchange": "NFO"}, rows)
    row = next((r for r in found if r["symbol"] != "NIFTY 50" or underlying == "NIFTY"), None)
    if row is None:
        notes.append(f"no NSE instrument for underlying {underlying}")
        return None, None, None, notes
    symbol, token = row["symbol"], int(row["instrument_token"])
    key = index_daily_key(symbol) or symbol
    opened = norm["opened_at"] or now
    entry_day = opened.astimezone(IST).date()
    ctx = None
    try:
        target = service.last_completed_session(now)
        # T-564: every store call (SQLite) in a worker thread, never on the event loop
        last = await asyncio.to_thread(service.store.last_daily_session, key)
        if not last or last < target:
            start_day = last + timedelta(days=1) if last else target - timedelta(days=450)
            bars = await service._history(token, "day", shared.session.fetch_start(start_day),
                                          session_close_at(target))      # T-360: schedule-driven
            await asyncio.to_thread(service.store.upsert_daily_bars, key, [b for b in bars if b.session <= target])
        daily = await asyncio.to_thread(service.store.daily_bars, key)
        prior = [c for c in daily_contexts(symbol, daily) if c.session < entry_day]
        ctx = prior[-1] if prior else None
    except Exception as exc:
        notes.append(f"daily bars unavailable ({type(exc).__name__})")
    spot, source = None, None
    if norm["kind"] == "OPTION":
        if norm["opened_at"] is not None:
            try:
                spot = await _spot_at_entry(service, token, opened, now)
                if spot is not None:
                    source = "UNDERLYING_1M_CLOSE_AT_ENTRY"
            except Exception as exc:
                notes.append(f"underlying minute bars at entry unavailable ({type(exc).__name__})")
        if spot is None:
            try:
                quotes = await service.manager.fetch_zerodha_quotes([row["provider_symbol"]])
                quote = next((q for q in quotes if q.get("status") == "VALID"), None)
                if quote:
                    spot, source = float(quote["last_price"]), "CURRENT_QUOTE"
                    notes.append("spot at entry unknown; the current underlying quote was used for the entry "
                                 "implied volatility (levels are approximate if the underlying moved since entry)")
                else:
                    # Outside the session Kite's quote is not VALID (stale by design). A carried position still
                    # needs levels before the open: use the last traded price, labelled as such (user, 5 Oct).
                    last = next((q for q in quotes if isinstance(q.get("last_price"), (int, float))
                                 and q["last_price"] > 0), None)
                    if last:
                        spot, source = float(last["last_price"]), f"LAST_TRADED_{last.get('status') or 'UNKNOWN'}"
                        notes.append(f"market closed: the underlying's last traded price ({last.get('status')}) was used "
                                     "for the entry implied volatility; levels refresh from live quotes in session")
            except Exception as exc:
                notes.append(f"underlying quote unavailable ({type(exc).__name__})")
    return ctx, spot, source, notes


def approved_plan(store, position_id) -> dict | None:
    """AT-1 (T-1036, approve-to-track): the plan of the idea a position is ENTERED-linked to (the trader approved it and
    bought it). A tracked trade is watched on that plan's stop and targets; without it the Tracker recomputed generic
    rule levels from the fill, so one trade was alerted on two different stops (T-1005 / R-109). None when the position
    is not linked or the idea has no usable levels."""
    if not position_id or store is None:
        return None
    for link in store.links(states=("ENTERED",)):
        if str(link.get("position_id") or "") != str(position_id):
            continue
        idea = store.idea(link["idea_id"], events="none") or {}
        stop = _num(idea.get("stop"))
        targets = [t for t in (_num(x) for x in (idea.get("targets") or [])) if t is not None]
        if stop is None or stop <= 0 or not targets:
            return None
        plan = {"stop": stop, "targets": targets, "idea_id": link["idea_id"], "link_id": link["link_id"],
                "underlying_invalidation": _num(idea.get("underlying_invalidation"))}
        if link.get("link_basis") == "AUTO_ALERT":   # T-1338: linked automatically, never approved: said so
            plan["link_basis"] = "AUTO_ALERT"
        return plan
    return None


def apply_plan(out: dict, plan: dict, req: dict, *, params: dict | None = None,
               risk: tuple[dict, str | None] | None = None, now: datetime | None = None) -> dict:
    """AT-1: replace the rule levels with the approved plan's (risk and the option trailing step recomputed on them)."""
    norm, _ = validate(req)
    params = params or load_params()
    risk_cfg, risk_version = risk or risk_rules.load_config()
    entry = norm["entry"]
    if plan.get("link_basis") == "AUTO_ALERT":
        # T-1338: the user bought the exact contract of an alerted idea without approving it; the trade is tracked on
        # that idea's plan, labelled as an automatic link (never "approved")
        out.update(basis="ALERTED_IDEA_PLAN", method=f"plan of idea {plan['idea_id']} (linked automatically: you "
                   "bought its exact contract after the alert, not approved on the Desk; your own stop on the "
                   "position still wins in the Tracker)")
    else:
        out.update(basis="APPROVED_PLAN", method=f"approved plan of idea {plan['idea_id']} (the levels you approved; "
                   "your own stop on the position still wins in the Tracker)")
    out.update(stop=plan["stop"], targets=list(plan["targets"]), idea_id=plan["idea_id"], link_id=plan["link_id"])
    if plan.get("underlying_invalidation") is not None:
        out["underlying_invalidation"] = plan["underlying_invalidation"]
    if norm["kind"] == "OPTION" and entry:
        out["trailing"] = trailing_step(entry, plan["stop"], list(plan["targets"]), params, norm["trail_state"],
                                        now or clk.now())
    if entry:
        out["risk"] = risk_block(entry, plan["stop"], list(plan["targets"]), norm["quantity"], norm["lot_size"], risk_cfg,
                                 risk_version, None, None)
        out["risk_config_version"] = risk_version
        out["status"] = "AVAILABLE"
        out["reasons"] = []
    return out


SIGNAL_PLAN_RULE = ("the newest idea whose position is open (TRIGGERED / ACTIVE / T1 / T2 / T3) on this exact contract "
                    "and side; its stop as it stands now (trailed / moved to cost) and its targets")


async def latest_signal_plan(service, tradingsymbol: str, side: str) -> dict:
    """T-2792 (owner 5 Nov 2026 06:35: held trades follow the latest MarketMind signal levels): the latest ACTIVE signal
    plan for a contract, for the Tracker's plan recheck. ACTIVE = {status ACTIVE, idea_id, stop, targets, signal_at,
    levels_at}; NO_SIGNAL when no open idea is on this contract and side; UNAVAILABLE when the store cannot be read
    (the Tracker then keeps its levels). Read-only."""
    from ideas.ideas.picks import OPEN_STATUSES
    store = getattr(service, "store", None)
    base = {"tradingsymbol": str(tradingsymbol or "").upper(), "side": str(side or "").upper(), "rule": SIGNAL_PLAN_RULE,
            "as_of": clk.now().isoformat()}
    if store is None:
        return {**base, "status": "UNAVAILABLE", "reasons": ["the ideas store is not ready"]}
    try:
        plan = await asyncio.to_thread(store.latest_signal_plan, tradingsymbol, side, OPEN_STATUSES)
    except Exception as exc:  # noqa: BLE001 - unknown stays unknown: the Tracker keeps its levels
        log.warning("signal_plan_read_failed error=%s", type(exc).__name__)
        return {**base, "status": "UNAVAILABLE", "reasons": [f"ideas store read failed ({type(exc).__name__})"]}
    if plan is None:
        return {**base, "status": "NO_SIGNAL", "reasons": ["no open MarketMind signal on this contract and side"]}
    return {**base, "status": "ACTIVE", **plan}


async def levels_for(service, req: dict) -> dict:
    now = clk.now()
    if req.get("plan_check"):
        # T-1338: the Tracker's check whether a young leg on rule levels is linked to an idea now. No plan: a cheap
        # NO_PLAN answer (the rule levels are not recomputed); a plan: the full answer below
        import asyncio
        try:
            linked = await asyncio.to_thread(approved_plan, getattr(service, "store", None), req.get("position_id"))
        except Exception as exc:  # noqa: BLE001 - the Tracker keeps its levels
            log.warning("personal_levels_plan_check_failed error=%s", type(exc).__name__)
            linked = None
        if not linked:
            return {"status": "NO_PLAN", "basis": None, "reasons": ["this position is not linked to an idea"]}
    try:
        ctx, spot, source, notes = await gather(service, req, now)
    except Exception as exc:  # fail closed: UNAVAILABLE, never a guess
        log.warning("personal_levels_gather_failed error=%s", type(exc).__name__)
        ctx, spot, source, notes = None, None, None, [f"inputs unavailable ({type(exc).__name__})"]
    timeframe = None
    try:   # the personal setup timeframe from config/risk_budget.yaml (T-887: no 1R is read; none exists, T-882)
        from ideas import risk_budget_router
        cfg, _ = await risk_budget_router.current_budget(now)
        timeframe = (cfg.get("stop_check") or {}).get("personal_setup_timeframe")
    except Exception as exc:  # noqa: BLE001 - unknown stays unknown
        log.warning("personal_levels_timeframe_unavailable error=%s", type(exc).__name__)
    out = compute(req, ctx=ctx, spot=spot, spot_source=source, now=now, setup_timeframe=timeframe)
    out["notes"] = notes
    out.setdefault("basis", "RULE_LEVELS")
    try:   # AT-1: a trade the trader approved and entered is tracked on that approved plan
        import asyncio
        plan = await asyncio.to_thread(approved_plan, getattr(service, "store", None), req.get("position_id"))
    except Exception as exc:  # noqa: BLE001 - a lookup failure keeps the rule levels, stated
        log.warning("personal_levels_plan_lookup_failed error=%s", type(exc).__name__)
        plan = None
    if plan:
        apply_plan(out, plan, req, now=now)
    return out
