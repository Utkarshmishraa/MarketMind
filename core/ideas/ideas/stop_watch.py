"""T-939 stop watch: what one live option quote says about an ACTIVE idea's stop (``stop_quote_state``, pure; T-1499)
and the fast pass's watch of every ACTIVE option idea (``StopWatchPass``, a mixin of IdeasService, moved from
ideas/service.py unchanged on 8 Nov 2026)."""
from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from datetime import datetime

import shared.session
from shared.observability.incidents import IncidentLog
from ideas import clock as clk
from ideas.ideas import liquidity
from ideas.ideas import quote_rules
from ideas.ideas.lifecycle import STAGED_FAMILIES
from shared.contracts.ideas_params import QuoteAgeNotConfigured, quote_max_age_seconds

_log = logging.getLogger(__name__)

# T-939: what one live option quote says about an ACTIVE staged idea's stop (work order only, never an exit by itself)
STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE = "CROSSED", "CLEAR", "STALE", "UNAVAILABLE"
_LIVE_QUOTE_SOURCES = quote_rules._LIVE   # the option gate's own live-feed list (one source)


def _stamp(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else None


def stop_quote_state(stop: float | None, answer, now: datetime, max_age_s: float,
                     opened: datetime | None = None) -> dict:
    """T-939 (pure): the stop-watch verdict of one ACTIVE long-premium idea from its live quote ``answer`` (the
    (quote, reason) pair of liquidity.prefetch_contract_quotes, or None when no answer came back).

    CROSSED = a fresh live quote's last traded price is at or below the stop; CLEAR = fresh and above it;
    STALE = a quote older than ``max_age_s``, without a valid timestamp or not from a live feed; UNAVAILABLE = no
    quote or no last price. Fail closed: only CROSSED moves the underlying to the head of the armed lane, and even
    then the exit itself is still decided by the unchanged 1-minute bar rule (lifecycle.step_option: bar low <= stop,
    closed bars only), so a quote never closes an idea, changes a stop or invents a fill.
    T-2890 (live 5 Nov 09:15:00: an opening alert judged the previous session's premium): ``opened`` is today's session
    open (the caller's shared.session answer); a quote stamped before it, or whose own last trade time (Kite full mode
    lastTradeTime) is before it, is no trade of today: STALE, never CROSSED or CLEAR."""
    quote, reason = (answer if isinstance(answer, tuple) and len(answer) == 2 else (None, None))
    out = {"state": STOP_UNAVAILABLE, "ltp": None, "quote_at": None, "age_s": None, "source": None,
           "reason": reason or "no live quote was returned for this contract"}
    if not isinstance(quote, dict):
        return out
    out.update(source=quote.get("source"), reason=None)
    leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
    quoted = _stamp(quote.get("timestamp"))
    if quoted is None:
        return {**out, "state": STOP_STALE, "reason": "the quote has no valid timestamp"}
    age = (now - quoted).total_seconds()
    out.update(quote_at=quoted.isoformat(), age_s=round(age, 1))
    if quote.get("source") not in _LIVE_QUOTE_SOURCES:
        return {**out, "state": STOP_STALE, "reason": f"not a live feed (source {quote.get('source')})"}
    if age > max_age_s:
        return {**out, "state": STOP_STALE, "reason": f"the quote is {age:.0f}s old (limit {max_age_s:.0f}s)"}
    traded = _stamp(leg.get("lastTradeTime"))
    if opened is not None and (quoted < opened or (traded is not None and traded < opened)):
        return {**out, "state": STOP_STALE, "reason": "no trade in today's session yet (the price is the previous "
                                                      "session's)"}
    try:
        ltp = float(leg.get("lastPrice"))
    except (TypeError, ValueError):
        ltp = None
    if ltp is None or ltp != ltp or ltp <= 0:
        return {**out, "state": STOP_UNAVAILABLE, "reason": "the quote has no last traded price"}
    out["ltp"] = ltp
    if stop is None or stop <= 0:
        return {**out, "state": STOP_UNAVAILABLE, "reason": "the idea has no stop"}
    return {**out, "state": STOP_CROSSED if ltp <= stop else STOP_CLEAR}


# the stock option families (the options alert lane's list rows) the stop watch follows beside the index ones
INTRADAY_OPTION_FAMILIES = frozenset({"INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"})

STOP_WATCH_REPORT_S = 900.0   # T-1464: an open stop-watch incident is summarised (info) at most this often

# T-1990: an open stop-watch incident ends only after every watched idea stayed fresh this long. Live 26 Oct 10:33-11:05:
# 9 WARN + 8 'recovered' lines in ~30 min, because ONE clean pass closed the incident and the next degraded pass a minute
# or two later opened a new one (stock option quotes cross the 60 s limit and back all session, T-1464). Ops logging
# value, not a trading rule: the view (state.timeliness.stop_watch) still shows every pass's verdicts as they are.
STOP_WATCH_RECOVER_S = 300.0


def stop_watch_incidents() -> IncidentLog:
    """T-1464 / T-1834: the stop watch's one incident (one WARN, one more when quotes go missing inside it, an info
    summary at most every STOP_WATCH_REPORT_S, one recovery line), through the shared shared.observability IncidentLog."""
    return IncidentLog(_log, "idea_stop_watch_degraded", summary_every_s=STOP_WATCH_REPORT_S)


class StopWatchPass:
    """The fast pass's stop watch (IdeasService mixin): needs ``tuning``, ``state``, ``_stop_crossed``,
    ``_stop_watch_incidents`` and ``_stop_watch_clean_since`` on the instance."""

    async def _option_quotes(self, contracts: list[dict]) -> dict:
        """The stop watch's live option quotes of ``contracts`` (T-1990, liquidity.watch_quotes): the engine stream's
        answer for every contract it holds (the ACTIVE ideas' contracts are leased in tier D every pass), a fresh
        complete book or, for a thin contract, its last packet with its own exchange time; only the rest goes through
        the gate's waiting read (REST, taped). Before, every contract went through the waiting read: a thin contract
        without a complete book fresh within 10 s waited on Insight's REST batch, and while that batch was pending or
        backing off the idea read UNAVAILABLE ('no live quote came back', 1-6 ACTIVE ideas a pass live on 30 Oct)
        although the stream held its price. The verdict is unchanged: stop_quote_state still judges the quote's own
        exchange time against the 60 s limit, so an old last packet is STALE (named), never CLEAR."""
        return await liquidity.watch_quotes(contracts)

    async def _stop_watch(self, ideas_today: list[dict], now: datetime) -> frozenset[str]:
        """T-939: the underlyings (idea symbols) whose ACTIVE option idea has a fresh live quote at or through its
        current stop, now or on an earlier pass while it stayed ACTIVE (sticky: a quote seen mid-bar may bounce back
        before the bar closes, but that bar's low is then still through the stop). Never raises. Every verdict
        (CROSSED, CLEAR, STALE, UNAVAILABLE with its reason) is shown in ``state.timeliness.stop_watch``: a missing quote
        is reported, never a silent miss, and a STALE or UNAVAILABLE quote never moves anything (fail closed). The stop
        itself is decided by each idea's own closed bars. The degraded log line names the STALE / UNAVAILABLE ideas."""
        active = [i for i in ideas_today if i.get("status") == "ACTIVE"
                  and i.get("family") in STAGED_FAMILIES | INTRADAY_OPTION_FAMILIES]
        live_ids = {i["idea_id"] for i in active}
        self._stop_crossed = {k: v for k, v in self._stop_crossed.items() if k in live_ids}
        view = {"as_of": now.isoformat(), "enabled": self.tuning.stop_watch, "max_age_s": None, "active": len(active),
                "counts": {s: 0 for s in (STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE)}, "ideas": []}
        self.state.setdefault("timeliness", {})["stop_watch"] = view
        if not active or not self.tuning.stop_watch:
            return frozenset()
        try:
            max_age = await asyncio.to_thread(quote_max_age_seconds)   # a config file stat / read: off the event loop
        except QuoteAgeNotConfigured:   # T-2500: no limit configured = no stop-watch read (fails closed)
            _log.warning("idea_stop_watch_quote_age_not_configured")
            return frozenset()
        view["max_age_s"] = max_age
        # T-2890: today's F&O continuous open (shared.session, IST via ideas.clock); a quote of before it is STALE
        day = now.astimezone(clk.IST).date()
        sched = await asyncio.to_thread(shared.session.load)   # the schedule files' stat: off the event loop
        opened = sched.at(day, sched.open_time(day, "FO"))
        contracts = [i["contract"] for i in active if isinstance(i.get("contract"), dict)
                     and i["contract"].get("tradingsymbol")]
        try:
            answers = await self._option_quotes(contracts) if contracts else {}
        except Exception as exc:  # noqa: BLE001 - every idea is then UNAVAILABLE, with this reason
            _log.warning("idea_stop_watch_quotes_failed error=%s", type(exc).__name__)
            answers, failed = {}, f"option quote read failed ({type(exc).__name__})"
        else:
            failed = None
        for item in active:
            ts = str((item.get("contract") or {}).get("tradingsymbol") or "").upper()
            answer = answers.get(ts) if ts else None
            if answer is None:
                answer = (None, failed or ("the idea has no contract" if not ts else
                                           "no live quote came back for this contract in this pass"))
            verdict = stop_quote_state(item.get("stop"), answer, now, max_age, opened)
            if verdict["state"] == STOP_CROSSED:
                self._stop_crossed.setdefault(item["idea_id"], verdict["quote_at"])
            view["counts"][verdict["state"]] += 1
            view["ideas"].append({"idea_id": item["idea_id"], "symbol": item.get("symbol"), "tradingsymbol": ts or None,
                                  "stop": item.get("stop"), **verdict,
                                  "crossed_at": self._stop_crossed.get(item["idea_id"])})
        stale_ids = tuple(sorted(x["idea_id"] for x in view["ideas"] if x["state"] == STOP_STALE))
        unavailable_ids = tuple(sorted(x["idea_id"] for x in view["ideas"] if x["state"] == STOP_UNAVAILABLE))
        self._report_stop_watch(view, stale_ids, unavailable_ids, now)
        return frozenset(i.get("symbol") for i in active if i["idea_id"] in self._stop_crossed)

    def _report_stop_watch(self, view: dict, stale_ids: tuple, unavailable_ids: tuple, now: datetime) -> None:
        """T-1464 (live 23 Oct 14:08-15:14 IST: 'Idea stop watch degraded' 29 times in 66 min). The old line fired on
        every change of the STALE / UNAVAILABLE id set, and that set changes on nearly every pass: an ACTIVE stock
        option's Kite quote timestamp moves only when the exchange sends a new packet (desk quote tape, 23 Oct
        14:20-15:15: Kite REST quotes arrived p50 28 s / p90 52 s old, a contract's next new timestamp p90 95 s
        later), so ideas cross the 60 s limit and back all day. That is real (fail closed, kept in
        ``state.timeliness.stop_watch``), but one incident, not 29 warnings. Now: ONE warning when the watch becomes
        degraded (counts, the ids, the commonest reasons and what still decides exits), one more only when quotes go
        missing (UNAVAILABLE appears) inside it, an info summary at most every STOP_WATCH_REPORT_S while it lasts, and
        an info line with its length when every watched idea is fresh again. T-1834: the incident state is the shared
        IncidentLog made in __init__ (was an uninitialised getattr copy of it)."""
        incident, at = self._stop_watch_incidents, now.timestamp()
        if not stale_ids and not unavailable_ids:
            # T-1990: recovered only once clean for STOP_WATCH_RECOVER_S (one clean pass between degraded ones is
            # still the same incident); the first clean pass starts that clock
            clean_since = self._stop_watch_clean_since
            if clean_since is None:
                self._stop_watch_clean_since = clean_since = at
            if at - clean_since >= STOP_WATCH_RECOVER_S:
                incident.recovered("", at=at)
            return
        self._stop_watch_clean_since = None
        reasons: dict[str, list[str]] = defaultdict(list)
        for row in view["ideas"]:
            if row["state"] in (STOP_STALE, STOP_UNAVAILABLE):
                reasons[re.sub(r"\d+s old", "Ns old", str(row.get("reason") or "-"))].append(row["idea_id"])
        # T-1990: every degraded idea is named under its cause (the 26 Oct line listed ids with no reason per id)
        top = "; ".join(f"{len(ids)} x {r} ({','.join(sorted(ids))})"
                        for r, ids in sorted(reasons.items(), key=lambda kv: (-len(kv[1]), kv[0])))
        line = (f"active={view['active']} stale={len(stale_ids)} unavailable={len(unavailable_ids)} "
                f"limit_s={view['max_age_s']:.0f} reasons={top} stale_ids={','.join(stale_ids) or '-'} "
                f"unavailable_ids={','.join(unavailable_ids) or '-'}")
        incident.failed("", f"{line} (stops of these ideas are still decided by the closed 1-minute bar rule)",
                        worse=bool(unavailable_ids), at=at)
