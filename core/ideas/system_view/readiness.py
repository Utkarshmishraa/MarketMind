"""T-3509 / T-3519 (review 13 Nov 2026): the one morning readiness view, in stages, per service and overall.

A healthy container says only that its process answers. This view says how far MarketMind is from a usable session,
one stage after the other:

  PROCESS_STARTED     every required service answers (the operations board's service cards: liveness)
  DEPENDENCIES_READY  each service's own readiness checks (workers, database read, config) and every required service up
  AUTH_READY          the Kite login VERIFIED by the market-data service (a stored token that no Kite call has confirmed
                      is not ready); the live stream's own word on the session is a second witness
  DATA_READY          today's instrument list held by the collector (the newest list that can exist now,
                      shared.session.instrument_list_day), and in session the stream connected with a first packet
                      today; BSE F&O only where shared.session knows the BSE session
  WARM_COMPLETE       every REQUIRED start-up warm read of ideas, broker and trades succeeded (shared/startup_warm.py
                      snapshot in each /health/ready body): per read its status, attempts, last error, retrying or
                      given up (still asked again slowly)
  MARKET_READY        the session's own prerequisites by the time of day (shared.session: an unknown day fails closed;
                      no session today is information; before the open and in session every earlier stage plus the
                      calendar, and in session the market data age and the start-of-day cash read)

Optional sources (the AI, each Kite account) are shown on their own as degraded and never hold a stage.

ONE judgement for every reader: System > Health draws it (the readiness part of GET /api/ideas/view/system/health)
and the morning go / no-go (scripts/go_no_go.py) reads GET /api/ideas/view/system/readiness. Its inputs are the
existing reads, never a second copy of their rules: the operations board (service cards, header.readiness items:
Kite, calendar, market data, cash), the data-collection view's stream facts (data_collection.stream_facts) and the
services' own /health/ready bodies. Every input that cannot be read fails its stage closed with the reason.
Read-only: no Kite call, no order, no credential.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Awaitable, Callable
from shared.contracts import trades_client   # T-2838: the one trades URL rule

SCHEMA = "mm.readiness_stages.v1"
STAGES = ("PROCESS_STARTED", "DEPENDENCIES_READY", "AUTH_READY", "DATA_READY", "WARM_COMPLETE", "MARKET_READY")
TITLES = {"PROCESS_STARTED": "Services started", "DEPENDENCIES_READY": "Services ready",
          "AUTH_READY": "Kite login verified", "DATA_READY": "Market data stream",
          "WARM_COMPLETE": "Start-up reads", "MARKET_READY": "Ready for the session"}
ACT, WATCH, INFO = "act", "watch", "info"
# the required services in the operations board's order (ops_board.CARDS; the AI is optional, shown apart)
SERVICES = ("ideas", "collector", "market-data", "broker", "trades", "jobs", "web")
WARMED = ("ideas", "broker", "trades")        # the services that run the start-up warm (shared/startup_warm.py)
READY_TIMEOUT_S = 3.0                         # one /health/ready read of a service (technical bound)
_DOWN = ("FAULT", "UNAVAILABLE")
_WARM_OK = ("warm", "degraded", "off")
_log = logging.getLogger("ideas.system_view.readiness")


def _stage(sid: str, ok: bool, level: str, glance: str, words: str, lines: list[str] | None = None) -> dict:
    return {"id": sid, "title": TITLES[sid], "ok": bool(ok), "level": INFO if ok else level, "glance": glance,
            "words": words, "lines": [x for x in (lines or []) if x]}


def _day(d: date) -> str:
    return d.strftime("%a %d %b")


def _iso_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def session_phase(now: datetime, schedule: Any) -> dict:
    """{day_state, phase, next_session}: phase unknown (not verified: fail closed) / no_session / pre_open / session /
    closed, from the one session owner (shared.session)."""
    import shared.session
    today = now.astimezone(shared.session.IST).date()
    try:
        state = schedule.day_state(today)
        window = schedule.trading_window(today) if state == "OPEN" else None
        nxt = shared.session.next_session(today, schedule=schedule) if state in ("WEEKEND", "HOLIDAY") else None
    except Exception as exc:  # noqa: BLE001 - an unreadable schedule is an unverified day (fails closed)
        _log.warning("readiness_schedule_unreadable error=%s", type(exc).__name__)
        return {"day_state": None, "phase": "unknown", "next_session": None, "today": today}
    if state in ("WEEKEND", "HOLIDAY"):
        return {"day_state": state, "phase": "no_session", "next_session": nxt, "today": today}
    if state != "OPEN" or window is None:
        return {"day_state": state, "phase": "unknown", "next_session": None, "today": today}
    t = now.astimezone(shared.session.IST).time().replace(tzinfo=None)
    phase = "pre_open" if t < window[0] else "session" if t < window[1] else "closed"
    return {"day_state": state, "phase": phase, "next_session": None, "today": today}


def _due(phase: str) -> bool:
    """Is the session's work due now (before the open and in session on a trading day)?"""
    return phase in ("pre_open", "session")


