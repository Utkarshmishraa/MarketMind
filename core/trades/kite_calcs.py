"""T-3397 (owner 12 Nov 2026: use the new Kite reads smartly): three market-data reads put on the Trades page and the
Dashboard, in plain words, through the trades service (the browser reaches them only under /api/trades/personal, which
is the owner's alone):

  * the charges check: market-data's GET /api/kite/charges/today (Kite's charges calculation of the day's fills against
    THE modelled charges, market_data/kite_charges.py) -> the day's totals, the biggest difference and the rows Kite
    priced that the model cannot (UNMODELLED) or that did not match (UNMATCHED), said plainly;
  * the hedged pair's margin: market-data's GET /api/kite/basket-margin (Kite's basket margin calculation,
    market_data/basket_margin.py) for the legs of each protective hedge (trades.hedges groups): the pair's margin and
    the hedge benefit; kept a while, read in the background, "not read" with the reason when unavailable. trades.hedges
    stays pure: this module only adds the ``margin`` block to a group;
  * your Kite alerts: market-data's GET /api/account/alerts (+ the trigger history of the triggered ones) -> name,
    condition, on/off and when it last triggered.

Every figure is Kite's or the model's as market-data answers it; nothing is recomputed here beyond picking the biggest
difference. Read only: a calculation or a read; nothing places, modifies or cancels an order, and no Kite alert is
created, changed or deleted.

T-3849 (17 Nov 2026: the charges check and the Kite alerts gave Account B's one answer, unlabelled, under A, B and Both):
both routes take the page's account choice (``?account=a|b|both``; none = the main book's) and ask market-data for
THAT account by name (``account=<id>``: Kite read on that account's own key, never another account's key in its place).
Every answer names its ``account``; Both is each account's own answer under ``accounts``, side by side, never one mixed
total."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Callable

import httpx
from fastapi import APIRouter, HTTPException, Query

from shared.contracts import market_data_client
from shared.contracts.kite_api_catalogue import CALCULATION_LEGS
from shared.contracts.kite_names import kite_display_name, parse_tradingsymbol, trader_name
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, BOTH, account_meta, account_scope
from shared.contracts.strategy_math import MARGIN_NOTE
from shared.observability.service_token import service_headers
from trades import kite_charges_log
from trades.personal_rules import _fmt_price, _fmt_rupees
from shared.contracts.numeric import parse_number

log = logging.getLogger(__name__)

CHARGES_PATH = "/api/kite/charges/today"
ALERTS_PATH = "/api/account/alerts"
CHARGES_ROUTE = "/api/trades/personal/kite-charges"
ALERTS_ROUTE = "/api/trades/personal/kite-alerts"
CACHE_SECONDS = 60.0          # the charges and alerts answers (market-data keeps Kite's for 30 s itself)
MARGIN_SECONDS = 120.0        # a pair's margin moves with the price; one Kite calculation per pair per 2 minutes
HISTORY_READS = 5             # at most this many alerts' trigger histories per alerts read (the latest triggered)
PRODUCTS = frozenset({"CNC", "NRML", "MIS"})
CALLER = {"X-MarketMind-Caller": "trades-kite-calcs"}

# market-data's fixed outcome codes (market_data/order_margin.py and friends) -> plain words
CODE_WORDS = {"SESSION_INVALID": "Kite is not logged in", "KITE_NOT_CONFIGURED": "Kite is not set up on this machine",
              "KITE_CHARGES_UNAVAILABLE": "Kite did not answer", "KITE_BASKET_MARGIN_UNAVAILABLE": "Kite did not answer",
              # T-3418: the owner switched this Kite read off (System > Kite and accounts > Kite API list)
              "KITE_READ_SWITCHED_OFF": "switched off by the owner (System > Kite and accounts)"}
PART_WORDS = {"stt": "STT", "exchange": "exchange charges", "sebi": "SEBI fee", "brokerage": "brokerage",
              "stamp_duty": "stamp duty", "gst": "GST"}
ATTRIBUTE_WORDS = {"LastTradedPrice": "last price", "HighPrice": "day high", "LowPrice": "day low",
                   "OpenPrice": "open", "ClosePrice": "close", "DayChange": "day change", "DayChangePercent": "day change %"}
STATUS_WORDS = {"enabled": "on", "disabled": "off"}
OPERATOR_WORDS = {">=": "at or above", "<=": "at or below", ">": "above", "<": "below", "==": "at"}


def why_not(status: int | None, body) -> str:
    """The plain reason a market-data read gave no answer."""
    code = body.get("detail") if isinstance(body, dict) and isinstance(body.get("detail"), str) else None
    if code in CODE_WORDS:
        return CODE_WORDS[code]
    return f"market-data answered HTTP {status}" if status else "market-data did not answer"


def not_read(reason: str) -> dict:
    return {"state": "not_read", "word": "not read", "reason": reason}


# ── the charges check ──
def _name(row: dict) -> str:
    """'BUY 65 NIFTY NOV 25150 CE': the order by its display name, never the raw trading code (T-3915)."""
    symbol = str(row.get("tradingsymbol") or "")
    parsed = parse_tradingsymbol(symbol)
    contract = trader_name(kite_display_name(parsed["underlying"], None, None, None, symbol)) if parsed else symbol
    return f"{row.get('transaction_type') or ''} {row.get('quantity') or ''} {contract}".strip()


def charges_check(body: dict) -> dict:
    """market-data's charges comparison -> the card: the day's totals, the biggest difference and plain notes. Pure."""
    summary = body.get("summary") if isinstance(body.get("summary"), dict) else {}
    orders = [r for r in body.get("orders") or [] if isinstance(r, dict)]
    day = str(body.get("fetched_at") or "")[:10] or None
    rows, notes = [], []
    for r in orders:
        status = str(r.get("status") or "")
        row = {"name": _name(r), "status": status}
        if status == "OK":
            kite, ours, diff = (r.get(k) or {} for k in ("kite", "model", "diff"))
            row.update(kite=parse_number(kite.get("total")), ours=parse_number(ours.get("total")), diff=parse_number(diff.get("total")))
            parts = [(k, parse_number(diff.get(k))) for k in PART_WORDS if parse_number(diff.get(k)) is not None]
            top = max(parts, key=lambda p: abs(p[1]), default=None)
            row["most_in"] = PART_WORDS[top[0]] if top and top[1] else None
            row["word"] = "matches" if not row["diff"] else "differs"
        elif status == "UNMODELLED":
            row.update(kite=parse_number((r.get("kite") or {}).get("total")), ours=None, diff=None,
                       word="our model cannot price it")
        else:
            row.update(kite=None, ours=None, diff=None, word="Kite's answer did not match this order")
        rows.append(row)
    priced = [r for r in rows if r["status"] == "OK"]
    biggest = max((r for r in priced if r["diff"]), key=lambda r: abs(r["diff"]), default=None)
    unmodelled, unmatched = int(summary.get("unmodelled") or 0), int(summary.get("unmatched") or 0)
    if unmodelled:
        notes.append(f"{unmodelled} order{'s' if unmodelled != 1 else ''} our model cannot price (Kite priced "
                     f"{'them' if unmodelled != 1 else 'it'}); left out of the totals")
    if unmatched:
        notes.append(f"{unmatched} order{'s' if unmatched != 1 else ''} Kite's answer did not match; left out of the "
                     "totals")
    kite_total, ours_total, gap = (parse_number(summary.get(k)) for k in ("kite_total", "model_total", "diff"))
    if not orders:
        headline = "No fills today: nothing to check"
    elif not priced:
        headline = "No order could be compared"
    else:
        side = "more than" if gap and gap > 0 else "less than" if gap and gap < 0 else "the same as"
        headline = (f"Kite charged {_fmt_rupees(kite_total, signed=False)} on {len(priced)} order"
                    f"{'s' if len(priced) != 1 else ''}; our model said {_fmt_rupees(ours_total, signed=False)}"
                    + (f", {_fmt_rupees(abs(gap), signed=False)} {side} Kite" if gap else ", the same"))
    return {"state": "ok", "day": day, "headline": headline, "kite_total": kite_total, "ours_total": ours_total,
            "diff": gap, "diff_pct": parse_number(summary.get("diff_pct")), "priced": len(priced), "unmodelled": unmodelled,
            "unmatched": unmatched, "notes": notes, "rows": rows,
            "biggest": None if biggest is None else {**biggest, "line": (
                f"Biggest difference: {biggest['name']}: Kite {_fmt_rupees(biggest['kite'], signed=False)}, ours "
                f"{_fmt_rupees(biggest['ours'], signed=False)} ({_fmt_rupees(biggest['diff'])}"
                + (f", mostly {biggest['most_in']}" if biggest.get("most_in") else "") + ")")},
            "basis": "Kite's charges calculation of today's fills (its contract note) against our charges model; "
                     "Kite checks today's fills only",
            "fetched_at": body.get("fetched_at")}


# ── your Kite alerts ──
def _side_of(prefix: str, a: dict) -> str:
    return str(a.get(f"{prefix}_tradingsymbol") or "")


def condition(a: dict) -> str:
    """'NIFTY 50 last price at or above 26,000.00' from Kite's alert fields; '' when Kite gave none."""
    lhs = _side_of("lhs", a)
    attr = ATTRIBUTE_WORDS.get(str(a.get("lhs_attribute") or ""), str(a.get("lhs_attribute") or "").lower())
    op = OPERATOR_WORDS.get(str(a.get("operator") or ""), str(a.get("operator") or ""))
    if str(a.get("rhs_type") or "") == "instrument":
        rhs_attr = ATTRIBUTE_WORDS.get(str(a.get("rhs_attribute") or ""), str(a.get("rhs_attribute") or "").lower())
        rhs = f"{_side_of('rhs', a)} {rhs_attr}".strip()
    else:
        value = parse_number(a.get("rhs_constant"))
        rhs = _fmt_price(value) if value is not None else str(a.get("rhs_constant") or "")
    return " ".join(p for p in (lhs, attr, op, rhs) if p)


