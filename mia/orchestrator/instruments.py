from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore[import-untyped]
    _YAML_AVAILABLE = True
except ImportError:
    _YAML_AVAILABLE = False

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "instruments.yaml"

# Fallback NIFTY-50 constituent list (NSE: prefixed for Zerodha batch-quote API).
# Update when NSE announces index reconstitution; YAML nifty50_constituents key overrides.
_NIFTY50_FALLBACK: list[str] = [
    "NSE:ADANIENT",   "NSE:ADANIPORTS",  "NSE:APOLLOHOSP",  "NSE:ASIANPAINT",
    "NSE:AXISBANK",   "NSE:BAJAJ-AUTO",  "NSE:BAJFINANCE",  "NSE:BAJAJFINSV",
    "NSE:BPCL",       "NSE:BHARTIARTL",  "NSE:BRITANNIA",   "NSE:CIPLA",
    "NSE:COALINDIA",  "NSE:DIVISLAB",    "NSE:DRREDDY",     "NSE:EICHERMOT",
    "NSE:GRASIM",     "NSE:HCLTECH",     "NSE:HDFCBANK",    "NSE:HDFCLIFE",
    "NSE:HEROMOTOCO", "NSE:HINDALCO",    "NSE:HINDUNILVR",  "NSE:ICICIBANK",
    "NSE:INDUSINDBK", "NSE:INFY",        "NSE:ITC",         "NSE:JSWSTEEL",
    "NSE:KOTAKBANK",  "NSE:LT",          "NSE:LTIM",        "NSE:M&M",
    "NSE:MARUTI",     "NSE:NESTLEIND",   "NSE:NTPC",        "NSE:ONGC",
    "NSE:POWERGRID",  "NSE:RELIANCE",    "NSE:SBILIFE",     "NSE:SBIN",
    "NSE:SHRIRAMFIN", "NSE:SUNPHARMA",   "NSE:TATACONSUM",  "NSE:TATAMOTORS",
    "NSE:TATASTEEL",  "NSE:TCS",         "NSE:TECHM",       "NSE:TITAN",
    "NSE:ULTRACEMCO", "NSE:WIPRO",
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
    expiry_rule: str | None
    market_session: str
    enabled: bool


def _load_yaml(path: Path) -> dict[str, Any]:
    if not _YAML_AVAILABLE:
        raise RuntimeError("PyYAML is required for instrument registry. Run: pip install pyyaml")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


class InstrumentRegistry:
    """Single source of truth for all canonical instruments."""

    def __init__(self, config_path: Path = _CONFIG_PATH) -> None:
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
                expiry_rule=row.get("expiry_rule"),
                market_session=row.get("market_session", "NSE_EQUITY"),
                enabled=bool(row.get("enabled", False)),
            )
            self._instruments[inst.instrument_id] = inst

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
                strike_step=50,
                lot_size=65,  # NSE NIFTY lot (Kite instrument list, 4 Oct 2026; T-146)
                expiry_rule="weekly_thursday",
                market_session="NSE_EQUITY",
                enabled=True,
            )

    def get(self, instrument_id: str) -> CanonicalInstrument | None:
        return self._instruments.get(instrument_id)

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

    def zerodha_symbol_for(self, instrument_id: str) -> str | None:
        inst = self.get(instrument_id)
        return inst.zerodha_symbol if inst else None

    def validate_zerodha_symbol(self, zerodha_symbol: str) -> str | None:
        """Return instrument_id if the Zerodha symbol matches a known instrument."""
        for inst in self._instruments.values():
            if inst.zerodha_symbol == zerodha_symbol:
                return inst.instrument_id
        return None

    def validate_cross_mapping(self, instrument_id: str, zerodha_symbol: str) -> bool:
        """Return True only if the symbol belongs to the declared instrument. Prevents cross-index contamination."""
        inst = self.get(instrument_id)
        if inst is None:
            return False
        return inst.zerodha_symbol == zerodha_symbol


# Module-level singleton
_registry: InstrumentRegistry | None = None


def get_registry() -> InstrumentRegistry:
    global _registry
    if _registry is None:
        _registry = InstrumentRegistry()
    return _registry