# ── per service ─────────────────────────────────────────────────────────────────────────────────────────────────────
def process_of(card: dict | None, board_error: str | None, phase: str, name: str = "") -> dict:
    """{ok, level, words} of one service's process (its board card)."""
    if card is None:
        why = (f"the operations board could not be read ({board_error})" if board_error
               else f"{name or 'a service'} is not on the operations board")
        return {"ok": False, "level": ACT, "words": why}
    name = card.get("label") or card.get("id")
    if card.get("resting"):
        if _due(phase):
            return {"ok": False, "level": ACT, "words": f"{name} is still resting: the morning start has not started it"}
        return {"ok": True, "level": INFO, "words": f"{name} rests outside the session, by design"}
    if card.get("starting"):
        return {"ok": False, "level": WATCH, "words": f"{name} is starting after a restart"}
    if card.get("health") in _DOWN:
        return {"ok": False, "level": ACT, "words": f"{name} is not answering"}
    return {"ok": True, "level": INFO, "words": f"{name} answers"}


def dependencies_of(service: str, ready: tuple | None) -> dict | None:
    """{ok, level, words} of a service's own readiness checks (workers, database, config); None for a service without
    a readiness read here (its process answering is its readiness)."""
    if service not in WARMED:
        return None
    code, body, error = ready or (None, None, "not read")
    if not isinstance(body, dict):
        return {"ok": False, "level": ACT, "words": f"its readiness could not be read ({error or f'HTTP {code}'})"}
    if service == "broker":
        db = (body.get("database") or {}).get("status")
        if db != "ok":
            return {"ok": False, "level": ACT, "words": "its database does not answer a read"}
        return {"ok": True, "level": INFO, "words": "database answers"}
    checks = body.get("checks") or {}
    words = {"workers": "background workers", "database": "database read", "config": "settings"}
    failed = [words[k] for k in words if checks.get(k) is not True]
    if failed:
        workers = ", ".join(str(w) for w in body.get("failing_workers") or [])
        return {"ok": False, "level": ACT, "words": "not ready: " + ", ".join(failed)
                + (f" (workers: {workers})" if workers else "")}
    return {"ok": True, "level": INFO, "words": "workers, database and settings ready"}


def read_row(service: str, name: str, row: dict) -> dict:
    """One start-up warm read in plain words (T-3519): what it is, how it went, its attempts and last error, whether it
    is retrying or gave up its fast retries (still asked again slowly: it recovers on its own when the source does)."""
    outcome, required = row.get("outcome"), bool(row.get("required", True))
    attempts, error = int(row.get("attempts") or 0), row.get("last_error")
    if outcome == "ok":
        words = "read" + (f" after {attempts} tries (last failure {error})" if attempts > 1 and error else "")
        level = INFO
    elif outcome == "pending":
        words, level = "still running", WATCH if required else INFO
    elif not required:
        words, level = f"failed ({error or 'no answer'}); optional, not retried", WATCH
    elif row.get("gave_up"):
        words, level = (f"gave up after {attempts} tries ({error or 'no answer'}); still asked again every few "
                        "minutes, ready again on its own when the source answers", ACT)
    else:
        words, level = f"failed ({error or 'no answer'}), try {attempts}; retrying", ACT
    return {"service": service, "name": name, "required": required, "outcome": outcome, "status": row.get("status"),
            "attempts": attempts, "last_error": error, "retrying": bool(row.get("retrying")),
            "gave_up": bool(row.get("gave_up")), "timed_out": bool(row.get("timed_out")), "level": level,
            "words": words}


