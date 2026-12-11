"""T-3769 slice (roadmap Phase 3, design V-15, trades owns it): "Your day, scored", the trader's own day read back to him
twice: a MIDDAY check-in (from the configured time, in session) and the POST-MARKET review (after the close). ADVICE ONLY
(D-006): nothing here blocks, gates, sizes or approves, no limit is set from it and nothing places, modifies or cancels an
order. Every figure is a fact from his own recorded trades, nothing is invented: the "score" is a count, never a weighted
grade.

Built here (the ideas service keeps the table of every alert of the day against what he took, GET /api/ideas/day-review/
table; this reads his side and does not copy that table):
  * ``post_market``  each closed trade of the session against the plan MarketMind showed when he entered it (the one
                     price-only reading ``awareness.plan_outcome``: R, whether the exit stood past the stop, between the
                     stop and the first target, or at a target), the alerts it showed and how many sounded
                     (``awareness_snapshots``, trades opened since that store began), the slippage past a stop after a stop
                     alert (the Tracker's ``exit_slip``), the net after charges, and the day's counts in plain words;
  * ``midday``       the open book (legs, open and booked rupees), what changed since the morning (stops moved, targets
                     hit, stops hit and alerts, from the stored events of the day), and one behaviour line from his own
                     record (``behaviour_notices.after_exit``: a very short hold), at the time ``tracker.midday_check.at``;
  * a stored copy of the post-market read, one row per (session, account) in ``day_scores`` (migration 21), written by the
                     Tracker's worker after the close. It is a cache of a deterministic reading (the latest build wins),
                     not evidence: the evidence is ``awareness_snapshots`` and the Tracker's own closed trades.
Left (next slices): the room today and the market's change since the morning (kept by the ideas service), the alerts
taken against skipped (the ideas day table), and the Saturday coach note over the stored scores."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query

import shared.session
from config_cache import load_yaml
from shared.contracts import kite_session
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_meta, account_scope
from shared.contracts.numeric import parse_number
from shared.session import IST, SYSTEM_CLOCK
from trades import awareness, behaviour_notices
from shared.contracts.money import rupees
from shared.observability.packed_read import packed_tuples

log = logging.getLogger("trades.personal_trades")   # the tracker's one logger (shared.observability configures it)

ROUTE = "/api/trades/personal/day-score"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"
LABEL = ("Your day, scored: facts from your own trades and the plan MarketMind showed when you entered; counts, not a "
         "grade. Advice only: it never blocks anything and nothing is ordered")
HISTORY_DAYS = 90   # calendar days of your closed trades behind the behaviour line's record
TABLE = "day_scores"
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS day_scores (session TEXT NOT NULL, account_id TEXT NOT NULL, "
    "kind TEXT NOT NULL CHECK (kind IN ('POST')), built_at TEXT NOT NULL, payload TEXT NOT NULL, "
    "PRIMARY KEY (session, account_id, kind))",
)
WORDS = {"at_target": "left at or beyond its first target",
         "between": "left before its stop or first target was reached",
         "past_stop": "left past the stop of its plan",
         "unknown": "no plan to compare with"}
EVENT_WORDS = {"TRAIL_MOVED": "stops trailed", "USER_STOP_MOVED": "stops you moved", "STOP_HIT": "stops hit",
               "PERSONAL_OPENED": "trades opened", "PERSONAL_CLOSED": "trades closed"}


def midday_at(config_path: Path | None = None) -> str:
    """config/tracker.yaml tracker.midday_check.at: a shared.session anchor or 'HH:MM'. Raises ValueError otherwise."""
    raw = ((load_yaml(config_path or CONFIG_PATH) or {}).get("tracker") or {}).get("midday_check") or {}
    value = raw.get("at")
    ok = isinstance(value, str) and (shared.session.is_anchor(value) or _hhmm(value))
    if not ok:
        raise ValueError(f"config/tracker.yaml tracker.midday_check.at must be a session anchor or HH:MM, got {value!r}")
    return value


def _hhmm(text: str) -> bool:
    try:
        datetime.strptime(text.strip(), "%H:%M")
        return True
    except ValueError:
        return False


def moment_of(day: date, at: str, schedule) -> datetime | None:
    """The midday time of ``day`` (IST), or None when ``day`` is not a verified trading day."""
    if schedule.is_trading_day(day) is not True:
        return None
    t = shared.session.resolve_time(at, day, schedule)
    return datetime.combine(day, t, IST) if t is not None else None


def phase(now: datetime, day: date, at: str, schedule) -> tuple[str, str | None]:
    """(state, why): MIDDAY (in session from the check-in time), POST (after the close), BEFORE_MIDDAY, or NOT_A_SESSION
    (not a verified trading day: said, never guessed). Time comes from shared.session only."""
    if schedule.is_trading_day(day) is not True:
        return "NOT_A_SESSION", "not a verified trading day"
    close = schedule.close_time(day, "FO")
    mid = moment_of(day, at, schedule)
    if close is None or mid is None:
        return "NOT_A_SESSION", "the session's times are not known"
    local = now.astimezone(IST)
    if local.date() < day:
        return "BEFORE_MIDDAY", "the session has not started"
    if local.date() > day or local >= datetime.combine(day, close, IST):
        return "POST", None
    return ("MIDDAY", None) if local >= mid else ("BEFORE_MIDDAY", f"the check-in comes at {mid:%H:%M}")


# ── one closed trade against its plan ─────────────────────────────────────────────────────────────────────────────────
def trade_check(item: dict, shown: dict | None) -> dict[str, Any]:
    """One closed trade of the day: its plan at entry against what he did, and the alerts it showed. ``item``: a closed
    leg of the Tracker's closed-trades read; ``shown``: ``awareness.read`` of it (None: not read)."""
    plan = item.get("levels_at_entry") if isinstance(item.get("levels_at_entry"), dict) else {}
    stop = plan.get("stop") if plan.get("stop") is not None else item.get("stop")
    outcome = awareness.plan_outcome(side=item.get("side"), entry=item.get("entry_price"), exit_price=item.get("exit_price"),
                                     stop=stop, targets=plan.get("targets"))
    has_snap = bool(shown and shown.get("outcome"))
    slip = item.get("exit_slip") if isinstance(item.get("exit_slip"), dict) else None
    return {"id": item.get("id"), "name": item.get("name") or item.get("tradingsymbol"), "side": item.get("side"),
            "net": parse_number(item.get("net_pnl")), "net_reason": item.get("net_pnl_reason"),
            "hold_minutes": parse_number(item.get("hold_minutes")), "r_multiple": outcome["r_multiple"],
            "left": outcome["left"], "words": WORDS[outcome["left"]], "targets_reached": outcome["targets_reached"],
            "alerts_shown": shown["outcome"]["alerts_shown"] if has_snap else None,
            "alerts_sounded": shown["outcome"]["alerts_sounded"] if has_snap else None,
            "slip_past_stop": {"points": slip.get("points"), "rupees": slip.get("rupees")} if slip else None,
            "from_idea": bool(item.get("idea_link"))}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def post_market(session: str, items: list[dict], shown_by_id: dict[str, dict | None], history: list[dict] | None = None,
                cfg: dict | None = None) -> dict[str, Any]:
    """The post-market review of one account's closed trades of ``session`` (pure: every input is passed in)."""
    rows = [trade_check(i, shown_by_id.get(str(i.get("id")))) for i in items]
    planned = [r for r in rows if r["left"] != "unknown"]
    counts = {"trades": len(rows), "with_plan": len(planned), "no_plan": len(rows) - len(planned),
              "at_target": sum(1 for r in planned if r["left"] == "at_target"),
              "between": sum(1 for r in planned if r["left"] == "between"),
              "past_stop": sum(1 for r in planned if r["left"] == "past_stop")}
    nets = [r["net"] for r in rows]
    known = [n for n in nets if n is not None]
    net = round(sum(known), 2) if rows and len(known) == len(nets) else (0.0 if not rows else None)
    with_alerts = [r for r in rows if r["alerts_shown"] is not None]
    out: dict[str, Any] = {"session": session, "kind": "POST", "label": LABEL, "advice": "none: facts only", "trades": rows,
                           "counts": counts, "net": net,
                           "net_reason": None if net is not None else f"{len(nets) - len(known)} of {len(nets)} trades have no net yet",
                           "alerts": {"trades_recorded": len(with_alerts),
                                      "shown": sum(r["alerts_shown"] for r in with_alerts),
                                      "sounded": sum(r["alerts_sounded"] for r in with_alerts)} if with_alerts else None,
                           "unavailable": [{"part": "alerts_taken_vs_skipped",
                                            "reason": "which alerts you took or skipped is on the Ideas page"}]}
    inside = counts["at_target"] + counts["between"]
    out["score"] = ({"inside_plan": inside, "of": counts["with_plan"],
                     "text": f"{inside} of {_plural(counts['with_plan'], 'trade', 'trades')} with a plan stayed inside "
                             "its stop"} if counts["with_plan"] else None)
    lines: list[dict] = []
    if not rows:
        lines.append({"rank": "info", "text": "No trade of yours closed this session."})
    else:
        if out["score"]:
            parts = [f"{counts['at_target']} reached a first target", f"{counts['between']} left before its stop or first target",
                     f"{counts['past_stop']} left past its stop"]
            lines.append({"rank": "watch" if counts["past_stop"] else "info",
                          "text": f"{out['score']['text']}: " + ", ".join(parts) + "."})
        if counts["no_plan"]:
            lines.append({"rank": "info", "text": f"{_plural(counts['no_plan'], 'trade', 'trades')} had no plan recorded to compare with."})
        lines.append({"rank": "info", "text": ("Net after charges " + rupees(net, signed=True) + ".") if net is not None
                      else f"Net after charges not known: {out['net_reason']}."})
        if out["alerts"]:
            lines.append({"rank": "info", "text": f"Your trades showed {out['alerts']['shown']} alerts, "
                                                  f"{out['alerts']['sounded']} of them sounded "
                                                  f"({_plural(out['alerts']['trades_recorded'], 'trade', 'trades')} opened since this record began)."})
        slips = [r for r in rows if r["slip_past_stop"] and r["slip_past_stop"].get("rupees")]
        if slips:
            total = round(sum(r["slip_past_stop"]["rupees"] for r in slips), 2)
            lines.append({"rank": "watch", "text": f"{_plural(len(slips), 'exit', 'exits')} went past the stop after the stop alert, "
                                                   f"{rupees(-abs(total))} beyond the stop in all."})
        notice = _behaviour(rows, history or [], cfg)
        if notice:
            lines.append({"rank": "info", "text": notice["text"]})
    out["lines"] = lines
    return out


