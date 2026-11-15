"""T-181 idea risk gate; T-362 (audit 6 Oct 2026, decision D-006): ALERT-QUALITY checks only, failing closed.

Pure functions: every entry-type idea event is checked against `config/risk.yaml`. Each check reads its limit
from config; a missing limit, level or input makes that check UNAVAILABLE, never PASS. Exit and update events
get verdict N/A. Decision support only: nothing here sizes, places or routes an order.

D-006 (user, 6 Oct): the system creates alerts and tracks the user's trades; how many trades the user takes does not
matter to it. The personal limits (per-trade rupees, daily loss, trades per day, cooldown after a stop) are therefore
NOT gate checks any more: their names are in REMOVED_CHECKS and are skipped even if an old risk.yaml still lists them.
They live on only as OPTIONAL ADVISORY personal guardrails (config/guardrails.yaml, ideas/guardrails.py),
which warn and never block. T-400 (8 Oct 2026): the per-trade and daily rupee helpers are deleted with the old test
values; the per-trade figure is the computed 1R and the daily one the computed daily budget (ideas/risk_budget.py,
shared/contracts/daily_budget.py). Their names stay in REMOVED_CHECKS so an old config cannot revive them. What stays here: fresh live quote, liquidity/spread, live price vs the card (stop already
breached, T2 already reached, entry drift, premium chase), ban list, market session, last entry and opening window
judged at the APPROVAL time (`context["now"]`, I-004), contract expiry sanity, reward:risk (display).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from config_cache import load_yaml, parse_yaml
from ideas import reward_risk
from shared.contracts.money import rupees
from shared.contracts.ideas_params import QuoteAgeNotConfigured, quote_max_age_seconds
from shared.session import IST
from ideas import clock as clk

LABELS = {"risk_reward": "Reward : risk", "last_entry_time": "Last entry time",
          "opening_window": "Opening window", "market_session": "Market session", "expiry": "Contract expiry",
          "bid_ask_spread": "Bid-ask spread", "option_volume": "Option volume", "option_oi": "Open interest",
          "premium_chase": "Premium chase", "quote_vs_levels": "Live price vs card",
          "historical_expectancy": "Backtest expectancy", "fo_ban": "F&O ban list"}
QUOTE_REASON = "needs a live quote at approval"
# D-006: personal limits are not gates. Listed names are skipped by evaluate() (a stale config cannot revive them).
# T-874 (owner 16 Oct: no personal rules): opening_window (the owner's "no entries in the first 15 minutes") is retired.
REMOVED_CHECKS = frozenset({"per_trade_risk", "daily_loss_remaining", "trades_per_day", "cooldown_after_stop",
                            "opening_window"})
# A FAIL of these can never be approved, with or without an override reason (exchange rule / the card is void).
DEFAULT_NON_OVERRIDABLE = ("fo_ban", "quote_vs_levels", "expiry", "market_session")
IDEAS_CONFIG = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"
# T-2144: the one path of risk.yaml (the idea gate, picks and the NIFTY RiskEngine all read it from here).
RISK_CONFIG = Path(__file__).resolve().parents[2] / "config" / "risk.yaml"


@dataclass
class DailyStats:
    date: str
    trades_taken: int = 0
    consecutive_losses: int = 0
    daily_loss_points: float = 0.0
    daily_loss_rupees: float = 0.0
    last_stop_at: datetime | None = None
    last_trade_at: datetime | None = None


class DayRiskMeter:
    """The ADVISORY day meter of GET /api/ideas/status `risk_today` (T-340 polish; T-2144 moved it here from
    the old NIFTY RiskEngine). It holds the Trade Tracker's account-wide day state and never blocks an entry
    (T-362 / D-006: personal limits are advisory)."""

    def __init__(self) -> None:
        self._stats = DailyStats(date=self._today())
        # Until the first successful sync_daily_state the meter reads unavailable (T-362: not a gate).
        self._day_state_unavailable = True
        # T-220: True only when the Tracker's day state carried daily_loss_rupees; otherwise the loss is unknown.
        self._daily_rupees_reported = False

    @staticmethod
    def _today() -> str:
        return clk.now(IST).strftime("%Y-%m-%d")

    def _reset_if_new_day(self) -> None:
        today = self._today()
        if self._stats.date != today:
            self._stats = DailyStats(date=today)

    def sync_daily_state(self, state: dict[str, Any] | None) -> None:
        """Replace today's counters with the Trade Tracker's account-wide day state (T-020 part 2). None = the Tracker
        could not be read: the meter then reads unavailable (never a clean day)."""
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
        self._stats.daily_loss_points = float(loss)   # option premium points (the Tracker records premiums)
        self._stats.daily_loss_rupees = float(rupees)
        self._stats.last_stop_at, self._stats.last_trade_at = last_stop, last_trade
        self._daily_rupees_reported = "daily_loss_rupees" in state
        self._day_state_unavailable = False

    def daily_stats(self) -> DailyStats:
        self._reset_if_new_day()
        return self._stats

    def risk_today(self, daily_budget_rupees: float | None = None) -> dict[str, Any]:
        """Read-only snapshot for the top-bar meter (no decision). T-400: there is no rupee ceiling; the meter's scale
        is the computed daily budget when the caller passes it, else null (the status strip reads GET
        /api/ideas/risk-day). The trades guardrail is ADVISORY (D-006). `available` is False until the Trade
        Tracker's day state was read (never shows a clean day as fact)."""
        stats = self.daily_stats()
        from ideas import guardrails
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




