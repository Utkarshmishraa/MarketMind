"""Zerodha Kite naming for F&O contracts (pure functions, no service dependencies).

Kite shows weekly options as ``NIFTY 6th w OCT 22400 CE`` and monthly options as ``NIFTY OCT 22400 CE``; futures
as ``NIFTY OCT FUT``. The exchange tradingsymbol (pasted into Kite's search to find the instrument, exchange NFO)
follows Kite's published convention:

* weekly option:  UNDERLYING + YY + month code (1-9 Jan-Sep, O, N, D) + DD + STRIKE + CE/PE  -> NIFTY26O0622400CE
* monthly option: UNDERLYING + YY + MON + STRIKE + CE/PE                                    -> NIFTY26OCT22400CE
* future:         UNDERLYING + YY + MON + FUT                                                -> NIFTY26OCTFUT

The server keeps a copy of ``kite_display_name`` in ``broker/src/services/broker_positions.py`` (the server is a
standalone service); its tests assert both copies agree. Change both together.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_WEEKLY_CODES = {**{str(n): n for n in range(1, 10)}, "O": 10, "N": 11, "D": 12}

_WEEKLY_TAIL = re.compile(r"^(?P<yy>\d{2})(?P<m>[1-9OND])(?P<dd>\d{2})(?P<strike>\d+(?:\.\d+)?)(?P<type>CE|PE)$")
_MONTHLY_TAIL = re.compile(r"^(?P<yy>\d{2})(?P<mon>[A-Z]{3})(?P<strike>\d+(?:\.\d+)?)(?P<type>CE|PE)$")
_FUTURE_TAIL = re.compile(r"^(?P<yy>\d{2})(?P<mon>[A-Z]{3})FUT$")
_ROOT = r"(?P<root>[A-Z0-9&\-]+?)"

# T-850: an index option's underlying (the instrument dump's ``name`` column: NIFTY, BANKNIFTY ...) is not the spot
# index's tradingsymbol. Kite's instruments dump (https://api.kite.trade/instruments, segment INDICES) names the spot
# indices "NIFTY 50" (token 256265), "NIFTY BANK" (260105), "NIFTY FIN SERVICE", "NIFTY MID SELECT", "NIFTY NEXT 50"
# (NSE) and "SENSEX", "BANKEX" (BSE); the same NSE map is config/backtest.yaml index_symbols (not re-read from the dump
# for this change: verify against the cached instruments CSV when adding a name). T-3348: NIFTYFPI (NFO FUT + CE/PE, lot
# 1100) is the F&O root of the NSE index "NIFTY FPI 150" (segment INDICES, token 418825; cached Kite masters
# instruments-NSE / -NFO 2-11 Nov 2026, read for T-3347); NSE lists no equity of that name. T-3559: SENSEX50 (BFO FUT +
# CE/PE, ``name`` "SENSEX50", lot 75; cached Kite master instruments_BFO of Fri 13 Nov 2026) is the F&O root of the BSE
# index "SNSX50" ("BSE INDEX SNSX50", segment INDICES, token 286729; cached Kite master instruments-BSE 8 Nov 2026).
INDEX_SPOT_NAMES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "FINNIFTY": "NIFTY FIN SERVICE",
                    "MIDCPNIFTY": "NIFTY MID SELECT", "NIFTYNXT50": "NIFTY NEXT 50", "SENSEX": "SENSEX",
                    "BANKEX": "BANKEX", "NIFTYFPI": "NIFTY FPI 150", "SENSEX50": "SNSX50"}
# T-3660 (owner 16 Nov 2026: "new indices nowhere visible"): the plain name each index has on screen, in the same order.
# The web reads this whole list (and INDEX_EXCHANGE) through the generated core/web/lib/index-list.js
# (scripts/ui_tokens.py), so every page that lists indices shows every recorded index; the short strip names are
# layout (ui/layout.json).
INDEX_LABELS = {"NIFTY": "NIFTY 50", "BANKNIFTY": "Bank NIFTY", "FINNIFTY": "Fin NIFTY", "MIDCPNIFTY": "Midcap NIFTY",
                "NIFTYNXT50": "NIFTY Next 50", "SENSEX": "SENSEX", "BANKEX": "BANKEX", "NIFTYFPI": "NIFTY FPI 150",
                "SENSEX50": "SENSEX 50"}


def index_spot_name(underlying: str | None) -> str | None:
    """The spot tradingsymbol for an F&O underlying: index aliases map ("NIFTY" -> "NIFTY 50"), stocks are unchanged."""
    if underlying is None:
        return None
    cleaned = str(underlying).strip().upper().split(":")[-1]
    return INDEX_SPOT_NAMES.get(cleaned, cleaned)


# T-905 / SSOT-02: the ONE home of index names. Every alias map in Python code is derived from INDEX_SPOT_NAMES here
# (signal_router, premarket_plan, ideas levels / card_risk / backtest_gate / staged / ban_gate / event_check, the
# selection pipeline); the desk's JS copy is checked against this file by core/tests/test_t905_index_names.js and a grep
# guard (ideas/tests/test_t905_index_names.py) fails on a new hard-coded alias dict elsewhere. The signal engine
# names indices by their spot tradingsymbol ("NIFTY FIN SERVICE", T-896), the ideas store by its daily key ("NIFTY_50"),
# Kite quotes by "NSE:NIFTY 50": all of these resolve to the F&O root (FINNIFTY ...).
INDEX_EXCHANGE = {"SENSEX": "BSE", "BANKEX": "BSE", "SENSEX50": "BSE"}   # every other index is NSE
BSE_INDEX_ROOTS = tuple(root for root in INDEX_SPOT_NAMES if INDEX_EXCHANGE.get(root) == "BSE")   # options on BFO


def _alias_forms(root: str, spot: str) -> set[str]:
    forms = {root, spot, spot.replace(" ", "_"), root.replace(" ", "_")}
    exchange = INDEX_EXCHANGE.get(root, "NSE")
    return forms | {f"{exchange}:{f}" for f in (root, spot)}


# alias (upper case) -> F&O root: NIFTY / "NIFTY 50" / NIFTY_50 / "NSE:NIFTY 50" -> NIFTY; "NIFTY FIN SERVICE" -> FINNIFTY
INDEX_ROOT_ALIASES = {form: root for root, spot in INDEX_SPOT_NAMES.items() for form in _alias_forms(root, spot)}
INDEX_ALIASES = frozenset(INDEX_ROOT_ALIASES)
# IdeaStore daily-bar key of each index (T-591: NIFTY keeps its historical "NIFTY_50"; every other index its root)
INDEX_DAILY_KEYS = {root: ("NIFTY_50" if root == "NIFTY" else root) for root in INDEX_SPOT_NAMES}


def option_exchange(underlying: str | None) -> str:
    """T-1256: the Kite F&O exchange of an option whose instrument-master row is not at hand: "BFO" (BSE F&O) for a
    BSE index (SENSEX, BANKEX per INDEX_EXCHANGE), "NFO" otherwise. A caller holding the instrument-master row uses
    its ``exchange`` column instead (Kite public list https://api.kite.trade/instruments/BFO, read 22 Oct 2026:
    SENSEX options are exchange BFO, segment BFO-OPT; NSE index and stock options are NFO, segment NFO-OPT)."""
    cleaned = str(underlying or "").strip().upper().split(":")[-1]
    root = INDEX_ROOT_ALIASES.get(cleaned, cleaned)
    return "BFO" if INDEX_EXCHANGE.get(root) == "BSE" else "NFO"


# T-3662 (owner 16 Nov 2026: "all index option details must be stored ... no restriction on any index"): the ONE rule of
# which config/instruments.yaml rows market-data builds and records an option chain for: every segment INDEX row that
# names its F&O root, by ``option_root`` (NSE rows the contract-facts refresh also reads) or ``kite_option_name`` (rows
# kept out of that refresh: BSE's SENSEX / BANKEX / SENSEX50 on BFO, NIFTYNXT50, NIFTYFPI). Read by market-data's chain
# builder, the ideas config context and scripts/ui_tokens.py (the web's index list), so none re-implements it.
CHAIN_ROOT_KEYS = ("option_root", "kite_option_name")


def chain_root(row: dict | None) -> str | None:
    """The F&O root whose option chain is recorded for one instruments.yaml row; None for a non-INDEX row or a row
    naming no root."""
    if not isinstance(row, dict) or str(row.get("segment") or "").strip().upper() != "INDEX":
        return None
    root = next((str(row[k]).strip().upper() for k in CHAIN_ROOT_KEYS if str(row.get(k) or "").strip()), None)
    return root or None


def chain_exchange(row: dict | None) -> str:
    """The Kite F&O exchange of a recorded chain row: its ``kite_option_exchange`` (NFO / BFO), else the index-name rule
    (option_exchange: BFO for a BSE index)."""
    named = str((row or {}).get("kite_option_exchange") or "").strip().upper()
    return named if named in ("NFO", "BFO") else option_exchange(chain_root(row))


def index_root(name: str | None) -> str | None:
    """The F&O root of an index in any alias form ("NIFTY FIN SERVICE", "NSE:NIFTY 50", "nifty_bank"); None for a
    stock or an unknown name (never guessed from a prefix)."""
    if name is None:
        return None
    return INDEX_ROOT_ALIASES.get(str(name).strip().upper())


def is_index(name: str | None) -> bool:
    return index_root(name) is not None


def option_is_index(underlying: str | None = None, tradingsymbol: str | None = None) -> bool | None:
    """T-3597: True for an index option, False for a stock option, from the contract's underlying (else the underlying
    its Kite tradingsymbol names); None when neither says (the expiry instant is then unknown: callers fail closed)."""
    name = (underlying or "").strip()
    if not name and tradingsymbol:
        name = ((parse_tradingsymbol(tradingsymbol) or {}).get("underlying") or "").strip()
    return is_index(name) if name else None


def index_daily_key(name: str | None) -> str | None:
    """IdeaStore daily-bar key of an index in any alias form ("NIFTY 50" -> "NIFTY_50", "NIFTY BANK" -> "BANKNIFTY");
    None for a stock."""
    root = index_root(name)
    return INDEX_DAILY_KEYS[root] if root else None


def ordinal(day: int) -> str:
    """1st 2nd 3rd 4th ... 11th 12th 13th ... 21st 22nd 23rd ... 31st."""
    suffix = "th" if 11 <= day % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def format_strike(strike) -> str:
    """22400.0 -> '22400', 22.5 -> '22.5', 1067.50 -> '1067.5'."""
    value = float(strike)
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _as_date(expiry) -> date | None:
    if expiry is None or expiry == "":
        return None
    if isinstance(expiry, datetime):
        return expiry.date()
    if isinstance(expiry, date):
        return expiry
    try:
        return date.fromisoformat(str(expiry)[:10])
    except ValueError:
        return None


def parse_tradingsymbol(tradingsymbol: str, underlying: str | None = None) -> dict | None:
    """Kite NFO/BFO tradingsymbol -> {style, underlying, year, month, day, strike, option_type}; None if unknown.

    ``style`` is WEEKLY, MONTHLY or FUTURE. ``day`` is known only for weekly options."""
    symbol = (tradingsymbol or "").strip().upper()
    if ":" in symbol:  # "NFO:NIFTY26O0622400CE"
        symbol = symbol.split(":", 1)[1]
    candidates = []
    root = (underlying or "").strip().upper()
    if root and symbol.startswith(root):
        candidates.append((root, symbol[len(root):]))
    for pattern in (_WEEKLY_TAIL, _MONTHLY_TAIL, _FUTURE_TAIL):
        match = re.match(_ROOT + pattern.pattern[1:], symbol)
        if match:
            candidates.append((match.group("root"), symbol[len(match.group("root")):]))
    for name, tail in candidates:
        if m := _WEEKLY_TAIL.match(tail):
            return {"style": "WEEKLY", "underlying": name, "year": 2000 + int(m["yy"]), "month": _WEEKLY_CODES[m["m"]],
                    "day": int(m["dd"]), "strike": float(m["strike"]), "option_type": m["type"]}
        if (m := _MONTHLY_TAIL.match(tail)) and m["mon"] in MONTHS:
            return {"style": "MONTHLY", "underlying": name, "year": 2000 + int(m["yy"]),
                    "month": MONTHS.index(m["mon"]) + 1, "day": None, "strike": float(m["strike"]),
                    "option_type": m["type"]}
        if (m := _FUTURE_TAIL.match(tail)) and m["mon"] in MONTHS:
            return {"style": "FUTURE", "underlying": name, "year": 2000 + int(m["yy"]),
                    "month": MONTHS.index(m["mon"]) + 1, "day": None, "strike": None, "option_type": "FUT"}
    return None


def kite_expiry_label(expiry) -> str | None:
    """2026-10-06 -> '6th Oct' (how Kite writes an expiry day)."""
    when = _as_date(expiry)
    return f"{ordinal(when.day)} {MONTHS[when.month - 1].title()}" if when else None


# T-3915 (live 19 Nov 2026: 'Buy NIFTYNXT50 DEC 72100 CE', 'Buy MIDCPNIFTY ...' on Ideas): the root Kite files an index's
# options under is an exchange code, not a name a trader says. NIFTY, SENSEX and BANKEX are the names already.
_TRADER_ROOT_NAMES = {root: label for root, label in INDEX_LABELS.items() if root not in ("NIFTY", "SENSEX", "BANKEX")}


def trader_name(name: str | None) -> str | None:
    """A contract's display name with an index's F&O root said as its plain name ('MIDCPNIFTY DEC 14100 CE' -> 'Midcap
    NIFTY DEC 14100 CE', 'NIFTYNXT50 ...' -> 'NIFTY Next 50 ...'); anything else is returned as it is. Pure."""
    text = str(name or "")
    root, _, rest = text.partition(" ")
    plain = _TRADER_ROOT_NAMES.get(root.upper())
    return f"{plain} {rest}".strip() if plain else name


def kite_display_name(underlying, expiry, strike, option_type, tradingsymbol=None, monthly=None) -> str:
    """Zerodha Kite display name: 'NIFTY 6th w OCT 22400 CE', 'NIFTY OCT 22400 CE', 'NIFTY OCT FUT'.

    Weekly vs monthly comes from the tradingsymbol pattern when it parses, else from ``monthly``, else the
    weekly style (with the day) is assumed. Missing expiry/strike/type are filled from the tradingsymbol.
    Equity (option_type None/EQ and no derivative symbol) returns the symbol unchanged."""
    parsed = parse_tradingsymbol(tradingsymbol, underlying) if tradingsymbol else None
    kind = str(option_type or (parsed or {}).get("option_type") or "").upper()
    name = str(underlying or (parsed or {}).get("underlying") or tradingsymbol or "").strip().upper()
    if kind not in {"CE", "PE", "FUT"}:
        return str(underlying or tradingsymbol or "").strip()
    when = _as_date(expiry)
    month = MONTHS[when.month - 1] if when else (MONTHS[parsed["month"] - 1] if parsed else None)
    if kind == "FUT":
        return " ".join(p for p in (name, month, "FUT") if p)
    day = when.day if when else (parsed or {}).get("day")
    if parsed and parsed["style"] in {"WEEKLY", "MONTHLY"}:
        is_monthly = parsed["style"] == "MONTHLY"
    elif monthly is not None:
        is_monthly = bool(monthly)
    else:
        is_monthly = False
    if strike is None and parsed:
        strike = parsed["strike"]
    parts = [name]
    if month:
        parts.append(month if is_monthly or day is None else f"{ordinal(day)} w {month}")
    if strike is not None:
        parts.append(format_strike(strike))
    parts.append(kind)
    return " ".join(parts)


def contract_name(tradingsymbol: Any, underlying: Any = None, display: Any = None) -> str | None:
    """T-3915 (live 17 Nov 2026: 134 Info rows read 'Buy BANKNIFTY26DEC62300CE' while Act now read 'Buy MIDCPNIFTY NOV
    14375 CE'): the one name a Desk row, an alert and the Day review give a contract (moved here from ideas.desk_view so the engine path does not reach the Desk view): its display name when served, else the Kite display name of
    its tradingsymbol (shared.contracts.kite_names: 'NIFTY 17th w NOV 25300 CE', 'BANKNIFTY DEC 62300 CE'), else the
    symbol as it is (a stock, an index); an index root is said as its plain name (T-3915 reopened: 'Midcap NIFTY
    DEC 14100 CE', not 'MIDCPNIFTY ...'). None when there is nothing to name."""
    if display:
        return trader_name(str(display))
    symbol = str(tradingsymbol or "").strip()
    if not symbol:
        return None
    parsed = parse_tradingsymbol(symbol, str(underlying or "") or None)
    return (trader_name(kite_display_name(parsed["underlying"], None, None, None, symbol))
            if parsed else symbol)


_SHORT_WEEKLY = re.compile(r"^(.+?) (\d{1,2})(?:st|nd|rd|th) w ([A-Z]{3}) (\d+(?:\.\d+)?) (CE|PE)\b(.*)$")
_SHORT_MONTHLY = re.compile(r"^(.+?) ([A-Z]{3}) (\d+(?:\.\d+)?) (CE|PE)\b(.*)$")
_SHORT_FUTURE = re.compile(r"^(.+?) ([A-Z]{3}) FUT$")
_SIDE_WORD = {"CE": "Call", "PE": "Put"}


def short_contract(name: Any) -> str:
    """T-4309 (live 20 Nov 2026: Portfolio risk said 'NIFTY NOV 25400 CE' while the Trades list said 'NIFTY Nov 25400
    Call'): the one short contract wording, the same as the web's shortContract
    (components/trades/trades-words.js): 'NIFTY 17th w NOV 25200 CE' -> 'NIFTY 17 Nov 25200 Call', 'NIFTY NOV 25200 PE' ->
    'NIFTY Nov 25200 Put', 'BANKNIFTY JAN FUT' -> 'Bank NIFTY Jan future' (trader_name). Anything else is returned
    unchanged. Pure."""
    text = str(trader_name(name) or "")
    cap = str.capitalize
    w = _SHORT_WEEKLY.match(text)
    if w:
        return f"{w[1]} {int(w[2])} {cap(w[3])} {w[4]} {_SIDE_WORD[w[5]]}{w[6]}"
    m = _SHORT_MONTHLY.match(text)
    if m:
        return f"{m[1]} {cap(m[2])} {m[3]} {_SIDE_WORD[m[4]]}{m[5]}"
    f = _SHORT_FUTURE.match(text)
    return f"{f[1]} {cap(f[2])} future" if f else text