def _behaviour(rows: list[dict], history: list[dict], cfg: dict | None) -> dict | None:
    """One behaviour line from your own record: the day's quickest exit (behaviour_notices.after_exit)."""
    held = [r for r in rows if r["hold_minutes"] is not None]
    if not held or cfg is None:
        return None
    quickest = min(held, key=lambda r: r["hold_minutes"])
    return behaviour_notices.after_exit({"hold_minutes": quickest["hold_minutes"]}, history, cfg)


# ── midday ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def midday(session: str, now: datetime, at: str, open_legs: list[dict], closed_today: list[dict], events: list[dict],
           history: list[dict] | None = None, cfg: dict | None = None) -> dict[str, Any]:
    """The midday check-in of one account (pure). ``open_legs``: its stored open legs; ``closed_today``: its closed legs
    of the session; ``events``: its stored events of the session so far {type, at, sounded}."""
    unreal = [parse_number(p.get("unrealised")) for p in open_legs]
    open_net = round(sum(unreal), 2) if open_legs and all(u is not None for u in unreal) else (0.0 if not open_legs else None)
    booked = [parse_number(i.get("net_pnl")) for i in closed_today]
    booked_net = round(sum(booked), 2) if closed_today and all(b is not None for b in booked) else (
        0.0 if not closed_today else None)
    changed = {}
    for e in events:
        if e["type"] in EVENT_WORDS or str(e["type"]).startswith("TARGET_"):
            key = "targets hit" if str(e["type"]).startswith("TARGET_") else EVENT_WORDS[e["type"]]
            changed[key] = changed.get(key, 0) + 1
    sounded = sum(1 for e in events if e.get("sounded"))
    rows = [{"name": p.get("display_name") or p.get("tradingsymbol"), "side": p.get("side"),
             "unrealised": parse_number(p.get("unrealised")),
             "stop": parse_number(((p.get("levels") or {}).get("stop")) if p.get("current_stop") is None else p.get("current_stop")),
             "state_line": None} for p in open_legs]
    quick = [{"hold_minutes": parse_number(i.get("hold_minutes")), "net": parse_number(i.get("net_pnl"))} for i in closed_today]
    notice = (_behaviour([{"hold_minutes": q["hold_minutes"]} for q in quick if q["hold_minutes"] is not None], history or [], cfg)
              if quick else None)
    lines = [{"rank": "info", "text": (f"{_plural(len(open_legs), 'open leg', 'open legs')}, "
                                        + (f"{rupees(open_net, signed=True)} open" if open_net is not None else "open result not known")
                                        + f"; {_plural(len(closed_today), 'trade', 'trades')} closed"
                                        + (f", {rupees(booked_net, signed=True)} booked after charges." if booked_net is not None
                                           else ", booked result not known."))}]
    if changed or sounded:
        lines.append({"rank": "info", "text": "Since the open: " + ", ".join(f"{n} {k}" for k, n in sorted(changed.items()))
                      + (f"; {_plural(sounded, 'alert', 'alerts')} sounded." if sounded else ".")})
    if notice:
        lines.append({"rank": "info", "text": notice["text"]})
    return {"session": session, "kind": "MIDDAY", "label": LABEL, "advice": "none: facts only",
            "as_of": now.astimezone(timezone.utc).isoformat(), "at": at,
            "open": {"legs": len(open_legs), "unrealised": open_net, "rows": rows},
            "booked": {"trades": len(closed_today), "net": booked_net},
            "since_open": changed, "alerts_sounded": sounded, "lines": lines,
            "unavailable": [{"part": "room_left", "reason": "Home shows it"},
                            {"part": "market_change", "reason": "what changed in the market is on the Ideas page"}]}


