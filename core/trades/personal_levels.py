"""The tracker's checks of an open leg: rule levels, stop / target / trail, own plan, time, risk and the watch.

Moved out of personal_trades.py unchanged (owner 9 Nov 2026, Trades rebuild: no module over ~1,000 lines); PersonalTracker
(trades.personal_trades) is the one class that mixes it in. Read-only towards the broker: nothing here places,
modifies or cancels an order."""
from __future__ import annotations

import asyncio
import httpx
import json
import math
import shared.session
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from shared.contracts import market_data_client
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.money import rupees
from shared.contracts.session_date import IST
from shared.observability.service_token import service_headers
from trades import at_line, expiry_settlement, fills_basis, gtt_plan, hedges, plan_restart, position_state, pullback_read, signal_levels, stop_read, target_extension
from trades.live_ticks import _int
from trades.personal_config import (_bar_closed_since, _local, _provenance, account_of_key, contract_expired, log,
                                    MIA_STOP_REACHED, PRIMARY_ACCOUNT, session_bounds)
from trades.personal_rules import (_fmt_rupees, _iso, _parse, advisory_limits, event_level, level_sources, own_plan, PLAN_BASES, stop_in_force,
                                   under_average)
from shared.contracts.numeric import parse_number
from shared.contracts.stop_words import stop_note
from urllib.parse import quote