def last_triggered(history) -> str | None:
    """The newest trigger time of one alert's history (Kite's ``created_at`` per trigger), or None."""
    times = [str(h.get("created_at")) for h in history or [] if isinstance(h, dict) and h.get("created_at")]
    return max(times) if times else None


def alerts_list(alerts, histories: dict | None = None) -> dict:
    """Kite's alert list -> the card's rows (deleted ones left out), triggered first then by name. Pure."""
    histories = histories or {}
    rows = []
    for a in alerts or []:
        if not isinstance(a, dict) or str(a.get("status") or "").lower() == "deleted":
            continue
        status = str(a.get("status") or "").lower()
        count = int(parse_number(a.get("alert_count")) or 0)
        rows.append({"id": str(a.get("uuid") or ""), "name": str(a.get("name") or "unnamed alert"),
                     "condition": condition(a), "status": STATUS_WORDS.get(status, status or "not known"),
                     "why_off": str(a.get("disabled_reason") or "") or None, "times": count,
                     "last_triggered": histories.get(str(a.get("uuid") or "")),
                     "kind": "places a basket order on trigger" if str(a.get("type") or "") == "ato" else None})
    rows.sort(key=lambda r: r["name"].lower())
    rows.sort(key=lambda r: r["last_triggered"] or "", reverse=True)   # stable: the latest triggered first
    on = sum(r["status"] == "on" for r in rows)
    return {"state": "ok", "rows": rows, "headline": (f"{len(rows)} alert{'s' if len(rows) != 1 else ''} on Kite, "
                                                      f"{on} on" if rows else "No alert set on Kite"),
            "basis": "your alerts as Kite lists them (read only: set or change them on Kite)"}


