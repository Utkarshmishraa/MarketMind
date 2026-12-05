"""Per-trade historical backtest evidence (T-190) — see docs/BACKTEST.md.

Two layers, never mixed: REAL_OPTION (the idea family's rules on real Kite option candles of live contracts)
and MODELLED (the same entry rules on long underlying history with Black-Scholes premiums). Results are
evidence for a human; nothing here approves, blocks, sizes or routes a trade, and nothing places orders.
"""
from __future__ import annotations

import os
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any


MIA_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = MIA_ROOT / "config" / "backtest.yaml"
REAL_OPTION, MODELLED, UNAVAILABLE = "REAL_OPTION", "MODELLED", "UNAVAILABLE"
# T-3449: the PRICE basis of an option result, on every option trade row and stats layer: REAL_PRICES (recorded exchange
# prices: Kite option candles, NSE F&O bhavcopy closes) or MODELLED (Black-Scholes premiums). Never ranked together.
REAL_PRICES = "REAL_PRICES"
PREMIUM_BASIS = {REAL_OPTION: REAL_PRICES, MODELLED: MODELLED}


def premium_basis(layer: str) -> str | None:
    """REAL_PRICES / MODELLED of an option layer (``"REAL_OPTION"`` or ``"REAL_OPTION|minute"``); None for a non-option
    layer (EQUITY)."""
    return PREMIUM_BASIS.get(str(layer or "").split("|", 1)[0])


def one_premium_basis(rows) -> str | None:
    """The one price basis of rows that are compared or ranked together (their ``premium_basis``, else their layer's).
    ValueError when REAL_PRICES and MODELLED rows are mixed: such a list is never ranked as one."""
    found = {r.get("premium_basis") or premium_basis(r.get("layer")) for r in rows} - {None}
    if len(found) > 1:
        raise ValueError(f"REAL_PRICES and MODELLED option results are never ranked together (found {sorted(found)})")
    return next(iter(found), None)
# T-2756: how a stock session was admitted when no daily point-in-time list exists; carried on every such trade
FO_LIST_MONTHLY, STORED_DAILY_SURVIVORS = "FO_LIST_MONTHLY", "STORED_DAILY_SURVIVORS"


def load_config(path: Path | None = None) -> dict[str, Any]:
    """config/backtest.yaml with its ``config_version`` (content hash): read every call (an edit applies on the next
    call) but parsed once per file content (config_cache, an own copy per caller; 5 Nov: T-2790 resolves the evidence
    fingerprint once per list read, so a warm Desk refresh must not parse it again, T-1515)."""
    from config_cache import parse_yaml
    source = Path(path or CONFIG_PATH)
    raw = source.read_bytes()
    config = parse_yaml(raw, str(source)) or {}
    config["config_version"] = sha256(raw).hexdigest()[:12]
    return config


def history_from(config: dict[str, Any] | None = None) -> date:
    """Owner 13 Nov 2026: the first session any backtest or research run tests (backtest.yaml ``history_from``,
    settings registry backtest.history_from). Earlier stored bars stay readable as indicator warm-up only. A missing or
    malformed value raises: no run tests a guessed span."""
    value = (config if config is not None else load_config()).get("history_from")
    if value is None:
        raise ValueError("backtest.yaml history_from is missing")
    return date.fromisoformat(str(value))


def resolve(path: str | Path, base: Path = MIA_ROOT) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else base / candidate


def data_root(config: dict) -> Path | None:
    """MM_BACKTEST_DATA_DIR (or its legacy MIA name), else the first configured replay cache root that exists."""
    override = (os.getenv("MM_BACKTEST_DATA_DIR") or os.getenv("MIA_BACKTEST_DATA_DIR") or "").strip()
    if override:
        return Path(override)
    for root in (config.get("data") or {}).get("roots") or []:
        path = resolve(root)
        if path.is_dir():
            return path
    return None


def file_name(symbol: str) -> str:
    return symbol.replace(" ", "_").replace("/", "_")