def warm_of(service: str, ready: tuple | None) -> dict:
    """{ok, level, state, words, reads[]} of one service's start-up warm (its /health/ready body startup_warm)."""
    code, body, error = ready or (None, None, "not read")
    snap = body.get("startup_warm") if isinstance(body, dict) else None
    if not isinstance(snap, dict):
        why = f"readiness not read ({error or f'HTTP {code}'})" if not isinstance(body, dict) else "not reported"
        return {"ok": False, "level": ACT, "state": None, "words": f"start-up reads {why}", "reads": []}
    state = snap.get("state")
    reads = [read_row(service, n, r) for n, r in (snap.get("reads") or {}).items() if isinstance(r, dict)]
    bad = [r for r in reads if r["outcome"] != "ok"]
    if state in _WARM_OK:
        words = "all read" if not bad else "required reads done; optional not read: " + ", ".join(r["name"] for r in bad)
        return {"ok": True, "level": INFO, "state": state, "words": words, "reads": reads}
    if state == "warming":
        return {"ok": False, "level": WATCH, "state": state, "words": "start-up reads running", "reads": reads}
    failed = [r for r in bad if r["required"]]
    names = ", ".join(f"{r['name']} ({r['words']})" for r in failed) or (state or "not known")
    return {"ok": False, "level": ACT, "state": state, "words": f"not done: {names}", "reads": reads}


# ── the stages ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _items(board: dict | None) -> dict:
    items = (((board or {}).get("header") or {}).get("readiness") or {}).get("items") or []
    return {i.get("id"): i for i in items if isinstance(i, dict)}


def auth_stage(kite: dict | None, stream: dict | None, phase: str) -> dict:
    sid = "AUTH_READY"
    state = (kite or {}).get("state")
    witness = ((stream or {}).get("readiness") or {}).get("kite_auth")
    level = ACT if _due(phase) else WATCH
    if state == "dev":
        return _stage(sid, False, INFO, "Dev PC", "Dev PC: no Kite login here, by design (the live machine logs in)")
    if kite is None:
        return _stage(sid, False, level, "Not known", "The Kite login state could not be read")
    if state == "connected":
        if witness == "INVALID":
            return _stage(sid, False, level, "Refused by the stream",
                          "Kite login verified by market data, but the live stream says Kite refused the session: "
                          "log in again")
        return _stage(sid, True, INFO, "Verified", kite.get("words") or "Kite login verified",
                      ["The live stream is connected with it too" if witness == "OK" else None])
    words = {"unverified": "A Kite token is stored but no Kite call has confirmed it yet",
             "expired": "Kite login needed: the token has expired",
             "unconfigured": "Kite is not set up on this machine"}.get(state, kite.get("words") or "Kite state not known")
    glance = {"unverified": "Not verified", "expired": "Log in", "unconfigured": "Not set up"}.get(state, "Not known")
    return _stage(sid, False, level, glance, words)