def load_config(path: Path | None = None) -> tuple[dict, str | None]:
    """risk.yaml and a short content hash; ({}, None) when unreadable (every check then reports UNAVAILABLE)."""
    try:
        source = Path(path or RISK_CONFIG)
        raw = source.read_bytes()
        data = parse_yaml(raw, str(source)) or {}   # T-1515 / T-1509: parsed once per file content, a copy per call
        return (data if isinstance(data, dict) else {}), sha256(raw).hexdigest()[:12]
    except (OSError, yaml.YAMLError):
        return {}, None


def approval_quote_config(path: Path | None = None) -> dict:
    """ideas.yaml `approval_quote` (T-362): how the live quote fetched at approval is compared with the card.
    {} when unreadable: the comparison then reports UNAVAILABLE (fail closed), never PASS."""
    try:
        data = load_yaml(path or IDEAS_CONFIG) or {}
        block = data.get("approval_quote") if isinstance(data, dict) else None
        return block if isinstance(block, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def _num(value) -> float | None:
    """A finite number or None (NaN/inf/bool/str are not numbers: I-006)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        return None
    return float(value)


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
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    idea = idea or {}
    targets = detail.get("targets") if detail.get("targets") is not None else idea.get("targets") or []
    # A malformed targets field (a number, a string) is not coerced: it is kept as "no usable targets" so the
    # level checks report it, instead of raising and skipping the whole gate (Q-011).
    targets = list(targets) if isinstance(targets, (list, tuple)) else []
    return {"idea_id": pay.get("idea_id"), "event_type": pay.get("event_type"), "kind": pay.get("kind") or idea.get("kind"),
            "entry": _num(pay.get("price")) if pay.get("event_type") != "WATCHLIST" else None,
            "stop": _num(detail.get("stop", idea.get("stop"))), "targets": targets,
            "contract": pay.get("contract") or idea.get("contract"),
            "at": item.get("event_at") or next((e["at"] for e in idea.get("events", [])
                                                if e.get("event_id") == item.get("event_id")), None)}


def _check(name: str, status: str, value=None, limit=None, unit: str = "", reason: str = "") -> dict:
    return {"name": name, "label": LABELS.get(name, name), "status": status,
            "passed": True if status == "PASS" else False if status == "FAIL" else None,
            "value": value, "limit": limit, "unit": unit, "reason": reason}


def _missing(name: str, key: str) -> dict:
    return _check(name, "UNAVAILABLE", reason=f"limit {key} not configured in risk.yaml")


def evaluate(item_or_idea: dict, context: dict | None, config: dict | None) -> dict:
    """Gate verdict for one inbox item (or a prepared subject dict with event_type/entry/stop/targets/at).

    Verdicts: PASS | BLOCK (a blocking check FAILed) | UNAVAILABLE (a blocking check could not be evaluated) | N/A.
    `hard_failures` names FAILed checks that no override reason can release (idea_gate.non_overridable_checks);
    T-1775: `hard_unavailable` names those essential checks that could not be verified (also never approvable).
    `context["now"]` (aware datetime) is the APPROVAL / read instant: time checks use it when present (I-004);
    without it (entry stamping, replay) they use the event time. `context["quote_required"]` + `context["quote"]`
    carry the live quote fetched at approval; without `quote_required` the quote checks are N/A (not checked here)."""
    context, config = context or {}, config or {}
    subject = (subject_from_item(item_or_idea, context.get("idea")) if "payload" in item_or_idea else item_or_idea)
    gate = config.get("idea_gate") if isinstance(config.get("idea_gate"), dict) else None
    source = {"file": "config/risk.yaml", "version": context.get("config_version"),
              "mode": (gate or {}).get("mode")}
    result = {"verdict": "N/A", "checks": [], "reasons": [], "config_source": source,
              "event_type": subject.get("event_type"), "hard_failures": [], "unavailable": [],
              "hard_unavailable": []}
    if gate is None:
        return {**result, "verdict": "UNAVAILABLE", "reasons": ["idea_gate is not configured in risk.yaml"],
                "unavailable": ["idea_gate"], "hard_unavailable": ["idea_gate"]}
    if subject.get("event_type") not in set(gate.get("entry_events") or []):
        return {**result, "reasons": ["exit / update event: the entry gate does not apply"]}
    names = [n for n in (gate.get("checks") or {}).get(subject.get("kind")) or [] if n not in REMOVED_CHECKS]
    if not names:
        return {**result, "verdict": "UNAVAILABLE", "unavailable": ["idea_gate.checks"],
                "hard_unavailable": ["idea_gate.checks"],
                "reasons": [f"no idea_gate checks configured for {subject.get('kind') or 'unknown'} ideas"]}
    checks = [_run(name, subject, context, config, gate) for name in names]
    # non_blocking_checks: shown on the card, never decide the verdict (reward:risk display, backtest evidence).
    # D-013 (owner 12 Nov 2026): a backtest-evidence check is information only whatever the config lists
    hard = set(gate.get("non_overridable_checks") or DEFAULT_NON_OVERRIDABLE)
    # T-3493 (review 13 Nov): an essential check (the configured non-overridable ones and always the defaults: F&O ban,
    # live price vs card, expiry, session) always decides; listing it in non_blocking_checks never makes it display-only
    informational = (set(gate.get("non_blocking_checks") or []) - hard - set(DEFAULT_NON_OVERRIDABLE)) | EVIDENCE_CHECKS
    for c in checks:
        if c["name"] in informational:
            c["non_blocking"] = True
    failed = [c for c in checks if c["status"] == "FAIL" and c["name"] not in informational]
    missing = [c for c in checks if c["status"] == "UNAVAILABLE" and c["name"] not in informational]
    verdict = "BLOCK" if failed else "UNAVAILABLE" if missing else "PASS"
    return {**result, "verdict": verdict, "checks": checks,
            "hard_failures": [c["name"] for c in failed if c["name"] in hard],
            "unavailable": [c["name"] for c in missing],
            "hard_unavailable": [c["name"] for c in missing if c["name"] in hard],
            "reasons": [f"{c['label']}: {c['reason']}" for c in failed + missing]}


# D-013 (owner 12 Nov 2026: no alert blocked for backtest reasons): checks that judge backtest evidence, never a block
EVIDENCE_CHECKS = frozenset({"historical_expectancy"})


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


def _risk_reward(subject, context, config, gate):
    """Reward:risk on the configured basis (entry.rr_basis). Listed in idea_gate.non_blocking_checks: it is shown on
    the card as the basis the user reads, it does not decide approval (valid levels do: INVALID_LEVELS)."""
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


def _eval_time(subject: dict, context: dict, name: str) -> tuple[datetime, str] | dict:
    """(instant, word): the APPROVAL / read time when the caller supplies `context["now"]` (I-004: a card created at
    14:44 is judged at 15:13 when it is approved then), else the event time (entry stamping, replay)."""
    now = context.get("now")
    if isinstance(now, datetime):
        if now.tzinfo is None:
            return _check(name, "UNAVAILABLE", reason="approval time has no timezone")
        return now.astimezone(IST), "approval"
    at = event_time(subject.get("at"))
    return (at, "event") if at is not None else _check(name, "UNAVAILABLE", reason="event time missing")


def _schedule(context: dict | None = None):
    """The one exchange session schedule (core/shared/session.py, T-360/D-003); None when it cannot be imported.
    T-927: a list annotation loads it once per build and passes it as ``context["schedule"]`` (shared.session.load
    re-reads the file on every call), so its rows share one read; without it every check loads it as before."""
    given = (context or {}).get("schedule")
    if given is not None:
        return given
    try:
        import shared.session
        return shared.session.load()
    except Exception:   # noqa: BLE001 - the session checks then report UNAVAILABLE (fail closed)
        return None


SESSION_WORDS = {"FO": "F&O", "CM_CAS": "cash-market"}   # the segment of _segment in plain words (T-1116)


def _segment(subject: dict) -> str:
    # F&O stocks are in the closing-auction cash segment (continuous to 15:15); options trade in FO. Stock ideas use
    # CM_CAS for every symbol (the earlier close is the safe side for a non-F&O stock, whose continuous session ends 15:30).
    return "FO" if subject.get("kind") == "OPTION" else "CM_CAS"


def _last_entry_time(subject, context, config, gate):
    """OPTION: entry.last_new_entry_time_ist. EQUITY (Q-012): idea_gate.equity_entry_cutoff_minutes_before_close
    before the exchange's continuous close of the cash segment (shared.session), so a 09:40 card cannot be approved
    in the closing auction."""
    when = _eval_time(subject, context, "last_entry_time")
    if isinstance(when, dict):
        return when
    at, word = when
    if subject.get("kind") == "EQUITY":
        minutes = _num(gate.get("equity_entry_cutoff_minutes_before_close"))
        if minutes is None or minutes < 0:
            return _missing("last_entry_time", "idea_gate.equity_entry_cutoff_minutes_before_close")
        schedule = _schedule(context)
        cutoff = schedule.minutes_before_close(at.date(), "CM_CAS", int(minutes)) if schedule else None
        if cutoff is None:
            return _check("last_entry_time", "UNAVAILABLE", reason="session schedule has no cash-market close for this day")
    else:
        # T-874: a session-schedule anchor ('INDEX.close': the spot the levels use freezes then) or 'HH:MM'
        spec = (config.get("entry") or {}).get("last_new_entry_time_ist")
        import shared.session
        try:
            cutoff = shared.session.resolve_time(spec, at.date(), context.get("schedule")) if spec else None
        except Exception:  # noqa: BLE001 - unreadable value: the check cannot run (UNAVAILABLE, never PASS)
            cutoff = None
        if cutoff is None:
            return _missing("last_entry_time", "entry.last_new_entry_time_ist")
    # T-874: the cut-off is the end of continuous trading (sourced boundary); the session is [open, close), so an entry
    # AT the boundary is outside it
    ok = at.time().replace(tzinfo=None) < cutoff
    return _check("last_entry_time", "PASS" if ok else "FAIL", at.strftime("%H:%M"), cutoff.strftime("%H:%M"), "IST",
                  f"{word} at {at:%H:%M} IST {'before' if ok else 'after'} the {cutoff:%H:%M} last-entry cut-off")


def _market_session(subject, context, config, gate):
    """The exchange must be in its continuous session at the evaluation instant (a weekday that is not a holiday, a
    verified calendar year, inside the segment's continuous window). An unverified day is UNAVAILABLE."""
    when = _eval_time(subject, context, "market_session")
    if isinstance(when, dict):
        return when
    at, word = when
    schedule = _schedule(context)
    if schedule is None:
        return _check("market_session", "UNAVAILABLE", reason="session schedule (shared/session.py) unavailable")
    status = schedule.status(at.date())
    seg = _segment(subject)
    if status.state == "UNVERIFIED":
        return _check("market_session", "UNAVAILABLE", at.strftime("%Y-%m-%d %H:%M"), seg, "",
                      "session schedule unverified for this day: " + "; ".join(status.reasons))
    if status.state != "OPEN":
        return _check("market_session", "FAIL", at.strftime("%Y-%m-%d %H:%M"), seg, "",
                      f"{word} on {at:%a %d %b}: the exchange is closed ({status.state.lower()})")
    window = schedule.window(at.date(), seg)
    ok = schedule.in_continuous(at, seg)
    span = f"{window[0]:%H:%M}-{window[1]:%H:%M}" if window else "unknown"
    # T-1116: plain words, the hours from the session schedule for that day; no segment code, no typed time
    market = SESSION_WORDS[seg]
    hours = f"{window[0]:%H:%M} to {window[1]:%H:%M} IST" if window else "hours unknown"
    return _check("market_session", "PASS" if ok else "FAIL", at.strftime("%H:%M"), span, "IST",
                  f"{word} at {at:%H:%M} IST {'while' if ok else 'outside the hours when'} {market} trading is open "
                  f"({at:%a %d %b}: {hours}, session schedule)")


def _expiry_date(contract: dict) -> date | None:
    for text, fmt in ((contract.get("expiry"), None), (contract.get("expiry_display"), "%d %b %Y")):
        try:
            if text:
                return date.fromisoformat(str(text)[:10]) if fmt is None else datetime.strptime(str(text), fmt).date()
        except ValueError:
            continue
    return None


def _expiry(subject, context, config, gate):
    """Contract sanity: a dict contract with a parseable expiry that has not passed, and at least
    option_quality.min_days_to_expiry calendar days left (0 = expiry-day entries allowed)."""
    contract = subject.get("contract")
    if not isinstance(contract, dict):
        return _check("expiry", "UNAVAILABLE", reason="the card's contract is missing or malformed")
    minimum = _num((config.get("option_quality") or {}).get("min_days_to_expiry"))
    if minimum is None or minimum < 0:
        return _missing("expiry", "option_quality.min_days_to_expiry")
    expiry = _expiry_date(contract)
    if expiry is None:
        return _check("expiry", "UNAVAILABLE", reason="contract expiry missing or unreadable")
    when = _eval_time(subject, context, "expiry")
    if isinstance(when, dict):
        return when
    days = (expiry - when[0].date()).days
    if days < 0:
        return _check("expiry", "FAIL", days, minimum, "days", f"contract expired on {expiry.isoformat()}")
    ok = days >= minimum
    return _check("expiry", "PASS" if ok else "FAIL", days, minimum, "days",
                  f"{days} day(s) to the {expiry.isoformat()} expiry vs minimum {minimum:g}")


def _is_check(value) -> bool:
    return isinstance(value, dict) and {"name", "status", "passed"} <= set(value)


def _quote(name: str, context: dict) -> dict:
    """The live quote supplied at approval, or a check result: N/A when this read does not need one (entry stamping,
    replay, a card that is not pending), UNAVAILABLE when it is required but missing, stale or from the future."""
    if not context.get("quote_required"):
        return _check(name, "N/A", reason="checked against the live quote at approval")
    quote = context.get("quote") if isinstance(context.get("quote"), dict) else None
    if not quote:
        return _check(name, "UNAVAILABLE", reason=QUOTE_REASON)
    now = context.get("now") if isinstance(context.get("now"), datetime) else clk.now()
    try:   # T-2500: the one reader; a missing / invalid limit fails closed (was a silent 60 s)
        max_age = quote_max_age_seconds(context.get("approval_quote") if isinstance(context.get("approval_quote"), dict) else None)
    except QuoteAgeNotConfigured as exc:
        return _check(name, "UNAVAILABLE", reason=f"live quote age limit not configured ({exc})")
    try:
        stamp = datetime.fromisoformat(str(quote.get("as_of")).replace("Z", "+00:00"))
        age = (now - stamp).total_seconds() if stamp.tzinfo else None
    except (TypeError, ValueError):
        age = None
    if age is None:
        return _check(name, "UNAVAILABLE", reason="live quote has no valid timestamp")
    if age < -5:   # I-008: a quote stamped in the future is not fresh
        return _check(name, "UNAVAILABLE", round(age), max_age, "seconds", f"live quote stamped {-age:.0f}s in the future")
    if age > max_age:
        return _check(name, "UNAVAILABLE", round(age), max_age, "seconds", f"live quote is stale ({age:.0f}s old)")
    return quote


def _bid_ask_spread(subject, context, config, gate):
    limit = _num((config.get("option_quality") or {}).get("max_bid_ask_spread_percent"))
    if limit is None:
        return _missing("bid_ask_spread", "option_quality.max_bid_ask_spread_percent")
    quote = _quote("bid_ask_spread", context)
    if _is_check(quote):
        return quote
    bid, ask = _num(quote.get("bid")), _num(quote.get("ask"))
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return _check("bid_ask_spread", "UNAVAILABLE", limit=limit, unit="percent", reason="no two-sided bid/ask in the live quote")
    spread = round((ask - bid) / ((ask + bid) / 2) * 100, 2)
    ok = spread <= limit
    return _check("bid_ask_spread", "PASS" if ok else "FAIL", spread, limit, "percent",
                  f"spread {spread:g}% vs maximum {limit:g}%")


def _minimum(name: str, key: str, quote_key: str, word: str):
    def check(subject, context, config, gate):
        limit = _num((config.get("option_quality") or {}).get(key))
        if limit is None:
            return _missing(name, f"option_quality.{key}")
        quote = _quote(name, context)
        if _is_check(quote):
            return quote
        value = _num(quote.get(quote_key))
        if value is None:
            return _check(name, "UNAVAILABLE", limit=limit, unit="lots", reason=f"{word} missing from the live quote")
        ok = value >= limit
        return _check(name, "PASS" if ok else "FAIL", value, limit, "lots",
                      f"{word} {value:,.0f} lots vs minimum {limit:,.0f}")
    return check


def _premium_chase(subject, context, config, gate):
    """B-004 / I-004(a): what a buyer pays NOW (the ask; the last price when no ask) against the card's entry premium.
    FAIL above entry.max_premium_chase_percent."""
    limit = _num((config.get("entry") or {}).get("max_premium_chase_percent"))
    if limit is None:
        return _missing("premium_chase", "entry.max_premium_chase_percent")
    if subject.get("event_type") == "WATCHLIST":
        return _check("premium_chase", "N/A", reason="a watch has no entry yet")
    quote = _quote("premium_chase", context)
    if _is_check(quote):
        return quote
    price, entry = _num(quote.get("ask")) or _num(quote.get("ltp")), _num(subject.get("entry"))
    if price is None or price <= 0 or entry is None or entry <= 0:
        return _check("premium_chase", "UNAVAILABLE", limit=limit, unit="percent",
                      reason="live price or card entry missing")
    chase = round((price - entry) / entry * 100, 2)
    ok = chase <= limit
    return _check("premium_chase", "PASS" if ok else "FAIL", chase, limit, "percent",
                  f"buy price {price:g} is {chase:+g}% from the card entry {entry:g} vs maximum +{limit:g}%")


def _quote_vs_levels(subject, context, config, gate):
    """Q-002: the live option price fetched at approval compared with the card's premium levels. T-2500: long and
    short, option buy and sell: the card's side (BUY / SELL, reward_risk.side_sign; without one, the side the stop sits
    on) gives the direction. FAIL when the price is already beyond the stop (at or below it for a long card, at or above
    it for a short one), already at or beyond T2 (the furthest target when fewer than two) or further than
    ideas.yaml approval_quote.max_entry_drift_percent from the entry in either direction. A stop on the wrong side of
    the entry for the card's side is UNAVAILABLE (fails closed)."""
    if subject.get("event_type") == "WATCHLIST":
        return _check("quote_vs_levels", "N/A", reason="a watch has no entry or stop yet")
    quote = _quote("quote_vs_levels", context)
    if _is_check(quote):
        return quote
    cfg = context.get("approval_quote") if isinstance(context.get("approval_quote"), dict) else {}
    drift_limit = _num(cfg.get("max_entry_drift_percent"))
    if drift_limit is None or drift_limit <= 0:
        return _check("quote_vs_levels", "UNAVAILABLE", reason="ideas.yaml approval_quote.max_entry_drift_percent not configured")
    entry, stop = _num(subject.get("entry")), _num(subject.get("stop"))
    targets = [t for t in (_num(x) for x in subject.get("targets") or []) if t is not None]
    ltp = _num(quote.get("ltp"))
    bid, ask = _num(quote.get("bid")), _num(quote.get("ask"))
    price = ltp if ltp is not None and ltp > 0 else (round((bid + ask) / 2, 2) if bid and ask else None)
    if entry is None or stop is None or not targets or entry <= 0:
        return _check("quote_vs_levels", "UNAVAILABLE", reason="card entry, stop or targets missing")
    if stop <= 0:
        # T375-F1: a bought option's premium cannot fall below zero, so a stop at or below 0 is not a stop level
        return _check("quote_vs_levels", "UNAVAILABLE", reason=f"card stop {stop:g} is not a valid premium stop (must be above 0)")
    if price is None or price <= 0:
        return _check("quote_vs_levels", "UNAVAILABLE", reason="no live price in the quote")
    sign = reward_risk.side_sign(subject.get("side"))
    if sign is None:   # no side on the card: the stop's side of the entry says which way the position runs
        sign = 1 if stop < entry else -1 if stop > entry else None
    if sign is None or sign * (entry - stop) <= 0:
        return _check("quote_vs_levels", "UNAVAILABLE",
                      reason=f"card stop {stop:g} is not on the loss side of the entry {entry:g} for a "
                             f"{'short' if sign == -1 else 'long'} card")
    far = targets[1] if len(targets) >= 2 else (max(targets) if sign > 0 else min(targets))
    far_name = "T2" if len(targets) >= 2 else "the furthest target"
    drift = round((price - entry) / entry * 100, 2)
    if sign * (price - stop) <= 0:
        return _check("quote_vs_levels", "FAIL", price, stop, "premium",
                      f"live price {price:g} is already at or {'below' if sign > 0 else 'above'} the stop {stop:g}: the idea is void")
    if sign * (price - far) >= 0:
        return _check("quote_vs_levels", "FAIL", price, far, "premium",
                      f"live price {price:g} has already reached {far_name} {far:g}: the move is over")
    if abs(drift) > drift_limit:
        return _check("quote_vs_levels", "FAIL", drift, drift_limit, "percent",
                      f"live price {price:g} is {drift:+g}% from the card entry {entry:g} (maximum +/-{drift_limit:g}%)")
    return _check("quote_vs_levels", "PASS", drift, drift_limit, "percent",
                  f"live price {price:g} ({drift:+g}% from entry {entry:g}) between stop {stop:g} and {far_name} {far:g}")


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
                          f"{(dev.get('t1_rate') or 0) * 100:.0f}%, {rupees(value)}/lot after costs "
                          f"{'meets' if ok else 'is below'} the {rupees(min_exp)} minimum (advisory)")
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
    if ban and ban.get("basis") == "PREVIOUS_DAY":
        # D-35 (user 9 Oct 2026 ~09:20, re-review C-02): yesterday's list cannot hold a stock that enters the ban
        # today, so it is information only and this non-overridable check FAILS (closed) until today's list loads.
        from ideas.ideas import ban_gate
        on_old = symbol in ban.get("symbols", set())
        out = _check("fo_ban", "FAIL", symbol, None, "", ban_gate.PREVIOUS_DAY_BLOCK_REASON
                     + (f" ({symbol} is on the {ban.get('basis_date')} list)" if on_old else ""))
        out.update(basis="PREVIOUS_DAY", basis_date=ban.get("basis_date"), basis_label=ban.get("label"))
        return out
    if not ban or not ban.get("loaded"):
        return _check("fo_ban", "UNAVAILABLE", symbol, None, "",
                      f"F&O ban list for {ban.get('date') if ban else 'this day'} not loaded — ban status unknown")
    banned = symbol in ban.get("symbols", set())
    return _check("fo_ban", "FAIL" if banned else "PASS", symbol, None, "",
                  f"{symbol} is in the F&O ban period (no new positions)" if banned
                  else f"{symbol} not in the {ban.get('date')} ban list")


CHECKS = {"risk_reward": _risk_reward, "fo_ban": _fo_ban, "last_entry_time": _last_entry_time,
          "market_session": _market_session, "expiry": _expiry,
          "bid_ask_spread": _bid_ask_spread,
          "option_volume": _minimum("option_volume", "min_option_volume", "volume", "volume"),
          "option_oi": _minimum("option_oi", "min_option_oi", "oi", "open interest"),
          "premium_chase": _premium_chase, "quote_vs_levels": _quote_vs_levels,
          "historical_expectancy": _historical_expectancy}
