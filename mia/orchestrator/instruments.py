from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time as dtime
from pathlib import Path
from typing import Any
from urllib.parse import quote as _url_quote
from orchestrator import clock as clk
from orchestrator.clock import IST

try:
    import yaml  # type: ignore[import-untyped]
    _YAML_AVAILABLE = True
except ImportError:
    _YAML_AVAILABLE = False

import index_constituents

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "instruments.yaml"

# Last-resort NIFTY-50 constituent list (NSE: prefixed), used only if config/nifty50_constituents.json is unreadable.
# Corrected 6 Oct 2026 from the official list (T-377); the dated file is the source of truth, refreshed nightly.
_NIFTY50_FALLBACK: list[str] = [
    "NSE:ADANIENT",   "NSE:ADANIPORTS",  "NSE:APOLLOHOSP",  "NSE:ASIANPAINT",
    "NSE:AXISBANK",   "NSE:BAJAJ-AUTO",  "NSE:BAJFINANCE",  "NSE:BAJAJFINSV",
    "NSE:BEL",        "NSE:BHARTIARTL",  "NSE:BSE",         "NSE:CIPLA",
    "NSE:COALINDIA",  "NSE:DRREDDY",     "NSE:EICHERMOT",   "NSE:ETERNAL",
    "NSE:GRASIM",     "NSE:HCLTECH",     "NSE:HDFCBANK",    "NSE:HDFCLIFE",
    "NSE:HINDALCO",   "NSE:HINDUNILVR",  "NSE:ICICIBANK",   "NSE:INDIGO",
    "NSE:INFY",       "NSE:ITC",         "NSE:JIOFIN",      "NSE:JSWSTEEL",
    "NSE:KOTAKBANK",  "NSE:LT",          "NSE:M&M",         "NSE:MARUTI",
    "NSE:MAXHEALTH",  "NSE:NESTLEIND",   "NSE:NTPC",        "NSE:ONGC",
    "NSE:POWERGRID",  "NSE:RELIANCE",    "NSE:SBILIFE",     "NSE:SBIN",
    "NSE:SHRIRAMFIN", "NSE:SUNPHARMA",   "NSE:TATACONSUM",  "NSE:TATASTEEL",
    "NSE:TCS",        "NSE:TECHM",       "NSE:TITAN",       "NSE:TMPV",
    "NSE:TRENT",      "NSE:ULTRACEMCO",
]


@dataclass(frozen=True)
class CanonicalInstrument:
    instrument_id: str
    underlying: str
    display_name: str
    exchange: str
    segment: str
    zerodha_symbol: str
    zerodha_token: int | None
    fyers_symbol: str
    insight_symbol: str
    option_root: str | None
    strike_step: int | None
    lot_size: int | None
    market_session: str
    enabled: bool


def _load_yaml(path: Path) -> dict[str, Any]:
    if not _YAML_AVAILABLE:
        raise RuntimeError("PyYAML is required for instrument registry. Run: pip install pyyaml")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


