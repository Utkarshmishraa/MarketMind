from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from orchestrator.contracts import RiskDecision
from orchestrator.instruments import ContractFactsStore, get_contract_facts

try:
    import yaml
    _YAML = True
except ImportError:
    _YAML = False

_RISK_CONFIG = Path(__file__).resolve().parent.parent / "config" / "risk.yaml"
_IST = timezone(timedelta(hours=5, minutes=30))
_SOFT_CODES = frozenset({"EXPIRY_DAY_CAUTION"})


@dataclass(frozen=True)
class StockRiskEvidence:
    underlying: str
    membership_version: str
    membership_fresh: bool
    contract_identity_verified: bool
    option_mode: str
    expiry: datetime
    exit_before: datetime
    lot_size: int
    lots: int
    option_stop: float
    target_1: float
    daily_loss_rupees: float
    derivatives_ban_status: str
    event_risk_status: str


@dataclass(frozen=True)
class RiskContext:
    instrument: str
    direction: str
    regime: str
    regime_confidence: str
    direction_strength: str
    data_confidence: str
    provider_agreement: bool
    bid_ask_spread_pct: float | None
    option_volume: int | None
    option_oi: int | None
    premium: float | None
    entry_trigger_level: float | None
    current_price: float
    vwap: float | None
    atr: float | None
    is_opening_period: bool
    is_expiry_day: bool
    minutes_to_close: float | None
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    stock_evidence: StockRiskEvidence | None = None
    # T-220: the selected contract's planned option stop and first target (premium levels). The index (NIFTY)
    # path checks reward:risk, one-trade rupee risk and the daily loss remaining from these, the premium and the
    # Kite lot size. None (no plan) blocks with a named reason; levels are never inferred here.
    option_stop: float | None = None
    option_target_1: float | None = None
    option_target_2: float | None = None   # T-349: optional; with rr_basis t2 a missing T2 falls back to T1
    option_target_3: float | None = None
    # T-409 / U2: AGREE / DISAGREE / SINGLE_SOURCE / NONE (engine.provider_source_state). None = legacy callers, where
    # provider_agreement False still means PROVIDER_DISAGREEMENT. With a source state, PROVIDER_DISAGREEMENT is raised
    # only for a real disagreement between two independent sources; one source (Kite) is not a block by itself.
    source_state: str | None = None


@dataclass
class DailyStats:
    date: str
    trades_taken: int = 0
    consecutive_losses: int = 0
    daily_loss_points: float = 0.0
    daily_loss_rupees: float = 0.0
    last_stop_at: datetime | None = None
    last_trade_at: datetime | None = None


@dataclass(frozen=True)
class RiskResult:
    decision: RiskDecision
    blocks: list[str]
    reasons: list[str]
    warnings: list[str]


