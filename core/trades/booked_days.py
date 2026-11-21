"""Owner 9 Nov 2026 ("refactor, not change"): the trading calendar's booked P&L by day (T-3089), moved back from git
(trades/fills_basis.py booked_by_day and PersonalTracker.booked_fills / booked_days before the 9 Nov Trades rebuild).
Every sell is booked on its own session, part-sales included, after that day's charges, from the fills the server's
store holds (read-only GET /kite/trade-journal, never a Kite call). Facts about your own trades; nothing written."""
from __future__ import annotations

import json
from datetime import datetime

from shared.session import IST
from shared.contracts.kite_session import PRIMARY_ACCOUNT
from trades.fills_basis import (_booked_segments, _order_split, build_legs, charges, contract_key, exit_source,
                                parse_fill, split_key, square_off_charge, tag_account)
from trades.personal_config import account_of_key, session_day
from trades.personal_rules import _parse
from shared.contracts.numeric import parse_number
from shared.observability.packed_read import packed_dicts


def _leg_day_charges(leg: dict, session_of, kind: str | None, product: str | None, exchange: str | None,
                     symbol: str | None, cfg: dict | None, square_off_cfg: dict | None) -> dict[str, float | None]:
    """Per session, the charges of this leg's orders of that session (a carried lot's earlier order is not one of them)
    plus Zerodha's square-off charge on a broker exit; None when a part is unknown."""
    by_day: dict[str, list[dict]] = {}
    for row in leg["fill_list"]:
        if not row.get("carried"):
            by_day.setdefault(session_of(row["time"]), []).append(row)
    out: dict[str, float | None] = {}
    for day, rows in by_day.items():
        orders, buy, sell = _order_split(rows)
        total = charges(kind, product, buy, sell, [round(v, 2) for v in orders.values()], cfg, "FILLS_ORDER_IDS_DAY",
                        exchange=exchange, tradingsymbol=symbol).get("total")
        rms = square_off_charge(exit_source(rows, product), square_off_cfg)
        extra = 0.0 if rms is None else rms.get("total")
        out[day] = None if total is None or extra is None else round(total + extra, 2)
    return out


def booked_by_day(fills: list[dict], session_of, kinds: dict[str, str] | None = None, cfg: dict | None = None,
                  square_off_cfg: dict | None = None, evidence: dict[str, list[tuple]] | None = None,
                  unusable: dict[str, int] | None = None) -> dict[str, dict]:
    """Per session, from the stored fills (oldest session the store holds onwards, so a carried leg's lots are its own
    fills): gross booked, charges of the day's orders, the sell orders and part-sales (a leg still open after that
    day), ``n_unpriced`` (an exit whose lot price is unknown, or an unusable stored fill: its known neighbours still
    count) and ``sold`` (the contracts "symbol|product" with an exit that day). Pure; ``session_of(iso time)`` -> day."""
    by_key: dict[str, list[dict]] = {key: [] for key in evidence or {}}
    for fill in fills:
        by_key.setdefault(contract_key(fill), []).append(fill)
    days: dict[str, dict] = {}

    def cell(day: str) -> dict:
        return days.setdefault(day, {"gross": 0.0, "charges": 0.0, "n_sells": 0, "n_part_sales": 0, "n_unpriced": 0,
                                     "n_charges_unknown": 0, "sold": set()})
    for key, rows in by_key.items():
        exchange, symbol, product = split_key(key)   # T-3398: a further account's key carries its id first
        for run, carry in _booked_segments(rows, (evidence or {}).get(key) or [], session_of):
            for leg in build_legs(run, {key: carry} if carry else None).get(key) or []:
                orders: dict[str, set] = {}
                for exit_ in leg["booked"]:
                    day = session_of(exit_["at"])
                    orders.setdefault(day, set()).add(exit_["order"])
                    if exit_["realised"] is None:
                        cell(day)["n_unpriced"] += 1
                    else:
                        cell(day)["gross"] += exit_["realised"]
                final = session_of(leg["exit_at"]) if leg["status"] == "CLOSED" else None
                for day, placed in orders.items():
                    cell(day)["n_sells"] += len(placed)
                    cell(day)["n_part_sales"] += day != final
                    cell(day)["sold"].add(f"{symbol}|{product}")
                paid = _leg_day_charges(leg, session_of, (kinds or {}).get(key), product, exchange, symbol, cfg,
                                        square_off_cfg)
                for day, total in paid.items():
                    if total is None:
                        cell(day)["n_charges_unknown"] += 1
                    else:
                        cell(day)["charges"] += total
    for day, count in (unusable or {}).items():
        if count:
            cell(day)["n_unpriced"] += count
    for one in days.values():
        one.update(gross=round(one["gross"], 2), charges=round(one["charges"], 2))
    return days


async def booked_fills(tracker, now: datetime, account: str = PRIMARY_ACCOUNT) -> dict | None:
    """T-3089: every fill the server's store holds up to ``now``, for the calendar's booked P&L: {"fills", "unusable"
    (per session, fills that cannot be parsed)}. The sessions come from the store's own list; earlier sessions are
    read once per read day (``_session_fills``), today's at each read. None when the store cannot be read.
    T-3398: the fills of ONE Kite ``account`` (its own store; a further account's fills carry its ``account_id``)."""
    today = now.astimezone(IST).date().isoformat()
    fills, unusable = [], {}
    async with tracker._client() as client:
        body = await tracker._stored_journal(client, today, account)
        if body is None:
            return None
        listed = {s for s in body.get("available_sessions") or [] if isinstance(s, str) and s < today}
        for session in sorted(listed):
            parsed = await tracker._session_fills(client, session, today, account)
            if parsed is None:
                return None
            fills += [f for f in parsed if f is not None]
            unusable[session] = sum(1 for f in parsed if f is None)
    parsed = [tag_account(parse_fill(r), None if account == PRIMARY_ACCOUNT else account) for r in body["items"]]
    return {"fills": fills + [f for f in parsed if f is not None],
            "unusable": {**unusable, today: sum(1 for f in parsed if f is None)}}

def booked_days(tracker, stored: dict, account: str = PRIMARY_ACCOUNT) -> dict[str, dict]:
    """T-3089: booked_by_day over ``booked_fills``, with what only the leg records know: each contract's
    kind (for the charges) and the quantity and price Kite carried into a day (``carry_day``). SUPERSEDED records
    (audited repair T-407) say nothing. T-3398: only ``account``'s records (two accounts are never one calendar)."""
    tracker.initialize()
    with tracker.repo.connect() as conn:
        rows = packed_dicts(conn, "SELECT payload FROM personal_positions")   # T-4303: one SQLite step, not a turn per leg
    kinds: dict[str, str] = {}
    evidence: dict[str, list[tuple]] = {}
    for pos in (json.loads(r["payload"]) for r in rows):
        key = pos.get("position_key")
        if not key or pos.get("status") == "SUPERSEDED" or account_of_key(key) != account:
            continue
        kinds[key] = pos.get("kind") or kinds.get(key)
        carry = pos.get("carry_day") or {}
        quantity = abs(int(parse_number(carry.get("quantity")) or 0))
        if carry.get("day") and quantity:
            signed = quantity if pos.get("side") == "BUY" else -quantity
            evidence.setdefault(key, []).append((carry["day"], signed, parse_number(carry.get("carry_price"))))
    return booked_by_day(stored["fills"], lambda at: session_day(_parse(at), tracker.cfg), kinds,
                                     tracker._costs_cfg(), tracker._square_off_charge_cfg(), evidence, stored["unusable"])