class InstrumentRegistry:
    """Single source of truth for all canonical instruments."""

    def __init__(self, config_path: Path = _CONFIG_PATH, facts: ContractFactsStore | None = None) -> None:
        self._facts = facts if facts is not None else get_contract_facts()
        self._instruments: dict[str, CanonicalInstrument] = {}
        self._constituents: list[str] = []
        self._sector_map: dict[str, str] = {}
        self._load(config_path)

    def _load(self, path: Path) -> None:
        try:
            data = _load_yaml(path)
        except (FileNotFoundError, RuntimeError):
            data = {}

        for row in data.get("instruments", []):
            inst = CanonicalInstrument(
                instrument_id=row["instrument_id"],
                underlying=row["underlying"],
                display_name=row["display_name"],
                exchange=row["exchange"],
                segment=row["segment"],
                zerodha_symbol=row["zerodha_symbol"],
                zerodha_token=row.get("zerodha_token"),
                fyers_symbol=row.get("fyers_symbol", ""),
                insight_symbol=row.get("insight_symbol", ""),
                option_root=row.get("option_root"),
                strike_step=row.get("strike_step"),
                lot_size=row.get("lot_size"),
                market_session=row.get("market_session", "NSE_EQUITY"),
                enabled=bool(row.get("enabled", False)),
            )
            self._instruments[inst.instrument_id] = inst

        # T-377 (audit RV-002/RV-004): for the shipped config the dated official list (config/nifty50_constituents.json,
        # refreshed nightly by market_events) wins over the legacy yaml keys and the static fallback; a custom config
        # path (tests, tools) keeps using its own yaml.
        official = index_constituents.load_nifty50() if Path(path) == _CONFIG_PATH else None
        self.constituents_status = official.as_dict() if official else None
        if official is not None and official.rows:
            self._constituents = official.quoted_symbols
            self._sector_map = official.industries      # official NSE industry names
        else:
            self._constituents = data.get("nifty50_constituents", []) or _NIFTY50_FALLBACK
            # sector_map: bare symbol (no NSE: prefix) → sector label
            self._sector_map = {str(k): str(v) for k, v in (data.get("nifty50_sector_map") or {}).items()}

        # Always ensure NIFTY is present even if yaml is missing
        if "NIFTY" not in self._instruments:
            self._instruments["NIFTY"] = CanonicalInstrument(
                instrument_id="NIFTY",
                underlying="NIFTY",
                display_name="NIFTY 50",
                exchange="NSE",
                segment="INDEX",
                zerodha_symbol="NSE:NIFTY 50",
                zerodha_token=256265,
                fyers_symbol="NSE:NIFTY50-INDEX",
                insight_symbol="NIFTY 50",
                option_root="NIFTY",
                # R-068 / T-189: no hardcoded contract facts. Lot size and strike step come from Kite via
                # ContractFactsStore; until they load they are unknown (None) and sizing fails closed.
                strike_step=None,
                lot_size=None,
                market_session="NSE_EQUITY",
                enabled=True,
            )

    def config_instrument(self, instrument_id: str) -> CanonicalInstrument | None:
        """The instrument exactly as config/instruments.yaml declares it (its lot size may be stale)."""
        return self._instruments.get(instrument_id)

    def get(self, instrument_id: str, *, now: datetime | None = None) -> CanonicalInstrument | None:
        """Instrument with Kite contract facts applied (R-068, T-189). Lot size comes only from fresh Kite
        facts (None otherwise, so nothing can size from a stale config lot); strike step is Kite first, with
        the config value kept only as an ATM/display fallback."""
        inst = self._instruments.get(instrument_id)
        if inst is None:
            return None
        facts, _reason = self._facts.fresh(inst.option_root or inst.instrument_id, now=now)
        if facts is None:
            return replace(inst, lot_size=None)
        lot = facts.lot_size if isinstance(facts.lot_size, int) else None
        return replace(inst, lot_size=lot, strike_step=facts.strike_step or inst.strike_step)

    def config_for_root(self, option_root: str) -> CanonicalInstrument | None:
        root = option_root.upper()
        return next((i for i in self._instruments.values() if (i.option_root or "").upper() == root), None)

    def option_roots(self) -> list[str]:
        """Every configured option underlying (enabled or not), for the contract-facts refresh."""
        return sorted({i.option_root for i in self._instruments.values() if i.option_root})

    def enabled_instruments(self) -> list[CanonicalInstrument]:
        return [i for i in self._instruments.values() if i.enabled]

    def nifty50_constituents(self) -> list[str]:
        return list(self._constituents)

    def sector_map(self) -> dict[str, str]:
        """Return mapping of bare NSE symbol → sector label (e.g. 'HDFCBANK' → 'Financial Services')."""
        return dict(self._sector_map)

    def sector_for_symbol(self, symbol: str) -> str | None:
        """Return sector for a bare symbol or NSE:-prefixed symbol. None if not mapped."""
        bare = symbol.removeprefix("NSE:").removeprefix("BSE:")
        return self._sector_map.get(bare)


    def validate_zerodha_symbol(self, zerodha_symbol: str) -> str | None:
        """Return instrument_id if the Zerodha symbol matches a known instrument."""
        for inst in self._instruments.values():
            if inst.zerodha_symbol == zerodha_symbol:
                return inst.instrument_id
        return None


# Module-level singleton
_registry: InstrumentRegistry | None = None


def get_registry() -> InstrumentRegistry:
    global _registry
    if _registry is None:
        _registry = InstrumentRegistry()
    return _registry