# ── reading market-data (the routes) ──
class _Kept:
    """One answer per key, kept CACHE_SECONDS (a failed read too, so a down Kite is not asked on every view)."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self.seconds, self.clock, self.values = seconds, clock, {}

    def get(self, key):
        hit = self.values.get(key)
        return hit[1] if hit and self.clock() - hit[0] < self.seconds else None

    def put(self, key, value):
        self.values[key] = (self.clock(), value)
        return value


async def _get(client: httpx.AsyncClient, path: str, params=None) -> tuple[int | None, object]:
    try:
        response = await client.get(f"{market_data_client.base_url()}{path}", params=params,
                                    headers={**service_headers(), **CALLER})
        try:
            body = response.json()
        except ValueError:
            body = None
        return response.status_code, body
    except httpx.HTTPError as exc:
        log.warning("kite_calcs_read_failed path=%s error=%s", path, type(exc).__name__)
        return None, None


async def read_charges(client: httpx.AsyncClient, account: str) -> dict:
    """One Kite account's charges check (T-3849: market-data reads that account's fills and calculation on its key)."""
    status, body = await _get(client, CHARGES_PATH, {"account": account})
    if status != 200 or not isinstance(body, dict):
        return not_read(why_not(status, body))
    try:   # T-3370 (a): every check is kept (append-only) so modelled vs Kite can be compared over time
        added = await asyncio.to_thread(kite_charges_log.record, body)
        log.info("kite_charges_log_recorded rows=%d", added)
    except Exception as exc:   # noqa: BLE001 - logged; the check is still answered (recording is a side record)
        log.warning("kite_charges_log_failed error=%s", type(exc).__name__)
    return charges_check(body)


async def read_alerts(client: httpx.AsyncClient, account: str, known: dict | None = None) -> dict:
    """``known``: (alert id, trigger count) -> its last trigger time, kept across reads. T-3605 (slow list 14 Nov 2026:
    p50 259 ms, p95 347 ms, budget 300): every read past the 60 s keep asked Kite for each triggered alert's history
    again, one after the other, though a history only grows when the alert triggers, and then its count rises. A
    history is now read only for a count not seen before; the Kite calls per read drop from 1 + triggered to 1."""
    known = {} if known is None else known
    status, body = await _get(client, ALERTS_PATH, {"account": account})   # T-3849: that account's alerts
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("data"), list):
        return not_read(why_not(status, body))
    alerts = [a for a in body["data"] if isinstance(a, dict)]
    triggered = sorted((a for a in alerts if (parse_number(a.get("alert_count")) or 0) > 0 and a.get("uuid")
                        and str(a.get("status") or "").lower() != "deleted"),
                       key=lambda a: str(a.get("updated_at") or ""), reverse=True)[:HISTORY_READS]
    histories = {}
    for a in triggered:
        key = (account, str(a["uuid"]), int(parse_number(a.get("alert_count")) or 0))
        if key not in known:
            h_status, h_body = await _get(client, f"{ALERTS_PATH}/{a['uuid']}/history", {"account": account})
            if h_status != 200 or not isinstance(h_body, dict):
                continue   # not kept: asked again on the next read
            known[key] = last_triggered(h_body.get("data"))
        histories[key[1]] = known[key]
    return {**alerts_list(alerts, histories), "as_of": body.get("as_of")}


def kite_calcs_router(clock: Callable[[], float] = time.monotonic, transport: httpx.AsyncBaseTransport | None = None):
    """GET CHARGES_ROUTE and ALERTS_ROUTE: the charges check and your Kite alerts of the chosen account(s), each account's
    answer kept CACHE_SECONDS."""
    router = APIRouter()
    kept = _Kept(CACHE_SECONDS, clock)
    # T-3605: (account, alert id, trigger count) -> last triggered
    known_triggers: dict[tuple[str, str, int], str | None] = {}

    async def answer(key: tuple[str, str], read) -> dict:
        hit = kept.get(key)
        if hit is not None:
            return hit
        async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(8.0, connect=1.0)) as client:
            value = await read(client)
        return kept.put(key, {**value, "account": account_meta(key[1]),
                              "read_at": datetime.now(timezone.utc).isoformat()})

    async def per_account(name: str, choice: str | None, read) -> dict:
        """One account's answer (named), or Both: each account's own answer under ``accounts``."""
        try:
            ids = account_scope(choice)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        answers = [await answer((name, one), lambda client, one=one: read(client, one)) for one in ids]
        if (choice or "").strip().lower() != BOTH:
            return answers[0]
        return {"state": "accounts", "accounts": answers, "read_at": datetime.now(timezone.utc).isoformat()}

    @router.get(CHARGES_ROUTE)
    async def kite_charges(account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict:
        """Today's fills of the chosen account: Kite's charges against our model, in plain words (read only; a
        calculation)."""
        return await per_account("charges", account, read_charges)

    @router.get(ALERTS_ROUTE)
    async def kite_alerts(account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict:
        """The chosen account's Kite alerts: name, condition, on/off, last triggered (read only)."""
        return await per_account("alerts", account, lambda client, one: read_alerts(client, one, known_triggers))

    return router


