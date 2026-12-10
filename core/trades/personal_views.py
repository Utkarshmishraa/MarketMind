"""The tracker's read model of open legs: positions, the day block and day net, one leg's view, your plan.

Moved out of personal_trades.py unchanged (owner 9 Nov 2026, Trades rebuild: no module over ~1,000 lines); PersonalTracker
(trades.personal_trades) is the one class that mixes it in. Read-only towards the broker: nothing here places,
modifies or cancels an order."""
from __future__ import annotations

import asyncio
import copy
import json
import shared.session
import threading
from dataclasses import field
from datetime import date, datetime, time, timedelta, timezone
from shared.contracts import kite_session
from shared.contracts.kite_session import BOOK, book_account
from shared.contracts.money import rupees
from shared.contracts.session_date import IST
from shared.observability.packed_read import packed_dicts, packed_tuples
from trades import fills_basis, gtt_plan, hedges, keep_gains, position_state, target_extension, trade_advice
from trades.live_ticks import price_time_words, session_close_words
from trades.personal_config import (
    account_of_key,
    tracked_tag,
    _closed_words,
    _monotonic,
    close_kind_of,
    contract_expired,
    FACT_KEYS,
    FILLS_EARLIER_SESSION,
    FILLS_NOT_KEPT,
    FILLS_NOT_READ_YET,
    log,
    market_open,
    POSITION_FILTERS,
    position_key,
    positions_final_at,
    price_session,
    quiet_since,
    retired_event_types,
    session_bounds,
    session_day,
    SOURCE,
)
from trades.personal_rules import (_iso, _parse, _plan_exit_at, _plan_source, _superseded_carry_close, advisory_limits, advisory_rules, break_even, closed_r, closed_rule_review, entries_advisory, entries_history, event_level, exit_slip, first_fill_entry, level_sources, lots_of, OPENED, opened_event_view, position_facts, recorded_hits, sizing_for, verdict_for)
from shared.contracts.numeric import parse_number
from trades.wire import json_bytes
from urllib.parse import quote

# T-3261: how old a shared positions body may be and still answer a service read at once while one build replaces it
# (shared_positions). Technical, no trading value: about two build-window turns of PERSONAL_POSITIONS_SHARED_SECONDS (3 s);
# the decisions service already keeps the same body 30 s for its advisory reads (risk_budget_router POSITIONS_SERVE_STALE_S).
SHARED_SERVE_STALE_S = 10.0
# T-3428 (slow list 14 Nov 2026, Saturday 16:18 IST: service reads p50 29 ms, p95 491 ms, 52 in 15 min, callers all
# "service"): the services' reads of one filter come ~15-35 s apart, so off-market most came after SHARED_SERVE_STALE_S
# and waited for a whole build on the 1-CPU trades container, though nothing could have changed. Off-market (the session
# owner's market_open) a kept body is answered at once up to this age while one build replaces it, as long as no
# pass or plan announced a change since it was built (``changed``). Technical, no trading value; its as_of says when.
SHARED_SERVE_STALE_OFF_MARKET_S = 120.0


def _in_book(pos: dict) -> bool:
    """T-3391: the leg belongs to the main book's account (kite_limits.yaml ``accounts`` role book)."""
    return tracked_tag(pos.get("position_key")) is None