def data_stage(stream: dict | None, collection_error: str | None, ph: dict, now: datetime, schedule: Any) -> dict:
    import shared.session
    sid, phase = "DATA_READY", ph["phase"]
    # T-3565: off-session (no session today, or the session is over) the stage is information; an unverified day
    # stays a watch (fails closed in MARKET_READY), the session's own hours act
    level = ACT if _due(phase) else INFO if phase in ("no_session", "closed") else WATCH
    if not stream or not stream.get("answered"):
        why = collection_error or (stream or {}).get("error") or "no answer"
        return _stage(sid, False, level, "Not known", f"The collector's stream could not be read ({why})")
    try:
        want = shared.session.instrument_list_day(now, schedule)
        # 16 Nov 2026 (07:30 IST, "BSE session hours not known for today" on a verified BSE day): BSE was judged only
        # once today's list was due, so before INSTRUMENT_LIST_READY and on a weekend an OPEN BSE day read as unknown.
        # BSE F&O is judged the NSE way: on the list's own day (the list the collector should hold).
        bse = schedule.bse_fo_day_state(want) if want is not None else None
    except Exception as exc:  # noqa: BLE001 - an unreadable schedule: the list cannot be judged (fails closed)
        want, bse = None, None
        _log.warning("readiness_list_day_unreadable error=%s", type(exc).__name__)
    lists = stream.get("lists") or {}
    held = stream.get("plan_day")
    held_day = _iso_day(held)
    lines, missing = [], []
    if want is None:
        missing.append("today's instrument list cannot be judged: the session calendar is not verified")
    elif held_day is None or not want <= held_day <= ph["today"] or not lists.get("NFO"):
        # T-3565: a list at or after the expected list day (up to today) is current: on a weekend the collector may
        # hold Saturday's download while the newest session list is Friday's (contracts cannot change in between)
        missing.append(f"the NSE F&O instrument list of {_day(want)} is not loaded"
                       + (f" (the collector holds {held}'s)" if held and held != want.isoformat() else ""))
    else:
        lines.append(f"Instrument list of {_day(held_day)}: {lists['NFO']:,} NSE F&O contracts")
        if bse == "OPEN":
            if lists.get("BFO"):
                lines.append(f"BSE F&O: {lists['BFO']:,} contracts")
            else:
                missing.append("the BSE F&O instrument list is not loaded")
        elif bse not in ("WEEKEND", "HOLIDAY"):
            lines.append(f"BSE trading on {_day(want)} is not in a verified BSE calendar: BSE contracts are not judged")
    connected, packets = bool(stream.get("connected")), int(stream.get("packets_today") or 0)
    if phase == "session":
        if not connected:
            missing.append("the Kite stream is not connected")
        elif not packets:
            missing.append("the stream is connected but no packet has arrived today")
        else:
            lines.append(f"Stream connected · {packets:,} packets today")
    elif phase == "pre_open":
        lines.append("Stream connected" if connected else "The stream connects for the open")
    if missing:
        return _stage(sid, False, level, "Not ready", "Not ready: " + "; ".join(missing), lines)
    glance = {"session": "Live", "pre_open": "List loaded"}.get(phase, "List loaded")
    return _stage(sid, True, INFO, glance, lines[0] if lines else "Ready", lines[1:])


def market_stage(earlier: list[dict], items: dict, ph: dict) -> dict:
    sid, phase = "MARKET_READY", ph["phase"]
    if phase == "unknown":
        return _stage(sid, False, ACT, "Calendar not verified",
                      "Today's session calendar is not verified: no new alerts until it is")
    if phase == "no_session":
        nxt = f" · next session {_day(ph['next_session'])}" if ph.get("next_session") else ""
        return _stage(sid, True, INFO, "No session today", f"No session today{nxt}")
    if phase == "closed":
        return _stage(sid, True, INFO, "Session over", "Today's session is over: the last good data is shown")
    missing = [s["title"] for s in earlier if not s["ok"]]
    needed = ("cal", "market", "cash") if phase == "session" else ("cal",)
    missing += [f"{(items.get(i) or {}).get('title') or i}: {(items.get(i) or {}).get('words') or 'not read'}"
                for i in needed if items.get(i) is None or items[i].get("level") == ACT]
    ban = items.get("ban")
    lines = [f"F&O ban list: {ban.get('words')}" if ban and ban.get("level") != INFO else None]
    if missing:
        return _stage(sid, False, ACT, "Not yet", "Not ready: " + "; ".join(missing), lines)
    return _stage(sid, True, INFO, "Ready" if phase == "session" else "Ready for the open",
                  "Ready to trade" if phase == "session" else "Ready for the open", lines)


def optional_sources(cards: dict, accounts: dict | None, accounts_error: str | None) -> list[dict]:
    """The sources nothing waits on, each with its plain state: degraded (watch) or fine (info)."""
    out = []
    ai = cards.get("ai")
    if ai and ai.get("health") == "OK":
        out.append({"id": "ai", "title": "AI", "level": INFO, "glance": "On", "words": "AI answers"})
    else:
        out.append({"id": "ai", "title": "AI", "level": WATCH, "glance": "Off or degraded",
                    "words": f"{(ai or {}).get('message') or 'AI not answering'}; trading never waits on it"})
    return out + kite_account_rows(accounts, accounts_error)