# ── Kite contract facts (R-068, T-157 follow-up T-189) ────────────────────────────────────────────────
# Lot size, strike step, tick size and expiries come from Kite's instrument list, served by MIA's Kite-backed
# Insight data service at /api/instruments/{symbol}. config/instruments.yaml values are compared against them
# (config drift) but never used to size a position. Facts are loaded at start-up and again each trading day;
# a copy whose Kite list predates KITE_FACTS_READY is "early" and is replaced once that time has passed.
#
# G6 #11 (time-awareness audit, owner 24 Oct 2026): freshness is keyed by the SESSION day, not the calendar day. The
# facts must come from a Kite list fetched after the ready time of the latest trading day that has reached it
# (today's once a trading day passes KITE_FACTS_READY, else the previous session's, market_schedule). So Friday's
# list stays fresh all weekend, on a holiday and from midnight to 08:35 of the next session (contracts cannot change
# while nothing trades); the nearest expiry is still checked. An UNKNOWN day (no verified calendar) fails closed.

_log = logging.getLogger(__name__)
# Kite fact, not a session time: Kite Connect generates the instrument dump "once everyday"
# (https://kite.trade/docs/connect/v3/market-quotes/#instrument-list, retrieved 2026-10-24); the ready time itself is
# UNVALIDATED (observed ~08:30 IST), the same boundary as insight_data.kite.INSTRUMENTS_READY.
KITE_FACTS_READY = dtime(8, 35)

FactsFetch = Callable[[str], Awaitable[Mapping[str, Any]]]


def _positive_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp needs a timezone")
    return value


@dataclass(frozen=True)
class ContractFacts:
    symbol: str
    lot_size: int | tuple[int, ...]       # tuple = Kite lists several lots for the near expiry (ambiguous)
    strike_step: float
    tick_size: float | None
    expiries: tuple[str, ...]
    nearest_expiry: str
    kite_fetched_at: datetime | None      # when Insight loaded the Kite instrument list
    loaded_at: datetime                   # when the Orchestrator loaded these facts
    source: str
    config_drift: dict[str, dict[str, Any]]

    @property
    def as_of(self) -> datetime:
        """Age of the underlying Kite list: the older of Insight's list time and our load time."""
        return min(t for t in (self.kite_fetched_at, self.loaded_at) if t is not None)

    def to_dict(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "source": self.source,
                "lot_size": list(self.lot_size) if isinstance(self.lot_size, tuple) else self.lot_size,
                "strike_step": self.strike_step, "tick_size": self.tick_size,
                "expiries": list(self.expiries), "nearest_expiry": self.nearest_expiry,
                "kite_fetched_at": self.kite_fetched_at.isoformat() if self.kite_fetched_at else None,
                "loaded_at": self.loaded_at.isoformat(), "config_drift": self.config_drift}


def parse_contract_facts(symbol: str, payload: Any, *, loaded_at: datetime,
                         config: CanonicalInstrument | None = None) -> ContractFacts:
    """Validate an Insight /api/instruments/{symbol} body. Raises ValueError rather than guessing any field."""
    symbol = symbol.upper()
    if not isinstance(payload, Mapping):
        raise ValueError("contract facts response is not an object")
    if str(payload.get("symbol", "")).upper() != symbol:
        raise ValueError(f"contract facts symbol does not match {symbol}")
    if payload.get("source") != "KITE":
        raise ValueError("contract facts are not from the Kite instrument list")
    raw_lot = payload.get("lot_size")
    if isinstance(raw_lot, list):
        parsed = [_positive_int(v) for v in raw_lot]
        if not parsed or None in parsed:   # checked before sorting: None cannot be ordered with ints
            raise ValueError("contract facts lot sizes are invalid")
        lots = tuple(sorted(set(parsed)))
        lot: int | tuple[int, ...] = lots[0] if len(lots) == 1 else lots
    else:
        lot = _positive_int(raw_lot)
        if lot is None:
            raise ValueError("contract facts lot size is missing or invalid")
    step = _positive_number(payload.get("strike_step"))
    if step is None:
        raise ValueError("contract facts strike step is missing or invalid")
    tick = _positive_number(payload.get("tick_size"))
    try:
        expiries = tuple(date.fromisoformat(e).isoformat() for e in payload.get("expiries") or [])
        nearest = date.fromisoformat(payload.get("nearest_expiry")).isoformat()
    except (TypeError, ValueError):
        raise ValueError("contract facts expiries are missing or invalid") from None
    if not expiries or nearest != expiries[0] or list(expiries) != sorted(expiries):
        raise ValueError("contract facts nearest expiry does not lead the Kite expiry list")
    fetched = payload.get("fetched_at")
    try:
        kite_fetched_at = _aware(datetime.fromisoformat(fetched.replace("Z", "+00:00"))) if fetched else None
    except (AttributeError, TypeError, ValueError):
        raise ValueError("contract facts fetched_at is invalid") from None
    drift: dict[str, dict[str, Any]] = {}
    upstream = payload.get("config_mismatch")
    if isinstance(upstream, Mapping):
        for key, value in upstream.items():
            if isinstance(value, Mapping):
                drift[str(key)] = {"kite": value.get("kite"), "config": value.get("config")}
    if config is not None:
        kite_lot = lot if isinstance(lot, int) else list(lot)
        for key, kite_value, cfg_value in (("lot_size", kite_lot, config.lot_size),
                                           ("strike_step", step, config.strike_step)):
            if cfg_value is not None and (isinstance(kite_value, list) or float(cfg_value) != float(kite_value)):
                drift[key] = {"kite": kite_value, "config": cfg_value}
    return ContractFacts(symbol=symbol, lot_size=lot, strike_step=step, tick_size=tick, expiries=expiries,
                         nearest_expiry=nearest, kite_fetched_at=kite_fetched_at, loaded_at=_aware(loaded_at),
                         source="KITE", config_drift=drift)


