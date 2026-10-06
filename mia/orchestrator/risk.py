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
_SOFT_CODES = frozenset({"HIGH_VOLATILITY_CAUTION", "EXPIRY_DAY_CAUTION"})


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
        # Fail closed until the first successful sync_daily_state (review 5 Oct): no day state, no ALLOWED.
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
        survive restarts and count every tracked trade. None = the Tracker could not be read: entries block
        with DAILY_RISK_STATE_UNAVAILABLE until it can (fail closed, never assume a clean day)."""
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
        trading = cfg.get("trading", {})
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
        if ctx.minutes_to_close is None:
            issues.append("MARKET_SESSION_UNAVAILABLE")
            human.append("No active market session available for a new entry")

        if ctx.data_confidence == "LOW":
            issues.append("LOW_DATA_CONFIDENCE")
            human.append("Data confidence is LOW — insufficient signal quality for a trade")
        if not ctx.provider_agreement:
            issues.append("PROVIDER_DISAGREEMENT")
            human.append("Independent price providers disagree beyond configured threshold")
        if ctx.direction_strength == "WEAK":
            issues.append("WEAK_DIRECTION_SIGNAL")
            human.append("Directional signal strength is WEAK — no edge identified")
        if ctx.regime_confidence == "WEAK":
            issues.append("WEAK_REGIME_CONFIDENCE")
            human.append("Regime confidence is WEAK — market structure unclear")

        opening_minutes = session.get("opening_session_no_trade_minutes", 15)
        if ctx.is_opening_period:
            issues.append("OPENING_SESSION_NO_TRADE")
            human.append(
                f"Within the first {opening_minutes} minutes of the session — no entries allowed"
            )

        if ctx.minutes_to_close is not None:
            if ctx.minutes_to_close < 15:
                issues.append("LAST_15_MINUTES")
                human.append("Fewer than 15 minutes to market close — no new entries")
            elif ctx.minutes_to_close < 30:
                issues.append("TOO_CLOSE_TO_MARKET_CLOSE")
                human.append("Fewer than 30 minutes to market close — entry window closed")

        cutoff_str: str = entry.get("last_new_entry_time_ist", "14:45")
        now_ist = ctx.now.astimezone(_IST)
        try:
            ch, cm = map(int, cutoff_str.split(":"))
            cutoff_dt = now_ist.replace(hour=ch, minute=cm, second=0, microsecond=0)
            if now_ist > cutoff_dt:
                issues.append("PAST_ENTRY_CUTOFF")
                human.append(f"Current IST time is past the last entry cutoff of {cutoff_str}")
        except ValueError:
            pass

        if self._day_state_unavailable:
            issues.append("DAILY_RISK_STATE_UNAVAILABLE")
            human.append("Today's trade count, losses and cooldown could not be read from the Trade Tracker")

        max_trades: int = trading.get("max_trades_per_day", 2)
        if self._stats.trades_taken >= max_trades:
            issues.append("MAX_TRADES_PER_DAY_REACHED")
            human.append(
                f"Daily trade limit reached ({self._stats.trades_taken}/{max_trades})"
            )

        max_consec: int = trading.get("max_consecutive_losses", 2)
        if self._stats.consecutive_losses >= max_consec:
            issues.append("MAX_CONSECUTIVE_LOSSES_REACHED")
            human.append(
                f"Consecutive loss limit reached ({self._stats.consecutive_losses}) — session paused"
            )

        # T-152 (user, 5 Oct): the daily loss limit is in rupees. A config that still uses the old points key is
        # honoured only as a fallback; with neither key the engine fails closed rather than allowing unlimited loss.
        max_rupees = trading.get("max_daily_loss_rupees")
        max_points = trading.get("max_daily_loss_points")
        if max_rupees is not None:
            if self._stats.daily_loss_rupees >= float(max_rupees):
                issues.append("MAX_DAILY_LOSS_REACHED")
                human.append(f"Daily loss of Rs {self._stats.daily_loss_rupees:,.0f} reached the Rs {float(max_rupees):,.0f} limit — no further entries")
        elif max_points is not None:
            if self._stats.daily_loss_points >= float(max_points):
                issues.append("MAX_DAILY_LOSS_REACHED")
                human.append(f"Daily loss limit of {max_points} points reached — no further entries")
        else:
            issues.append("DAILY_LOSS_LIMIT_UNCONFIGURED")
            human.append("No daily loss limit is configured (risk.yaml trading.max_daily_loss_rupees)")

        cooldown: float = trading.get("cooldown_after_stop_minutes", 30.0)
        if self._stats.last_stop_at is not None:
            elapsed = (
                ctx.now - self._stats.last_stop_at.astimezone(timezone.utc)
            ).total_seconds() / 60.0
            if elapsed < cooldown:
                remaining = round(cooldown - elapsed, 1)
                issues.append("COOLDOWN_ACTIVE")
                human.append(
                    f"Cooldown after stop-loss: {remaining} minutes remaining"
                )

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

        if ctx.regime in ("RANGE_BOUND", "UNCERTAIN", "LOW_VOLATILITY"):
            issues.append("UNFAVORABLE_REGIME")
            human.append(f"Regime '{ctx.regime}' does not support directional option buying")

        if ctx.regime == "HIGH_VOLATILITY":
            issues.append("HIGH_VOLATILITY_CAUTION")
            human.append("High-volatility regime — premium is elevated; size and stops with care")

        if ctx.is_expiry_day:
            avoid_until_str: str = session.get("avoid_expiry_day_until_ist", "11:00")
            try:
                eh, em = map(int, avoid_until_str.split(":"))
                avoid_until = now_ist.replace(hour=eh, minute=em, second=0, microsecond=0)
                if now_ist < avoid_until:
                    issues.append("EXPIRY_DAY_EARLY_BLOCK")
                    human.append(
                        f"Expiry day: entries blocked before {avoid_until_str} IST"
                    )
                else:
                    issues.append("EXPIRY_DAY_CAUTION")
                    human.append("Expiry day — gamma risk is elevated; use reduced size")
            except ValueError:
                issues.append("EXPIRY_DAY_CAUTION")
                human.append("Expiry day — proceed with elevated caution")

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
        """T-220: reward:risk, one-trade rupee risk and daily loss remaining for an index option entry.

        Limits come from risk.yaml (entry.min_risk_reward, trading.max_risk_per_trade_rupees,
        trading.max_daily_loss_rupees, and idea_gate.lots: the lots every rupee check assumes, shared with the
        idea risk gate); the lot size comes from today's Kite contract facts (position_quantity). Every missing or
        invalid input is a named block: these checks fail or are unavailable, they never pass by default."""
        trading = self._config.get("trading") or {}
        entry = self._config.get("entry") or {}
        gate = self._config.get("idea_gate") or {}
        out: list[tuple[str, str]] = []

        def number(value):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return None
            return float(value) if value > 0 else None

        min_rr = number(entry.get("min_risk_reward"))
        max_trade = number(trading.get("max_risk_per_trade_rupees"))
        max_day = number(trading.get("max_daily_loss_rupees"))
        lots = gate.get("lots")
        if min_rr is None:
            out.append(("RISK_REWARD_LIMIT_UNCONFIGURED",
                        "No minimum reward:risk is configured (risk.yaml entry.min_risk_reward)"))
        if max_trade is None:
            out.append(("RISK_PER_TRADE_LIMIT_UNCONFIGURED",
                        "No per-trade rupee limit is configured (risk.yaml trading.max_risk_per_trade_rupees)"))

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

        quantity = None
        if isinstance(lots, bool) or not isinstance(lots, int) or lots <= 0:
            out.append(("RISK_LOTS_UNCONFIGURED",
                        "No lot count is configured for rupee risk checks (risk.yaml idea_gate.lots)"))
        else:
            quantity, reason = self.position_quantity(ctx.instrument, lots, now=ctx.now)
            if quantity is None:
                out.append((f"LOT_SIZE_UNVERIFIED_{reason}",
                            f"Kite lot size for {ctx.instrument} unavailable ({reason}); rupee risk is unknown"))

        if levels_ok and min_rr is not None:
            from orchestrator import reward_risk   # T-349: same basis logic as the idea gate (entry.rr_basis)
            m = reward_risk.measure(premium, stop, [target, number(ctx.option_target_2), number(ctx.option_target_3)],
                                    reward_risk.basis_of(entry), min_rr)
            if m["status"] != "OK":
                out.append(("RISK_REWARD_UNAVAILABLE", f"Reward:risk cannot be measured: {m['reason']}"))
            elif m["value"] < min_rr:
                out.append(("RISK_REWARD_BELOW_MIN",
                            f"Reward:risk {m['value']:.2f} to {m['used']} is below the minimum {min_rr:g}{m['note']}"))

        planned = (premium - stop) * quantity if levels_ok and quantity is not None else None
        if planned is not None and max_trade is not None and planned > max_trade:
            out.append(("RISK_PER_TRADE_EXCEEDED",
                        f"Rs {planned:,.0f} at risk for {lots} lot(s) exceeds the Rs {max_trade:,.0f} per-trade limit"))

        if max_day is None:
            out.append(("DAILY_LOSS_REMAINING_UNAVAILABLE",
                        "No rupee daily loss limit is configured (risk.yaml trading.max_daily_loss_rupees)"))
        elif self._day_state_unavailable or not self._daily_rupees_reported:
            out.append(("DAILY_LOSS_REMAINING_UNAVAILABLE",
                        "Today's realised rupee loss is unknown; the daily loss remaining cannot be checked"))
        elif planned is not None:
            remaining = max_day - self._stats.daily_loss_rupees
            if planned > remaining:
                out.append(("DAILY_LOSS_REMAINING_EXCEEDED",
                            f"Rs {planned:,.0f} at risk exceeds the Rs {max(remaining, 0.0):,.0f} left of the "
                            f"Rs {max_day:,.0f} daily loss limit"))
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
        limits = [cfg.get(name) for name in ('max_risk_per_trade_rupees', 'max_daily_loss_rupees', 'min_risk_reward')]
        if not all(finite(value) for value in limits):
            blocks.append('STOCK_CASH_RISK_LIMITS_UNCONFIGURED')
        elif valid_levels and 'STOCK_QUANTITY_INVALID' not in blocks:
            planned_risk = (ctx.premium - evidence.option_stop) * evidence.lot_size * evidence.lots
            if planned_risk > limits[0]:
                blocks.append('STOCK_MAX_CASH_RISK_EXCEEDED')
            if (evidence.target_1 - ctx.premium)/(ctx.premium - evidence.option_stop) < limits[2]:
                blocks.append('STOCK_RISK_REWARD_INSUFFICIENT')
            if not finite(evidence.daily_loss_rupees, False):
                blocks.append('STOCK_DAILY_LOSS_UNKNOWN')
            elif evidence.daily_loss_rupees + planned_risk > limits[1]:
                blocks.append('STOCK_DAILY_CASH_RISK_EXCEEDED')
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

    def risk_today(self) -> dict[str, Any]:
        """Read-only snapshot for the page's top-bar meter: what the risk gate already holds, no new decision.
        `available` is False until the Trade Tracker's day state was read (never shows a clean day as fact)."""
        stats = self.daily_stats()
        trading = self._config.get("trading") or {}
        def limit(key):
            value = trading.get(key)
            return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None
        max_loss, max_trades = limit("max_daily_loss_rupees"), limit("max_trades_per_day")
        available = not self._day_state_unavailable
        used = float(stats.daily_loss_rupees) if available and self._daily_rupees_reported else None
        trades = int(stats.trades_taken) if available else None
        pct = lambda a, b: round(100.0 * a / b, 1) if a is not None and b else None
        return {
            "available": available,
            "date": stats.date,
            "daily_loss_rupees": used,
            "daily_loss_limit_rupees": max_loss,
            "daily_loss_pct": pct(used, max_loss),
            "trades_taken": trades,
            "max_trades_per_day": int(max_trades) if max_trades is not None else None,
        }