def kite_account_rows(accounts: dict | None, accounts_error: str | None) -> list[dict]:
    """T-3852 (17 Nov 2026: the main account, B, was shown as 'Second Kite account' and Account A had no row, so A's
    logout never showed): one row per registered Kite account, named by its label and ROLE (the broker's accounts read:
    ``role`` book = the main book, else tracked; never by which file is the primary one), the main book first, each
    with its own verified login. A logged-out account names the account(s) every read then runs on."""
    if accounts is None:
        return [{"id": "kite_accounts", "title": "Kite accounts", "level": WATCH, "glance": "Not known",
                 "words": f"The Kite accounts could not be read ({accounts_error or 'no answer'})"}]
    rows = [r for r in accounts.get("accounts") or [] if isinstance(r, dict)]
    if len(rows) < 2:
        return [{"id": "kite_accounts", "title": "Kite accounts", "level": INFO, "glance": "One account",
                 "words": "Only one Kite account is set up: every read runs on it"}]
    rows.sort(key=lambda r: r.get("role") != "book")           # the main book first, then registry order

    def name(r: dict) -> str:
        return str(r.get("label") or r.get("account"))

    def logged_in(r: dict) -> bool:
        return bool(r.get("connected")) and not r.get("tokenUnverified")
    out = []
    for r in rows:
        book = r.get("role") == "book"
        title = f"Kite {name(r)}{'' if book else ' (tracked)'}"
        if logged_in(r):
            out.append({"id": f"account_{r.get('account')}", "title": title, "level": INFO, "glance": "Logged in",
                        "words": f"{name(r)} logged in ({'the main book' if book else 'tracked'})"})
            continue
        others = [name(o) for o in rows if o is not r and logged_in(o)]
        state = "login could not be verified" if r.get("tokenUnverified") else "not logged in"
        out.append({"id": f"account_{r.get('account')}", "title": title, "level": WATCH,
                    "glance": "Not verified" if r.get("tokenUnverified") else "Not logged in",
                    "words": f"{name(r)} {state}: its share of the Kite request budget is missing; "
                             + (f"every read runs on {' and '.join(others)}" if others
                                else "no Kite account is logged in")})
    return out


def build(*, board: dict | None, board_error: str | None, collection: dict | None, collection_error: str | None,
          ready: dict[str, tuple], accounts: dict | None, accounts_error: str | None, schedule: Any,
          now: datetime) -> dict:
    """The view (pure: every input is passed in). ``ready``: service -> (HTTP code, body, error) of its /health/ready."""
    ph = session_phase(now, schedule)
    cards = {c.get("id"): c for c in (board or {}).get("cards") or [] if isinstance(c, dict)}
    items = _items(board)
    stream = (collection or {}).get("stream")
    services = []
    for sid in SERVICES:
        card = cards.get(sid) if board is not None else None
        row = {"id": sid, "title": (card or {}).get("label") or sid.replace("-", " ").capitalize(),
               "process": process_of(card, board_error, ph["phase"], sid),
               "dependencies": dependencies_of(sid, ready.get(sid))}
        if sid in WARMED:
            row["warm"] = warm_of(sid, ready.get(sid))
        services.append(row)

    def worst(rows: list[dict]) -> str:
        return ACT if any(r["level"] == ACT for r in rows) else WATCH

    procs = [s["process"] for s in services]
    down = [p for p in procs if not p["ok"]]
    stages = [_stage("PROCESS_STARTED", not down, worst(down), f"{len(procs) - len(down)} of {len(procs)} up",
                     "All required services answer" if not down else "; ".join(dict.fromkeys(p["words"] for p in down)))]
    bad = [dict(s["dependencies"], words=f"{s['title']}: {s['dependencies']['words']}") for s in services
           if s["dependencies"] and not s["dependencies"]["ok"]] + down
    stages.append(_stage("DEPENDENCIES_READY", not bad, worst(bad) if bad else INFO,
                         "Ready" if not bad else f"{len(bad)} not ready",
                         "Every required service and its database are ready" if not bad else
                         "; ".join(dict.fromkeys(d["words"] for d in bad))))
    stages.append(auth_stage(items.get("kite") if board is not None else None, stream, ph["phase"]))
    stages.append(data_stage(stream, collection_error if collection is None else None, ph, now, schedule))
    warms = [dict(s["warm"], who=s["title"]) for s in services if "warm" in s]
    cold = [w for w in warms if not w["ok"]]
    stages.append(_stage("WARM_COMPLETE", not cold, worst(cold) if cold else INFO,
                         "All read" if not cold else f"{len(cold)} not done",
                         "Every required start-up read succeeded" if not cold else
                         "; ".join(f"{w['who']}: {w['words']}" for w in cold),
                         [f"{w['who']}: {r['name']} {r['words']}" for w in warms for r in w["reads"]
                          if r["outcome"] != "ok"]))
    stages.append(market_stage(stages, items, ph))
    reached = next((stages[i - 1]["id"] for i, s in enumerate(stages) if not s["ok"]), stages[-1]["id"])
    reached = None if not stages[0]["ok"] else reached
    blocking = next((s for s in stages if not s["ok"]), None)
    overall = {"ready": blocking is None, "reached": reached, "blocked_by": blocking["id"] if blocking else None,
               "level": blocking["level"] if blocking else INFO,
               "glance": "Ready" if blocking is None else f"Not yet: {blocking['title']}",
               "words": stages[-1]["words"] if blocking is None else f"{blocking['title']}: {blocking['words']}"}
    return {"schema": SCHEMA, "as_of": now.isoformat(), "phase": ph["phase"], "day_state": ph["day_state"],
            "overall": overall, "stages": stages, "services": services,
            "optional": optional_sources(cards, accounts, accounts_error), "read_only": True}


