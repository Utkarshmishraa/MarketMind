"""Owner 11 Nov 2026 ("the suggestion for next day trading is coming in the morning, which causes us to lose the benefit of
gap up ... Is it possible to get a new list by 3:15, so he can buy a few in the market's end hours?"): the PROVISIONAL
list for the next session, built in session. RESEARCH, advisory only: nothing here creates, approves, sizes, routes or
orders anything, and no live rule reads it.

* The same ranking and rules as the after-close list (ideas/tomorrow_watchlist.rank, its evidence and settings): only the
  input differs. Today's day candle is not stored yet in session, so it is made from the day's bars up to the last CLOSED
  ``bar_minutes`` candle (``cut_at``; config/tomorrow_watchlist.yaml ``provisional``) and put after the stored day candles
  of the sessions before it.
* The day's bars are the collector's stored 1-minute bars (GET /bars/{token}, through ideas/bar_source.EngineBars: no Kite
  call), the tokens from market-data's stored instrument list. A name whose bars do not start at the open or are not
  complete to the cut is left out and counted by reason; T-4041: a name whose bars do, but whose series the collector
  proves only from a later minute (a live-feed break it did not refill), is read and counted as such on the list. Fewer
  than ``min_read_share`` of the universe read is no list (exit 1, the loop tries again until its ready-by time): the
  reason is stored as a not-built record (the Home card says it) and logged as one plain WARN line with the tries.
* When: the jobs loop's ``loop.provisional_watchlist`` (config/batches.yaml: 5 minutes before the F&O stocks' continuous
  close, a schedule anchor of shared.session: CM_CAS 15:15 in the closing-auction era, so 15:10; ready by 15:15; options
  trade on to the F&O close, 15:40). Seconds of work: no backtest, no history fetch.
* Store: table ``tomorrow_watchlist_provisional`` of the paper-ledger file (jobs writes, ideas reads), one row per target
  session; an existing row is kept. The after-close list (ideas/tomorrow_watchlist.py ``night``) still builds and replaces
  it on every screen, which then says what changed (tomorrow_watchlist_read.changes).

    python -m ideas.tomorrow_watchlist provisional
Exit 0 = built, kept (already built) or outside the session (nothing to do); 1 = the stored bars could not be read;
2 = configuration / missing input."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Iterable, Mapping

import yaml

import shared.session
from ideas.clock import IST
from shared.contracts.bar import Bar
from ideas.tomorrow_watchlist_read import (KEY_TO_ROOT, NOT_BUILT, PROVISIONAL_LABEL, PROVISIONAL_TABLE,
                                           read_provisional)

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA = "tomorrow_watchlist_provisional/1"
UNREAD = 1                    # exit: the stored bars could not be read (the loop tries again)
CONFIG_ERROR = 2
CALLER = "jobs-watchlist-provisional"   # market-data's per-caller tag (no Kite call is made: the instrument list is stored)
READ_TIMEOUT_S = 5.0          # one local read (collector / market-data); a technical bound, no trading value


@dataclass(frozen=True)
class HoldRule:
    """The owner's 7 Nov 2026 hold rule, shown as words on each pick (T-3165): a monthly option 2-3 sessions, a weekly index
    option at most ``weekly_max_sessions``."""
    monthly_sessions: tuple[int, int]
    weekly_max_sessions: int
    weekly_roots: tuple[str, ...]


@dataclass(frozen=True)
class ProvisionalSettings:
    """config/tomorrow_watchlist.yaml ``tomorrow_watchlist.provisional`` (settings registry research.tomorrow_watchlist)."""
    bar_minutes: int
    min_read_share: float
    hold_rule: HoldRule


def load_provisional(path: Path | None = None) -> ProvisionalSettings:
    """Raises when the file or a key is missing or out of range (the job's configuration error)."""
    from ideas.tomorrow_watchlist import CONFIG_FILE
    block = (yaml.safe_load(Path(path or CONFIG_FILE).read_text(encoding="utf-8")) or {})["tomorrow_watchlist"]["provisional"]
    rule = block["hold_rule"]
    monthly = tuple(int(v) for v in rule["monthly_sessions"])
    out = ProvisionalSettings(bar_minutes=int(block["bar_minutes"]), min_read_share=float(block["min_read_share"]),
                              hold_rule=HoldRule(monthly_sessions=monthly, weekly_max_sessions=int(rule["weekly_max_sessions"]),
                                                 weekly_roots=tuple(str(r).upper() for r in rule["weekly_roots"])))
    if not 1 <= out.bar_minutes <= 15 or not 0.0 <= out.min_read_share <= 1.0 or len(monthly) != 2 \
            or not 1 <= monthly[0] <= monthly[1] <= 10 or not 1 <= out.hold_rule.weekly_max_sessions <= 10:
        raise ValueError("config/tomorrow_watchlist.yaml provisional: bar_minutes 1-15, min_read_share 0-1, "
                         "hold_rule.monthly_sessions [low, high] within 1-10, weekly_max_sessions 1-10")
    return out


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def cut_at(now: datetime, bar_minutes: int, schedule=None) -> datetime | None:
    """The end of the last CLOSED ``bar_minutes`` candle of the session in hand (the grid from the continuous open of the
    cash market, shared.session), or None outside it: not a session day, before the first candle closed, or at / after
    the cash close (the after-close list's time)."""
    sched = schedule or shared.session.load()
    local = now.astimezone(IST)
    day = local.date()
    if shared.session.session_of(local, sched) != day:
        return None
    opens = shared.session.session_open_at(day, "CM_CAS", sched)
    close = sched.at(day, sched.close_time(day, "CM_CAS"))
    if opens is None or close is None or local >= close:
        return None
    step = timedelta(minutes=int(bar_minutes))
    done = int((local - opens) / step)
    return opens + done * step if done > 0 else None


def build_time(day: date, spec: str) -> datetime | None:
    """The build instant of ``day`` from a loop anchor (e.g. 'CM_CAS.close-5m'), in that day's era; None without one."""
    at = shared.session.resolve_time(spec, day)
    return datetime.combine(day, at, IST) if at is not None else None


def day_so_far(rows: Iterable[tuple], session: date, cut: datetime, bar_minutes: int) -> Bar | None:
    """Today's day candle as far as ``cut``: ``rows`` = (open time, open, high, low, close, volume) of intraday bars of
    ``bar_minutes``; only the bars of ``session`` that have closed by ``cut`` count. None when there is none."""
    size = timedelta(minutes=int(bar_minutes))
    inside = sorted((r for r in rows if r[0].astimezone(IST).date() == session and r[0] + size <= cut), key=lambda r: r[0])
    if not inside:
        return None
    return Bar(datetime.combine(session, time.min, IST), float(inside[0][1]), max(float(r[2]) for r in inside),
               min(float(r[3]) for r in inside), float(inside[-1][4]), float(sum(float(r[5] or 0) for r in inside)))


def hold_words(pick: Mapping, rule: HoldRule) -> str:
    """The owner's hold rule for this pick in one line: a weekly index (the configured roots) says both contracts."""
    low, high = rule.monthly_sessions
    monthly = f"monthly option {low}-{high} days" if low != high else f"monthly option {low} days"
    root = KEY_TO_ROOT.get(str(pick.get("daily_key") or ""))
    if root and root.upper() in rule.weekly_roots:
        days = rule.weekly_max_sessions
        return f"Your hold rule: {root} weekly at most {days} day{'' if days == 1 else 's'}, {monthly}."
    return f"Your hold rule: {monthly}."


OVERNIGHT_NOTE = ("Overnight hold: bought before the close, held into the next open. The open can gap either way, "
                  "for you or against you.")


def ranked_bars(held: Mapping[str, list], partial: Mapping[str, Bar], session: date) -> dict[str, list]:
    """Each read name's stored day candles before ``session`` with today's candle so far after them."""
    return {k: [b for b in held.get(k) or [] if b.session < session] + [bar] for k, bar in partial.items()}


def body_of(ranked: dict, *, session: date, target: date, now: datetime, cut: datetime, cfg, pcfg: ProvisionalSettings,
            read: dict, notes: list[str]) -> dict:
    """The stored provisional list: the after-close list's shape plus its own facts (provisional, the data's time, the
    overnight note and each pick's hold rule)."""
    from ideas.tomorrow_watchlist import LABEL
    for p in ranked["picks"]:
        p["hold"] = hold_words(p, pcfg.hold_rule)
    return {"schema": SCHEMA, "label": LABEL, "provisional": True, "title": PROVISIONAL_LABEL,
            "target_session": target.isoformat(), "built_from": session.isoformat(),
            "built_at": now.isoformat(timespec="seconds"), "data_to": cut.isoformat(timespec="minutes"), **ranked,
            "read": read, "overnight": OVERNIGHT_NOTE,
            "settings": {"top_n": cfg.top_n, "status": "UNCALIBRATED", "bar_minutes": pcfg.bar_minutes,
                         "min_read_share": pcfg.min_read_share},
            "notes": notes}


# ── store ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def write(ledger, body: dict) -> None:
    with ledger.connect() as conn:
        conn.executescript(PROVISIONAL_TABLE)
        conn.execute("INSERT OR REPLACE INTO tomorrow_watchlist_provisional (target_session, built_from, built_at, data_to, "
                     "body_json) VALUES (?,?,?,?,?)", (body["target_session"], body["built_from"], body["built_at"],
                                                      body["data_to"], json.dumps(body, sort_keys=True, default=str)))


# ── reading the day so far (the collector's stored bars; no Kite call) ─────────────────────────────────────────────
async def tokens_of(client, params: dict) -> dict[str, int]:
    """{day-candle key: instrument token}: the NSE stocks from market-data's stored instrument list (one read), the
    indices from the followed index targets (as the ideas service's daily scan reads them)."""
    from ideas.ideas.index_targets import index_targets
    from shared.contracts import market_data_client
    reply = await asyncio.wait_for(client.get(market_data_client.instruments_url("NSE")), READ_TIMEOUT_S)
    reply.raise_for_status()
    rows = market_data_client.instrument_rows(reply.json(), "NSE")
    out = {str(r["tradingsymbol"]): int(r["instrument_token"]) for r in rows
           if str(r.get("segment") or "") == "NSE" and r.get("tradingsymbol") and r.get("instrument_token")}
    out.update({t.daily_key: int(t.token) for t in index_targets(params.get("option_levels"))[0]})
    out.setdefault("NIFTY_50", 256265)   # NIFTY 50's day candle feeds the market's side, as in the daily scan
    return out


# T-4041: why a name was not read, in words (the count of each goes on the log line and the Home card)
UNREAD_WORDS = {"no_token": "no instrument number", "no_answer": "the collector gave no answer",
                "gap_open": "the collector is still refilling a live-feed break",
                "late_start": "no bars from the open", "behind": "bars not complete to the cut", "empty": "no bars today"}


@dataclass
class DayRead:
    """``read_day``'s answer: {key: today's candle to the cut}, [keys not read], {reason: [keys]} and the names read
    whose series the collector proves only from a later minute (``unproven``: {key: that minute})."""
    got: dict
    missing: list
    why: dict
    unproven: dict


def _accept(answer, opens: datetime, cut: datetime) -> str | None:
    """None when the collector's answer (bars, covers_from, complete_through) holds the day from the open to the cut,
    "unproven" when it does but the collector proves it only from a later minute, else the reason it is not read.

    T-4041 (live 16 Nov 13:09 and 17 Nov 15:00): a live-feed break of under a minute makes the collector mark a hole in
    EVERY symbol's series and skip its refill ("Gap refill skipped single bar", T-1174), so ``covers_from`` sits after that
    minute for the rest of the day. Asking ``covers_from`` <= the open refused all 225 names. A series whose first bar is
    the open's and that is complete to the cut is read; the unproven minute is counted and said on the list."""
    if not answer:
        return "no_answer"
    bars, covers, through = answer
    if covers is None:
        return "gap_open"
    if through < cut:
        return "behind"
    today = [c.open_time for c in bars if c.open_time.astimezone(IST).date() == opens.date() and c.open_time < cut]
    if not today:
        return "empty"
    if covers <= opens:
        return None
    return "unproven" if min(today) <= opens else "late_start"


async def read_day(engine, client, keys: list[str], tokens: Mapping[str, int], session: date, cut: datetime) -> DayRead:
    """Today's candle to ``cut`` of each name the collector holds from the open (``_accept``). One name at a time: a
    light read."""
    opens = shared.session.session_open_at(session)
    out = DayRead({}, [], {}, {})
    for key in keys:
        token = tokens.get(key)
        answer = await engine.minute_bars(client, token, opens) if token and opens is not None else None
        why = "no_token" if not token else _accept(answer, opens, cut) if opens is not None else "no_answer"
        bar = None if why not in (None, "unproven") else \
            day_so_far(((c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in answer[0]), session, cut, 1)
        if bar is None:
            why = why if why not in (None, "unproven") else "empty"
            out.missing.append(key)
            out.why.setdefault(why, []).append(key)
            continue
        if why == "unproven":
            out.unproven[key] = answer[1]
        # an index trades no volume: the collector's is its future's (T-3002), the day candle's 0
        out.got[key] = Bar(bar.ts, bar.open, bar.high, bar.low, bar.close, 0.0) if key in KEY_TO_ROOT else bar
    return out


def why_words(why: Mapping[str, list]) -> str:
    """'225 the collector is still refilling a live-feed break, 3 no bars from the open': the reasons, most first."""
    parts = sorted(((len(v), k) for k, v in why.items() if v), key=lambda p: (-p[0], p[1]))
    return ", ".join(f"{n} {UNREAD_WORDS.get(k, k)}" for n, k in parts)


def unread_reason(read: DayRead, universe: int, nifty: bool, min_share: float) -> str:
    """The one sentence of a failed build: what was read, the floor, and why the rest were not."""
    if not universe:
        return "no stored day candles of the previous session to rank"
    said = f"{len(read.got)} of {universe} names read from the collector's stored bars"
    if len(read.got) / universe < min_share:
        said += f", fewer than the {min_share:.0%} needed"
    if not nifty:
        said += ", NIFTY 50 not read"
    detail = why_words(read.why)
    return said + (f" ({detail})" if detail else "")


def unread_line(record: Mapping) -> str:
    """The one WARN line of a failed build (T-4041: plain words, the tries of the day counted; was a printed dict)."""
    tries = int(record.get("tries") or 1)
    first = datetime.fromisoformat(str(record.get("first_try_at") or record.get("built_at"))).astimezone(IST)
    again = f" (try {tries} since {first:%H:%M})" if tries > 1 else ""
    return (f"The in-session list for {record.get('target_session')} is not built yet{again}: {record.get('why')}. "
            f"The jobs loop tries again until the continuous close.")


def record_try(ledger, *, target: date, session: date, now: datetime, cut: datetime, why: str, counts: dict) -> dict:
    """T-4041: the failed build's record (the provisional table, state NOT_BUILT; never shown as a list): the reason in
    words and the tries of the day, so the Home card says why and the log line counts the repeats. The build replaces it."""
    from ideas.tomorrow_watchlist_read import read_provisional_try
    before = read_provisional_try(ledger, target.isoformat())
    same_day = before is not None and before.get("built_from") == session.isoformat()
    body = {"schema": SCHEMA, "state": NOT_BUILT, "target_session": target.isoformat(), "built_from": session.isoformat(),
            "built_at": now.isoformat(timespec="seconds"), "data_to": cut.isoformat(timespec="minutes"), "why": why,
            "read": counts, "tries": int(before.get("tries") or 1) + 1 if same_day else 1,
            "first_try_at": before.get("first_try_at") if same_day else now.isoformat(timespec="seconds")}
    write(ledger, body)
    return body


def run(store, ledger, now: datetime, *, cfg, pcfg: ProvisionalSettings, params: dict, fno, events, evidence_inputs,
        read) -> tuple[str, dict | None]:
    """("OUTSIDE", None) | ("KEPT", body) | ("UNREAD", the not-built record) | ("BUILT", body). ``read(keys, session,
    cut)`` returns a ``DayRead`` (``read_day`` in production, fixed bars in tests)."""
    from ideas import tomorrow_watchlist as tw
    cut = cut_at(now, pcfg.bar_minutes)
    if cut is None:
        return "OUTSIDE", None
    session = cut.astimezone(IST).date()
    target = shared.session.next_session(session)
    have = read_provisional(ledger, target.isoformat())
    if have is not None:
        return "KEPT", have["body"]
    keys = tw.universe(tw._stored_keys(store, shared.session.previous_session(session)), fno)
    day = read(keys, session, cut)
    partial, missing = day.got, day.missing
    share = len(partial) / len(keys) if keys else 0.0
    if not keys or share < pcfg.min_read_share or "NIFTY_50" not in partial:
        counts = {"read": len(partial), "universe": len(keys), "share": round(share, 3), "nifty": "NIFTY_50" in partial,
                  "why": {k: len(v) for k, v in day.why.items()}}
        return "UNREAD", record_try(ledger, target=target, session=session, now=now, cut=cut, counts=counts,
                                    why=unread_reason(day, len(keys), "NIFTY_50" in partial, pcfg.min_read_share))
    held = {k: store.daily_bars(k) for k in partial}
    ranked = tw.rank(ranked_bars(held, partial, session), session, events_by_name=events[0], params=params, cfg=cfg)
    tw.attach_evidence(ranked["picks"], *evidence_inputs)
    notes = [f"Provisional: ranked on today's prices up to {cut.astimezone(IST):%H:%M} (the last closed "
             f"{pcfg.bar_minutes}-minute candle), not the close. The list made after the close replaces it.",
             "Overnight hold: the next open can gap for you or against you.",
             "Scores and cut-offs are UNCALIBRATED (config/tomorrow_watchlist.yaml)."]
    if day.unproven:
        latest = max(day.unproven.values()).astimezone(IST)
        notes.append(f"{len(day.unproven)} of {len(keys)} names include a live-feed break the collector did not refill "
                     f"(their bars are proven only from {latest:%H:%M}): their day so far is built from the live "
                     f"1-minute bars and may miss a few ticks of that break.")
    if missing:
        notes.append(f"{len(missing)} of {len(keys)} names could not be read from the stored bars and are not ranked "
                     f"({why_words(day.why)}).")
    if fno is None:
        notes.append("The Kite F&O list could not be read: every stored stock was ranked.")
    if events[1]:
        notes.append(f"Events not checked: {events[1]}.")
    body = body_of(ranked, session=session, target=target, now=now, cut=cut, cfg=cfg, pcfg=pcfg,
                   read={"names": len(partial), "universe": len(keys), "not_read": len(missing),
                         "unproven": len(day.unproven)}, notes=notes)
    write(ledger, body)
    return "BUILT", body


def main(store, ledger, now: datetime, inputs: dict) -> int:
    """The CLI action (ideas.tomorrow_watchlist ``provisional``): reads the day so far and builds the list."""
    from ideas import bar_source
    from ideas.loopback_url import caller_headers, service_client
    try:
        pcfg = load_provisional()
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"CONFIG: config/tomorrow_watchlist.yaml provisional unreadable ({type(exc).__name__}: {exc})", flush=True)
        return CONFIG_ERROR
    engine = bar_source.default_engine()
    if engine is None:
        print("CONFIG: the collector's bars are switched off here (ORCHESTRATOR_ENGINE_BARS)", flush=True)
        return CONFIG_ERROR

    async def read_all(keys, session, cut):
        async with service_client(READ_TIMEOUT_S, headers=caller_headers(CALLER)) as client:
            try:
                tokens = await tokens_of(client, inputs["params"])
            except Exception as exc:  # noqa: BLE001 - no instrument list: nothing read, the loop tries again
                why = f"market-data's instrument list unreadable ({type(exc).__name__})"
                return DayRead({}, list(keys), {why: list(keys)}, {})
            return await read_day(engine, client, keys, tokens, session, cut)

    state, body = run(store, ledger, now, pcfg=pcfg, read=lambda k, s, c: asyncio.run(read_all(k, s, c)), **inputs)
    if state == "OUTSIDE":
        print("provisional watchlist: outside the session (nothing to do)", flush=True)
        return 0
    if state == "UNREAD":
        _log.warning(unread_line(body))
        return UNREAD
    print(f"provisional watchlist {body['target_session']} from {body['built_from']} to {body['data_to']}: "
          f"{len(body.get('picks') or [])} picks ({'built' if state == 'BUILT' else 'kept, already built'})", flush=True)
    return 0