class ViewsMixin:
    # ── read models ──
    def positions(self, now: datetime | None = None, status: str = "open") -> dict:
        """Live views default to OPEN positions (T-253). ``status``: open (default), closed (today's closed legs) or
        all. The ``day`` block is the one set of day numbers every UI shows (same source as every leg row)."""
        if status not in POSITION_FILTERS:
            raise ValueError(f"status must be one of {', '.join(POSITION_FILTERS)}")
        self.initialize()
        now = now or datetime.now(timezone.utc)
        today = now.astimezone(IST).date().isoformat()
        with self.repo.connect() as conn:
            rows = packed_dicts(conn, "SELECT payload FROM personal_positions WHERE status='OPEN' OR "
                                "substr(closed_at,1,10) >= ? ORDER BY first_seen", (
                                    (now.astimezone(IST).date() - timedelta(days=1)).isoformat(),))
            records = self._records_today(conn, today)
            payloads = trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])
        carried_today = {r["position_key"] for r in records if r.get("carried")}
        day = self._day(records, today, now)
        entries_today = parse_number(day.get("entries_today"))
        items, superseded, open_now = [], [], []
        for pos in payloads:
            if pos["status"] == "CLOSED" and _parse(pos["closed_at"]).astimezone(IST).date().isoformat() != today:
                continue
            if pos["status"] not in ("OPEN", "CLOSED"):   # SUPERSEDED by the audited repair (T-407): kept, not shown
                continue
            if _superseded_carry_close(pos, today, carried_today):
                superseded.append(pos["id"])
                continue
            if pos["status"] == "OPEN":
                open_now.append(pos)
            if status != "all" and pos["status"] != status.upper():
                continue
            if pos.get("carried_into") == today:
                pos = {**pos, "carried": True}   # an earlier session's leg carried into today (T-405)
            view = self._view(pos, now=now, entries_today=entries_today)
            if (tag := tracked_tag(pos.get("position_key"))) is not None:   # T-3391: a tracked leg is labelled
                view["account"] = tag
            items.append(view)
        # T-3391: the book's legs first, each tracked account's after them (stable: the old order within each)
        items.sort(key=lambda i: 1 if i.get("account") else 0)
        # T-3356: a protective hedge (long future + long put, short + long call) is one position: its protection leg
        # is judged by the pair's stop, never "Exit" on its own premium stop; `hedges` = the groups with their net.
        # T-3391: a pair is only ever within one account (two people's legs never protect each other)
        hedge_groups = [group for owner in dict.fromkeys((i.get("account") or {}).get("id") for i in items)
                        for group in hedges.annotate([i for i in items if i.get("status") == "OPEN"
                                                      and (i.get("account") or {}).get("id") == owner])]
        # T-2113: the day's open figures at the same price the rows show (position_price), not the stored sync price
        priced = [self._at_price(p, now) for p in open_now]
        tracked_priced: list[tuple[dict, dict]] = []
        tracked_records: list[dict] = []
        if len(kite_session.ACCOUNTS) > 1:   # T-3391: every day figure is the book's alone; a tracked account's day net is its own
            tracked_priced = [(p, x) for p, x in priced if not _in_book(p)]
            priced = [(p, x) for p, x in priced if _in_book(p)]
            tracked_records = [r for r in records if not _in_book(r)]
            records = [r for r in records if _in_book(r)]
            day = self._day(records, today, now)
        open_now = [p for p, _ in priced]
        # committee review 13 Nov 2026 (action 2): an expired contract is settled, so it is not an open leg any more
        self._open_figures(day, [p for p in open_now if contract_expired(p, now, self.cfg) is None], today)
        live_net = self._day_net(records, priced, today, now)
        if len(kite_session.ACCOUNTS) > 1:
            live_net = self._tracked_apart(live_net, tracked_records, tracked_priced, today, now)
        day["day_net"] = self._served_day_net(live_net, today, now)
        two = len(kite_session.ACCOUNTS) > 1
        day["kite_book"] = self._kite_book(live_net, priced, today, now, _in_book if two else None)
        if two:   # T-4039: each Kite account's own book figure, so the check against Kite is one per account
            day["kite_book_by_account"] = {book_account().id: day["kite_book"]}
            for row in live_net.get("tracked") or []:
                mine = (lambda r, a=row["account"]: account_of_key(r.get("position_key") or "") == a)
                day["kite_book_by_account"][row["account"]] = self._kite_book(
                    {"gross": row.get("gross"), "closed_gross": row.get("closed_gross"),
                     "open_gross": row.get("open_gross"), "reason": row.get("reason")},
                    [(p, x) for p, x in tracked_priced if mine(p)], today, now, mine)
        day["view"] = self._view_day(priced, today, now)
        day.update(self._keep_gains(day["day_net"], records, tracked_records, now))
        # T-2764: each open leg's expected change at the GIFT NIFTY implied open (market-data's ONE estimate; RESEARCH)
        expected = self._at_open(items, now, {p["id"]: ((p.get("levels") or {}).get("inputs") or {}).get("implied_vol")
                                              for p in open_now}) if status != "closed" else None
        return {"as_of": _iso(now), "source": SOURCE, "items": items, "sync": dict(self.state), "filter": status,
                "superseded": superseded, "at_open": expected, "hedges": hedge_groups,
                "day": day, "quote": self.quote_state(now),
                "label": "Your positions (personal trades) — rule levels, decision support only, no orders placed"}

    _at_open_reader = None    # T-2764: market-data's GIFT NIFTY estimate reader (one per process, cached 60 s)

    _at_open_spots = None     # market-data's off-market underlying prices (at_open.SpotReader, cached 60 s)

    _at_open_forwards = None  # T-3785: each open leg's expiry forward (at_open.ForwardReader, cached 60 s)

    def _at_open(self, items: list[dict], now: datetime, vols: dict) -> dict | None:
        """T-2764: the expected-open block and each open leg's ``at_open`` (trades.at_open); None when it cannot be built
        (information only: a failure never fails the positions read)."""
        try:
            from trades import at_open
            if type(self)._at_open_reader is None:
                type(self)._at_open_reader = at_open.EstimateReader()
                type(self)._at_open_spots = at_open.SpotReader()
                type(self)._at_open_forwards = at_open.ForwardReader()
            estimate = type(self)._at_open_reader.get()
            # off-market the collector has no underlying LTP: market-data's last close / last price stands in (labelled)
            wanted = at_open.needed_spots(items)
            spots = type(self)._at_open_spots.get(wanted) if wanted else {}
            # owner 5 Nov 2026: the underlying level at each level of the Targets & stop table (same inputs)
            # T-3785: the parity forward of each leg's expiry (labelled approximate where market-data has no pair)
            wanted_forwards = at_open.needed_forwards(items)
            forwards = type(self)._at_open_forwards.get(wanted_forwards) if wanted_forwards else {}
            at_open.attach_underlying_at(items, now, vols, spots, forwards)
            block = at_open.attach(items, estimate, now, vols, spots, forwards)
            # T-3217: the GIFT NIFTY read of the next open per leg (with / against), its held-back record and time
            from trades import gift_read
            block["gift_read"] = gift_read.attach(items, estimate, now)
            return block
        except Exception:  # noqa: BLE001 - logged; the rows stay without the line
            log.warning("at_open_failed", exc_info=True)
            return None

    async def shared_positions(self, status: str = "open", fresh: bool = False) -> bytes:
        """T-2258: ``positions(status)`` as JSON bytes: built at most once per ``positions_shared_seconds`` per filter,
        and readers arriving while it is built wait for that one build. The body is exactly the per-request one of its
        build time (its as_of says when).
        T-3833 (in-app timing 17-18 Nov: the route 300-545 ms against 300 ms, browser reads p95 1,383 ms): a browser
        read was built for itself, so the Trades page, the charts and the pullback read each paid a whole build, also
        beside one already running. Now every reader shares the one build. ``fresh`` (a browser read: the page reads
        again right after each announced change) takes a kept body only inside the window AND built after the last
        announced change (``changed``: a pass, a plan), joins a running build only when it started after that change,
        and otherwise waits for a new build: never a served-stale body, never the state before a change it was told
        of."""
        window = self.cfg.positions_shared_seconds
        kept = self._shared_positions.get(status)
        age = self._monotonic() - kept[0] if kept is not None else None
        if age is not None and age < window and (not fresh or kept[2] == self._change_seq):
            return kept[1]
        running = self._shared_builds.get(status)
        if running is None or running.done() or running.get_loop() is not asyncio.get_running_loop() \
                or (fresh and self._shared_build_seq.get(status) != self._change_seq):
            self._shared_build_seq[status] = self._change_seq
            running = self._shared_builds[status] = asyncio.ensure_future(
                self._build_shared(status, self._change_seq))
            running.add_done_callback(lambda t: t.cancelled() or t.exception())   # a build nobody awaits never warns
        # T-3261 (in-app timing 8-12 Nov: 301-500 ms against 300 ms): the services poll this read every few seconds, so
        # about every other read came after the window and waited for a whole build (~300-500 ms of pure Python). A body
        # up to SHARED_SERVE_STALE_S old is now answered at once while that ONE build replaces it (its as_of says when it
        # was built); an older or missing body, or one a plan change dropped (set_plan clears it), still waits.
        if not fresh and age is not None and (age < SHARED_SERVE_STALE_S or (
                age < SHARED_SERVE_STALE_OFF_MARKET_S and kept[2] == self._change_seq
                and not self._shared_market_open())):
            return kept[1]
        return await asyncio.shield(running)

    def _shared_market_open(self) -> bool:
        """T-3428: in session (the session owner's answer on the Tracker's calendar; an unknown day counts as open, so
        the shorter in-session window holds)."""
        open_, why = market_open(datetime.now(timezone.utc), self.cfg)
        return open_ or why in ("CALENDAR_UNAVAILABLE", "CALENDAR_UNVERIFIED", "SCHEDULE_UNVERIFIED")

    async def _build_shared(self, status: str, seq: int) -> bytes:
        """One build; ``seq`` = the changes announced when it was asked for. A build that ends after a newer one
        (T-3833: a browser read may start one beside an older running build) never replaces the newer body."""
        started = self._monotonic()
        body = await asyncio.to_thread(self.positions, None, status)
        raw = json_bytes(body)
        kept = self._shared_positions.get(status)
        if kept is None or (kept[2], kept[0]) <= (seq, started):
            self._shared_positions[status] = (started, raw, seq)
        return raw

    def _at_price(self, pos: dict, now: datetime) -> tuple[dict, dict]:
        """An OPEN leg re-marked at THE price every row shows (position_price, T-1327) and that price block."""
        price = self.position_price(pos, now)
        un = self._unrealised(pos, price["ltp"]) if price["ltp"] is not None else None
        if price["ltp"] is not None and price["ltp"] != pos.get("ltp"):
            # a leg without stored fills has no fills-basis P&L but its contract estimate is at this price too
            pos = {**pos, "ltp": price["ltp"], **({"unrealised": un, "pnl": un} if un is not None else {})}
        return pos, price

    def _tracked_apart(self, book: dict, records: list[dict], priced: list[tuple[dict, dict]], today: str,
                       now: datetime) -> dict:
        """T-3391 (owner 12 Nov 2026: no mixed totals): the headline day net is the book account's alone, said so; each
        tracked account's day net over its own legs is beside it, labelled, and never added to the book's."""
        rows = []
        for account in (a for a in kite_session.ACCOUNTS if a.role != BOOK):
            mine = lambda r: account_of_key(r.get("position_key") or "") == account.id   # noqa: E731
            net = self._day_net([r for r in records if mine(r)], [(p, x) for p, x in priced if mine(p)], today, now)
            rows.append({"account": account.id, "label": account.label, "role": account.role, "value": net.get("value"),
                         "state": net.get("state"), "stale": net.get("stale"), "words": net.get("label"),
                         "reason": net.get("reason"), "m2m": net.get("m2m"),
                         "charges": net.get("charges"),   # T-4013: its own charges today (its after-charges figure)
                         # T-3913: what its close adds (trades closed today / positions open from entry), kept with it
                         "closed_gross": net.get("closed_gross"), "charges_closed": net.get("charges_closed"),
                         # T-4039: its own book figure (booked + open lots) for its own check against Kite
                         "gross": net.get("gross"), "open_gross": net.get("open_gross")})
        owner = book_account()
        return {**book, "tracked": rows, "scope": "BOOK", "scope_label": owner.label, "scope_account": owner.id}

    def _day_net(self, records: list[dict], priced: list[tuple[dict, dict]], today: str, now: datetime) -> dict:
        """T-2113: THE day net (fills_basis.day_net, DAY_NET_V2) with its source and as-of time; every screen reads
        this block. Headline = Kite positions P&L: every leg closed today or open now adds its gross_since_entry (the
        contract's realised + open P&L at the row price, from the leg's own entry), minus today's charges (closed legs:
        charges_today; open legs: the charges of today's executed orders; an open record of an earlier session not
        carried into today: none). The M2M move (pnl_today: a carried lot from the previous close) is reported apart
        in ``m2m``; an open record not carried into today adds only its open P&L there. The figure is as
        current as its oldest price; in the session a price or a positions read older than the quote age is STALE;
        before the first positions read of the IST day there is no figure for that day (never yesterday's legs)."""
        costs_cfg = self._costs_cfg()
        legs = []
        for r in records:
            if r.get("status") != "CLOSED":
                continue
            c = self._contract(r, costs_cfg, self._carried_on(r, today))
            legs.append({"name": r.get("display_name") or r.get("tradingsymbol"), "status": "CLOSED",
                         "book_gross": c["book_gross"], "book_reason": c["gross_since_entry_reason"],
                         "realised_today": c["pnl_today"], "unrealised_today": 0.0, "reason": c["pnl_today_reason"],
                         "charges_today": c["charges_today"], "charges_reason": c["charges_today_reason"]})
        for pos, _ in priced:
            tf = self._today(pos, today)
            # V2 (owner 29 Oct): the headline is the leg's P&L from its own entry (Kite positions P&L), T-3177: on Kite's book
            since = self._contract(pos, costs_cfg, self._carried_on(pos, today))
            of_today = self._session_day(pos) == today or self._carried_on(pos, today)
            paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                                parse_number(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                                parse_number(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                                exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))
            charges = (None if paid["entry"] is None or paid["partial_exit"] is None
                       else round(paid["entry"] + paid["partial_exit"], 2)) if of_today else 0.0
            legs.append({"name": pos.get("display_name") or pos.get("tradingsymbol"), "status": "OPEN",
                         "book_gross": since["book_gross"], "open_pnl": since["open_pnl"],
                         "book_reason": since["gross_since_entry_reason"],
                         "realised_today": tf["realised_today"] if of_today else 0.0,
                         "unrealised_today": tf["unrealised_today"], "reason": tf["pnl_today_reason"],
                         "charges_today": charges, "charges_reason": paid["reason"]})
        out = {"date": today, **fills_basis.day_net(legs)}
        last_ok = _parse(self.state.get("last_ok_sync_at"))
        times = [_parse(price.get("price_at")) for _, price in priced]
        out["as_of"] = (_iso(min(times)) if priced and all(times) else _iso(last_ok))
        open_, market = market_open(now, self.cfg)
        stale_legs = [pos.get("display_name") or pos.get("tradingsymbol") for pos, price in priced if price["stale"]]
        read_old = last_ok is None or (now - last_ok).total_seconds() > self.cfg.quote_max_age_seconds
        if last_ok is None or last_ok.astimezone(IST).date().isoformat() != today:
            when = last_ok.astimezone(IST).strftime("%d %b %H:%M IST") if last_ok else "never"
            out.update(value=None, stale=True, state="NO_READ_TODAY",
                       reason=f"no positions read yet on {today} (last read {when}): today's net starts at the first "
                              "read", label=f"no read yet today · last read {when}")
        elif open_ and (stale_legs or read_old):
            out.update(stale=True, state="STALE", label=(
                f"stale · price older than {self.cfg.quote_max_age_seconds:g} s on {', '.join(stale_legs[:3])}"
                if stale_legs else f"stale · last positions read older than {self.cfg.quote_max_age_seconds:g} s"))
        elif open_:
            out.update(stale=False, state="LIVE", label="live")
        elif market in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY"):
            # T-2791 (5 Nov: "Closed · 4 Nov · last price 02:56"): the label is the closed session only; the prices'
            # basis is that session's close, and their time is said for what it is ("read 02:56" for a REST snapshot,
            # "traded 15:29" for a stream tick), in the tooltip only (owner 5 Nov: a card shows a time only when stale)
            closed = price_session(now, today, self.cfg)   # T-2854: before the open, the previous session's close
            out.update(stale=False, state="MARKET_CLOSED", label=_closed_words(closed), **self._price_words(priced, closed))
        else:
            out.update(stale=False, state="SESSION_UNKNOWN", label=f"market session unknown ({market})")
        if out["legs"] == 0 and out["value"] is not None:
            out["label"] = f"no trades today · {out['label']}"   # ₹0 is the day, said as such (never "not available")
        return out

    @staticmethod
    def _price_words(priced: list[tuple[dict, dict]], session: str) -> dict:
        """T-2791: the off-market prices' basis ("Fri 6 Nov close") and what their time is ("read Sat 01:32")."""
        oldest = min(((_parse(p.get("price_at")), p.get("source")) for _, p in priced if p.get("price_at")),
                     default=(None, None), key=lambda t: t[0])
        return {"price_basis": session_close_words(session),
                "price_time": price_time_words(session, *oldest) if priced else None}

    def _view_day(self, priced: list[tuple[dict, dict]], today: str, now: datetime) -> dict:
        """T-3177 (owner 7 Nov: "Trades · Today" over Friday's figures): the session the page's figures belong to
        (price_session: shared.session), its words for the header, and off-market where the prices come from. The
        tracker's calendar says it; a screen never works it out from a clock of its own."""
        session = price_session(now, today, self.cfg)
        day = date.fromisoformat(session)
        open_, _ = market_open(now, self.cfg)
        return {"session": session, "is_today": session == today, "words": f"{day:%a} {day.day} {day:%b}",
                **({} if open_ else self._price_words(priced, session))}

    def _kite_book(self, live: dict, priced: list[tuple[dict, dict]], today: str, now: datetime, mine=None) -> dict:
        """T-3177: what Kite's positions book should total on the last read's broker day (``_read_day``, kept by
        ``_apply``), for the check against Kite: on Friday night that is Friday's sales + open lots; once Kite's read shows
        the reset the next session's (no sales yet). ``live``: the day net of ``today``, used when the book is on it.
        T-4039: ``mine`` (a record -> bool) keeps one Kite account's records when the book day's figure is rebuilt, so
        an account's figure never holds another account's legs (``live`` and ``priced`` are already that account's)."""
        book_day = self.state.get("book_day") or session_day(now, self.cfg)
        net = live
        if book_day != today:
            with self.repo.connect() as conn:
                records = [r for r in self._records_today(conn, book_day) if mine is None or mine(r)]
            net = self._day_net(records, priced, book_day, now)
        return {"session": book_day, "gross": net.get("gross"), "booked": net.get("closed_gross"),
                "open": net.get("open_gross"), "reason": net.get("reason")}

    def _served_day_net(self, live: dict, today: str, now: datetime) -> dict:
        """T-2113 (live 29 Oct 03:20, 776ac4f2: "My day, net: Not available" on every screen): off-market the day net
        is the one the LAST SESSION closed with, labelled "Closed · <date>". The session comes from shared.session
        (``quiet_since``: the F&O close that began the quiet spell), never the calendar date: after midnight, on a
        weekend or a holiday the calendar day has no session, and a read made then (a process start at 02:56 IST)
        rebuilt the 29th from no fills, so the recomputed figure was unknown. The kept figure is the one the read
        after that session's close computed (``_keep_day_net``). While prices can move (``quiet_since`` None) and on
        the evening of the session itself the live figure is served. No kept figure: unknown with the reason."""
        quiet = quiet_since(now, self.cfg)
        session = quiet.astimezone(IST).date().isoformat() if quiet is not None else None
        if session is None or session == today:
            return live
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_day_net WHERE account=? AND session=?",
                               (book_account().id, session)).fetchone()
        if row is not None:
            kept = json.loads(row["payload"])
            words = _closed_words(session)
            if kept.get("version") != fills_basis.DAY_NET_VERSION:   # a row kept before V2 stays as it was, said so
                words = f"{words} · older basis: move from the previous close"
            return {**kept, "date": session, "session": session, "state": "MARKET_CLOSED", "stale": False,
                    "label": f"{words} · no trades" if kept.get("legs") == 0 and kept.get("value") is not None
                    else words, "kept": True}
        return {**live, "date": session, "session": session, "value": None, "stale": True, "state": "NOT_KEPT",
                "kept": False, "label": f"{_closed_words(session)} · day net not kept",
                "reason": f"no day net kept for the {session} session (no positions read succeeded after its close)"}

    def _keep_day_net(self, now: datetime) -> None:
        """T-2113: keep the day net of a read made after the session's close on that session's own IST day (the
        off-hours read once the positions are final), so the night, weekend and holidays serve it. A known figure is
        never replaced by an unknown one (a later failed fills read)."""
        quiet = quiet_since(now, self.cfg)
        today = now.astimezone(IST).date().isoformat()
        if quiet is None or quiet.astimezone(IST).date().isoformat() != today:
            return
        net = self.positions(now, "open")["day"]["day_net"]
        if net.get("date") != today:
            return
        # T-3432: one row per Kite account: the book's whole block, each tracked account's own figure beside it
        kept = [(book_account().id, net)] + [(t["account"], keep_gains.account_payload(net, t, today))
                                             for t in net.get("tracked") or [] if t.get("account")]
        with self.repo.connect() as conn:
            for account, body in kept:
                old = conn.execute("SELECT payload FROM personal_day_net WHERE account=? AND session=?",
                                   (account, today)).fetchone()
                if body.get("value") is None and old is not None and json.loads(old["payload"]).get("value") is not None:
                    continue
                conn.execute("INSERT INTO personal_day_net(account, session, payload, kept_at) VALUES (?,?,?,?) "
                             "ON CONFLICT(account, session) DO UPDATE SET payload=excluded.payload, kept_at=excluded.kept_at",
                             (account, today, json.dumps(body, sort_keys=True, allow_nan=False), _iso(now)))
        self.note_day_net(net, now, close=True)   # T-993: each account's close and the amount it gave back

    @classmethod
    def _today(cls, pos: dict, today: str | None) -> dict:
        """T-539: today's figures of one leg record (fills_basis.today_figures); carried = carried into `today`."""
        carried = cls._carried_on(pos, today) if today else bool(pos.get("carried"))
        return fills_basis.today_figures(pos.get("side"), pos.get("status"), parse_number(pos.get("realised")),
                                         parse_number(pos.get("unrealised")), carried, pos.get("carry_day"))

    @classmethod
    def _open_figures(cls, day: dict, open_now: list[dict], today: str | None = None) -> None:
        """Rehearsal 9 Oct: the day block's open count and open P&L are the OPEN legs this same read lists (the header
        said "0 open, ₹0.00" while the list showed one open leg: an earlier session's OPEN record not yet marked as
        carried into today). Open figures are a "now" fact, so they follow the listed rows; an unknown leg P&L makes
        the total unknown (None), never 0. Realised / entries stay today's session records.
        T-539: `unrealised` / `total` are TODAY's (a carried quantity marked from the previous close, Kite's day view);
        the since-entry open figure stays in `unrealised_since_entry` / `total_since_entry`."""
        un = [cls._today(p, today)["unrealised_today"] for p in open_now]
        unreal = None if any(u is None for u in un) else round(sum(un), 2)
        un_entry = [parse_number(p.get("unrealised")) for p in open_now]
        unreal_entry = None if any(u is None for u in un_entry) else round(sum(un_entry), 2)
        day["open_legs"] = len(open_now)
        day["unrealised"] = unreal
        day["total"] = None if day.get("realised") is None or unreal is None else round(day["realised"] + unreal, 2)
        day["unrealised_since_entry"] = unreal_entry
        entry_r = day.get("realised_since_entry")
        day["total_since_entry"] = None if entry_r is None or unreal_entry is None else round(entry_r + unreal_entry, 2)
        day["open_basis"] = "the OPEN legs listed by this read (fills basis); unknown leg P&L = unknown total"

    def _day(self, records: list[dict], today: str, now: datetime | None = None) -> dict:
        """THE day summary (fills_basis.day_summary) over today's leg records; entries vs the configured limit is
        information only. Costs come from costs.yaml for bought options (None when any closed leg has none)."""
        limit = next((v for v in (parse_number(((r.get("levels") or {}).get("risk") or {}).get("max_trades_per_day"))
                                  for r in records) if v), None)
        costs_cfg = self._costs_cfg()
        items, since_entry = [], []
        for r in records:
            # T-539: the day block is TODAY's: a carried leg's charges are today's orders only
            # T-620: a closed leg's charges are the contract's charges_today (one builder, incl. a square-off charge)
            c = self._contract(r, costs_cfg, self._carried_on(r, today)) if r.get("status") == "CLOSED" else None
            ch = ({**(c["charges_today_parts"] or {}), "total": c["charges_today"], "reason": c["charges_today_reason"]}
                  if c else None)
            # a leg carried into today is not an entry of today (T-405), whatever its own session recorded
            # T-539: day figures are TODAY's (carried quantity marked from the previous close, Kite's day view)
            tf = self._today(r, today)
            since_entry.append(parse_number(r.get("realised")))
            items.append({**r, "carried": self._carried_on(r, today), "costs": c["charges_today"] if c else None,
                          "charges": ch, "realised": tf["realised_today"], "unrealised": tf["unrealised_today"],
                          "pnl_today_reason": tf["pnl_today_reason"]})
        out = fills_basis.day_summary(items, today, int(limit) if limit else None)
        out["realised_since_entry"] = None if any(v is None for v in since_entry) else round(sum(since_entry), 2)
        reasons = sorted({i["pnl_today_reason"] for i in items if i.get("pnl_today_reason")})
        out.update(pnl_day_basis="TODAY: legs opened today since entry; carried quantity from the previous session "
                                 "close (Kite close_price), as Kite's day / M2M view",
                   pnl_day_reason="; ".join(reasons) or None)
        out["budget"] = self._day_budget(records, today, now)
        losses = [_parse(r.get("closed_at")) for r in records if r.get("status") == "CLOSED"
                  and parse_number(r.get("realised")) is not None and r["realised"] < 0 and r.get("closed_at")]
        last = max(losses) if losses else None
        out["last_loss_closed_at"] = _iso(last)
        now = datetime.now(timezone.utc)
        out["minutes_since_last_loss"] = round((now - last).total_seconds() / 60, 1) if last else None
        if type(self)._adv_limits is None:
            type(self)._adv_limits = advisory_limits()
        adv = type(self)._adv_limits
        per_day = adv.get("trades_per_day")
        by_day = self._history_by_day(costs_cfg)
        history = entries_history(by_day, per_day) if per_day and by_day is not None else None
        out["entries_advisory"] = entries_advisory(out.get("entries_today"), per_day, history,
                                                   bool(adv.get("guardrails_enabled")))
        return out

    def _keep_gains(self, day_net: dict, records: list[dict], tracked_records: list[dict], now: datetime) -> dict:
        """T-993 (owner 17 Oct; T-981): the keep-the-gains facts served with the day summary, all about his own trades
        and advisory only (D-006): ``kept_today`` (the session's recorded best point of THE day net, the share of it in
        hand now, trades opened since), ``after_exit`` (the last exit today and his re-entry record on the same
        underlying, for the Desk's after-exit card) and ``gave_back_sessions`` (best, close and given back per session,
        for Trades > History > Performance). ``now`` is the read's clock; the session comes from shared.session.
        T-3432 (live 12 Nov 2026: one account's best against the other's close): every fact is ONE Kite account's,
        from its own day net, its own recorded best and its own legs. The top level is the main book's (as before);
        ``by_account`` holds every registered account's block, the book's included (the T-3419 selector picks)."""
        if type(self)._adv_limits is None:
            type(self)._adv_limits = advisory_limits()
        adv = type(self)._adv_limits
        current = session_day(now, self.cfg)
        session = day_net.get("date") or current
        by_day = self._history_by_day(self._costs_cfg())
        window, lookback = adv.get("after_exit_minutes"), adv.get("reentry_lookback_days")
        running = current if positions_final_at(now, self.cfg) is None else None
        # T-4153 (live 19 Nov before the open: "today's P&L has given back ..." over Wednesday's figures): the session
        # the lines are about is named when it is not today's date
        said = date.fromisoformat(session)
        past = None if said == now.astimezone(IST).date() else f"{said:%a} {said.day} {said:%b}"
        book = book_account().id
        nets = {book: day_net, **{t["account"]: {"date": day_net.get("date"), "as_of": day_net.get("as_of"),
                                                 "value": t.get("value"), "state": t.get("state"),
                                                 "reason": t.get("reason") or t.get("words")}
                                  for t in day_net.get("tracked") or [] if t.get("account")}}
        blocks = {}
        with self.repo.connect() as conn:
            for account in kite_session.account_ids():
                net = nets.get(account) or {"date": session, "value": None,
                                            "reason": "this account's day net is not read"}
                mine = (lambda r, a=account: account_of_key(r.get("position_key") or "") == a)
                acct_by_day = self._history_of(account, by_day)
                acct_records = [r for r in (records if account == book else tracked_records) if mine(r)] \
                    if len(kite_session.ACCOUNTS) > 1 else records
                row = keep_gains.best_row(conn, session, account=account)
                # only a session whose prices can still move is "still running": off-market (a weekend read belongs to
                # the last session) that session is finished and its close is listed
                sessions = keep_gains.gave_back_sessions(conn, running, account)
                record = (keep_gains.reentry_record(acct_by_day, date.fromisoformat(current), window, int(lookback))
                          if acct_by_day is not None and window and lookback else None)
                today_legs = None if acct_by_day is None else acct_by_day.get(session, [])
                kept = keep_gains.kept_today(row, net, today_legs)
                # T-2691: the advisory lines Trades shows (only while the owner's advisory warnings are on)
                lines = (keep_gains.advisories(kept, today_legs, adv.get("giveback_advisory_pct"),
                                               adv.get("cooldown_after_loss_minutes"), past)
                         if adv.get("guardrails_enabled") else [])
                blocks[account] = {"kept_today": kept, "after_exit": keep_gains.after_exit(acct_records, now, window, record),
                                   "gave_back_sessions": sessions, "keep_advisories": lines,
                                   "advisories_for": past}   # T-4268: the earlier session the lines are about (None = today's)
        return {**blocks[book], "by_account": blocks}

    _hist_split: tuple | None = None

    def _history_of(self, account: str, by_day: dict[str, list[dict]] | None) -> dict[str, list[dict]] | None:
        """T-3432: one Kite account's stored legs per session day, split once per ``_history_by_day`` build (the
        positions read runs every few seconds; the split is redone only when a stored leg changed)."""
        if by_day is None:
            return None
        if self._hist_split is None or self._hist_split[0] is not by_day:
            self._hist_split = (by_day, {})
        split = self._hist_split[1]
        if account not in split:
            split[account] = {d: [r for r in legs if account_of_key(r.get("position_key") or "") == account]
                              for d, legs in by_day.items()}
        return split[account]

    def gave_back_record(self, account: str, now: datetime, closed: dict | None = None) -> dict:
        """T-3432: one Kite account's per-session best, close and given back (History > Gave back by session).
        ``closed`` (T-4221): the closed-trade list the caller already read (``closed_trades``); a session outside its
        range reads its own day."""
        running = session_day(now, self.cfg) if positions_final_at(now, self.cfg) is None else None
        listed = self._closed_nets(closed, account) if closed is not None else {}

        def closed_net_of(session: str) -> float | None:
            if closed is not None and closed["from"] <= session <= closed["to"]:
                return listed.get(session, 0.0)
            day = date.fromisoformat(session)
            return self._closed_nets(self._closed_trades(day, day), account).get(session, 0.0)

        with self.repo.connect() as conn:
            return keep_gains.gave_back_sessions(conn, running, account, closed_net_of=closed_net_of)

    def _closed_nets(self, body: dict, account: str) -> dict[str, float | None]:
        """T-4221 (live 19 Nov: the Gave back card's closed column read 19 Nov -16,410 and 12 Nov 0 against a closed
        list of +33,394 and -948): the net of ``account``'s closed trades per session day, summed from the closed-trade
        list's own rows, the figure its rows show (``net_since_entry``), listed on the IST day of the exit like the
        list. A session with a trade whose net is unknown: None (no split is said, never a partial sum). A session
        with no trade is absent (the caller says 0)."""
        out: dict[str, float | None] = {}
        for item in body.get("items") or []:
            if account_of_key(item.get("position_key") or "") != account:
                continue
            day = _parse(item["exit_at"]).astimezone(IST).date().isoformat()
            net = parse_number(item.get("net_since_entry"))
            out[day] = None if net is None or out.get(day, 0.0) is None else out.get(day, 0.0) + net
        return {day: None if net is None else round(net, 2) for day, net in out.items()}

    def note_day_net(self, day_net: dict, now: datetime, close: bool = False) -> dict | None:
        """T-993: record the session's running best of THE day net (keep_gains.record_best). In the session only a LIVE
        figure of the current session (shared.session) counts; ``close`` = the read after the close, whose figure is the
        session's close. A kept (earlier session's) or unknown figure is never recorded. T-3432: each Kite account's
        own figure under its own id (the headline is the book's; ``tracked`` holds each other account's); returns the
        book's row."""
        session = session_day(now, self.cfg)
        if day_net.get("kept") or day_net.get("date") != session:
            return None
        figures = [(book_account().id, day_net.get("value"), day_net.get("state"))] + [
            (t["account"], t.get("value"), t.get("state")) for t in day_net.get("tracked") or [] if t.get("account")]
        rows = {}
        with self.repo.connect() as conn:
            for account, raw, state in figures:
                value = parse_number(raw)
                if value is None or (not close and state != "LIVE"):
                    continue
                rows[account] = keep_gains.record_best(conn, session, value, now, close=close, account=account)
        return rows.get(book_account().id)

    async def record_day_best(self, now: datetime) -> dict | None:
        """T-993: one worker pass's best-point sample, from the shared positions build (the day net other services
        read; no second build of the day net)."""
        if not market_open(now, self.cfg)[0]:
            return None
        body = json.loads(await self.shared_positions("open"))
        return self.note_day_net((body.get("day") or {}).get("day_net") or {}, now)

    _hist_cache: tuple | None = None
    _hist_lock = threading.Lock()

    def _history_by_day(self, costs_cfg) -> dict[str, list[dict]] | None:
        """Every stored session's legs (session day -> legs with their since-entry charges), for the own-history facts
        (entries_history, reentry_record, gave_back_days). Read-only; cached until a stored leg changes; None when the
        store cannot be read (the facts are then omitted).
        T-4204 / T-3791 (live 9 Dec 2026: ten threads in this build at once, 13 s each, /api/trades/status 57 s): in
        session every pass rewrites the open legs, so each pass made every reader rebuild EVERY stored leg. Only the
        rows written since the last build are read and built again (a row's rowid and updated_at say which), and
        readers that arrive together wait for one build."""
        try:
            with self._hist_lock, self.repo.connect() as conn:
                stamps = [tuple(r) for r in packed_tuples(conn, "SELECT id, rowid, updated_at FROM personal_positions "
                                                          "ORDER BY rowid")]
                key = ((costs_cfg or {}).get("config_version"), costs_cfg is None, tuple(stamps))
                if self._hist_cache and self._hist_cache[0] == key:
                    return self._hist_cache[1]
                held = self._hist_cache[2] if self._hist_cache and self._hist_cache[0][:2] == key[:2] else {}
                changed = [i for i, rowid, at in stamps if (held.get(i) or (None,))[0] != (rowid, at)]
                payloads: list[dict] = []
                for start in range(0, len(changed), 500):
                    chunk = changed[start:start + 500]
                    payloads += [json.loads(r["payload"]) for r in packed_dicts(
                        conn, f"SELECT payload FROM personal_positions WHERE id IN ({','.join('?' * len(chunk))})",
                        tuple(chunk))]
                fresh = {p["id"]: p for p in trade_advice.hydrate(conn, payloads)}
                rows: dict[str, tuple] = {}
                by_day: dict[str, list[dict]] = {}
                for ident, rowid, at in stamps:
                    if ident in fresh:
                        built = (rowid, at), self._history_leg(fresh[ident], costs_cfg)
                    else:
                        built = held.get(ident)
                    if built is None:
                        continue
                    rows[ident] = built
                    if built[1] is not None:
                        by_day.setdefault(built[1][0], []).append(built[1][1])
                self._hist_cache = (key, by_day, rows)
                return by_day
        except Exception:   # noqa: BLE001 - an own-data hint; unknown means it is omitted
            return None

    def _history_leg(self, pos: dict, costs_cfg) -> tuple[str, dict] | None:
        """One stored leg's (session day, row) of ``_history_by_day``; None for a leg the history leaves out."""
        if pos.get("status") not in ("OPEN", "CLOSED") or pos.get("carried"):
            return None
        # T-620: a closed leg's charges are the contract's charges_since_entry (one builder)
        ch = (self._contract(pos, costs_cfg, False)["charges_since_entry"]
              if pos["status"] == "CLOSED" and costs_cfg is not None else None)
        return self._session_day(pos), {**pos, "costs": ch}

    @staticmethod
    def _costs_cfg():
        try:
            from option_charges import load_costs
            return load_costs()
        except Exception:   # costs are optional: unknown stays unknown
            return None

    def quote_state(self, now: datetime) -> dict:
        """Age of the last price read, said honestly: outside the session (after the close, a weekend or holiday) an
        old price is "market closed · last price at close", not STALE; STALE only while the session is open."""
        open_, why = market_open(now, self.cfg)
        q = self._quote_at
        age = round((now - q).total_seconds(), 1) if q else None
        closed = why in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY")
        if not open_:
            state = "MARKET_CLOSED" if closed else "SESSION_UNKNOWN"
            label = ("market closed · last price at close" if closed else
                     f"market session unknown ({why}) · last price read "
                     f"{q.astimezone(IST).strftime('%H:%M') if q else '—'}")
        elif age is None or age > self.cfg.quote_max_age_seconds:
            state, label = "STALE", f"price older than {self.cfg.quote_max_age_seconds:g} s"
        else:
            state, label = "LIVE", "live"
        base = {"as_of": _iso(q), "age_seconds": age, "state": state, "label": label, "market": why,
                "max_age_seconds": self.cfg.quote_max_age_seconds}
        return {**base, **self.live_quote(now, base)}   # 8 Oct: source KITE_WS (live) or KITE_REST (delayed)

    def _view(self, pos: dict, now: datetime | None = None, entries_today: float | None = None) -> dict:
        pos = first_fill_entry(pos)   # owner 21 Nov 2026: a late-started Tracker's entry time is the first fill's
        price = None
        if pos["status"] == "OPEN":   # T-1327: the one price (and its age) the 1 s price feed serves, never a second
            price = self.position_price(pos, now or datetime.now(timezone.utc))
            if price["ltp"] is not None and price["ltp"] != pos.get("ltp"):
                un = self._unrealised(pos, price["ltp"])
                pos = {**pos, "ltp": price["ltp"], **({"pnl": un, "unrealised": un, "leg_pnl": None if pos.get(
                    "realised") is None else round(pos["realised"] + un, 2)} if un is not None else {})}
        levels = pos.get("levels") or {}
        risk = levels.get("risk") or {}
        entry, ltp = pos.get("avg_price"), pos.get("ltp")
        sign = 1 if pos.get("side") == "BUY" else -1
        is_open = pos["status"] == "OPEN"
        view = {"id": pos["id"], "source": SOURCE, "tradingsymbol": pos["tradingsymbol"], "exchange": pos["exchange"],
                # one name everywhere: Zerodha display name for reading, raw tradingsymbol for copy
                "name": pos.get("display_name") or pos["tradingsymbol"], "display_name": pos.get("display_name"),
                "instrument_token": pos.get("instrument_token"), "kind": pos.get("kind"),
                "underlying": pos.get("underlying"), "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                "option_type": pos.get("option_type"), "product": pos.get("product"), "side": pos.get("side"),
                "quantity": pos.get("quantity"), "lot_size": pos.get("lot_size"),
                "lots": lots_of(pos.get("quantity"), pos.get("lot_size"), None if pos["status"] != "OPEN" else pos.get("lots")),
                "leg_no": pos.get("leg_no"), "max_quantity": pos.get("max_quantity"),
                "avg_price": entry, "avg_basis": pos.get("avg_basis"), "entry_price": pos.get("entry_price"),
                "anchor_entry": pos.get("anchor_entry"), "ltp": ltp, "broker_gtt": pos.get("broker_gtt"),
                "product_reconciliation": pos.get("product_reconciliation"),
                # open P&L = (LTP - average) x quantity on the fills basis; leg_pnl adds the realised part
                "pnl": pos.get("pnl") if is_open else pos.get("realised"), "realised": pos.get("realised"),
                "unrealised": pos.get("unrealised") if is_open else 0.0, "leg_pnl": pos.get("leg_pnl"),
                "pnl_basis": pos.get("pnl_basis"),
                "pnl_pct": round(sign * (ltp - entry) / entry * 100, 2) if is_open and entry and ltp is not None
                else (round(sign * (pos["exit_price"] - entry) / entry * 100, 2)
                      if not is_open and entry and pos.get("exit_price") is not None else None),
                "opened_at": pos.get("opened_at"), "opened_at_basis": pos.get("opened_at_basis"),
                "status": pos["status"], "closed_at": pos.get("closed_at"), "exit_price": pos.get("exit_price"),
                "exit_price_basis": pos.get("exit_price_basis"),
                # T-2389: SOLD_FROM_HOLDINGS = shares sold from the account's holdings (entry = the holding's average)
                "close_kind": close_kind_of(pos), "holding": pos.get("holding"),
                "holding_reason": pos.get("holding_reason"),
                "levels": {"status": levels.get("status"), "stop": levels.get("stop"), "targets": levels.get("targets") or [],
                           "trailing_stop": pos.get("current_stop") if pos.get("current_stop") != levels.get("stop") else None,
                           "current_stop": pos.get("current_stop"),
                           "underlying_invalidation": levels.get("underlying_invalidation"),
                           "method": levels.get("method"), "label": levels.get("label"),
                           "config_version": levels.get("config_version"), "reasons": levels.get("reasons") or [],
                           # T-2792: where the levels come from now ("from the 10:42 signal", "set at entry; ...")
                           "source": pos.get("levels_source"),
                           # owner 5 Nov 2026: the targets from extended.from_n on are the rule's extension
                           "extended": levels.get("extended"),
                           # owner 12 Nov 2026: the targets that extension will add, known from the start (planned)
                           "planned": target_extension.planned(pos, self._extend_cfg()) if is_open else None},
                # T-1322: core's entry checks (e.g. risk_reward FAIL) for the weak-entry chip and the evening review
                # T-1522: reward_risk on the gate's basis (rr_used names the target), from the one helper
                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "reward_risk": risk.get("reward_risk"),
                         "rr_used": risk.get("rr_used"),
                         "checks": [dict(c) for c in risk.get("checks") or [] if isinstance(c, dict)]},
                # owner 5 Nov 2026: `price` is what traded when the event fired; `level` is the level the event is
                # about (the target reached, the stop moved TO, the stop hit), as the levels were at that moment
                "events": [{"type": e["event_type"], "at": e["event_timestamp"], "price": e["price"],
                            "traded": e["price"], "level": event_level(e),
                            "message": e["message"], "latency_seconds": e.get("latency_seconds"),
                            "summary": e.get("summary"),   # T-2792: "Targets updated 10:45 · T2 627.90 → 640.10"
                            # T-3922: did this event ring (position_state.decide)? False = kept quiet on purpose (a
                            # further target, a repeat): the Trades alerts card lists those too. None: recorded before
                            "sounds": (e.get("alert") or {}).get("sounds") if isinstance(e.get("alert"), dict) else None,
                            "retired": e["event_type"] in retired,
                            "retired_label": "retired rule" if e["event_type"] in retired else None,
                            # T-2794: the opened event says the entry the page uses (the average now), labelled
                            **(opened_event_view(e, {"avg_price": entry, "side": pos.get("side"),
                                                     "quantity": pos.get("quantity")})
                               if e["event_type"] == OPENED else {})}
                           for retired in (retired_event_types(),) for e in self.events_for(pos["id"])],
                "carry_outcomes": self.carry_outcomes_for(pos["id"]),
                "idea_link": self.idea_link_for(pos["id"])}
        view["user_plan"] = pos.get("user_plan")
        # owner 5 Nov 2026: the levels reached so far (with time and traded price) for the Targets & stop table
        view["level_hits"] = recorded_hits(view["events"])
        view["level_sources"] = level_sources(pos)   # T-1311: one level source, core vs yours (T-1529: closed legs too)
        view["price_source"], view["price_at"] = pos.get("price_source"), pos.get("price_at")   # live tick vs REST
        if price is not None:   # T-1327: the price block every reader shows: source, its own time, age, label
            view["price"] = price
            view["price_source"], view["price_at"] = price["source"], price["price_at"]
        view["first_seen"] = pos.get("first_seen")
        view["anchor_entry"] = pos.get("anchor_entry")
        if pos.get("kind") == "OPTION":
            quote = pos.get("underlying_quote") or {}
            view.update(underlying_ltp=quote.get("ltp"), underlying_as_of=quote.get("as_of"),
                        underlying_source=quote.get("source"), underlying_age_seconds=quote.get("age_seconds"),
                        underlying_reason=quote.get("reason") or
                        (None if quote.get("ltp") is not None else "data collector quote has not been captured"))
        # R-083: ONE verdict (HOLD / BOOK / EXIT) from the technical stop, trail and targets only; the clients
        # render it. Sizing (risk at the rule stop, facts only, T-887) is separate information, never a stop.
        view["verdict"] = verdict_for({**view, "levels": view["levels"],   # T-3910: the stop read's open doubt
                                        "stop_doubt": pos.get("stop_doubt"),
                                        # T-4031: the break-even after charges, said when the targets sit under the average
                                        "break_even": break_even(parse_number(pos.get("avg_price")),
                                                                 parse_number(pos.get("quantity")), pos.get("side"),
                                                                 gtt_plan.charges_for(pos, self._costs()))}) if is_open else None
        if view["verdict"] is not None and view["verdict"].get("reason") == "STOP":   # T-3382: escalates per session
            past = position_state.past_stop(view.get("ltp"), view["verdict"]["stop"], pos.get("side"),
                                            position_state.breach_since(view["events"]), now or datetime.now(timezone.utc))
            if past is not None and past["session"]:
                view["verdict"] = {**view["verdict"], "past": past,
                                   "headline": f"{view['verdict']['headline']} · {past['session_words']}"}
        view["sizing"] = sizing_for(view) if is_open else None
        view["state_line"] = position_state.state_line({**pos, **{k: view[k] for k in ("unrealised", "realised") if k in view}}) if is_open else None   # T-3194
        if view["verdict"] is not None:
            at = (now or datetime.now(timezone.utc)).astimezone(IST)
            bounds = session_bounds(self.cfg, at.date())
            if type(self)._adv_limits is None:
                type(self)._adv_limits = advisory_limits()
            after_close = bounds is None or at.time() > bounds[1]
            broken = advisory_rules(pos, view["sizing"], type(self)._adv_limits,
                                    entries_today=int(entries_today) if entries_today is not None else None,
                                    after_close=after_close)
            view["verdict"] = {**view["verdict"], "rules_broken": broken, "facts": position_facts(pos, after_close),
                               "rules_basis": "advisory rules: they never block and never change the action"}   # D-006
            if broken and view["verdict"]["reason"] == "WITHIN_RULES":
                view["verdict"]["reason"] = "RULES_BROKEN_ADVISORY"
        costs_cfg = self._costs()
        # T-539: risk_inputs feed the daily budget (Tracker day block and Orchestrator /risk-day): TODAY's basis.
        # risk_now (the position's own risk and R) stays on the since-entry basis.
        # T-3398: an open leg whose contract's expiry day has ended (shared.session) reads expired: settled at its last
        # price, P&L final, no stop / target action (view_parts.open_row) and no stop alarm (personal_levels._check);
        # committee review 13 Nov 2026 (action 2): its risk inputs book it CLOSED at the settlement (no open risk)
        view["expired"] = contract_expired(pos, now or datetime.now(timezone.utc), self.cfg) if is_open else None
        # T-3467 (live 13 Nov 10:16, account B: yesterday's expired SENSEX 12 Nov 82600 CE, no exit fill, made Room
        # today's realised_net, used and every loss check unknown): the row's risk inputs are TODAY's (the listing's
        # IST day, as positions() reads it), so a contract that expired before today was booked on its own expiry day
        # and adds nothing today (_expired_inputs); without ``today`` it was valued again on today's basis from no fills
        view["risk_inputs"] = self._risk_inputs(pos, costs_cfg, day_basis=True, expired=view["expired"],
                                                today=(now or datetime.now(timezone.utc)).astimezone(IST).date().isoformat())
        view["risk_now"] = self._risk_now(pos, self._risk_inputs(pos, costs_cfg), costs_cfg) if is_open else None
        if is_open:
            # T-2844 (live 5 Nov NIFTY 24500 CE after an add: risk.rupees_to_stop 9,555 = the ideas service's figure at
            # ENTRY for 390 at 79.75 to 55.25, beside risk_now 11,358.76): an open leg says ONE open risk, risk_now's
            # (average entry of the quantity held, fills FIFO, to the stop in force); the entry figure is kept by name
            view["risk"] = {**view["risk"], "rupees_to_stop": view["risk_now"]["risk_at_stop"],
                            "rupees_to_stop_basis": "RISK_NOW", "rupees_to_stop_at_entry": risk.get("rupees_to_stop")}
        view["time_facts"] = self._time_facts(pos, datetime.now(timezone.utc)) if is_open else None
        view["profit_steps"] = (self._profit_steps(pos, costs_cfg, datetime.now(timezone.utc))
                                if is_open and pos.get("kind") == "OPTION" else None)
        view.update(self._fills_view(pos))
        # T-620: THE per-leg P&L contract (fills_basis.pnl_contract); pnl_since_entry / pnl_today below are aliases
        contract = self._contract(pos, costs_cfg, bool(pos.get("carried")))
        view.update(contract)
        view.update(self._pnl_bases(pos, contract, self._book_session(now or datetime.now(timezone.utc))))
        view["gtt_plan"] = gtt_plan.leg_view(pos, contract, costs_cfg)   # T-3420: the system's shadow GTT plan vs yours
        if not is_open:
            src = fills_basis.exit_source(pos.get("fill_list"), pos.get("product"))
            view.update(exit_source=src["source"], exit_source_reason=src["reason"],
                        exit_source_basis=src.get("basis"))
            # T-1813: the one trade R of the closed leg (closed_r); the Desk's Review card reads it, never recomputes
            r = closed_r(pos, contract.get("net_since_entry"))
            view.update({k: v for k, v in r.items() if k != "trade_risk"})
            # T-1525: the rule review rides on every closed record (the Desk's monitor and Review read this view)
            types = [e["type"] for e in view["events"]]
            view["review"] = self.rule_review(pos, types, exit_slip(pos, view["events"], r["trade_risk"]),
                                              self.trade_idea(pos["id"]))   # T-2929: the owner's link, else the recorded idea match
        # T-1185: the same answer split in two: what was filled and what the leg made (never from a level), and core's
        # advice (levels, trailed stop, your plan). The flat fields above stay for every existing reader.
        view["facts"] = {k: view.get(k) for k in FACT_KEYS if k in view}
        view["advice"] = trade_advice.advice_of(pos)
        return view

    def rule_review(self, pos: dict, event_types, slip: dict | None, idea_link: dict | None) -> dict:
        """T-1525: the closed leg's rule review (closed_rule_review), the one builder every reader renders."""
        if type(self)._adv_limits is None:
            type(self)._adv_limits = advisory_limits()
        return closed_rule_review(pos, event_types=event_types, idea_linked=idea_link is not None,
                                  limits=type(self)._adv_limits, slip=slip,
                                  idea_entry=(idea_link or {}).get("idea_entry"))

    @classmethod
    def _contract(cls, pos: dict, costs_cfg, carried: bool) -> dict:
        """T-620: the leg's P&L contract (gross / charges / net since entry and today), the one builder."""
        return fills_basis.pnl_contract(pos, costs_cfg, carried, cls._square_off_charge_cfg())

    def _book_session(self, now: datetime) -> str:
        """T-3178: the session the rows' "today" figures are valued in: the broker day of the last positions read
        (``_read_day``, kept as ``book_day``; it moves to the next session once Kite's book has reset), else the
        session ``now`` belongs to (shared.session). Never the calendar date."""
        return self.state.get("book_day") or session_day(now, self.cfg)

    @classmethod
    def _figures_session(cls, pos: dict) -> str:
        """T-3178: the session the leg's stored realised / carry figures belong to: its last fills read's session
        (``session_realised``), else its carry day, else the record's own session."""
        return ((pos.get("session_realised") or {}).get("session") or (pos.get("carry_day") or {}).get("day")
                or cls._session_day(pos))

    @classmethod
    def _pnl_bases(cls, pos: dict, contract: dict | None = None, session: str | None = None) -> dict:
        """T-539: the leg's two P&L figures, each with its basis. `pnl_since_entry` = realised + unrealised on the
        FIFO fills basis from the leg's entry (the existing pnl / realised / leg_pnl fields, unchanged); `pnl_today` =
        today's P&L with a carried quantity marked from the previous session close (Kite's day / M2M view). The
        carried quantity was bought in an earlier session, so its fill is not in today's fill list (Kite /trades is
        today only); `carry` names its quantity, carry price and the previous close instead.
        T-620: `pnl_since_entry` is an alias of the contract's gross_since_entry (one figure, one builder).
        T-3178: ``session`` = the session being valued (``_book_session``); a leg whose figures are of an earlier
        session books nothing in it (fills_basis.earlier_session_today), so a row never carries the last session's
        money into the next one after Kite's book reset."""
        if contract is None:
            contract = fills_basis.pnl_contract(pos, None, bool(pos.get("carried")))
        since = contract["gross_since_entry"]
        figures = cls._figures_session(pos)
        today = (fills_basis.earlier_session_today(pos.get("status"), figures, session)
                 if session and figures and figures < session else cls._today(pos, None))
        cd = pos.get("carry_day") or None
        return {"carried": bool(pos.get("carried")),
                "pnl_since_entry": since, "pnl_since_entry_basis": fills_basis.PNL_SINCE_ENTRY_BASIS,
                "pnl_today": today["pnl_today"], "pnl_today_basis": today["pnl_today_basis"],
                "pnl_today_reason": today["pnl_today_reason"], "realised_today": today["realised_today"],
                "unrealised_today": today["unrealised_today"],
                "carry": None if not cd else {k: cd.get(k) for k in ("quantity", "carry_price", "prev_close",
                                                                     "prev_close_source", "closed_quantity", "day")}}

    @staticmethod
    def _fills_view(pos: dict) -> dict:
        """T-391.BE1: the leg's Kite fills (time, side, qty, price, trade id, order id, OPEN/CLOSE effect) and their
        count, from the same fills the leg figures are built from. Older records have none: null + reason.
        T-2804: the reason in plain words, and a leg bought in an earlier session says why its entry fill cannot be
        listed: Kite's GET /trades is "all executed trades for the day" (https://kite.trade/docs/connect/v3/orders/,
        retrieved 2026-11-05), so its entry is Kite's average price, labelled an estimate.
        T-2809: a carried leg lists its own entry fills from the server's stored fills (rows with ``carried`` and their
        ``session``); only when the store does not hold them is the entry the estimate, said with the store's reason."""
        rows = pos.get("fill_list")
        carried = bool(pos.get("carried")) or bool(pos.get("carried_into"))
        earlier = FILLS_EARLIER_SESSION + (f" ({pos['carry_entries_reason']})" if pos.get("carry_entries_reason")
                                           else "")
        if not isinstance(rows, list):
            reason = (FILLS_NOT_KEPT if pos.get("status") != "OPEN" else
                      earlier if carried else FILLS_NOT_READ_YET)
            return {"fills": None, "fill_count": None, "fills_reason": reason}
        if carried and not rows and pos.get("status") == "OPEN":
            return {"fills": None, "fill_count": 0, "fills_reason": earlier}
        # T-3739: a carried leg lists the fills of the lots it sold in earlier sessions first (``earlier_session``), so
        # the list is every fill of the leg and adds up to its gross; money booked earlier without kept fills says so
        before, before_reason = fills_basis.earlier_fills(pos.get("carry_in"))
        fills = [{**{k: f.get(k) for k in fills_basis.FILL_ROW_KEYS}, "session": f.get("session"),
                  "earlier_session": True} for f in before]
        fills += [{**{k: f.get(k) for k in fills_basis.FILL_ROW_KEYS},
                   **({"session": f.get("session"), "carried": True} if f.get("carried") else {})} for f in rows]
        return {"fills": fills, "fill_count": len(fills), "fills_reason": None,
                "fills_earlier_reason": before_reason, "fills_basis": "KITE_FILLS_TRADE_JOURNAL"}

    @staticmethod
    def _square_off_charge_cfg() -> dict | None:
        """zerodha.auto_square_off_charge from config/broker_rules.yaml (verified from Zerodha support, dated there)."""
        from trades.personal_trades import PersonalTracker# the one class
        try:
            from shared.contracts import option_facts
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_facts.load_config()
            return ((PersonalTracker._tf_cfg.get("broker_rules") or {}).get("zerodha") or {}).get("auto_square_off_charge")
        except Exception:  # noqa: BLE001 - unknown stays unknown
            return None

    def _risk_now(self, pos: dict, inputs: dict, costs_cfg) -> dict:
        """Design 9.2 for an open leg: risk at the current stop (from the average entry, all charges and the exit
        slippage, review M1) in rupees (T-887: no R against a personal 1R), the trade's own R-multiple now and the stop
        used. Unknown -> null + reason."""
        from shared.contracts import daily_budget
        at = daily_budget.leg_at_stop(inputs, costs_cfg)
        # T-512 (re-review D-01): trade R is measured from the AVERAGE entry of the quantity held (the same FIFO
        # average the P&L uses), against the stop recorded at entry (T-391 MF2). The first lot's price (anchor_entry)
        # overstated R after lots were added and could give R the opposite sign to the rupee result.
        entry, ltp = parse_number(pos.get("avg_price")), parse_number(pos.get("ltp"))
        if entry is None:
            entry = parse_number(pos.get("anchor_entry"))
        initial = parse_number(((pos.get("levels_at_entry") or {}).get("stop")))
        if initial is None:
            initial = parse_number((pos.get("user_plan") or {}).get("initial_stop") or (pos.get("user_plan") or {}).get("stop"))
        side = 1 if pos.get("side") == "BUY" else -1
        risk = None if at["pnl_at_stop"] is None else round(-at["pnl_at_stop"], 2)
        return {"stop": inputs.get("current_stop"), "stop_source": inputs.get("stop_source"),
                "risk_at_stop": risk,
                # T-2050: the result at THE stop in force before charges (directional, any segment); a gain when a
                # trailed stop is past the entry. Known while a charge is not (then risk_at_stop is None + reason)
                "gross_at_stop": at["gross_at_stop"],
                "exit_charges": at["exit_charges"], "exit_slippage": at["exit_slippage"],
                "entry_charges": at["entry_charges"],
                "r_multiple_now": (round(side * (ltp - entry) / abs(entry - initial), 2)
                                   if None not in (ltp, entry, initial) and entry != initial else None),
                "r_multiple_basis": "the trade's own risk: average entry of the quantity held to the stop recorded at entry",
                "reason": at["reason"] if risk is None else None,
                "text": ("risk not known: no stop set" if inputs.get("current_stop") is None else None)}   # T-1728: plain words

    def set_plan(self, position_id: str, stop: float, targets: list[float] | None = None,
                 now: datetime | None = None, exit_at: str | None = None, source: str | None = None) -> dict:
        """The user's OWN plan for an OPEN position (6 Oct: "no stop set" must be fixable in the UI): stop, optional
        targets, and (T-1906, T-1035 slice 2) an optional plan exit time ``exit_at`` ('HH:MM' IST, today, inside the
        trading window of config/session_schedule.yaml) and ``source`` (where the idea came from, e.g. "Liquide";
        typed by the owner and labelled as his). Recorded with its time; R and the outcome use the stop recorded first.
        On an own trade (no MarketMind idea plan behind it) the plan drives the lifecycle alerts: your stop, your
        targets and your exit time (``_check_own_plan`` / ``_time_check``). It changes no verdict and can only be set
        while the position is open (never after the outcome is known). A later call without exit_at / source keeps
        the ones recorded before."""
        self.initialize()
        now = now or datetime.now(timezone.utc)
        stop = parse_number(stop)
        if stop is None or stop <= 0:
            raise ValueError("stop must be a positive price")
        clean = [t for t in (parse_number(v) for v in (targets or [])) if t is not None and t > 0][:3]
        exit_iso = _plan_exit_at(exit_at, now) if exit_at not in (None, "") else None
        source = _plan_source(source)
        with self.repo.connect() as conn:
            row = conn.execute("SELECT payload FROM personal_positions WHERE id=?", (position_id,)).fetchone()
            if row is None:
                raise LookupError("position not found")
            pos = trade_advice.hydrate(conn, [json.loads(row["payload"])])[0]
            if pos.get("status") != "OPEN":
                raise ValueError("a stop can only be recorded while the position is open")
            entry = parse_number(pos.get("anchor_entry")) or parse_number(pos.get("avg_price"))
            buy = pos.get("side") == "BUY"
            if entry is not None and ((buy and stop >= entry) or (not buy and stop <= entry)):
                raise ValueError(f"stop must be {'below' if buy else 'above'} the entry {entry:g} to define the risk")
            prior = pos.get("user_plan") or {}
            # Trader review (T-400): R is measured against the stop recorded FIRST (at entry, or the first time the user
            # recorded one), never the latest; the current stop is a separate field and every move is an event.
            initial = parse_number(prior.get("initial_stop")) if prior else None
            if initial is None:
                initial = parse_number(prior.get("stop")) if prior else None
            first = initial is None
            moves = list(prior.get("moves") or [])
            if not first and parse_number(prior.get("stop")) != stop:
                moves.append({"from": prior.get("stop"), "to": stop, "at": _iso(now)})
            pos["user_plan"] = {"stop": stop, "targets": clean, "set_at": _iso(now), "entry_at_set": entry,
                                "source": "USER", "initial_stop": stop if first else initial,
                                "initial_set_at": _iso(now) if first else prior.get("initial_set_at") or prior.get("set_at"),
                                "moves": moves,
                                "exit_at": exit_iso or prior.get("exit_at"),
                                "idea_source": source or prior.get("idea_source"),
                                "alerts": prior.get("alerts") or {"targets_hit": 0, "stop_hit": False}}
            if not first and parse_number(prior.get("stop")) != stop:
                self._emit(conn, pos, "USER_STOP_MOVED", f"{len(moves)}|{stop}", stop, now,
                           f"{pos['tradingsymbol']}: your stop moved from {prior.get('stop')} to {stop} "
                           f"(R stays measured from the stop recorded first, {initial}).")
            self._save(conn, pos, now)
        self._shared_positions.clear()   # T-2258: a plan the user just set is in the next service read
        return {"id": position_id, "user_plan": pos["user_plan"]}