# ── the hedged pair's margin ──
def _leg_accounts(group: dict, items_by_id: dict) -> set[str]:
    """The tracked-account ids of a group's legs ("" for a leg of the main book: it carries no ``account`` tag)."""
    tags = [(items_by_id.get(str(leg_id)) or {}).get("account") for leg_id in group.get("legs") or []]
    return {str(tag.get("id") or "") if isinstance(tag, dict) else "" for tag in tags}


def basket_account(group: dict, items_by_id: dict) -> str | None:
    """T-3853: the Kite account whose own key prices the group's legs: a tracked account's id (the legs' ``account``
    tag); None for the main book's legs (market-data's default key, as before)."""
    ids = _leg_accounts(group, items_by_id)
    return (next(iter(ids)) or None) if len(ids) == 1 else None


def basket_legs(group: dict, items_by_id: dict) -> tuple[list[str] | None, str | None]:
    """The basket-margin legs (EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT) of one hedge group, or (None, plain reason).
    T-3853 (live 17 Nov: Account A's pair said "a tracked account's pair: Kite's margin is read for your own account
    only" with A's key logged in): a tracked account's legs are asked too, on that account's own key (basket_account);
    only legs of two accounts in one group are refused (a margin is one account's)."""
    if len(_leg_accounts(group, items_by_id)) > 1:
        return None, "the legs are in two Kite accounts: Kite's margin is one account's"
    specs = []
    for leg_id in group.get("legs") or []:
        item = items_by_id.get(str(leg_id)) or {}
        qty = abs(int(parse_number(item.get("quantity")) or 0))
        side = "SELL" if str(item.get("side") or "").upper() == "SELL" or (parse_number(item.get("quantity")) or 0) < 0 else "BUY"
        product = str(item.get("product") or "").upper()
        if product not in PRODUCTS:
            return None, "a leg has no exchange, symbol, quantity or product to ask Kite with"
        try:   # T-3527: the one leg format (market_data_client.basket_leg_spec)
            specs.append(market_data_client.basket_leg_spec(item.get("exchange"), item.get("tradingsymbol"), side, qty,
                                                            product))
        except ValueError:
            return None, "a leg has no exchange, symbol, quantity or product to ask Kite with"
    low, high = CALCULATION_LEGS   # T-3551: one leg up to an account's open book
    if not low <= len(specs) <= high:
        return None, f"Kite's basket margin takes {low} to {high} legs"
    return specs, None