class ContractFactsStore:
    """In-memory Kite contract facts per option underlying, with fail-closed freshness."""

    def __init__(self, retry_seconds: float = 120.0) -> None:
        self._facts: dict[str, ContractFacts] = {}
        self._errors: dict[str, str] = {}
        self._attempted: dict[str, datetime] = {}
        self.retry_seconds = retry_seconds

    @staticmethod
    def _boundary(now_ist: datetime) -> datetime | None:
        """KITE_FACTS_READY of the latest trading day that has reached it at ``now_ist`` (session-day key): today's on
        a trading day from KITE_FACTS_READY, else the previous session's. None when today is UNKNOWN (fail closed)."""
        import market_schedule
        today = now_ist.date()
        answer = market_schedule.load().is_trading_day(today)
        if answer is None:
            return None
        if not (answer and now_ist.time().replace(tzinfo=None) >= KITE_FACTS_READY):
            today = market_schedule.previous_session(today)
        return datetime.combine(today, KITE_FACTS_READY, IST)

    def put(self, facts: ContractFacts) -> None:
        self._facts[facts.symbol] = facts
        self._errors.pop(facts.symbol, None)

    def fresh(self, symbol: str, *, now: datetime | None = None) -> tuple[ContractFacts | None, str | None]:
        """(facts, None) when usable now, else (None, reason). Reasons: CONTRACT_FACTS_MISSING,
        CONTRACT_FACTS_DAY_UNKNOWN (the calendar cannot say whether today trades: fail closed), CONTRACT_FACTS_STALE
        (nearest expiry passed, or the list predates the previous session's ready time), CONTRACT_FACTS_EARLY (on a
        trading day after its ready time, a list fetched earlier that day still in use)."""
        facts = self._facts.get(symbol.upper())
        if facts is None:
            return None, "CONTRACT_FACTS_MISSING"
        now_ist = _aware(now or clk.now()).astimezone(IST)
        as_of = facts.as_of.astimezone(IST)
        boundary = self._boundary(now_ist)
        if boundary is None:
            return None, "CONTRACT_FACTS_DAY_UNKNOWN"
        if date.fromisoformat(facts.nearest_expiry) < now_ist.date():
            return None, "CONTRACT_FACTS_STALE"
        if as_of < boundary:
            early = boundary.date() == now_ist.date() and as_of.date() == now_ist.date()
            return None, "CONTRACT_FACTS_EARLY" if early else "CONTRACT_FACTS_STALE"
        return facts, None

    def lot_size(self, symbol: str, *, now: datetime | None = None) -> tuple[int | None, str | None]:
        """Kite lot size for position sizing, or (None, fail-closed reason). Never falls back to config."""
        facts, reason = self.fresh(symbol, now=now)
        if facts is None:
            return None, reason
        if not isinstance(facts.lot_size, int):
            return None, "LOT_SIZE_AMBIGUOUS"
        return facts.lot_size, None

    def due(self, symbols: Iterable[str], *, now: datetime | None = None) -> list[str]:
        """Symbols needing a (re)load: not fresh, and not attempted within retry_seconds — except that an
        attempt made before the current ready boundary never delays its replacement. G6 #11: retries every
        retry_seconds only on a trading day after its ready time; otherwise (weekend, holiday, UNKNOWN, a trading
        day before KITE_FACTS_READY) a failed load is tried once per boundary: no newer Kite list can exist before the
        next ready time, so a weekend reload after a token lapse no longer polls Insight every two minutes."""
        now = _aware(now or clk.now())
        now_ist = now.astimezone(IST)
        boundary = self._boundary(now_ist)
        trading = boundary is not None and boundary.date() == now_ist.date()
        out = []
        for symbol in symbols:
            symbol = symbol.upper()
            if self.fresh(symbol, now=now)[0] is not None:
                continue
            last = self._attempted.get(symbol)
            if (last is None or (boundary is not None and last < boundary)
                    or (trading and (now - last).total_seconds() >= self.retry_seconds)):
                out.append(symbol)
        return out

    async def refresh(self, fetch: FactsFetch, symbols: Iterable[str], *, now: datetime | None = None,
                      config_for: Callable[[str], CanonicalInstrument | None] | None = None) -> dict[str, str]:
        """Load facts for each symbol. A failure keeps no guessed value: the old facts stay (and age out
        through fresh()), and the error is reported in status()."""
        config_for = config_for or (lambda s: get_registry().config_for_root(s))
        results: dict[str, str] = {}
        for symbol in [s.upper() for s in symbols]:
            stamp = _aware(now or clk.now())
            self._attempted[symbol] = stamp
            try:
                payload = await fetch(symbol)
                facts = parse_contract_facts(symbol, payload, loaded_at=stamp, config=config_for(symbol))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # provider/HTTP/validation: record, never substitute config values
                self._errors[symbol] = f"{type(exc).__name__}: {exc}"[:300]
                results[symbol] = "ERROR"
                _log.warning("contract facts refresh failed", extra={"symbol": symbol, "error": self._errors[symbol]})
                continue
            self.put(facts)
            results[symbol] = "OK"
            if facts.config_drift:
                _log.warning("config drift from Kite contract facts",
                             extra={"symbol": symbol, "config_drift": facts.config_drift})
        return results

    def status(self, symbols: Iterable[str] | None = None, *, now: datetime | None = None) -> dict[str, Any]:
        """Dashboard/API view: per-symbol source, facts, state and config drift."""
        names = sorted({s.upper() for s in (symbols or [])} | set(self._facts) | set(self._errors))
        rows = {}
        for symbol in names:
            facts = self._facts.get(symbol)
            _usable, reason = self.fresh(symbol, now=now)
            attempted = self._attempted.get(symbol)
            rows[symbol] = {**(facts.to_dict() if facts else {"symbol": symbol, "source": None}),
                            "state": reason or "FRESH", "last_error": self._errors.get(symbol),
                            "last_attempt_at": attempted.isoformat() if attempted else None}
        return {"source": "KITE", "via": "Insight /api/instruments/{symbol}",
                "ready_time_ist": KITE_FACTS_READY.strftime("%H:%M"), "symbols": rows,
                "config_drift": {s: r["config_drift"] for s, r in rows.items() if r.get("config_drift")}}


