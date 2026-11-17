"""Option contract search over the watch catalogue already in memory (ideas/watch_market.py rows; no Kite call per
keystroke). Used by the Research page's search box (GET /api/ideas/watch/search): a contract found opens on Charts.
WATCH ONLY: never an idea, an approval, a size or an order.
"""
from __future__ import annotations

import re
from datetime import date

SEARCH_LIMIT = 25   # contracts listed per search (display only)
_MONTHS = {"JAN": 1, "JANUARY": 1, "FEB": 2, "FEBRUARY": 2, "MAR": 3, "MARCH": 3, "APR": 4, "APRIL": 4, "MAY": 5,
           "JUN": 6, "JUNE": 6, "JUL": 7, "JULY": 7, "AUG": 8, "AUGUST": 8, "SEP": 9, "SEPT": 9, "SEPTEMBER": 9,
           "OCT": 10, "OCTOBER": 10, "NOV": 11, "NOVEMBER": 11, "DEC": 12, "DECEMBER": 12}
_GLUED = re.compile(r"(\d)(CE|PE|CALL|PUT)\b")   # a strike glued to its side ("4000CE", "4000ce")


def contract_label(underlying: str, expiry: str, strike: float, option_type: str) -> str:
    """'NIFTY 3 Nov 2026 22750 CE'."""
    when = date.fromisoformat(expiry)
    return f"{underlying} {when.day} {when.strftime('%b')} {when.year} {strike:g} {option_type}"


def search(rows: list[dict] | None, query: str, today: date, limit: int = SEARCH_LIMIT) -> list[dict]:
    """Option contracts of the catalogue matching ``query`` ("NIFTY 22750 CE", "banknifty 51000 pe nov", "nifty 3 nov
    22750"): the name (exact, else prefix), a strike, CE/PE, a month and a day of month. Unexpired only, nearest expiry
    first, then strike. [] for an empty query."""
    text = str(query or "").upper().strip()
    # T-3826 (owner 17 Nov 2026: "bse nov 4000 ce no able to find on kite app"; "BSE26NOV4000CE" found nothing): the
    # exact trading code (with or without "NFO:" / "BFO:", any case, spaces) finds its contract first
    code = re.sub(r"\s+", "", text.split(":", 1)[1] if re.match(r"^[A-Z]{2,4}:", text) else text)
    if code and (hit := [r for r in rows or [] if str(r.get("symbol") or "").upper() == code]):
        return _shaped(hit, today, limit)
    text = _GLUED.sub(r"\1 \2", text)   # "4000CE" -> "4000 CE"
    words = re.findall(r"[A-Z0-9&\-]+(?:\.\d+)?", text.replace("BANK NIFTY", "BANKNIFTY").replace("FIN NIFTY", "FINNIFTY")
                       .replace("MIDCAP NIFTY", "MIDCPNIFTY"))
    if not words:
        return []
    names, numbers, side, month = [], [], None, None
    for w in words:
        if w in ("CE", "CALL"):
            side = "CE"
        elif w in ("PE", "PUT"):
            side = "PE"
        elif w in _MONTHS:
            month = _MONTHS[w]
        elif re.fullmatch(r"\d+(?:ST|ND|RD|TH)?", w):
            numbers.append(int(re.sub(r"\D", "", w)))
        elif re.fullmatch(r"\d+\.\d+", w):
            numbers.append(float(w))
        else:
            names.append(w)
    options = [r for r in rows or [] if r.get("option_type") in ("CE", "PE") and r.get("expiry")
               and str(r["expiry"])[:10] >= today.isoformat()]
    if names:
        name = names[0]
        exact = [r for r in options if str(r.get("underlying") or "").upper() == name]
        options = exact or [r for r in options if str(r.get("underlying") or "").upper().startswith(name)]
    if side:
        options = [r for r in options if r["option_type"] == side]
    if month:
        options = [r for r in options if int(str(r["expiry"])[5:7]) == month]
    strikes = [n for n in numbers if n > 31]
    days = [n for n in numbers if isinstance(n, int) and n <= 31]
    if strikes:
        options = [r for r in options if any(abs(float(r.get("strike") or 0) - s) < 1e-6 for s in strikes)]
    if days:
        options = [r for r in options if int(str(r["expiry"])[8:10]) in days]
    return _shaped(options, today, limit)


def _shaped(rows: list[dict], today: date, limit: int) -> list[dict]:
    """The found option contracts, unexpired only, nearest expiry first, then strike, as the search answers them."""
    options = [r for r in rows if r.get("option_type") in ("CE", "PE") and r.get("expiry")
               and str(r["expiry"])[:10] >= today.isoformat()]
    options.sort(key=lambda r: (str(r["expiry"])[:10], str(r.get("underlying")), float(r.get("strike") or 0),
                                r["option_type"]))
    out = []
    for r in options[:max(1, int(limit))]:
        underlying, expiry, strike = str(r.get("underlying") or "").upper(), str(r["expiry"])[:10], float(r["strike"])
        out.append({"instrument_token": r["instrument_token"], "tradingsymbol": r.get("symbol"),
                    "underlying": underlying, "expiry": expiry, "strike": strike,
                    "option_type": r["option_type"], "lot_size": r.get("lot_size"), "exchange": r.get("exchange"),
                    "label": contract_label(underlying, expiry, strike, r["option_type"])})
    return out