def margin_block(body: dict, pair: bool = True) -> dict:
    """market-data's basket margin -> the card's lines. Pure. T-3853 (live 17 Nov: "Margin for the pair ...; the
    legs alone ..., so the hedge saves Rs 0.00" for five single calls and no pair): ``pair`` False = legs that are not
    one hedged pair (an account's open legs): "Margin for these legs", and a saving is said only when there is one."""
    initial, final, benefit = (parse_number(body.get(k)) for k in ("initial", "final", "benefit"))
    if pair:
        line = (f"Margin for the pair {_fmt_rupees(final, signed=False)}; the legs alone "
                f"{_fmt_rupees(initial, signed=False)}, so the hedge saves {_fmt_rupees(benefit, signed=False)}")
    else:
        line = f"Margin for these legs {_fmt_rupees(final, signed=False)}" + (
            f"; each leg alone adds up to {_fmt_rupees(initial, signed=False)}, so holding them together saves "
            f"{_fmt_rupees(benefit, signed=False)}" if benefit is not None and benefit > 0 else "")
    return {"state": "ok", "margin": final, "without_hedge": initial, "benefit": benefit, "line": line,
            "basis": f"Kite's basket margin calculation of {'the pair' if pair else 'these legs'} at the market price now "
                     "(a calculation; nothing is ordered)",
            "note": MARGIN_NOTE, "fetched_at": body.get("fetched_at")}


