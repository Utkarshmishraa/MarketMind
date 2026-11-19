"""Mutual funds per Kite account: Kite's own fund holdings and SIPs, read only.

Source: Kite Connect v3 mutual funds docs, https://kite.trade/docs/connect/v3/mutual-funds/ (retrieved 2026-11-14).
GET /mf/holdings: folio, fund, tradingsymbol (the ISIN), average_price (allotted NAV), last_price (last available NAV),
last_price_date (the day that NAV is for), pnl (net returns on the last NAV), quantity (units).
GET /mf/sips: sip_id, fund, tradingsymbol, status (ACTIVE / PAUSED / CANCELLED), frequency (monthly / weekly /
quarterly), instalment_amount, transaction_type (BUY / SELL), next_instalment, instalment_day, ... .
Both are GET "Retrieve" reads; the API takes no fund orders (placing one is never called here).

Each account is read on its own key and budget through market-data's one Kite caller (insight_data_client.account,
pinned like the holdings auctions), at most once per _TTL_SECONDS in session and once per quiet spell off-market.
Kite's pnl, last_price and last_price_date are used as Kite sent them; the only sums are the card's totals (value =
units x Kite's NAV per fund, as the stock holdings; P&L = Kite's pnl added up). Bodies are never logged."""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone

from shared.contracts import kite_session
from src.services import market_state_service

_log = logging.getLogger(__name__)

# T-4146: a fund's NAV changes once a day and the book only when the owner places a fund order elsewhere, while each read
# is two Kite calls (404 ms median live, 17-19 Nov 2026): kept 15 minutes, not 1. UNCALIBRATED technical value.
_TTL_SECONDS = 900
_CACHE: dict[str, dict] = {}
_FREQUENCIES = ("monthly", "weekly", "quarterly")


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _rows(answer) -> list[dict] | None:
    """Kite's list, or None when the answer is not a list of rows (a failed read, never "no funds")."""
    if not isinstance(answer, list) or not all(isinstance(row, dict) for row in answer):
        return None
    return answer


def fund_row(raw: dict) -> dict:
    """One fund as Kite sent it; ``value`` is units x Kite's NAV (None when either is missing)."""
    units, nav = _num(raw.get("quantity")), _num(raw.get("last_price"))
    return {"fund": str(raw.get("fund") or raw.get("tradingsymbol") or ""), "isin": str(raw.get("tradingsymbol") or ""),
            "folio": raw.get("folio"), "units": units, "averageNav": _num(raw.get("average_price")), "nav": nav,
            "navDate": str(raw.get("last_price_date") or "") or None, "pnl": _num(raw.get("pnl")),
            "value": units * nav if units is not None and nav is not None else None}


def sip_row(raw: dict) -> dict:
    return {"fund": str(raw.get("fund") or raw.get("tradingsymbol") or ""), "isin": str(raw.get("tradingsymbol") or ""),
            "status": str(raw.get("status") or "").upper(), "frequency": str(raw.get("frequency") or "").lower(),
            "side": str(raw.get("transaction_type") or "BUY").upper(), "amount": _num(raw.get("instalment_amount")),
            "nextInstalment": str(raw.get("next_instalment") or "") or None,
            "instalmentDay": raw.get("instalment_day") if isinstance(raw.get("instalment_day"), int) else None}


def summary(funds: list[dict], sips: list[dict]) -> dict:
    """The card's totals: value and P&L of the funds Kite valued (a fund with no value is counted, not guessed), the
    NAV dates Kite sent, and the active buy SIPs' commitment per frequency (monthly is never made from weekly)."""
    valued = [f for f in funds if f["value"] is not None]
    pnl_known = [f for f in funds if f["pnl"] is not None]
    dates = sorted({f["navDate"] for f in funds if f["navDate"]})
    active = [s for s in sips if s["status"] == "ACTIVE" and s["side"] == "BUY"]
    commitment = {freq: sum(s["amount"] for s in active if s["frequency"] == freq and s["amount"] is not None)
                  for freq in _FREQUENCIES if any(s["frequency"] == freq for s in active)}
    return {"funds": len(funds), "value": sum(f["value"] for f in valued) if valued else None,
            "unvalued": len(funds) - len(valued), "pnl": sum(f["pnl"] for f in pnl_known) if pnl_known else None,
            "navDates": dates, "activeSips": len(active),
            "pausedSips": sum(1 for s in sips if s["status"] == "PAUSED"), "commitment": commitment}


def read_account(account_id: str, now: datetime | None = None) -> dict:
    """One account's mutual funds: {ok, funds, sips, summary, readAt} or {ok: False, detail} (never an empty book)."""
    final = market_state_service.settled_since(now or datetime.now(timezone.utc))
    kept = _CACHE.get(account_id)
    if kept and ((time.time() - kept["at"]) < _TTL_SECONDS or (final is not None and kept["final_for"] == final)):
        return kept["answer"]
    from src.services import insight_data_client as gw
    try:
        holdings = _rows(gw.account("mf_holdings", account=account_id))
        sips = _rows(gw.account("mf_sips", account=account_id))
    except gw.GatewayReadError as exc:
        _log.info("mutual_funds_unread account=%s status=%s", account_id, exc.status)
        logged_out = exc.status in ("TOKEN_EXPIRED", "UNCONFIGURED")
        return {"ok": False, "loggedIn": False if logged_out else None,
                "detail": "Not logged in to Kite" if logged_out else "Kite's fund read failed"}
    if holdings is None or sips is None:
        return {"ok": False, "loggedIn": None, "detail": "Kite's fund answer was not a list"}
    funds, plans = [fund_row(r) for r in holdings], [sip_row(r) for r in sips]
    answer = {"ok": True, "funds": funds, "sips": plans, "summary": summary(funds, plans),
              "readAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _CACHE[account_id] = {"answer": answer, "at": time.time(), "final_for": final}
    return answer


def mutual_funds(choice: str | None = None, now: datetime | None = None) -> dict:
    """Every account the choice covers (none = every registered account, registry order), each on its own read and
    never added together. Raises ValueError for a choice that names no account."""
    ids = kite_session.account_ids() if choice is None else kite_session.account_scope(choice)
    return {"provider": "KITE", "accounts": [{**kite_session.account_meta(i), **read_account(i, now)} for i in ids]}