async def contract_facts_worker(fetch: FactsFetch, *, store: ContractFactsStore | None = None,
                                symbols: Callable[[], Iterable[str]] | None = None,
                                poll_seconds: float = 60.0,
                                clock: Callable[[], datetime] | None = None) -> None:
    """Start-up load plus daily refresh: the first pass runs immediately; later passes reload whatever is
    missing, from a previous day, or still the pre-08:35 copy."""
    store = store or get_contract_facts()
    symbols = symbols or (lambda: get_registry().option_roots())
    while True:
        now = clock() if clock else clk.now()
        due = store.due(symbols(), now=now)
        if due:
            await store.refresh(fetch, due, now=now)
        await clk.sleep(poll_seconds)


def insight_contract_fetch(manager: Any) -> FactsFetch:
    """Fetch /api/instruments/{symbol} from the Kite-backed Insight data service through the market client's
    HTTP client (same base URL the option evidence uses)."""
    async def fetch(symbol: str) -> Mapping[str, Any]:
        from orchestrator.market_client import insight_data_base
        base = insight_data_base(manager.settings)   # T-409: never the remote reference feed
        return await manager._get_json(f"{base}/api/instruments/{_url_quote(symbol, safe='')}")
    return fetch


_contract_facts: ContractFactsStore | None = None


def get_contract_facts() -> ContractFactsStore:
    global _contract_facts
    if _contract_facts is None:
        _contract_facts = ContractFactsStore()
    return _contract_facts