# ── the read ──────────────────────────────────────────────────────────────────────────────────────────────────────────
class DayScore:
    """The read behind ROUTE and the Tracker's after-close store. ``tracker`` is the PersonalTracker (its closed-trades
    read, stored open legs, events and awareness snapshots; read only here, apart from ``day_scores``)."""

    def __init__(self, tracker, clock=SYSTEM_CLOCK, schedule=None, config_path: Path | None = None):
        self.tracker, self.clock, self._schedule, self.config_path = tracker, clock, schedule, config_path

    def schedule(self):
        return self._schedule or shared.session.load()

    def _history(self, day: date, ids: tuple[str, ...]) -> list[dict]:
        """Your closed trades of the last HISTORY_DAYS before ``day`` as {hold_minutes, net} (the behaviour line's record)."""
        body = self.tracker.closed_trades(day - timedelta(days=HISTORY_DAYS), day - timedelta(days=1))
        return [{"hold_minutes": parse_number(i.get("hold_minutes")), "net": parse_number(i.get("net_pnl"))}
                for i in body["items"] if kite_session.item_account(i) in ids]

    def _events_today(self, day: date, position_ids: set[str]) -> list[dict]:
        start = datetime.combine(day, datetime.min.time(), IST).astimezone(timezone.utc).isoformat()
        with self.tracker.repo.connect() as conn:
            rows = packed_tuples(conn, "SELECT type, at, position_id, payload FROM personal_events WHERE at >= ? ORDER BY at",
                                 (start,))   # T-4303: one SQLite step, not a turn per event
        out = []
        for type_, at, pid, payload in rows:
            if pid in position_ids:
                alert = (json.loads(payload).get("alert") or {})
                out.append({"type": type_, "at": at, "sounded": bool(alert.get("sounds"))})
        return out

    def build(self, ids: tuple[str, ...], day: date | None = None, now: datetime | None = None) -> dict[str, Any]:
        """One read: the session's phase, and the midday check-in or the post-market review it allows. One block per
        account (A, B, Both), never one mixed total."""
        now = now or self.clock.now()
        day = day or now.astimezone(IST).date()
        sched, at = self.schedule(), midday_at(self.config_path)
        state, why = phase(now, day, at, sched)
        cfg = behaviour_notices.load_config()
        out: dict[str, Any] = {"session": day.isoformat(), "state": state, "state_reason": why, "label": LABEL,
                               "as_of": now.astimezone(timezone.utc).isoformat(), "accounts": []}
        if state in ("NOT_A_SESSION", "BEFORE_MIDDAY"):
            return out
        closed = self.tracker.closed_trades(day, day)["items"]
        # the record behind the behaviour line is read only when a trade of the day was held shorter than its limit
        limit = (cfg or {}).get("short_hold_minutes")
        quick = limit is not None and any((parse_number(i.get("hold_minutes")) or limit) < limit for i in closed)
        history = self._history(day, ids) if quick else []
        for account in ids:
            mine = [i for i in closed if kite_session.item_account(i) == account]
            block: dict[str, Any] = {"account": account_meta(account)}
            if state == "MIDDAY":
                legs = [p for p in self.tracker._stored_open().values()
                        if kite_session.account_of_key(p.get("position_key") or "") == account]
                pids = {str(p["id"]) for p in legs} | {str(i["id"]) for i in mine}
                block["midday"] = midday(day.isoformat(), now, at, legs, mine, self._events_today(day, pids), history, cfg)
            else:
                shown = {}
                with self.tracker.repo.connect() as conn:
                    for item in mine:
                        shown[str(item["id"])] = awareness.read(conn, str(item["id"]))
                block["post_market"] = post_market(day.isoformat(), mine, shown, history, cfg)
            out["accounts"].append(block)
        return out

    def store_post_market(self, now: datetime) -> int:
        """After the close: the session's post-market review of every account that traded, stored (the latest build wins).
        Returns the rows written. Called by the Tracker's worker each pass; a pass before the close writes nothing."""
        day = now.astimezone(IST).date()
        state, _ = phase(now, day, midday_at(self.config_path), self.schedule())
        if state != "POST":
            return 0
        built = self.build(account_scope("both"), day, now)
        written = 0
        with self.tracker.repo.connect() as conn:
            for block in built["accounts"]:
                post = block.get("post_market")
                if post and post["counts"]["trades"]:
                    body = json.dumps(post, sort_keys=True, default=str)
                    row = conn.execute("SELECT payload FROM day_scores WHERE session=? AND account_id=? AND kind='POST'",
                                       (day.isoformat(), block["account"]["id"])).fetchone()
                    if row is None or row[0] != body:
                        conn.execute("INSERT OR REPLACE INTO day_scores (session, account_id, kind, built_at, payload) "
                                     "VALUES (?,?,?,?,?)", (day.isoformat(), block["account"]["id"], "POST",
                                                            now.isoformat(), body))
                        written += 1
        return written

    def stored(self, day: date, account: str) -> dict | None:
        with self.tracker.repo.connect() as conn:
            row = conn.execute("SELECT built_at, payload FROM day_scores WHERE session=? AND account_id=? AND kind='POST'",
                               (day.isoformat(), account)).fetchone()
        return {"built_at": row[0], **json.loads(row[1])} if row else None

    def read(self, ids: tuple[str, ...], day: date | None = None, now: datetime | None = None) -> dict[str, Any]:
        """Use the worker's stored deterministic post-market review when it is available.

        A live build still supplies midday and the first post-close answer before the worker has
        recorded it. Later page reads avoid rebuilding each closed trade and its awareness view.
        """
        now = now or self.clock.now()
        day = day or now.astimezone(IST).date()
        state, why = phase(now, day, midday_at(self.config_path), self.schedule())
        if state != "POST":
            return self.build(ids, day, now)
        kept = {account: self.stored(day, account) for account in ids}
        # Before the worker writes the first copy for this session, the route still builds from
        # the source trades. Once any account has a kept row, accounts without one had no trades.
        if not any(kept.values()):
            return self.build(ids, day, now)
        blocks = []
        for account in ids:
            held = kept[account]
            post = ({key: value for key, value in held.items() if key != "built_at"}
                    if held is not None else post_market(day.isoformat(), [], {}))
            blocks.append({"account": account_meta(account), "post_market": post})
        return {"session": day.isoformat(), "state": state, "state_reason": why, "label": LABEL,
                "as_of": now.astimezone(timezone.utc).isoformat(), "accounts": blocks}


def day_score_router(engine: DayScore) -> APIRouter:
    """GET ROUTE: your day, scored (owner-only prefix). Read only. ``date`` (an IST session day, default today) and
    ``account`` a | b | both, as the other Trades reads take them."""
    router = APIRouter()

    @router.get(ROUTE)
    async def day_score(date_: str | None = Query(default=None, alias="date", pattern=r"^\d{4}-\d{2}-\d{2}$"),
                        account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict[str, Any]:
        try:
            ids = account_scope(account)
            day = date.fromisoformat(date_) if date_ else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return await asyncio.to_thread(engine.read, ids, day)

    return router