# ── the reads (the System part's build) ─────────────────────────────────────────────────────────────────────────────
async def _ready_read(url: str) -> tuple:
    """(code, body, error) of one /health/ready: its body counts on 200 and 503 (not ready still says why)."""
    from ideas.loopback_url import service_client, within

    async def call():
        async with service_client(READY_TIMEOUT_S) as client:
            return await client.get(url, timeout=READY_TIMEOUT_S)
    try:
        response = await within(call(), READY_TIMEOUT_S)
        body = response.json() if response.status_code in (200, 503) else None
    except Exception as exc:  # noqa: BLE001 - an unread readiness fails its stage closed with the reason
        return None, None, type(exc).__name__
    return response.status_code, body if isinstance(body, dict) else None, None if body else f"HTTP {response.status_code}"


def reader(app: Any, *, tracker_url: str | None = None, http_ready: Callable[[str], Awaitable[tuple]] | None = None,
           now: Callable[[], datetime] | None = None, schedule: Callable[[], Any] | None = None
           ) -> Callable[[], Awaitable[dict]]:
    """The readiness part's build: the board and data-collection reads in process (their own caches), the services'
    /health/ready bodies (ideas in process; broker and trades inside the stack) and the broker's Kite accounts."""
    import asyncio
    from datetime import timezone

    import httpx

    from ideas.loopback_url import service_client
    from ideas.server_address import broker_base_url
    from shared.observability.client import STARTUP_WARM_CALLER as BUILD_CALLER
    get_ready = http_ready or _ready_read
    trades = (tracker_url or trades_client.base_url() or trades_client.DEFAULT_URL).rstrip("/")

    async def local(path: str, accept: tuple = (200,)) -> tuple:
        try:
            async with service_client(None, transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as http:
                r = await http.get(path, headers={"X-MarketMind-Caller": BUILD_CALLER})
            body = r.json() if r.status_code in accept else None
            return r.status_code, body, None if body is not None else f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001 - said as not read, never as fine
            return None, None, type(exc).__name__

    async def read() -> dict:
        import shared.session
        server = broker_base_url()
        board, collection, ideas_ready, broker_ready, trades_ready, accounts = await asyncio.gather(
            local("/api/ideas/operations/board"), local("/api/ideas/operations/data-collection"),
            local("/health/ready", (200, 503)), get_ready(f"{server}/health/ready"),
            get_ready(f"{trades}/health/ready"), get_ready(f"{server}/kite/accounts"))
        try:
            sched = (schedule or shared.session.load)()
        except Exception as exc:  # noqa: BLE001 - an unreadable schedule: session_phase fails closed
            _log.warning("readiness_schedule_load_failed error=%s", type(exc).__name__)
            sched = None
        return build(board=board[1], board_error=board[2], collection=collection[1], collection_error=collection[2],
                     ready={"ideas": ideas_ready, "broker": broker_ready, "trades": trades_ready},
                     accounts=accounts[1], accounts_error=accounts[2], schedule=sched,
                     now=(now or (lambda: datetime.now(timezone.utc)))())
    return read