class BasketMargins:
    """The pairs' margins, read off the view's build: a kept answer is served at once (MARGIN_SECONDS), a missing or
    old one is read by ONE background thread per pair and ``on_new`` is called when it lands, so the view is rebuilt.
    Until the first answer the block says "being read"."""

    def __init__(self, on_new: Callable[[], None] = lambda: None, clock: Callable[[], float] = time.monotonic,
                 transport: httpx.BaseTransport | None = None, spawn=None):
        self.on_new, self.clock, self.transport = on_new, clock, transport
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, name="basket-margin", daemon=True).start())
        self._kept: dict[tuple, tuple[float, dict]] = {}
        self._reading: set[tuple] = set()
        self._lock = threading.Lock()

    def _read(self, legs: list[str], account: str | None = None, pair: bool = True) -> dict:
        params = [("leg", leg) for leg in legs] + [("consider_positions", "false")]
        if account:   # T-3853: a tracked account's legs on that account's own key
            params.append(("account", account))
        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(8.0, connect=1.0)) as client:
                response = client.get(market_data_client.basket_margin_url(), params=params,
                                      headers={**service_headers(), **CALLER})
            try:
                body = response.json()
            except ValueError:
                body = None
            if response.status_code == 200 and isinstance(body, dict) and parse_number(body.get("final")) is not None:
                if account and body.get("account") != account:
                    # an answer that does not name the account was priced on another key (a market-data that does
                    # not know ``account`` yet ignores it): never shown as this account's margin
                    return not_read("this account's margin was not read on its own Kite key")
                return margin_block(body, pair)
            return not_read(why_not(response.status_code, body))
        except httpx.HTTPError as exc:
            log.warning("kite_calcs_basket_failed error=%s", type(exc).__name__)
            return not_read(why_not(None, None))

    def _refresh(self, key: tuple) -> None:
        try:
            account, pair, *legs = key
            try:
                value = self._read(legs, account, pair)
            except Exception as exc:  # noqa: BLE001 - T-4271: a read that fails is said "not read", never "being read" for good
                log.warning("kite_calcs_basket_failed error=%s", type(exc).__name__)
                value = not_read(why_not(None, None))
            with self._lock:
                old = self._kept.get(key)
                self._kept[key] = (self.clock(), value)
            same = old is not None and {**old[1], "fetched_at": None} == {**value, "fetched_at": None}
            if not same:
                self.on_new()
        finally:
            with self._lock:
                self._reading.discard(key)

    def get(self, legs: list[str], account: str | None = None, pair: bool = True) -> dict:
        key = (account, pair, *legs)
        with self._lock:
            kept = self._kept.get(key)
            start = (kept is None or self.clock() - kept[0] >= MARGIN_SECONDS) and key not in self._reading
            if start:
                self._reading.add(key)
        if start:
            self.spawn(lambda: self._refresh(key))
        return kept[1] if kept is not None else {
            "state": "reading", "word": "being read",
            "reason": f"Kite's margin for {'the pair' if pair else 'these legs'} is being read"}

    def annotate(self, groups: list[dict], items: list[dict]) -> list[dict]:
        """Each group with its ``margin`` block (a copy; the groups from trades.hedges are not changed). A group of
        trades.hedges (it names its ``protection_ids``) is worded as the pair; any other as its legs (T-3853)."""
        by_id = {str(i.get("id")): i for i in items or [] if isinstance(i, dict)}
        out = []
        for group in groups or []:
            legs, reason = basket_legs(group, by_id)
            pair = bool(group.get("protection_ids"))
            out.append({**group, "margin": (self.get(legs, basket_account(group, by_id), pair) if legs
                                            else not_read(reason))})
        return out
