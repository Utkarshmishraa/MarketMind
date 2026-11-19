"""The Trades page's ONE prepared read (owner 8 Nov 2026, Trades rebuild): GET /api/trades/personal/view.

The trades service builds the whole first view when its data changes (a positions pass, a price tick at most once a
second, a plan write, a close: the tracker's ``changed`` hook) and serves it from memory; the route never builds on the
request path once a view exists. Each part (open positions, totals, closed trades, the check against Kite, the sync
line) carries its own version, so ``?since=<rev>`` answers only the parts that changed since that read, and an unchanged
view is a few bytes. A part that cannot be built says "could not be read" with the reason; the others still show.
Read-only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query, Request, Response

from trades import copilot, gtt_plan, kite_check, view_lines, view_parts, view_results
from shared.contracts import kite_session
from trades.kite_calcs import BasketMargins
from shared.contracts.kite_session import item_account
from trades.personal_rules import advisory_limits
from trades.wire import conditional_wire

log = logging.getLogger(__name__)

PARTS = ("open", "totals", "closed", "kite", "sync", "results", "notes", "quiet")
MIN_GAP_SECONDS = 1.0     # owner 8 Nov 2026: a rebuild at most once a second (price ticks)
STALE_SECONDS = 60.0      # a served view older than this asks for a rebuild (still served at once)


def _unreadable(part: str, exc: BaseException) -> dict:
    return {"state": "unreadable", "word": "could not be read",
            "reason": f"{part} could not be read: {type(exc).__name__}" + (f" ({str(exc)[:120]})" if str(exc) else "")}


class TradesView:
    def __init__(self, tracker, clock: Callable[[], datetime] | None = None,
                 monotonic: Callable[[], float] = time.monotonic, margins: BasketMargins | None = None,
                 carry=None, orders=None, forwards=None):
        self.tracker = tracker
        self.forwards = forwards   # T-3785: trades.option_forwards.ChainForwards (None: options priced off the spot at the rate, said)
        self.orders = orders   # T-4081: trades.order_history.OrderRecorder (None: no order-book note on the sync line)
        self.carry = carry   # T-3772: trades.carry_check.CarryCheck (None: no carry check served)
        # T-3397: each hedged pair's Kite basket margin, read in the background; its answer rebuilds the view
        self.margins = margins or BasketMargins(on_new=lambda: self.on_change("basket_margin"))
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic
        self.epoch = uuid.uuid4().hex[:8]
        self.version = 0
        self.parts: dict[str, Any] = {}
        self.hashes: dict[str, str] = {}
        self.part_version: dict[str, int] = {}
        self.built_at: str | None = None
        self.builds = 0
        self._built_mono: float | None = None
        self._closed_key: tuple | None = None
        self._closed_rows: list[dict] | None = None
        self._results: dict | None = None
        self._lock = threading.Lock()
        self._pending = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self.task: asyncio.Future | None = None   # the last build started by a change

    def _with_copilot(self, item: dict, carry: Any, now: datetime) -> dict:
        """The open row with its co-pilot block (T-3756 slice: trades/copilot.py, information only). A block that cannot be
        made leaves the row without one (logged), never without the row."""
        row = view_parts.open_row({**item, "carry_check": carry})
        try:
            row["copilot"] = copilot.block(row, item, now, forwards=self.forwards)
        except Exception:  # noqa: BLE001 - the row stays; the co-pilot says nothing rather than something wrong
            log.warning("copilot_block_failed id=%s", item.get("id"), exc_info=True)
            row["copilot"] = None
        return row

    @staticmethod
    def _same_bets(held: list[dict], rows: list[dict]) -> None:
        """T-3776 slice: open legs that are one bet (the same underlying, leaning the same way) say so in their co-pilot block
        ("Same bet as your Bank NIFTY call"). A label only; a correlated other underlying needs the correlation read and is
        left for the next slice."""
        from shared.contracts import same_bet
        items = [{"key": str(i.get("id")), "underlying": i.get("underlying"),
                  "name": same_bet.bet_name(i.get("underlying"), i.get("kind"), i.get("option_type")), "source": "position",
                  "direction": same_bet.direction(i.get("kind"), i.get("option_type"), i.get("side"))} for i in held]
        found = same_bet.same_bets(items)
        for row in rows:
            mine = found.get(str(row.get("id")))
            if mine and isinstance(row.get("copilot"), dict):
                row["copilot"]["same_bet"] = mine["label"]

    # ── building ──
    def build(self) -> int:
        """Build every part now (one thread at a time); returns the view's version."""
        with self._lock:
            now = self.clock()
            new: dict[str, Any] = {}
            positions = None
            try:
                positions = self.tracker.positions(now, "all")
                held = [i for i in positions.get("items") or [] if str(i.get("status")).upper() == "OPEN"]
                carry = self._carry(held, now)
                rows = [self._with_copilot(i, carry.get(str(i.get("id"))), now) for i in held]
                self._same_bets(held, rows)
                new["open"] = {"state": "ok", "rows": rows,
                               # T-3356: protective hedges, one net each; T-3397: + each pair's Kite margin
                               "groups": self.margins.annotate(positions.get("hedges") or [], positions.get("items") or [])}
                new["sync"] = view_parts.sync_line(positions, orders_not_read=self.orders.books_not_read(now) if self.orders else None)
            except Exception as exc:  # noqa: BLE001 - this part says it could not be read; the others still show
                log.warning("trades_view_part_failed part=open", exc_info=True)
                new["open"] = new["sync"] = _unreadable("Your open positions", exc)
            try:   # owner 11 Nov 2026: the day's advisory lines and after-exit record (the old Trades lines)
                if positions is None:
                    raise RuntimeError("positions not read")
                new["notes"] = view_lines.day_notes(positions)
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=notes", exc_info=True)
                new["notes"] = _unreadable("Today's advisory lines", exc)
            try:   # T-3922: the targets reached today that were kept quiet on purpose, for 'Alerts on your trades'
                if positions is None:
                    raise RuntimeError("positions not read")
                session = ((positions.get("day") or {}).get("view") or {}).get("session")
                new["quiet"] = {"state": "ok", "rows": view_lines.quiet_targets(positions.get("items") or [], session)}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=quiet", exc_info=True)
                new["quiet"] = _unreadable("The quiet target alerts", exc)
            try:
                new["closed"] ={"state": "ok", "rows": self._closed(now)}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=closed", exc_info=True)
                new["closed"] = _unreadable("Your closed trades", exc)
            try:   # T-3420: History's "System GTT plan vs you", per day of the closed legs that had a plan
                if new["closed"].get("state") != "ok":
                    raise RuntimeError("closed trades not read")
                new["gtt"] = {"state": "ok", "days": gtt_plan.day_summary(new["closed"]["rows"])}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=gtt", exc_info=True)
                new["gtt"] = _unreadable("The system GTT plan vs you", exc)
            try:
                if new["closed"].get("state") != "ok":
                    raise RuntimeError("closed trades not read")
                new["results"] = self._results
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=results", exc_info=True)
                new["results"] = _unreadable("Your results", exc)
            try:
                if positions is None:
                    raise RuntimeError("positions not read")
                closed = new["closed"]["rows"] if new["closed"].get("state") == "ok" else []
                # T-3419: each account's own totals, kept apart; the served read picks A, B or both side by side
                new["totals"] = {"state": "ok", "by_account": {a: view_parts.totals(positions, closed, a,
                                                                                    self.tracker.kite_read)
                                                               for a in kite_session.account_ids()}}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=totals", exc_info=True)
                new["totals"] = _unreadable("Today and week totals", exc)
            try:
                # T-4039 (live 17 Nov: one combined check shown alike under A, B and Both): each Kite account's own
                # check, kept apart; the served read picks A, B or both side by side. One account: the one check
                two = len(kite_session.ACCOUNTS) > 1
                new["kite"] = {"state": "ok", "by_account": {
                    a: kite_check.check(self.tracker.kite_read, positions, a if two else None)
                    for a in kite_session.account_ids()}}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=kite", exc_info=True)
                new["kite"] = _unreadable("The check against Kite", exc)
            self._commit(new, now)
            return self.version

    def _carry(self, held: list[dict], now: datetime) -> dict[str, dict]:
        """T-3772: each open position's newest stored carry read; starts the session's build when it is due (in the
        background: its end rebuilds the view). A failed read leaves the rows without one, logged."""
        if self.carry is None:
            return {}
        try:
            self.carry.tick(now)
            return self.carry.latest([str(i.get("id")) for i in held], now)
        except Exception:  # noqa: BLE001 - information only: the rows still show
            log.warning("trades_view_carry_failed", exc_info=True)
            return {}

    def _closed(self, now: datetime) -> list[dict]:
        """The closed legs' rows of the last 30 days and the results part, rebuilt only when the store's change marker
        moved (price ticks never rebuild them). One read reaches back over the trade-types lookback too."""
        today = now.astimezone(view_parts.IST).date()
        key = (self.tracker._closed_marker(), today)
        if key != self._closed_key or self._closed_rows is None:
            limits = advisory_limits()
            start = today - timedelta(days=view_parts.CLOSED_DAYS)
            lookback = limits.get("losing_types_lookback_days")
            first = min(start, today - timedelta(days=int(lookback))) if lookback else start
            legs = self.tracker.closed_trades(first, today).get("items") or []
            rows = [view_parts.closed_row(i) for i in legs if (view_parts._ist_day(i.get("exit_at")) or "") >= start.isoformat()]
            rows.sort(key=lambda r: r.get("exit_at") or "", reverse=True)
            # T-3419: each account's last 30 days from its own legs only (never two accounts' trades in one figure)
            self._results = {"state": "ok", "by_account": {
                a: view_results.results(self.tracker, [leg for leg in legs if item_account(leg) == a],
                                        start, today, limits) for a in kite_session.account_ids()}}
            self._closed_rows, self._closed_key = rows, key
        return self._closed_rows

    def _commit(self, new: dict, now: datetime) -> None:
        hashes = {k: sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:16] for k, v in new.items()}
        changed = [k for k in PARTS if hashes.get(k) != self.hashes.get(k)]
        if changed or not self.version:
            self.version += 1
            for k in changed:
                self.part_version[k] = self.version
            self.parts, self.hashes = new, hashes
        self.built_at = now.isoformat()
        self._built_mono = self.monotonic()
        self.builds += 1

    # ── when to build (the tracker's change hook; no loop of its own) ──
    def attach(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._loop = loop
        self.tracker.on_change.append(self.on_change)

    def on_change(self, _reason: str) -> None:
        """A change the view shows: build once, at most once a second (later changes in that second join it)."""
        loop = self._loop
        if loop is None or self._pending:
            return
        self._pending = True
        gap = 0.0 if self._built_mono is None else max(0.0, MIN_GAP_SECONDS - (self.monotonic() - self._built_mono))
        loop.call_soon_threadsafe(loop.call_later, gap, self._start_build)

    def _start_build(self) -> None:
        self._pending = False
        self.task = asyncio.ensure_future(asyncio.to_thread(self.build))
        self.task.add_done_callback(_log_failure)

    # ── serving (memory only) ──
    def rev(self) -> str:
        return f"{self.epoch}-{self.version}"

    def body(self, since: str | None = None, ids: tuple[str, ...] | None = None) -> dict:
        """``ids``: the Kite accounts served (T-3419, kite_session.account_scope; default the main book's)."""
        ids = ids or (kite_session.book_account().id,)
        base = {"rev": self.rev(), "built_at": self.built_at, "source": "PERSONAL",
                "label": "Your trades — decision support only, no orders placed",
                "accounts": [kite_session.account_meta(a) for a in ids], "account_choices": choices()}
        known = None
        if since and since.startswith(f"{self.epoch}-"):
            try:
                known = int(since.rsplit("-", 1)[1])
            except ValueError:
                known = None
        if known is None or known > self.version:
            return {**base, "full": True, "parts": scoped(self.parts, ids)}
        return {**base, "full": False,
                "parts": scoped({k: v for k, v in self.parts.items() if self.part_version.get(k, 0) > known}, ids)}

    def stale(self) -> bool:
        return self._built_mono is None or self.monotonic() - self._built_mono > STALE_SECONDS

    def wire(self, since: str | None = None, ids: tuple[str, ...] | None = None) -> tuple[bytes, str]:
        ids = ids or (kite_session.book_account().id,)
        raw = json.dumps(self.body(since, ids), sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()
        return raw, f'"trades-view-{self.rev()}-{since or "full"}-{"+".join(ids)}"'


def choices() -> list[dict]:
    """T-3419: the accounts a viewer can pick (each id, letter, label and role); one row on a one-account machine."""
    return [kite_session.account_meta(a) for a in kite_session.account_ids()]


def _pick(part: Any, ids: tuple[str, ...]) -> Any:
    """A per-account part (``by_account``) as served: one account's own block, or every account's side by side under
    ``accounts`` (never one mixed total)."""
    if not isinstance(part, dict) or "by_account" not in part:
        return part
    blocks = [{"account": kite_session.account_meta(a), **(part["by_account"].get(a) or {})} for a in ids]
    if len(ids) == 1:
        return {"state": part.get("state", "ok"), **(blocks[0] if len(kite_session.ACCOUNTS) > 1 else
                                                     {k: v for k, v in blocks[0].items() if k != "account"})}
    return {"state": part.get("state", "ok"), "accounts": blocks}


def _rows(part: Any, ids: tuple[str, ...]) -> Any:
    """A list part's rows of the served accounts only. With more than one account served every row names its account
    (the card's chip); with one, none does (the page's selector says whose they are)."""
    if not isinstance(part, dict) or part.get("state") != "ok":
        return part
    rows = [r for r in part.get("rows") or [] if item_account(r) in ids]
    if len(ids) > 1:
        rows = [{**r, "account": kite_session.account_meta(item_account(r))} for r in rows]
    elif len(kite_session.ACCOUNTS) > 1:
        rows = [{k: v for k, v in r.items() if k != "account"} for r in rows]
    out = {**part, "rows": rows}
    if "groups" in part:   # a protective hedge is within one account: kept when its legs are served
        shown = {str(r.get("id")) for r in rows}
        out["groups"] = [g for g in part.get("groups") or [] if shown & set(map(str, g.get("legs") or []))]
    return out


def scoped(parts: dict, ids: tuple[str, ...]) -> dict:
    """T-3419 (owner 12 Nov 2026): the view's parts for the chosen accounts. A or B: that account's rows and figures;
    both: every account's rows (each labelled) and each account's figures side by side."""
    out = dict(parts)
    for name in ("open", "closed", "quiet"):   # T-3922: the quiet target alerts are the served accounts' too
        if name in out:
            out[name] = _rows(out[name], ids)
    for name in ("totals", "results", "notes", "kite"):   # T-3432: each account's own day notes; T-4039: its own check
        if name in out:
            out[name] = _pick(out[name], ids)
    return out


def _log_failure(task: asyncio.Future) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("trades_view_build_failed error=%s", type(task.exception()).__name__)


def trades_view_router(view: TradesView) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/personal/view")
    async def personal_view(request: Request, since: str | None = Query(default=None, max_length=64),
                            account: str | None = Query(default=None, pattern=kite_session.ACCOUNT_CHOICE_PATTERN)) -> Response:
        """The Trades page's whole first view from memory (``since``: only the parts changed after that rev). The first
        read of a fresh process builds it once; a view older than a minute asks for a rebuild and is served at once.
        T-3419: ``account`` a | b | both (default the main book's) picks whose rows and figures."""
        try:
            ids = kite_session.account_scope(account)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not view.version:
            await asyncio.to_thread(view.build)
        elif view.stale():
            view.on_change("stale")
        raw, etag = view.wire(since, ids)
        return conditional_wire(request, raw, etag)

    return router