class RiskEngine:
    def __init__(self, config_path: Path = _RISK_CONFIG, contract_facts: ContractFactsStore | None = None) -> None:
        self._config = self._load_config(config_path)
        self._stats = DailyStats(date=self._today())
        # Until the first successful sync_daily_state the ADVISORY meter reads unavailable (T-362: not a gate).
        self._day_state_unavailable = True
        # T-220: True only when the Tracker's day state carried daily_loss_rupees; otherwise the daily loss
        # remaining for a new index entry is unknown (fail closed, never assume Rs 0).
        self._daily_rupees_reported = False
        # T-189: lot sizes for sizing come only from Kite contract facts (never config/instruments.yaml).
        self._facts = contract_facts if contract_facts is not None else get_contract_facts()

    def position_quantity(self, underlying: str, lots: int, *,
                          now: datetime | None = None) -> tuple[int | None, str | None]:
        """Units for `lots` lots using the fresh Kite lot size, or (None, fail-closed reason code):
        QUANTITY_INVALID, CONTRACT_FACTS_MISSING / _STALE / _EARLY, LOT_SIZE_AMBIGUOUS."""
        if isinstance(lots, bool) or not isinstance(lots, int) or lots <= 0:
            return None, "QUANTITY_INVALID"
        lot, reason = self._facts.lot_size(underlying, now=now)
        if lot is None:
            return None, reason
        return lot * lots, None

    def sync_daily_state(self, state: dict[str, Any] | None) -> None:
        """Replace today's counters with the Trade Tracker's account-wide day state (T-020 part 2), so limits
        survive restarts and count every tracked trade. None = the Tracker could not be read: the display meter then
        reads unavailable (never a clean day). T-362 / D-006: these counters feed only the ADVISORY risk_today meter;
        no entry is blocked on them."""
        self._reset_if_new_day()
        # Codex re-review of T-020: anything but a JSON object (list, string, number) is unavailable, not a crash.
        if not isinstance(state, dict) or state.get("trade_date") != self._stats.date:
            self._day_state_unavailable = True
            self._daily_rupees_reported = False
            return
        def stamp(value):
            return datetime.fromisoformat(value) if value else None
        def count(value):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("count must be a non-negative integer")
            return value
        try:
            trades, losses = count(state["trades_taken"]), count(state["consecutive_losses"])
            loss = state["daily_loss_premium_points"]
            rupees = state.get("daily_loss_rupees", 0.0)
            for value in (loss, rupees):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                    raise ValueError("daily loss must be a finite non-negative number")
            last_stop, last_trade = stamp(state.get("last_stop_at")), stamp(state.get("last_trade_at"))
            if any(t is not None and t.tzinfo is None for t in (last_stop, last_trade)):
                raise ValueError("timestamps need a timezone")
        except (KeyError, TypeError, ValueError):
            self._day_state_unavailable = True
            self._daily_rupees_reported = False
            return
        self._stats.trades_taken, self._stats.consecutive_losses = trades, losses
        # Option premium points (the Tracker records premiums); the configured limit's unit is pending (T-152).
        self._stats.daily_loss_points = float(loss)
        self._stats.daily_loss_rupees = float(rupees)
        self._stats.last_stop_at, self._stats.last_trade_at = last_stop, last_trade
        self._daily_rupees_reported = "daily_loss_rupees" in state
        self._day_state_unavailable = False

    def _load_config(self, path: Path) -> dict[str, Any]:
        if path.exists() and _YAML:
            with path.open() as fh:
                return yaml.safe_load(fh) or {}
        return {}

    def _today(self) -> str:
        return datetime.now(_IST).strftime("%Y-%m-%d")

    def _reset_if_new_day(self) -> None:
        today = self._today()
        if self._stats.date != today:
            self._stats = DailyStats(date=today)

    def evaluate(self, ctx: RiskContext) -> RiskResult:
        self._reset_if_new_day()
        cfg = self._config
        entry = cfg.get("entry", {})
        option = cfg.get("option_quality", {})
        session = cfg.get("session_rules", {})

        issues: list[str] = []
        human: list[str] = []

        if ctx.instrument != 'NIFTY':
            stock_blocks = self._stock_blocks(ctx)
            issues.extend(stock_blocks)
            human.extend(f'Stock-specific hard gate: {code}' for code in stock_blocks)
        else:
            for code, message in self._index_plan_blocks(ctx):
                issues.append(code)
                human.append(message)

        # Missing mandatory contract evidence is a block, never an exemption.
        required = (
            ("OPTION_PREMIUM_UNAVAILABLE", ctx.premium, True),
            ("OPTION_SPREAD_UNAVAILABLE", ctx.bid_ask_spread_pct, False),
            ("OPTION_VOLUME_UNAVAILABLE", ctx.option_volume, False),
            ("OPTION_OI_UNAVAILABLE", ctx.option_oi, False),
            ("ENTRY_TRIGGER_UNAVAILABLE", ctx.entry_trigger_level, True),
        )
        for code, value, positive in required:
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or (value <= 0 if positive else value < 0)):
                issues.append(code)
                human.append(f"Mandatory entry evidence missing or invalid: {code}")
        # T375-F2: NaN (or a non-number) is an unknown clock, not "far from the close": NaN < 15 is False, so it must be
        # caught here or the close-time rules below would be skipped.
        minutes_to_close = ctx.minutes_to_close
        if (isinstance(minutes_to_close, bool) or not isinstance(minutes_to_close, (int, float))
                or math.isnan(minutes_to_close)):
            minutes_to_close = None
        if minutes_to_close is None:
            issues.append("MARKET_SESSION_UNAVAILABLE")
            human.append("No active market session available for a new entry")

        if ctx.data_confidence == "LOW":
            issues.append("LOW_DATA_CONFIDENCE")
            human.append("Data confidence is LOW — insufficient signal quality for a trade")
        if ctx.source_state == "DISAGREE" or (ctx.source_state is None and not ctx.provider_agreement):
            issues.append("PROVIDER_DISAGREEMENT")
            human.append("Independent price providers disagree beyond configured threshold")
        elif ctx.source_state == "NONE":
            issues.append("NO_FRESH_LIVE_SOURCE")
            human.append("No fresh live price source")
        if ctx.direction_strength == "WEAK":
            issues.append("WEAK_DIRECTION_SIGNAL")
            human.append("Directional signal strength is WEAK — no edge identified")
        # T-905 / D-19: no '15' fallback. T-928: the block follows the OPENING phase of orchestrator/session.py, whose length
        # is risk.yaml session_rules.opening_phase_minutes, a house CONVENTION (no primary source; kept unchanged until the
        # owner decides from docs/reviews/2026-10/t928-opening-block.md). opening_session_no_trade_minutes (null since
        # T-874) is a different, removed setting and is not read here.
        opening_minutes = session.get("opening_phase_minutes")
        if ctx.is_opening_period:
            issues.append("OPENING_SESSION_NO_TRADE")
            window = (f"the opening phase ({opening_minutes} minutes after the open; house CONVENTION, "
                      f"risk.yaml session_rules.opening_phase_minutes)" if opening_minutes is not None
                      else "the opening phase")
            human.append(f"Within {window} — no entries allowed")

        if minutes_to_close is not None:
            if minutes_to_close < 15:
                issues.append("LAST_15_MINUTES")
                human.append("Fewer than 15 minutes to market close — no new entries")
            elif minutes_to_close < 30:
                issues.append("TOO_CLOSE_TO_MARKET_CLOSE")
                human.append("Fewer than 30 minutes to market close — entry window closed")

        # T-905 / SSOT-01: the cut-off is 'HH:MM' or a session-schedule anchor ('INDEX.close', T-873 / T-874), resolved
        # for the evaluation day by market_schedule.resolve_time (as ideas/risk_gate.py does). It was split on ':' with
        # a '14:45' default and `except ValueError: pass`, so the anchor never parsed and PAST_ENTRY_CUTOFF never fired.
        # A missing, unparseable or unresolvable value now FAILS CLOSED with a named block.
        cutoff_spec = entry.get("last_new_entry_time_ist")
        now_ist = ctx.now.astimezone(_IST)
        cutoff, cutoff_error = None, "not configured"
        if cutoff_spec:
            import market_schedule
            try:
                cutoff = market_schedule.resolve_time(cutoff_spec, now_ist.date())
                cutoff_error = "the session schedule has no such boundary for this day"
            except Exception as exc:  # noqa: BLE001 - any unreadable value blocks below (fail closed), never passes
                cutoff_error = f"unreadable ({type(exc).__name__})"
        if cutoff is None:
            issues.append("ENTRY_CUTOFF_UNAVAILABLE")
            human.append(f"Last new entry time (risk.yaml entry.last_new_entry_time_ist = {cutoff_spec!r}) is "
                         f"{cutoff_error}: no new entries")
        elif now_ist.time().replace(tzinfo=None) >= cutoff:
            # T-874: the cut-off is the end of continuous trading; the session is [open, close), so AT the boundary is out
            issues.append("PAST_ENTRY_CUTOFF")
            human.append(f"Current IST time {now_ist:%H:%M} is at or past the last entry cut-off of {cutoff:%H:%M} "
                         f"({cutoff_spec})")

        # T-362 / D-006 (user, 6 Oct 2026): personal limits are not gates. The former MAX_TRADES_PER_DAY_REACHED,
        # MAX_CONSECUTIVE_LOSSES_REACHED, MAX_DAILY_LOSS_REACHED, DAILY_LOSS_LIMIT_UNCONFIGURED, COOLDOWN_ACTIVE and
        # DAILY_RISK_STATE_UNAVAILABLE blocks are removed as CODE (not only their risk.yaml keys), so no built-in
        # default (2 trades, 2 losses, 30 min) can come back. The Tracker day state is still read for the display
        # meter (risk_today), labelled ADVISORY.

        if ctx.bid_ask_spread_pct is not None:
            max_spread: float = option.get("max_bid_ask_spread_percent", 2.0)
            if ctx.bid_ask_spread_pct > max_spread:
                issues.append("EXCESSIVE_BID_ASK_SPREAD")
                human.append(
                    f"Bid-ask spread {ctx.bid_ask_spread_pct:.2f}% exceeds max {max_spread}%"
                )

        if ctx.option_volume is not None:
            min_vol: int = option.get("min_option_volume", 100)
            if ctx.option_volume < min_vol:
                issues.append("INSUFFICIENT_OPTION_VOLUME")
                human.append(
                    f"Option volume {ctx.option_volume} below minimum {min_vol}"
                )

        if ctx.option_oi is not None:
            min_oi: int = option.get("min_option_oi", 500)
            if ctx.option_oi < min_oi:
                issues.append("INSUFFICIENT_OPTION_OI")
                human.append(
                    f"Option open interest {ctx.option_oi} below minimum {min_oi}"
                )

        if ctx.is_expiry_day:
            # T-362 / D-007: the expiry-morning block (session_rules.avoid_expiry_day_until_ist) was read only here, on a
            # path that can never alert (L-001); the key is removed and the block with it. A soft caution remains.
            issues.append("EXPIRY_DAY_CAUTION")
            human.append("Expiry day — gamma risk is elevated; use reduced size")

        hard_blocks = [c for c in issues if c not in _SOFT_CODES]
        soft_warnings = [c for c in issues if c in _SOFT_CODES]
        warn_messages = [
            msg for code, msg in zip(issues, human) if code in _SOFT_CODES
        ]
        block_messages = [
            msg for code, msg in zip(issues, human) if code not in _SOFT_CODES
        ]

        if not hard_blocks and not soft_warnings:
            decision = RiskDecision.ALLOWED
        elif not hard_blocks:
            decision = RiskDecision.WAIT
        else:
            decision = RiskDecision.BLOCKED

        return RiskResult(
            decision=decision,
            blocks=hard_blocks,
            reasons=block_messages,
            warnings=warn_messages,
        )

    def _index_plan_blocks(self, ctx: RiskContext) -> list[tuple[str, str]]:
        """T-220: the index option plan must exist and be coherent: option stop, first target, stop < premium < target
        and reward:risk (entry.min_risk_reward, basis entry.rr_basis). Every missing or invalid input is a named block.
        T-362 / D-006: the rupee per-trade and daily-loss-remaining checks are removed (personal limits are not gates).
        L-001 / D-007: the pipeline never supplies an option plan, so OPTION_STOP_UNAVAILABLE always fires and this
        path cannot reach ALLOWED (documented in docs/designs/T-362.md)."""
        entry = self._config.get("entry") or {}
        out: list[tuple[str, str]] = []

        def number(value):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return None
            return float(value) if value > 0 else None

        min_rr = number(entry.get("min_risk_reward"))
        if min_rr is None:
            out.append(("RISK_REWARD_LIMIT_UNCONFIGURED",
                        "No minimum reward:risk is configured (risk.yaml entry.min_risk_reward)"))
        # A missing/invalid premium is already OPTION_PREMIUM_UNAVAILABLE in evaluate().
        premium = number(ctx.premium)
        stop = number(ctx.option_stop)
        target = number(ctx.option_target_1)
        if stop is None:
            out.append(("OPTION_STOP_UNAVAILABLE", "No option stop premium for the selected contract"))
        if target is None:
            out.append(("OPTION_TARGET_UNAVAILABLE", "No first option target premium for the selected contract"))
        levels_ok = premium is not None and stop is not None and target is not None
        if levels_ok and not stop < premium < target:
            out.append(("OPTION_LEVELS_INVALID", "A bought option needs stop < entry premium < first target"))
            levels_ok = False
        if levels_ok and min_rr is not None:
            from orchestrator import reward_risk   # T-349: same basis logic as the idea gate (entry.rr_basis)
            m = reward_risk.measure(premium, stop, [target, number(ctx.option_target_2), number(ctx.option_target_3)],
                                    reward_risk.basis_of(entry), min_rr)
            if m["status"] != "OK":
                out.append(("RISK_REWARD_UNAVAILABLE", f"Reward:risk cannot be measured: {m['reason']}"))
            elif m["value"] < min_rr:
                out.append(("RISK_REWARD_BELOW_MIN",
                            f"Reward:risk {m['value']:.2f} to {m['used']} is below the minimum {min_rr:g}{m['note']}"))
        return out

    def _stock_blocks(self, ctx: RiskContext) -> list[str]:
        cfg = self._config.get('stock_options', {})
        blocks = []
        if cfg.get('calibrated') is not True or not cfg.get('validation_report_id'):
            blocks.append('STOCK_STRATEGY_UNVALIDATED')
        evidence = ctx.stock_evidence
        if evidence is None:
            return blocks + ['STOCK_RISK_EVIDENCE_MISSING']
        if evidence.underlying != ctx.instrument:
            blocks.append('STOCK_UNDERLYING_MISMATCH')
        if not evidence.membership_version or evidence.membership_fresh is not True:
            blocks.append('STOCK_MEMBERSHIP_UNVERIFIED')
        if evidence.contract_identity_verified is not True or evidence.option_mode != 'LIVE':
            blocks.append('STOCK_CONTRACT_UNVERIFIED')
        if evidence.derivatives_ban_status != 'CLEAR':
            blocks.append('STOCK_DERIVATIVES_BAN_UNKNOWN_OR_ACTIVE')
        if evidence.event_risk_status != 'CLEAR':
            blocks.append('STOCK_EVENT_RISK_UNKNOWN_OR_ACTIVE')
        timestamps = (evidence.expiry, evidence.exit_before, ctx.now)
        if any(not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None for t in timestamps):
            blocks.append('STOCK_EXPIRY_POLICY_INVALID')
        elif not ctx.now < evidence.exit_before < evidence.expiry:
            blocks.append('STOCK_EXPIRY_EXIT_CUTOFF')
        def finite(value, positive=True):
            return (not isinstance(value, bool) and isinstance(value, (int, float))
                and math.isfinite(value) and (value > 0 if positive else value >= 0))
        if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0
                for value in (evidence.lot_size, evidence.lots)):
            blocks.append('STOCK_QUANTITY_INVALID')
        else:
            # T-189: the evidence lot must be today's Kite lot; missing/stale/early facts block (fail closed).
            kite_lot, reason = self._facts.lot_size(evidence.underlying, now=ctx.now)
            if kite_lot is None:
                blocks.append(f'STOCK_LOT_SIZE_UNVERIFIED_{reason}')
            elif evidence.lot_size != kite_lot:
                blocks.append('STOCK_LOT_SIZE_MISMATCH_KITE')
        levels = (evidence.option_stop, ctx.premium, evidence.target_1)
        valid_levels = all(finite(value) for value in levels) and levels[0] < levels[1] < levels[2]
        if not valid_levels:
            blocks.append('STOCK_PREMIUM_LEVELS_INVALID')
        # T-362 / D-006: no rupee per-trade or daily cash limit here (personal limits are not gates).
        min_rr = cfg.get('min_risk_reward')
        if not finite(min_rr):
            blocks.append('STOCK_RISK_REWARD_UNCONFIGURED')
        elif valid_levels and (evidence.target_1 - ctx.premium)/(ctx.premium - evidence.option_stop) < min_rr:
            blocks.append('STOCK_RISK_REWARD_INSUFFICIENT')
        return blocks

    def record_trade_entry(self, direction: str) -> None:
        self._reset_if_new_day()
        self._stats.trades_taken += 1
        self._stats.last_trade_at = datetime.now(timezone.utc)

    def record_trade_exit(self, pnl_points: float) -> None:
        if pnl_points < 0:
            self._stats.consecutive_losses += 1
            self._stats.daily_loss_points += abs(pnl_points)
            self._stats.last_stop_at = datetime.now(timezone.utc)
        else:
            self._stats.consecutive_losses = 0

    def daily_stats(self) -> DailyStats:
        self._reset_if_new_day()
        return self._stats

    def risk_today(self, daily_budget_rupees: float | None = None) -> dict[str, Any]:
        """Read-only snapshot for the page's top-bar meter (no decision). T-400: there is no rupee ceiling; the meter's
        scale is the computed daily budget (daily R x 1R from Kite start-of-day cash) when the caller passes it, else
        null (the status strip reads GET /api/orchestrator/risk-day). The trades guardrail is ADVISORY (D-006).
        `available` is False until the Trade Tracker's day state was read (never shows a clean day as fact)."""
        stats = self.daily_stats()
        from orchestrator import guardrails
        guard = guardrails.load()
        on = guard.get("enabled") is True
        def limit(key):
            value = guard.get(key) if on else None
            return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None
        max_trades = limit("trades_per_day")
        budget = daily_budget_rupees if isinstance(daily_budget_rupees, (int, float)) and not isinstance(
            daily_budget_rupees, bool) and daily_budget_rupees > 0 else None
        available = not self._day_state_unavailable
        used = float(stats.daily_loss_rupees) if available and self._daily_rupees_reported else None
        trades = int(stats.trades_taken) if available else None
        pct = lambda a, b: round(100.0 * a / b, 1) if a is not None and b else None
        return {
            "available": available,
            "date": stats.date,
            "daily_loss_rupees": used,
            "daily_budget_rupees": budget,
            "daily_loss_pct": pct(used, budget),
            "trades_taken": trades,
            "max_trades_per_day": int(max_trades) if max_trades is not None else None,
            "enforcement": "ADVISORY",
            "guardrails_enabled": on,
        }