class LevelsMixin:
    def _quote_ok(self, quote_at: datetime | None, now: datetime) -> bool:
        """No alert from a stale, undated or off-session quote (T-253)."""
        if quote_at is None:
            return False
        if abs((now - quote_at).total_seconds()) > self.cfg.quote_max_age_seconds:
            return False
        local = quote_at.astimezone(IST)
        bounds = session_bounds(self.cfg, local.date())
        return bounds is not None and bounds[0] <= local.time() <= bounds[1]

    def _price_today(self, at: datetime | None, now: datetime) -> bool:
        """T-2844: a price a price alert may use: its own time is known, within the stale limit of ``now`` and at or
        after TODAY's session open (a pre-open or previous-session price never raises a price alert)."""
        opened = self._session_open_at(now)
        return at is not None and opened is not None and at >= opened and self._quote_ok(at, now)

    def _underlying_fresh(self, data: dict | None, now: datetime) -> bool:
        """T-2844: an underlying quote is used only while its own price time is fresh for ``now`` and of today's
        session (a quote stored by an earlier pass, e.g. the pre-open read, is read again, never reused)."""
        return bool(data) and data.get("ltp") is not None and self._price_today(_parse(data.get("price_at")), now)

    def _plan_recheck_due(self, pos: dict, now: datetime, asked: datetime) -> bool:
        """T-1338: a young open leg still on rule levels (no idea plan), untouched by any alert, target, trail or own
        stop, asks again every plan_recheck_seconds within plan_link_window_seconds of first being seen."""
        levels = pos.get("levels") or {}
        first = _parse(pos.get("first_seen"))
        return (levels.get("status") == "AVAILABLE" and levels.get("basis") not in PLAN_BASES
                and pos.get("status") == "OPEN" and first is not None
                and (now - first).total_seconds() <= self.cfg.plan_link_window_seconds
                and (now - asked).total_seconds() >= self.cfg.plan_recheck_seconds
                and not pos.get("targets_hit") and not STOP_HIT_KINDS & set(pos.get("events_seen") or [])
                and pos.get("current_stop") == levels.get("stop") and not pos.get("user_plan"))

    async def _ensure_levels(self, client, pos: dict, now: datetime) -> None:
        asked = _parse(pos.get("levels_requested_at"))
        have = (pos.get("levels") or {}).get("status") == "AVAILABLE"
        if asked and have and self._plan_recheck_due(pos, now, asked):
            levels = await self._levels(client, pos, plan_check=True)
            pos["levels_requested_at"] = _iso(now)
            if levels.get("status") == "AVAILABLE" and levels.get("basis") in PLAN_BASES:
                # the leg is linked to an idea now: track it on that idea's plan (the rule levels are kept for audit)
                pos["levels_before_plan"] = {k: (pos.get("levels") or {}).get(k)
                                             for k in ("stop", "targets", "method", "basis", "config_version")}
                levels = {**levels, "provenance": _provenance()}
                pos["levels"] = levels
                pos["current_stop"] = levels.get("stop")
                pos["trail_state"] = (levels.get("trailing") or {}).get("state")
                pos["levels_at_entry"] = {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation",
                                                                     "method", "config_version", "entry_price")}
            await asyncio.to_thread(self._save_one, pos, now)
            return
        if asked and (have or (now - asked).total_seconds() < self.cfg.levels_retry_seconds):
            return
        if parse_number(pos.get("anchor_entry")) is None and not have:
            # T-2031: no entry price of this leg's own yet (a re-opened contract before its fills arrive): no levels
            pos["levels"] = {"status": "UNAVAILABLE", "reasons": [pos.get("anchor_reason") or "no entry price for this leg yet"]}
            await asyncio.to_thread(self._save_one, pos, now)
            return
        levels = await self._levels(client, pos)
        pos["levels_requested_at"] = _iso(now)
        if levels.get("status") == "AVAILABLE":
            levels = {**levels, "provenance": _provenance()}   # T-365 (additive)
            pos["levels"] = levels
            pos["current_stop"] = levels.get("stop")
            pos["trail_state"] = (levels.get("trailing") or {}).get("state")
            if pos.get("levels_at_entry") is None:
                pos["levels_at_entry"] = {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation",
                                                                      "method", "config_version", "entry_price")}
        elif not have:
            pos["levels"] = levels
        await asyncio.to_thread(self._save_one, pos, now)

    async def _signal_plan(self, client, pos: dict) -> dict:
        """T-2792: the ideas service's latest ACTIVE signal plan for this leg's contract and side (read-only)."""
        _local(self.cfg.orchestrator_base)
        try:
            response = await client.get(self.cfg.orchestrator_base + "/api/ideas/signal-plan", headers=service_headers(),
                                        params={"tradingsymbol": pos["tradingsymbol"], "side": pos.get("side") or ""})
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reasons": [f"ideas signal plan unreachable ({type(exc).__name__})"]}
        if not isinstance(body, dict) or body.get("status") not in ("ACTIVE", "NO_SIGNAL", "UNAVAILABLE"):
            return {"status": "UNAVAILABLE", "reasons": ["invalid signal plan body"]}
        if body["status"] == "ACTIVE" and (parse_number(body.get("stop")) is None or not body.get("targets")
                                           or any(parse_number(t) is None for t in body["targets"])):
            return {"status": "UNAVAILABLE", "reasons": ["signal plan without a usable stop and targets"],
                    "unusable_plan": body}   # D-41: a leg entered on it says why it keeps its fill-time stop
        return body

    async def _follow_signal(self, client, pos: dict, now: datetime) -> None:
        """T-2792 (owner 5 Nov 2026 06:35): a held leg follows the latest MarketMind signal levels of its contract
        (trades.signal_levels: targets follow, a stop only tightens, your own plan / GTT stop wins, no signal keeps the
        levels). Asked every plan_recheck_seconds; an unreachable ideas service changes nothing."""
        why = signal_levels.skip_reason(pos)
        if why == "your plan":
            pos["levels_source"] = signal_levels.own_plan_source()
        if why:
            return
        asked = _parse(pos.get("signal_checked_at"))
        if asked is not None and (now - asked).total_seconds() < self.cfg.plan_recheck_seconds:
            return
        plan = await self._signal_plan(client, pos)
        pos["signal_checked_at"] = _iso(now)
        if plan.get("status") == "UNAVAILABLE":
            unusable = None if pos.get("stop_basis") else signal_levels.unusable_stop_basis(pos, plan.get("unusable_plan") or {})
            if unusable is not None:   # D-41: the idea's signal has no usable stop: the fill-time stop stays, said so
                self._record_stop_basis(pos, unusable, plan["unusable_plan"].get("idea_id"), now)
                await asyncio.to_thread(self._save_one, pos, now)
            return
        previous = pos.get("levels_source")
        if plan["status"] == "NO_SIGNAL":
            pos["levels_source"] = signal_levels.ended_source(previous, now)
            return
        plan = {**plan, "stop": float(plan["stop"]), "targets": [float(t) for t in plan["targets"]]}
        key = signal_levels.plan_key(plan)
        if (previous or {}).get("kind") == "SIGNAL" and previous.get("key") == key and not previous.get("ended_at"):
            return   # the same plan version as last time: nothing new
        out = signal_levels.follow(pos, plan, now)
        if "targets" in out["changes"]:
            # owner 5 Nov 2026: signal targets replace any extended ones (target_extension)
            pos["levels"] = {**{k: v for k, v in (pos.get("levels") or {}).items() if k != "extended"},
                             "targets": out["changes"]["targets"]}
            # T-2957: the targets reached are counted on the new plan (a kept T6 count read 'every target reached')
            hit = signal_levels.targets_still_hit(pos.get("targets_hit"), out["changes"]["targets"], pos["side"],
                                                  parse_number(pos.get("peak")))
            pos["targets_hit"] = hit
            if isinstance(pos.get("trail_state"), dict) and int(pos["trail_state"].get("targets_hit") or 0) > hit:
                pos["trail_state"] = {**pos["trail_state"], "targets_hit": hit}
        if "current_stop" in out["changes"]:
            pos["current_stop"] = out["changes"]["current_stop"]
        if out.get("stop_basis") is not None:   # D-41: where the stop at entry came from (read before levels.stop moves)
            self._record_stop_basis(pos, out["stop_basis"], plan.get("idea_id"), now)
        if out.get("entry_stop") is not None:
            # T-3919: the leg was entered on this idea: the idea's stop is its stop at entry (one stop on the Ideas
            # card, the quick view and the trade file; R from it). The Tracker's own rule stop is kept for audit.
            pos["levels_before_signal"] = {"stop": (pos.get("levels") or {}).get("stop"), "at": _iso(now),
                                           "idea_id": plan.get("idea_id")}
            pos["levels"] = {**(pos.get("levels") or {}), "stop": out["entry_stop"]}
            pos["levels_at_entry"] = {**(pos.get("levels_at_entry") or {}), "stop": out["entry_stop"]}
        pos["levels_source"] = out["source"]
        await asyncio.to_thread(self._save_followed, pos, out["event"], key, now)   # T-3485: off the event loop

    @staticmethod
    def _record_stop_basis(pos: dict, basis: dict, idea_id, now: datetime) -> None:
        """D-41: keep where the leg's stop at entry came from (shared.contracts.stop_words), the idea, the time and the
        stop worked out at the fill, once; every reader says it with ``stop_words.basis_words``."""
        pos["stop_basis"] = {**basis, "idea_id": idea_id, "at": _iso(now),
                             "fill_stop": parse_number((pos.get("levels") or {}).get("stop"))}

    def _save_followed(self, pos: dict, event: tuple | None, key: str, now: datetime) -> None:
        with self.repo.connect() as conn:
            if event is not None:
                kind, text, extra = event
                self._emit(conn, pos, kind, key, pos.get("ltp"), now, text, extra)
            self._save(conn, pos, now)

    async def _check(self, client, pos: dict, now: datetime) -> None:
        """The price checks of one leg (``_check_levels``), after restarting the rule plan of a leg held past its rule
        stop hit (owner 5 Nov 2026 13:45, ``plan_restart``): one PLAN_RESTARTED event with the restarted plan's stop
        (after the ladder / trail of this check) and next target.
        T-3356: the protection leg of a protective hedge (trades.hedges: a long put on a held long future or stock, a
        long call on a short one) raises no stop / target event of its own: its premium stop is not an exit (the
        pair's base leg carries the stop). Live 9-12 Nov: 4 STOP_HIT + 2 PLAN_RESTARTED on a BANKNIFTY put, 4
        TRAILING_STOP_HIT + 3 PLAN_RESTARTED on a NIFTY put, both protecting long futures."""
        # T-3398: an expired contract (personal_config.contract_expired: its expiry day's F&O trading has ended) is
        # settled: no stop / target alarm on it, whatever its last price did (live 12 Nov: SENSEX CE at 0.05 on B)
        # T-3485: the reads and writes around the price checks run on a worker thread, in the same order
        if contract_expired(pos, now, self.cfg) is not None or await asyncio.to_thread(self._is_protection, pos):
            await asyncio.to_thread(self._save_one, pos, now)
            return
        restart = await asyncio.to_thread(self._restart_plan, pos, now)
        await self._check_levels(client, pos, now)
        await asyncio.to_thread(self._gtt_shadow, pos, now)   # T-3420: the system's shadow GTT plan (places nothing)
        if restart is not None:
            await asyncio.to_thread(self._save_restarted, pos, restart, now)

    def _save_restarted(self, pos: dict, restart: dict, now: datetime) -> None:
        text, _summary, extra = plan_restart.event(pos, restart, now)
        with self.repo.connect() as conn:
            self._emit(conn, pos, plan_restart.PLAN_RESTARTED, f"R{len(pos.get('plan_restarts') or [])}",
                       pos.get("ltp"), now, text, extra)
            self._save(conn, pos, now)

    def _gtt_shadow(self, pos: dict, now: datetime) -> None:
        """T-3420 (owner 12 Nov 2026 23:00): build and step the SHADOW GTT plan of a primary-account leg
        (trades/gtt_plan.py) and record its new events. Shadow only: no Kite call of any kind is made here."""
        if account_of_key(pos.get("position_key") or "") != PRIMARY_ACCOUNT:
            return
        cfg = gtt_plan.load_config()
        if cfg is None:
            return
        before = len((pos.get("gtt_plan") or {}).get("events") or [])
        plan, events = gtt_plan.advance(pos.get("gtt_plan"), pos, now, cfg,
                                        gtt_plan.charges_for(pos, self._costs()), self._premium_today(pos, now))
        if plan is None:
            return
        pos["gtt_plan"] = plan
        if events:
            with self.repo.connect() as conn:
                gtt_plan.record(conn, pos["id"], events, before)
                self._save(conn, pos, now)

    def _is_protection(self, pos: dict) -> bool:
        """T-3356: is this open leg the protection of a protective hedge, among the open legs stored now (this leg as
        it is in memory)?"""
        if str(pos.get("kind") or "").upper() != "OPTION" or str(pos.get("side") or "").upper() != "BUY":
            return False
        with self.repo.connect() as conn:
            rows = [json.loads(r["payload"]) for r in
                    conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchall()]
        legs = [r for r in rows if r.get("id") != pos.get("id")] + [pos]
        return hedges.roles(legs).get(str(pos.get("id"))) == hedges.PROTECTION

    def _restart_plan(self, pos: dict, now: datetime) -> dict | None:
        """Owner 5 Nov 2026 13:45: a leg still open after its rule stop was recorded hit restarts the rule plan once per
        hit (``plan_restart.due``): the hit leaves the plan state (events_seen), the restart is recorded on the leg."""
        seen = pos.get("events_seen") or []
        if not STOP_HIT_KINDS & set(seen) or own_plan(pos) is not None or not self._premium_today(pos, now):
            return None
        kinds = sorted(STOP_HIT_KINDS)
        with self.repo.connect() as conn:
            row = conn.execute(f"SELECT at, type, payload FROM personal_events WHERE position_id=? AND type IN "
                               f"({','.join('?' * len(kinds))}) ORDER BY at DESC, rowid DESC LIMIT 1",
                               (pos["id"], *kinds)).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload"])
        hit = {"type": row["type"], "at": row["at"], "level": event_level(payload),
               "stop_source": payload.get("stop_source")}
        if not plan_restart.due(pos, hit, now, plan_restart.load_config()):
            return None
        restart = plan_restart.record(pos, hit, now)
        pos["events_seen"] = [e for e in seen if e not in STOP_HIT_KINDS]
        pos["plan_restarts"] = [*(pos.get("plan_restarts") or []), restart]
        return restart

    @staticmethod
    def _plan_key(pos: dict, key: str) -> str:
        """A stop event of a restarted plan is its own event (event ids are leg + type + key)."""
        n = len(pos.get("plan_restarts") or [])
        return f"R{n}|{key}" if n else key

    async def _check_levels(self, client, pos: dict, now: datetime) -> None:
        """STOP_HIT / STOP_NEAR / TARGET_n_HIT / TRAIL_MOVED against the leg's own anchor entry and current stop.
        Each at most once per leg per level (event_id = leg id + type + level). The stop alerted is the stop in force
        (T-2139: your plan / GTT when in force, else core's rule stop and its trail; never a rupee budget, R-083).
        T-400: STOP_HIT also fires when the underlying invalidation breaks first (should-fix 4; the premium check keeps working after 15:15 when spot-based checks are UNAVAILABLE); STOP_NEAR
        is one ATR of the setup timeframe from the stop in the same units (review M2), never a percent of the risk.
        T-1906: an own trade with the owner's plan is checked against that plan instead (``_check_own_plan``).
        T-2844: no price alert at all from a premium that is not a trade of today's session (``_premium_today``)."""
        if not self._premium_today(pos, now):
            await asyncio.to_thread(self._save_one, pos, now)
            return
        if own_plan(pos) is not None:
            await asyncio.to_thread(self._check_own_plan, pos, now)   # T-3485
            return
        levels, ltp = pos.get("levels") or {}, pos.get("ltp")
        mia_stop, targets = pos.get("current_stop"), levels.get("targets") or []
        entry, initial = pos.get("anchor_entry"), levels.get("stop")
        mia_ok = levels.get("status") == "AVAILABLE" and None not in (mia_stop, entry, initial)
        # T-2139 (lead 29 Oct, industry practice: the stop that fires is the one the trader runs): the critical stop
        # alert is on the stop IN FORCE (level_sources.in_force, T-2050: your plan > your broker GTT > core's rule
        # stop with its trail). When yours is in force, core's (trailed) stop is reference only: crossing it while yours
        # holds is one informational MIA_STOP_REACHED notice, never a critical STOP_HIT.
        force = stop_in_force(pos)
        yours = force["source"] in ("USER_PLAN", "BROKER_GTT") and force["stop"] is not None
        if ltp is None or not (mia_ok or yours):
            await asyncio.to_thread(self._save_one, pos, now)
            return
        stop = force["stop"] if yours else mia_stop
        sign = 1 if pos["side"] == "BUY" else -1   # directional: long stops sit below the price, short stops above
        name = pos["tradingsymbol"]
        near = await self._stop_near_inputs(client, pos, now) if mia_ok else None
        already_hit = any(e in STOP_HIT_KINDS for e in pos.get("events_seen", []))
        read = await self._read_stop(client, pos, stop, sign, now) if not already_hit else stop_read.Read()
        deeper = await self._read_deeper(client, pos, sign, now) if already_hit else None
        still = await self._still_past(client, pos, stop, sign, now) if already_hit and not deeper else None
        warned = bool(near and not already_hit and (near.get("broken") or near.get("touched") or near.get("near")))
        line = await self._at_line(client, pos, now) if read.hit or warned or deeper else None
        line_extra = {"at_the_line": line} if line else {}
        line_words = f" {line['text']}" if line else ""

        def stop_and_target_events() -> bool:
            """T-3520: the stop / target emits and the save, on a worker thread (one connect, same order)."""
            nonlocal levels, targets
            with self.repo.connect() as conn:
                stop_hit = already_hit
                if still:   # T-3382: a new session, the leg still through its stop: the stop alert again, escalated
                    self._emit(conn, pos, still["kind"], self._plan_key(pos, f"PAST|{still['day']}"), ltp, now,
                               f"{name} traded {ltp}: still {still['words']}, read on {still['basis']}."
                               f"{self._loss_text(pos, stop)} No SL-M on options: exit with a limit order.",
                               {"level": stop, "stop_source": force["source"], "past_stop": {
                                   k: still[k] for k in ("points", "pct", "stop", "since", "session")}})
                    position_state.settle_deeper(pos, sign, position_state.load_config(), still["day"])
                if deeper:
                    self._emit(conn, pos, deeper["kind"], self._plan_key(pos, f"DEEPER|{deeper['level']}"), ltp, now,
                               f"{name} traded {ltp}, further past the stop {deeper['level']} already reported today, read on "
                               f"{deeper['basis']}.{self._loss_text(pos, deeper['level'])}{line_words} No SL-M on options: "
                               "exit with a limit order.", {"level": deeper["level"], "deeper": True, **line_extra})
                self._record_target_hits(conn, pos, targets if mia_ok else [], ltp, now, stop_hit)
                # owner 5 Nov 2026 13:05: every target reached -> the plan extends (target_extension; T4... recorded
                # reached like any target when the price is already beyond them, so the ladder below moves the stop)
                ext = target_extension.extend(pos, ltp, now, self._extend_cfg()) if mia_ok and not stop_hit else None
                if ext is not None:
                    pos["levels"] = levels = {**levels, "targets": ext["targets"], "extended": ext["extended"]}
                    targets = ext["targets"]
                    self._emit(conn, pos, target_extension.TARGETS_EXTENDED, ext["key"], ltp, now, ext["text"],
                               ext["extra"])
                    self._record_target_hits(conn, pos, targets, ltp, now, stop_hit)
                loss = self._loss_text(pos, stop)
                self._emit_doubt(conn, pos, read, stop, ltp, now)
                if not stop_hit and read.hit:
                    trail = None if yours else self._trail_detail(conn, pos, initial, stop)
                    if yours:
                        kind, what, key = "STOP_HIT", f"{force['label']} {stop}", self._plan_key(pos, f"{force['source']}|{stop}")
                    elif trail:   # T-1115: the stop hit is the trailed one: say so and show where it came from
                        kind, what, key = ("TRAILING_STOP_HIT", f"the rule trailing stop {stop} ({trail['text']})",
                                         self._plan_key(pos, ""))
                    else:
                        kind, what, key = "STOP_HIT", f"the rule stop {stop}", self._plan_key(pos, "")
                    extra = {"stop_source": force["source"], "level": stop, "price_read": {"basis": read.basis, **read.facts},
                             **line_extra}
                    if trail:
                        extra["detail"] = {"trail": trail}
                    read_words = ""
                    if line:   # inside the line's band: this one alert carries the pullback read (one per dip)
                        read_words, read_extra = pullback_read.stop_read_words(conn, pos, now)
                        extra.update(read_extra)
                    stop_read.clear(pos)   # T-3910: before the alert, so its state line never calls a believed hit doubted
                    if self._emit(conn, pos, kind, key, ltp, now,
                                  f"{name} traded {ltp} — at or through {what}, read on {read.basis}.{loss}{line_words}{read_words} "
                                  f"No SL-M on options: exit with a limit order.", extra):
                        pos["events_seen"].append(kind)
                    stop_hit = True
                elif not stop_hit and yours and mia_ok and sign * (ltp - mia_stop) <= 0:
                    trail = self._trail_detail(conn, pos, initial, mia_stop)
                    what = f"rule trail {mia_stop} crossed" if trail else f"rule stop {mia_stop} crossed"
                    self._emit(conn, pos, MIA_STOP_REACHED, str(mia_stop), ltp, now,
                               f"{name} traded {ltp} — {what}; {force['label']} {stop} is the stop in force and still "
                               f"holds. Information only: the rule level is a reference, not your stop.",
                               {"stop_source": force["source"], "stop_in_force": stop, "mia_stop": mia_stop,
                                "detail": {"trail": trail} if trail else None})
                elif not stop_hit and yours and near and near.get("broken"):
                    self._emit(conn, pos, MIA_STOP_REACHED, f"INVALIDATION|{near['level']}", ltp, now,
                               f"{name}: {near['symbol']} closed a {near['timeframe']} bar at {near['bar_close']:,.2f}, "
                               f"through the rule stop on the underlying {near['level']:,.2f}; {force['label']} {stop} is "
                               f"the stop in force and still holds. Information only: the rule level is a reference.",
                               {"stop_source": force["source"], "stop_in_force": stop})
                elif not stop_hit and near and near.get("broken"):
                    if self._emit(conn, pos, "STOP_HIT", self._plan_key(pos, "INVALIDATION"), ltp, now,
                                  f"{name}: {near['symbol']} closed a {near['timeframe']} bar at {near['bar_close']:,.2f}, "
                                  f"through the rule stop on the underlying {near['level']:,.2f}, before the premium stop "
                                  f"{stop}.{loss}{line_words} No SL-M on options: exit with a limit order.", line_extra or None):
                        pos["events_seen"].append("STOP_HIT")
                    stop_hit = True
                # T-2183 (lead 29 Oct, same rule as T-2139: the warning is about the stop the trader runs): STOP_NEAR
                # (ACTION) is about the stop IN FORCE and names its source. The underlying invalidation is core's level,
                # so it warns only while core's rule stop is the stop in force. With your plan / GTT stop in force, a
                # touch of core's invalidation is the informational MIA_STOP_REACHED notice (no tier, no sound), and
                # nearing it is no alert at all (nearing your own stop is the alert service's STOP_APPROACHING on the
                # stop in force, T-2050).
                elif not stop_hit and yours and near and near.get("touched"):
                    self._emit(conn, pos, MIA_STOP_REACHED, f"INVALIDATION_TOUCH|{near['level']}", ltp, now,
                               f"{name}: {near['symbol']} {near['spot']:,.2f} touched the rule stop on the underlying "
                               f"{near['level']:,.2f} (no {near['timeframe']} bar has closed through it); "
                               f"{force['label']} {stop} is the stop in force and still holds. Information only: "
                               f"the rule level is a reference, not your stop.",
                               {"stop_source": force["source"], "stop_in_force": stop})
                elif not stop_hit and not yours and near and near.get("touched"):
                    self._emit(conn, pos, "STOP_NEAR", self._plan_key(pos, f"{near['path']}|{near['level']}"), ltp, now,
                               f"{name}: {near['symbol']} {near['spot']:,.2f} touched the rule stop on the underlying "
                               f"{near['level']:,.2f}; no {near['timeframe']} bar has closed through it and the premium "
                               f"{ltp} is {'above' if sign > 0 else 'below'} the stop in force, the rule stop "
                               f"{stop}. Watch it: a close through is the rule stop.{loss}{line_words}",
                               {"stop_source": force["source"] or "MIA_RULE", "stop_in_force": stop, **line_extra})
                elif not stop_hit and not yours and near and near.get("near"):
                    self._emit(conn, pos, "STOP_NEAR", self._plan_key(pos, f"{near['path']}|{near['level']}"), ltp, now,
                               f"{name}: {near['symbol']} {near['spot']:,.2f} is {near['distance']:g} pts "
                               f"({near['distance_atr']:.1f} ATR {near['timeframe']}) from the rule stop on the underlying "
                               f"{near['level']:,.2f}: one average bar from the stop in force, the rule stop "
                               f"{stop}.{loss}{line_words}",
                               {"stop_source": force["source"] or "MIA_RULE", "stop_in_force": stop, **line_extra})
                self._save(conn, pos, now)
            return stop_hit

        stop_hit = await asyncio.to_thread(stop_and_target_events)   # T-3520: off the event loop
        trailing = levels.get("trailing") or {}
        if stop_hit or not mia_ok or pos.get("kind") != "OPTION" or pos["side"] != "BUY" \
                or trailing.get("mode") != "apply":
            return
        stop, risk = mia_stop, abs(entry - initial)   # core's own trail moves core's stop only
        state = dict(pos.get("trail_state") or {})
        peak = max(parse_number(state.get("peak")) or entry, ltp)
        step = parse_number(trailing.get("step_r"))
        base = parse_number(state.get("trail_level")) or entry
        # T-2844: a target reached since the last trail answer is a rung of the target ladder (levels.trailing_step):
        # asked even when the peak is not one trail step beyond the last trail level
        ladder_due = int(pos.get("targets_hit") or 0) > int(state.get("targets_hit") or 0)
        # T-3034 (live 6 Nov M&M 3150 CE: bought at 62 at 09:15:14, first read 76.9 one second later moved the stop from
        # 40.7 to 60.9, the print 60.85 eight seconds later raised TRAILING_STOP_HIT; the premium then ran to 158): the
        # price of the read that first finds a leg starts no trail. The stop stays and the best price starts from the
        # entry; from the next read the rule runs as always. A target reached on that read still moves the stop to its
        # ladder rung (T-2844): only ``first_read`` changes, never a stop already moved.
        first_read = parse_number(pos.get("peak")) is None and parse_number(state.get("peak")) is None
        if first_read and not ladder_due:
            pos["peak"] = entry
            await asyncio.to_thread(self._save_one, pos, now)
            return
        if step is None or (not ladder_due and (peak <= (parse_number(pos.get("peak")) or entry)
                                                or peak < base + step * risk)):
            pos["peak"] = max(parse_number(pos.get("peak")) or entry, peak)
            return
        pos["peak"] = peak
        # owner 5 Nov 2026: the trail is measured on the levels this leg is tracked on (its stop at entry and its
        # targets, the table's), never on levels the ideas service recomputes at the moment of the trail call
        # T-2793: the targets the last answer covered, so a target reached since restarts the trail from it (the idea
        # engine's rule, lifecycle.step_option); a state stored before T-2793 counts as answered up to now
        answered = int(state["targets_hit"]) if parse_number(state.get("targets_hit")) is not None \
            else int(pos.get("targets_hit") or 0)
        answer = await self._levels(client, pos, {**state, "peak": peak, "stop": stop,
                                                  "targets_hit": pos.get("targets_hit", 0), "targets_answered": answered,
                                                  "initial_stop": initial, "targets": list(targets)})
        moved = (answer.get("trailing") or {}) if answer.get("status") == "AVAILABLE" else {}
        new_stop = parse_number(moved.get("trailing_stop"))

        def trail_events() -> None:
            """T-3520: the TRAIL_MOVED emit and the save, on a worker thread (one connect, same order)."""
            with self.repo.connect() as conn:
                if moved.get("moved") and new_stop is not None and new_stop > stop:   # never away from price
                    # the targets this answer was asked with are answered (ladder_due below)
                    pos["current_stop"] = new_stop
                    pos["trail_state"] = {**(moved.get("state") or {}), "targets_hit": pos.get("targets_hit", 0)}
                    pos["levels"]["trailing"] = moved
                    self._emit(conn, pos, "TRAIL_MOVED", str(new_stop), ltp, now,
                               f"{name}: the trailing rule moves the stop from {stop} to {new_stop} (peak {peak}).",
                               {"previous_stop": stop, "new_stop": new_stop, "peak": peak, "level": new_stop})
                elif moved:   # answered, no move: these targets are asked about once (ladder_due), not on every tick
                    # T-2793: a restarted trail keeps its new base (the target) although the stop did not move
                    restarted = {"trail_level": (moved.get("state") or {}).get("trail_level")} \
                        if moved.get("trail_restarted_at_target") else {}
                    pos["trail_state"] = {**state, **restarted, "targets_hit": pos.get("targets_hit", 0)}
                self._save(conn, pos, now)

        await asyncio.to_thread(trail_events)   # T-3520: off the event loop

    async def _read_stop(self, client, pos: dict, stop: float, sign: int, now: datetime) -> stop_read.Read:
        """T-3194: is the leg's price through ``stop`` a price to believe (trades/stop_read.py)? One option quote when a
        REST read disagrees with the stream's last trade (at most once per quote_retry_seconds). Time of the opening wait:
        the Tracker's session open (shared.session)."""
        cfg = stop_read.load_config()
        opens = stop_read.opening_end(self._session_open_at(now), cfg)
        read = stop_read.judge(pos, stop, sign, now, cfg, opens)
        if not read.ask_quote:
            return read
        book = await self._stop_quote(client, pos)
        return stop_read.judge(pos, stop, sign, now, cfg, opens, book) if book is not None else read

    async def _read_deeper(self, client, pos: dict, sign: int, now: datetime) -> dict | None:
        """T-3194: a leg past a stop already reported today, a believable price ``exits.position_alerts.deeper_r`` R further
        past it: one more stop alert for that level, so a folded re-hit is never silence on a real fall."""
        found = position_state.deeper_level(pos, sign, position_state.load_config(), position_state.day_of(now))
        ltp = parse_number(pos.get("ltp"))
        if found is None or ltp is None or sign * (ltp - found[0]) > 0:
            return None
        read = await self._read_stop(client, pos, found[0], sign, now)
        if not read.hit:
            return None
        kinds = [e for e in pos.get("events_seen") or [] if e in STOP_HIT_KINDS]
        return {"kind": kinds[-1] if kinds else "STOP_HIT", "level": found[1], "basis": read.basis}

    async def _still_past(self, client, pos: dict, stop, sign: int, now: datetime) -> dict | None:
        """T-3382 (12 Nov review: a put 41% past its stop read "At stop" for 3 sessions, one alert on the hit day): a leg
        whose stop hit is from an EARLIER session and whose believable price is still through the stop in force, before
        today's first stop alert: {kind, day, basis, points, pct, stop, since, session, words} for one escalated stop
        alert this session (event key PAST|day). None otherwise."""
        day = position_state.day_of(now)
        memory = pos.get("alert_memory") if isinstance(pos.get("alert_memory"), dict) else {}
        if memory.get("day") == day and memory.get("stops"):
            return None   # today's stop alert was already made: the deeper rule takes over
        if position_state.distance_past(pos.get("ltp"), stop, pos.get("side")) is None:
            return None
        with self.repo.connect() as conn:
            events = [{"type": r["type"], "at": r["at"]} for r in
                      conn.execute("SELECT type, at FROM personal_events WHERE position_id=?", (pos["id"],))]
        since = position_state.breach_since(events)
        hit_at = _parse(since["at"]) if since else None
        if hit_at is None or position_state.day_of(hit_at) >= day:
            return None
        read = await self._read_stop(client, pos, stop, sign, now)
        if not read.hit:
            return None
        past = position_state.past_stop(pos.get("ltp"), stop, pos.get("side"), since, now)
        if past is None:
            return None
        kinds = [e for e in pos.get("events_seen") or [] if e in STOP_HIT_KINDS]
        return {**past, "kind": kinds[-1] if kinds else str(since["type"]), "day": day, "basis": read.basis}

    async def _at_line(self, client, pos: dict, now: datetime) -> dict | None:
        """T-3194: the at-the-line fact of a stop event (trades/at_line.py), or None. Closed bars of the underlying from
        market-data, kept per closed bar, each read bounded: it never holds a stop alert up for long."""
        cfg = at_line.load_config()
        if cfg is None or not pos.get("underlying"):
            return None
        data = pos.get("underlying_quote")
        if not self._underlying_fresh(data, now):
            data = await self._underlying(client, pos.get("underlying"), now)
        token = _int((data or {}).get("token"))
        if token is None or (data or {}).get("ltp") is None:
            return None
        way = at_line.direction_of(pos)
        if way is None:
            return None
        series = {tf: await self._line_bars(client, token, tf, now, cfg) for tf in at_line.TIMEFRAMES}
        return at_line.fact(pos.get("underlying"), data["ltp"], way, series, cfg)

    async def _line_bars(self, client, token: int, tf: str, now: datetime, cfg: dict) -> list[tuple[float, float, float]]:
        interval, minutes = at_line.TIMEFRAMES[tf]
        stamp = int(now.timestamp()) // (minutes * 60)
        key = (token, tf)
        kept = self._line_cache.get(key)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        local = now.astimezone(IST)
        start = local - timedelta(days=cfg[f"history_days_{tf.replace('m', '')}m"])
        params = {"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": local.strftime("%Y-%m-%d %H:%M:%S")}
        bars: list[tuple[float, float, float]] = []
        try:
            response = await client.get(market_data_client.historical_url(token, interval), params=params,
                                        headers={**service_headers(), "X-MarketMind-Caller": "trades"},   # T-1313
                                        timeout=cfg["read_timeout_seconds"])
            response.raise_for_status()
            for row in response.json().get("candles") or []:
                opened = _parse(row[0]) if isinstance(row[0], str) else None
                if opened is not None and opened + timedelta(minutes=minutes) <= now:   # closed bars only
                    bars.append((float(row[2]), float(row[3]), float(row[4])))
        except (httpx.HTTPError, ValueError, TypeError, IndexError, AttributeError) as exc:
            log.warning("personal_at_line_bars_failed token=%s tf=%s error=%s", token, tf, type(exc).__name__)
            bars = []
        self._line_cache[key] = (stamp, bars)
        return bars

    async def _stop_quote(self, client, pos: dict) -> dict | None:
        """One option quote {bid, ask, at} of the leg's contract from market-data; None when there is no answer."""
        if pos.get("kind") != "OPTION":
            return None
        path = f"{market_data_client.base_url()}/api/market/option-quote/{quote(str(pos['tradingsymbol']), safe='')}"
        try:
            response = await client.get(path, headers=service_headers())
            response.raise_for_status()
            return stop_read.quote_body(response.json())
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("personal_stop_quote_failed symbol=%s error=%s", pos.get("tradingsymbol"), type(exc).__name__)
            return None

    def _emit_doubt(self, conn, pos: dict, read: stop_read.Read, stop: float, ltp: float, now: datetime) -> None:
        """T-3194: "price not believable", once per leg and stop level (the opening wait's note is History only)."""
        if not read.doubt:
            return
        name = pos.get("display_name") or pos["tradingsymbol"]
        word = "Read again" if read.quiet else "Price not believable"
        if not read.quiet:
            # T-3910: what was last believed (the exit side on the good side, or the stream's last trade) for the card
            believed = [(read.facts.get(k), w) for k, w in (("exit_side", "best bid" if pos["side"] == "BUY" else "best ask"),
                                                            ("last_trade", "stream trade"))
                        if parse_number(read.facts.get(k)) is not None]
            pos["stop_doubt"] = {"at": _iso(now), "level": stop,
                                 **({"believed": believed[0][0], "believed_basis": believed[0][1]} if believed else {})}
        key = self._plan_key(pos, f"{'OPENING' if read.quiet else 'DOUBT'}|{stop}")
        self._emit(conn, pos, stop_read.STOP_PRICE_DOUBT, key, ltp, now,
                   f"{name}: {word}: {read.doubt} The stop is not reported and is still being read. Check it on Kite.",
                   {"level": stop, "price_read": read.facts, "quiet": read.quiet})

    def _record_target_hits(self, conn, pos: dict, targets: list, ltp: float, now: datetime, stop_hit: bool) -> None:
        """TARGET_n_HIT once per target the price is at or beyond (in order), never after the stop was hit.
        T-4031 (live 19 Nov 09:45, NIFTY 25150 Call, average 184.61 after adds: "Target 1 hit" rang at 183.75 while the
        card said "No target hit"): a target at or under the average entry (personal_rules.under_average, the card's
        own rule) is no hit: no event, no alert, and the count of targets hit does not move for it. It is judged again
        on every pass, so a target the price reaches once it is past the average rings then."""
        levels = pos.get("levels") or {}
        sign = 1 if pos["side"] == "BUY" else -1
        for n, target in enumerate(targets, start=1):
            if under_average(target, pos.get("avg_price"), sign):
                continue
            if n > pos.get("targets_hit", 0) and sign * (ltp - target) >= 0 and not stop_hit:
                pos["targets_hit"] = n
                extended = target_extension.is_extended(levels, n)
                if self._emit(conn, pos, f"TARGET_{n}_HIT", str(target), ltp, now,
                              f"{pos['tradingsymbol']} traded {ltp} — rule target {n} ({target}"
                              f"{', extended' if extended else ''}) reached.",
                              {"level": target, "plan_basis": levels.get("basis") or "RULE_LEVELS",
                               **({"extended": True} if extended else {})}):
                    pos["events_seen"].append(f"TARGET_{n}_HIT")

    @staticmethod
    def _extend_cfg() -> dict | None:
        return target_extension.load_config()

    @staticmethod
    def _trail_detail(conn, pos: dict, initial, stop) -> dict | None:
        """T-1115: the trail behind a stop that is no longer the rule stop as first set: the initial stop, the stop now
        and each TRAIL_MOVED of the leg (time, from, to, peak; an event stored before T-1115 has no previous / new stop
        and reads them from its stored current_stop). None when the stop was never trailed (the plain STOP_HIT)."""
        if parse_number(stop) is None or parse_number(initial) is None or parse_number(stop) == parse_number(initial):
            return None
        rows = conn.execute("SELECT at, type, payload FROM personal_events WHERE position_id=? AND type IN (?, ?) "
                            "ORDER BY at, rowid", (pos["id"], "TRAIL_MOVED", signal_levels.LEVELS_UPDATED)).fetchall()
        history, previous = [], parse_number(initial)
        for row in rows:
            payload = json.loads(row["payload"])
            if row["type"] == signal_levels.LEVELS_UPDATED and payload.get("new_stop") is None:
                continue   # T-2792: a signal update that moved only the targets is no stop move
            to = parse_number(payload["new_stop"] if payload.get("new_stop") is not None else payload.get("current_stop"))
            start = parse_number(payload["previous_stop"]) if payload.get("previous_stop") is not None else previous
            history.append({"at": row["at"], "from": start, "to": to, "peak": parse_number(payload.get("peak"))})
            previous = to if to is not None else previous
        # T-4231: the words are the Ideas card's ("trailed up from 42.00 at 10:05"), one phrase from shared.contracts.stop_words
        text = stop_note({"stop_now": parse_number(stop), "stop_initial": parse_number(initial), "stop_trailed": True,
                          "stop_moved_at": history[-1]["at"] if history else None})
        return {"initial_stop": parse_number(initial), "stop": parse_number(stop), "moves": len(history), "history": history,
                "text": text}

    @staticmethod
    def _rb_cfg() -> dict:
        try:
            from shared.contracts import risk_config
            return risk_config.load_config()
        except Exception:  # noqa: BLE001 - unknown config: the ATR checks are UNAVAILABLE
            return {}

    async def _stop_near_inputs(self, client, pos: dict, now: datetime) -> dict | None:
        """Path (a) of review M2 for a held option: the underlying invalidation in underlying points against the
        underlying's ATR(14) on the setup timeframe, while the stop is still the plan's (not trailed). Path (b)
        (premium bars' ATR) is not available to the Tracker, so a trailed or user stop gives no STOP_NEAR (UNAVAILABLE),
        never a percent-of-risk guess. None when any input is unknown or the index spot is frozen (RV-003)."""
        levels = pos.get("levels") or {}
        level, initial = parse_number(levels.get("underlying_invalidation")), parse_number(levels.get("stop"))
        if pos.get("kind") != "OPTION" or pos.get("side") != "BUY" or level is None:
            return None
        if parse_number(pos.get("current_stop")) != initial:
            return None   # the stop was trailed: it is a premium level now (path b), not the invalidation
        cfg = self._rb_cfg()
        timeframe = levels.get("setup_timeframe") or (cfg.get("stop_check") or {}).get("personal_setup_timeframe")
        from shared.contracts import stop_check
        if not timeframe or stop_check.index_frozen(pos.get("underlying"), now):
            return None
        # T-2844 (live 5 Nov 09:15:00: "BANKNIFTY 55,381.65 touched the invalidation 55,536.32" while BANKNIFTY opened
        # near 57,100): the tick path checked on the quote STORED by an earlier pass, never re-checked for its age.
        # The quote is used only while its own price time is fresh and of today's session; else it is read again now.
        data = pos.get("underlying_quote")
        if not self._underlying_fresh(data, now):
            data = await self._underlying(client, pos.get("underlying"), now)
            pos["underlying_quote"] = data
        if not self._underlying_fresh(data, now):
            return None
        atr = (data.get("atr") or {}).get(str(timeframe))
        k = parse_number((cfg.get("stop_check") or {}).get("atr_multiple"))
        if atr is None or atr <= 0 or k is None:
            return None
        direction = 1 if pos.get("option_type") == "CE" else -1   # long CE: the invalidation is below the spot
        spot = data["ltp"]
        distance = round(direction * (spot - level), 2)
        entry_spot = parse_number((levels.get("inputs") or {}).get("spot"))
        initial_distance = None if entry_spot is None else direction * (entry_spot - level)
        suppressed = initial_distance is not None and initial_distance < k * atr   # the card said TOO_TIGHT
        # T-2005 (26 Oct IREDA 105CE: a critical STOP_HIT on a 0.02-point LTP touch of the invalidation while the
        # premium 1.55 was far above its stop 1.23): the invalidation is BROKEN only when a closed bar of the setup
        # timeframe closes through it, the rule the idea engine exits on (lifecycle.manage_exits "exits at a bar
        # close": underlying.close beyond underlying_invalidation; config/ideas.yaml exits.underlying_invalidation).
        # A last-trade touch without that close is a warning (STOP_NEAR), never the critical stop hit.
        close = parse_number((data.get("close") or {}).get(str(timeframe)))
        # T-2663 (2 Nov NTPC 322.5CE: STOP_HIT at the open instant 09:17:36, "closed a 5m bar at 315.55" = the previous
        # session's last bar, before today's first 5m bar had closed; premium 7.20 far above the stop 4.95): only a bar
        # that closed at or after the position opened can break its invalidation.
        if close is not None and not _bar_closed_since(pos.get("opened_at"), str(timeframe),
                                                       (data.get("bar_at") or {}).get(str(timeframe)), now):
            close = None
        broken = close is not None and direction * (close - level) <= 0
        return {"path": "UNDERLYING", "symbol": pos.get("underlying"), "spot": spot, "level": level,
                "timeframe": timeframe, "atr": atr, "distance": distance, "distance_atr": distance / atr,
                "bar_close": close, "broken": broken, "touched": distance <= 0 and not broken,
                "near": 0 < distance <= k * atr and not suppressed, "suppressed": suppressed}

    def _costs(self):
        return self._costs_cfg()

    def _expired_inputs(self, pos: dict, expired: dict, costs_cfg, day_basis: bool, today: str | None) -> dict:
        """Committee review 13 Nov 2026, action 2: an OPEN record whose contract has expired (personal_config.
        contract_expired) is booked CLOSED at its settlement: realised = the open quantity from its entry (day basis:
        today's figure, a carried lot from the previous close) to the settlement, charges = today's orders plus the
        settlement's own charge. T-3518: the settlement is trades.expiry_settlement's record (``settlement``): an index
        option at its intrinsic value on the final settlement price (worthless out of the money), exercise STT on a
        bought option exercised in the money at the dated rate (fo_settlement.exercise_stt), none on a sold or worthless
        one; without a known final settlement price the last price stays the settle (T-3398, labelled) and the exercise
        STT of a bought option is unknown. A stock option / future settles by delivery: no P&L is made up (pending). A
        contract that expired before ``today`` booked on its own expiry day: nothing today. No stop, no open risk. An
        unknown settlement or charge stays unknown with its reason, never 0."""
        name = pos.get("display_name") or pos.get("tradingsymbol")
        record = expiry_settlement.settlement_record(pos, day_end=expiry_settlement.parse_at(expired.get("day_end")),
                                                     costs=costs_cfg)
        known = record is not None and record["state"] in (expiry_settlement.CASH_EXERCISED,
                                                           expiry_settlement.EXPIRED_WORTHLESS)
        settle = record["intrinsic"] if known else parse_number(expired.get("settle_price"))
        qty = abs(pos.get("quantity") or 0)
        sign = 1 if pos.get("side") == "BUY" else -1
        base = {"status": "CLOSED", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                "expired": expired, "settle_price": settle, "charges_basis": "EXPIRY_SETTLEMENT",
                "settle_basis": "FINAL_SETTLEMENT_INTRINSIC" if known else "LAST_PRICE", "settlement": record,
                "charges_source": "today's orders plus the expiry settlement's own charge (exercise STT on a bought "
                                  "option exercised in the money, config/costs.yaml dated); an expiry has no exit order"}
        if day_basis and today and str(expired.get("expiry") or "") < today:
            return {**base, "realised_gross": 0.0, "charges": 0.0, "net_today": 0.0, "net_today_reason": None,
                    "realised_reason": None, "charges_reason": None}
        pending = record is not None and record["state"] in (expiry_settlement.DELIVERY_PENDING,
                                                             expiry_settlement.SETTLEMENT_PENDING)
        if settle is None or pending:
            why = record["reason"] if pending else f"no settlement price read for {name}"
            return {**base, "realised_gross": None, "charges": None, "realised_reason": why, "charges_reason": why}
        if day_basis:
            carried = self._carried_on(pos, today) if today else bool(pos.get("carried"))
            tf = fills_basis.today_figures(pos.get("side"), "OPEN", parse_number(pos.get("realised")),
                                           round(sign * (settle - (parse_number(pos.get("avg_price")) or 0.0)) * qty, 2)
                                           if parse_number(pos.get("avg_price")) is not None else None,
                                           carried, pos.get("carry_day"))
            gross = (None if tf["realised_today"] is None or tf["unrealised_today"] is None
                     else round(tf["realised_today"] + tf["unrealised_today"], 2))
            reason = tf["pnl_today_reason"]
        else:
            avg, realised = parse_number(pos.get("avg_price")), parse_number(pos.get("realised"))
            gross = None if avg is None or realised is None else round(realised + sign * (settle - avg) * qty, 2)
            reason = None if gross is not None else f"entry or realised P&L unknown on {name}"
        paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                            parse_number(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                            parse_number(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                            exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))
        stt, stt_why = 0.0, None   # exercise STT is a bought option's only (a sold option or a future pays none)
        if record is not None and pos.get("kind") == "OPTION" and sign == 1:
            stt = record["charges"] if known else None
            stt_why = record["reason"] or f"the final settlement price of {name} is not known, so its exercise STT is not"
        charges = (None if paid["entry"] is None or paid["partial_exit"] is None or stt is None
                   else round(paid["entry"] + paid["partial_exit"] + stt, 2))
        charges_reason = None if charges is not None else (paid["reason"] or stt_why)
        return {**base, "realised_gross": gross, "charges": charges, "exercise_stt": stt,
                "net_today": None if gross is None or charges is None else round(gross - charges, 2),
                "net_today_reason": reason or charges_reason, "realised_reason": reason, "charges_reason": charges_reason}

    def _risk_inputs(self, pos: dict, costs_cfg, day_basis: bool = False, today: str | None = None,
                     expired: dict | None = None) -> dict:
        """The per-leg inputs of the daily budget (shared/contracts/daily_budget.py, review M1).
        T-539 (user 9 Oct): `day_basis` = TODAY's basis, as the day totals: a carried quantity counts from the previous
        session close (realised, and the open leg's average entry to the stop), and a carried leg's charges are only
        today's orders. Unknown previous close -> realised_gross / avg_entry None with `realised_reason` (the budget
        is then UNAVAILABLE and never alerts). Without `day_basis` (stop-loss text, risk_now): since entry.
        ``expired``: the record's contract_expired fact; an expired OPEN record is booked closed (``_expired_inputs``)."""
        if expired is not None and pos.get("status") != "CLOSED":
            return self._expired_inputs(pos, expired, costs_cfg, day_basis, today)
        name = pos.get("display_name") or pos.get("tradingsymbol")
        realised = parse_number(pos.get("realised"))
        extra: dict = {}
        carried = self._carried_on(pos, today) if today else bool(pos.get("carried"))
        if day_basis:
            tf = self._today(pos, today)
            extra = {"realised_gross_since_entry": realised, "realised_basis": tf["pnl_today_basis"],
                     # only a TODAY-basis gap (close / carry price); no fills keeps the budget's own "no fills" reason
                     "realised_reason": tf["pnl_today_reason"]
                     if tf["realised_today"] is None and realised is not None else None}
            realised = tf["realised_today"]
        if pos.get("status") == "CLOSED":
            # T-620: a closed leg's figures are the contract's (one builder): day basis = pnl_today / charges_today /
            # net_today, else since entry. `realised_gross` / `charges` are aliases of those fields.
            c = self._contract(pos, costs_cfg, carried)
            if day_basis:
                realised, charges, charges_reason = c["pnl_today"], c["charges_today"], c["charges_today_reason"]
                extra.update(charges_scope=c["charges_today_scope"],
                             charges_scope_reason=c.get("charges_today_scope_reason"),
                             net_today=c["net_today"], net_today_reason=c["net_today_reason"])
            else:
                realised, charges = c["gross_since_entry"], c["charges_since_entry"]
                charges_reason = c["charges_since_entry_reason"]
            extra.update({k: c[k] for k in ("gross_since_entry", "charges_since_entry", "charges_since_entry_reason",
                                            "net_since_entry", "net_since_entry_reason", "pnl_contract")})
            return {"status": "CLOSED", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                    "realised_gross": realised, "charges": charges,
                    # additive (8 Oct): where the charges figure comes from, for the Review card's label
                    "charges_basis": c["charges_since_entry_basis"], "charges_reason": charges_reason,
                    "charges_source": "Estimate: config/costs.yaml rates (zerodha.com/charges) on the leg's "
                                      "order values; not the broker contract note", **extra}
        force = stop_in_force(pos)   # T-2003: the one stop (owner plan > broker GTT > core rule)
        stop, source = force["stop"], force["source"]
        open_qty = abs(pos.get("quantity") or 0) or None
        avg = parse_number(pos.get("avg_price"))
        # owner 5 Nov 2026: since entry (risk_now), a leg whose fills were never stored has its entry charges ESTIMATED
        # from the average entry x quantity (labelled); the day basis keeps "unknown" (today's orders are not known)
        estimate = round(avg * open_qty, 2) if not day_basis and avg and open_qty else None
        paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                            parse_number(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                            parse_number(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg,
                                            exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"),
                                            estimate_value=estimate)
        if day_basis:
            # owner 5 Nov 2026 (live: top bar "4 open · risk not known" while every leg's risk_now had its risk): the
            # open risk at the stops is measured as risk_now is (since entry, estimated entry charges when no fills
            # are stored), so the day block and /risk-day sum the same per-leg figure; the day basis above stays for
            # the worst-case day (`used`)
            since = self._risk_inputs(pos, costs_cfg)
            extra["since_entry"] = {k: since[k] for k in ("avg_entry", "entry_charges", "entry_charges_basis",
                                                          "entry_charges_reason")}
        if day_basis and carried:
            avg = self._open_avg_today(pos, avg, open_qty)
        return {"status": "OPEN", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                "exchange": pos.get("exchange"), "tradingsymbol": pos.get("tradingsymbol"),
                "product": pos.get("product"), "realised_gross": realised,
                "entry_charges": paid["entry"], "partial_exit_charges": paid["partial_exit"],
                "entry_charges_basis": paid["entry_basis"],
                "entry_charges_reason": paid["reason"] if paid["entry_basis"] == "ESTIMATE" else None,
                "avg_entry": avg, "open_quantity": open_qty,
                "current_stop": stop, "stop_source": source, **extra}

    @staticmethod
    def _open_avg_today(pos: dict, avg: float | None, open_qty: int | None) -> float | None:
        """T-539: average of the open lots with the carried lots still open priced at the previous close instead of the
        carry price (FIFO: the carried lot is the oldest). None when the close or carry price is unknown."""
        cd = pos.get("carry_day") or {}
        price, close = parse_number(cd.get("carry_price")), parse_number(cd.get("prev_close"))
        if avg is None or not open_qty or price is None or close is None:
            return None
        closed = min(int(cd.get("quantity") or 0), int(cd.get("closed_quantity") or 0))
        carry_open = max(0, int(cd.get("quantity") or 0) - closed)
        if carry_open > open_qty:
            return round(avg - open_qty * (price - close) / open_qty, 4)
        _, open_cost = fills_basis.carry_costs(cd, closed)   # T-2810: the open carried lots at their own prices
        return round(avg - (open_cost - carry_open * close) / open_qty, 4)

    def _loss_text(self, pos: dict, stop: float | None) -> str:
        """' Loss if the stop fills now: Rs x.' from the average entry with all charges (review M1); '' when unknown.
        T-887: rupees only (no R against a personal 1R)."""
        from shared.contracts import daily_budget
        inputs = self._risk_inputs({**pos, "current_stop": stop, "user_plan": None}, self._costs())
        # T-2004 (26 Oct NIFTY 22600CE leg 3: the message named the trailing stop 150.6 but said Rs 7,009.76, the loss
        # at the broker GTT stop 120, the farther stop the risk read then picked): the loss is at THIS stop only
        inputs["current_stop"] = parse_number(stop)
        at = daily_budget.leg_at_stop(inputs, self._costs())
        if at["pnl_at_stop"] is None:
            return ""
        loss = -at["pnl_at_stop"]
        word = "Loss" if loss >= 0 else "Result"
        return f" {word} if the stop fills now: {_fmt_rupees(abs(loss), signed=False)} net of charges and slippage."

    def _day_budget(self, records: list[dict], today: str | None = None, now: datetime | None = None) -> dict:
        """The day's FACTS (T-887: no personal daily budget, 1R or remaining) on TODAY's basis (T-539, user 9 Oct):
        realised net, open risk at the current stops and the worst-case day (`used`). A carried quantity counts from the
        previous session close and a carried leg's charges are today's orders only. An unknown previous close leaves
        realised_net / used None with the reason. The key stays `budget` in the day block (clients read it)."""
        from shared.contracts import daily_budget
        costs_cfg = self._costs()
        now = now or datetime.now(timezone.utc)
        # committee review 13 Nov 2026, action 2: an expired contract's record is booked closed at its settlement
        legs = [self._risk_inputs(r, costs_cfg, day_basis=True, today=today,
                                  expired=contract_expired(r, now, self.cfg) if r.get("status") == "OPEN" else None)
                for r in records]
        out = daily_budget.day_facts(legs, costs_cfg)
        day_reasons = [f"{leg.get('name')}: {leg['realised_reason']}" for leg in legs if leg.get("realised_reason")]
        if day_reasons and out["unavailable"].get("used"):
            out["unavailable"]["used"] = "today's P&L unknown on " + "; ".join(day_reasons[:3])
        scopes = {leg.get("charges_scope") for leg in legs if leg.get("charges_scope")}
        out["realised_basis"] = ("TODAY: legs opened today since entry; a carried quantity from the previous session "
                                 "close (Kite close_price), net of charges")
        out["charges_scope"] = (
            "today's orders only (a carried lot's earlier-session order is not counted)"
            if fills_basis.CHARGES_INCL_CARRY not in scopes else
            "today's orders, except a carried leg without stored fills: its charges include the carried lot's "
            "earlier-session order")
        return out

    def _check_own_plan(self, pos: dict, now: datetime) -> None:
        """T-1906 (T-1035 slice 2): the owner's own trade with his plan gets the lifecycle alerts of a MarketMind
        trade on HIS levels: TARGET_n_HIT for each of his targets, then STOP_HIT at or through his stop, each once per
        plan (state in ``user_plan.alerts``; the event discriminator names the plan level). The core rule levels stay
        reference only. No STOP_NEAR: the near check is one ATR of the rule's underlying invalidation, which an own
        stop does not have (UNAVAILABLE, as for a user stop before)."""
        plan, ltp = pos["user_plan"], parse_number(pos.get("ltp"))
        stop = parse_number(plan.get("stop"))
        if ltp is None or stop is None:
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        sign = 1 if pos["side"] == "BUY" else -1
        hits = plan.setdefault("alerts", {"targets_hit": 0, "stop_hit": False})
        cfg = stop_read.load_config()
        read = stop_read.Read() if hits.get("stop_hit") else stop_read.judge(
            pos, stop, sign, now, cfg, stop_read.opening_end(self._session_open_at(now), cfg))
        name = pos.get("display_name") or pos["tradingsymbol"]
        src = f" (your plan, from {plan['idea_source']})" if plan.get("idea_source") else " (your plan)"
        seen = pos.setdefault("events_seen", [])
        with self.repo.connect() as conn:
            for n, target in enumerate(plan.get("targets") or [], start=1):
                if under_average(target, pos.get("avg_price"), sign):   # T-4031: no hit at or under the average entry
                    continue
                if n > int(hits.get("targets_hit") or 0) and not hits.get("stop_hit") and sign * (ltp - target) >= 0:
                    hits["targets_hit"] = n
                    if self._emit(conn, pos, f"TARGET_{n}_HIT", f"USER_PLAN|{target}", ltp, now,
                                  f"{name} traded {ltp} — your target {n} ({target}) reached{src}.",
                                  {"plan_basis": "USER_PLAN", "level": target}):
                        seen.append(f"TARGET_{n}_HIT")
            self._emit_doubt(conn, pos, read, stop, ltp, now)
            if not hits.get("stop_hit") and read.hit:
                hits["stop_hit"] = True
                stop_read.clear(pos)   # T-3910: before the alert (its state line)
                if self._emit(conn, pos, "STOP_HIT", f"USER_PLAN|{stop}", ltp, now,
                              f"{name} traded {ltp} — at or through your stop {stop}{src}, read on {read.basis}."
                              f"{self._loss_text(pos, stop)} No SL-M on options: exit with a limit order.",
                              {"plan_basis": "USER_PLAN", "level": stop, "price_read": {"basis": read.basis, **read.facts}}):
                    seen.append("STOP_HIT")
            self._save(conn, pos, now)

    def _time_check(self, pos: dict, now: datetime) -> None:
        """T-400 H6 / H7 (D-001): PLAN_EXIT_NEAR (ACTION) time_stop.minutes_before the plan exit and PLAN_EXIT_REACHED
        (CRITICAL) at the plan exit while the leg is open, once each per leg. Times from early_exit.yaml (plan exit,
        policy) and broker_rules.yaml (Zerodha MIS square-off, MIS only). Unknown times never fire. T-3398: none on an
        expired contract."""
        if pos.get("status") != "OPEN" or not pos.get("quantity") or contract_expired(pos, now, self.cfg) is not None:
            return
        facts = self._time_facts(pos, now)
        # T-2100: a carried plan (NRML / CNC, expiry after today) has no rule plan exit (time_facts.plan_exit_applies,
        # option_facts.plan_exit_rule): minutes_to_plan_exit is None, so only the owner's own exit time can fire
        minutes, before = facts.get("minutes_to_plan_exit"), parse_number(facts.get("minutes_before"))
        at = (facts.get("plan_exit_at") or "")[11:16]
        whose, key = "Plan exit", at
        own_exit = _parse((own_plan(pos) or {}).get("exit_at"))
        if own_exit is not None:   # T-1906: the owner's own exit time replaces the rule plan exit on his own trade
            minutes = math.ceil((own_exit - now).total_seconds() / 60)
            at = own_exit.astimezone(IST).isoformat()[11:16]
            whose, key = "Your plan exit", f"USER_PLAN|{at}"
        if minutes is None or before is None:
            return
        name = pos.get("display_name") or pos["tradingsymbol"]
        if facts.get("mis_applies"):
            charge = facts.get("auto_square_off_charge") or {}
            tail = (f" Zerodha squares off MIS F&O at {facts.get('mis_square_off_at')}"
                    + (f" ({rupees(charge['rupees_per_order'])} + {charge['gst_pct']:g} % GST per order)."
                       if parse_number(charge.get("rupees_per_order")) is not None and parse_number(charge.get("gst_pct")) is not None
                       else "."))
        elif facts.get("mis_applies") is False:
            tail = f" {pos.get('product')}: not auto squared off; overnight carry (the rules are intraday only by default)."   # D-001
        else:
            tail = " Product unknown: the MIS square-off time applies to MIS positions only."
        with self.repo.connect() as conn:
            if minutes <= 0:
                self._emit(conn, pos, "PLAN_EXIT_REACHED", key, pos.get("ltp"), now,
                           f"{at} {whose.lower()} reached on {name}, still open.{tail}")
            elif minutes <= before:
                self._emit(conn, pos, "PLAN_EXIT_NEAR", key, pos.get("ltp"), now,
                           f"{whose} {at} in {minutes} min on {name}.{tail}")

    _tf_cfg: dict | None = None

    _adv_limits: dict | None = None   # advisory_limits() (config read once per process)

    def _time_facts(self, pos: dict, now: datetime) -> dict:
        try:
            from shared.contracts import option_facts
            if type(self)._tf_cfg is None:
                type(self)._tf_cfg = option_facts.load_config()
            cfg = type(self)._tf_cfg
            expiry = None
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            facts = option_facts.time_facts(expiry=expiry, now=now, cfg=cfg, product=pos.get("product"),
                                            **self._greek_inputs(pos))
            facts["minutes_before"] = (cfg.get("time_stop") or {}).get("minutes_before")
            return facts
        except Exception:  # noqa: BLE001 - unknown times never raise an alert
            return {}

    def _profit_steps(self, pos: dict, costs_cfg, now: datetime) -> dict | None:
        """T-2101: the premium (exact) and the approximate underlying spot at which one lot reaches T1-T3 and the
        option_guide.yaml rupee steps (option_facts.profit_steps, the one builder). None when it cannot be built."""
        try:
            from shared.contracts import option_facts
            if type(self)._tf_cfg is None:
                type(self)._tf_cfg = option_facts.load_config()
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            g = self._greek_inputs(pos)
            # T-3933 (live 17 Nov: the ladder's Net / lot filled for Target 1-3 only, empty for Target 4..12): every
            # target the ladder shows gets its step: the rule's extended ones and the planned grid (view_file.targets)
            planned = target_extension.planned(pos, self._extend_cfg()) or {}
            targets = [t for t in [*((pos.get("levels") or {}).get("targets") or []), *(planned.get("targets") or [])]
                       if parse_number(t) is not None]

            def steps(some: list) -> dict:
                return option_facts.profit_steps(
                    avg=parse_number(pos.get("avg_price")), lot=g["lot"], ltp=g["premium"], targets=some,
                    costs=costs_cfg or {}, cfg=type(self)._tf_cfg, now=now, side=pos.get("side"),
                    option_type=g["side"], strike=g["strike"], expiry=expiry, spot=g["spot"], iv_pct=g["iv_pct"],
                    symbol=pos.get("underlying"), exchange=pos.get("exchange"), tick=parse_number(pos.get("tick_size")))
            out = steps(targets)
            # the one builder words only the first targets of a call (T1-T3): the ones after them are asked the same
            # way, from where the last answer ended, and numbered on (same charges, same delta read; no second
            # arithmetic here, and no copy of the builder's own limit)
            done = sum(1 for s in out["steps"] if s.get("kind") == "TARGET")
            while 0 < done < len(targets):
                more = [s for s in steps(targets[done:])["steps"] if s.get("kind") == "TARGET"]
                if not more:
                    break
                out["steps"] += [{**s, "label": f"T{done + int(s['label'][1:])}"} for s in more]
                done += len(more)
            return out
        except Exception:  # noqa: BLE001 - information only: a failed build leaves the card without steps
            log.warning("profit_steps_failed id=%s", pos.get("id"), exc_info=True)
            return None

    @staticmethod
    def _greek_inputs(pos: dict) -> dict:
        """T-2100: the leg's own inputs for option_guide's MODELLED Greeks (time_facts, profit_steps): the contract, the
        underlying spot now (the Tracker's underlying quote; the spot at entry when there is none), the entry implied
        volatility the rule levels were priced with (levels.inputs.implied_vol, a fraction) and the levels' horizon.
        Missing values stay None: option_guide then says the Greeks are UNAVAILABLE, never a guess."""
        levels = pos.get("levels") or {}
        inputs = levels.get("inputs") or {}
        vol = parse_number(inputs.get("implied_vol"))
        spot = parse_number((pos.get("underlying_quote") or {}).get("ltp")) or parse_number(inputs.get("spot"))
        return {"horizon": levels.get("horizon"), "tradingsymbol": pos.get("tradingsymbol"),
                "underlying": pos.get("underlying"), "strike": parse_number(pos.get("strike")),
                "side": pos.get("option_type") if pos.get("option_type") in ("CE", "PE") else None,
                "spot": spot, "iv_pct": vol * 100.0 if vol else None, "premium": parse_number(pos.get("ltp")),
                "lot": parse_number(pos.get("lot_size"))}

    def _maintenance(self, now: datetime) -> str | None:
        """T-408: the planned-update flag written by `marketmind update/restart` ($MAINT in scripts/marketmind.sh),
        when it exists and is fresh; None otherwise (missing, unreadable or older than the max age)."""
        path = self.cfg.maintenance_flag
        try:
            age = now.timestamp() - path.stat().st_mtime
            if age > self.cfg.maintenance_max_age_seconds:
                return None
            return path.read_text(encoding="utf-8", errors="replace").strip()[:80] or "maintenance"
        except OSError:
            return None

    def _watch_lost_due(self, now: datetime) -> bool:
        """T-408: count this failed read into the current outage and say whether WATCH_LOST is due now. Not during a
        planned update, not in the warm-up before the first successful read, and only once the outage has lasted
        `watch_lost_after_seconds` over `watch_lost_min_failures` reads; then once per outage."""
        planned = self._maintenance(now)
        if planned:
            self._outage = None   # a planned restart is not an outage; one that outlasts the flag starts afresh
            self.state["watch_lost_suppressed"] = f"planned maintenance ({planned})"
            return False
        outage = self._outage
        if outage is None:
            outage = self._outage = {"since": now, "failures": 0, "alerted": False}
        outage["failures"] += 1
        if outage["alerted"]:
            return False
        started = self._started_at or now
        if not self._had_ok and (now - started).total_seconds() < self.cfg.watch_lost_startup_grace_seconds:
            self.state["watch_lost_suppressed"] = "Tracker warming up (no successful positions read yet)"
            return False
        if outage["failures"] < max(1, int(self.cfg.watch_lost_min_failures)) \
                or (now - outage["since"]).total_seconds() < self.cfg.watch_lost_after_seconds:
            self.state["watch_lost_suppressed"] = "positions read failing; outage not yet confirmed"
            return False
        outage["alerted"] = True
        self.state["watch_lost_suppressed"] = None
        return True

    def _watch_lost(self, now: datetime, exc: Exception) -> None:
        """Review should-fix 12: the positions read failed (for example the Kite session is invalid) while positions
        are open: money at risk with no watcher. ONE action event per outage; nothing is closed or invented."""
        with self.repo.connect() as conn:
            held = len(self._open_rows(conn))
        if not held:
            return
        pseudo = {"id": f"DAY-{now.astimezone(IST).date().isoformat()}", "tradingsymbol": "ACCOUNT", "exchange": "ALL",
                  "kind": None, "levels": {}}
        reason = "Kite session not valid" if "SESSION" in str(exc).upper() or "T-207" in str(exc) else "positions unreadable"
        with self.repo.connect() as conn:
            self._emit(conn, pseudo, "WATCH_LOST", _iso(now) or "", None, now,
                       f"Your {held} open position{'s are' if held != 1 else ' is'} NOT being watched: {reason} "
                       f"(MarketMind server positions read failed). Stops, targets and the daily budget cannot be checked until it "
                       f"recovers. Information only; nothing is closed and no order is placed.")
