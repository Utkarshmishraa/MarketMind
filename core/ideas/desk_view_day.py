"""T-3293 (owner 10 Nov 2026, reported twice): the Desk view of ANOTHER day, in the shape of the live Desk view
(ideas/desk_view.py: rows with a band, label, numbers, one status word and one short line; parts; a KPI line), so the
Desk page draws it with the same list:

* ``replay_body``: a finished Backtest > Test a day run (``/orchestrator?testRun=<id>``): its report
  (backtest.sandbox.report: the options alert lane's per-trigger table with the checks and the regime each trigger
  was judged in, the levels never crossed, the replayed ideas and the run's timing). Labelled
  "Replay of <day> · SIMULATED": a replay is never a live recommendation;
* ``review_body``: one past or current session's ideas and alerts (``/orchestrator?review=<day>|today|alerts``), from
  the end-of-day read of that session (ideas/ideas/quiet_log.day_story: what fired, what it did on paper, what held it).

Built on demand by ideas/desk_view_router.py and kept there (a finished run never changes); the live Desk view is not
touched. Pure: no I/O, no clock. Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from typing import Any

from ideas.desk_view import ACT, INFO, WATCH, plain, price
from ideas.ideas.series import IST
from shared.contracts.numeric import finite_number as _num

SIMULATED = "SIMULATED"
LIVE_HREF = "/orchestrator"
# the lane table's status -> (status word, band) (backtest.sandbox.lane_check judge_trigger)
LANE_STATUS = {"REACHED": ("Alerted", ACT), "JUDGED_ON_BARS": ("Judged on bars", INFO), "REFUSED": ("Refused", INFO),
               "NO_TAPE": ("No quote", INFO), "MISSED": ("Missed", WATCH), "NOT_ON_DESK": ("Not on the Desk", WATCH),
               "SEEN_LATE": ("Seen late", WATCH), "SEEN_LATE_RUN_START": ("Before the run", INFO),
               "NO_CONTRACT": ("No contract", INFO), "NO_LEVELS": ("No levels", INFO), "SAME_SIDE": ("Same side", INFO)}


def _hm(value: Any) -> str | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(IST).strftime("%H:%M")
    except (TypeError, ValueError):
        return None


def _numbers(*pairs) -> list[dict]:
    return [{"name": n, "value": str(v)} for n, v in pairs if v not in (None, "")]


def _seconds(value: Any) -> str | None:
    v = _num(value)
    return None if v is None else f"{v:,.1f} s"


def _side_words(side: Any) -> str:
    return "above" if str(side or "").upper() == "CE" else "below"


def lane_row(t: dict, i: int) -> dict:
    """One expected trigger of the options alert lane and what the lane did with it."""
    status, band = LANE_STATUS.get(str(t.get("status")), (plain(str(t.get("status") or "unknown")).capitalize(), INFO))
    root, side = t.get("root") or t.get("symbol") or "Index", str(t.get("side") or "")
    why = t.get("why") or t.get("words") or (f"refused by the {plain(t['failed_check'])} check" if t.get("failed_check") else None)
    return {"key": f"lane:{i}", "band": band, "group": "lane", "kind": "replay",
            "label": plain(f"{root} {side} {plain(t.get('family') or '')}".strip()), "status": status,
            "numbers": _numbers(("Level", price(t.get("level"))), ("Candle", _hm(t.get("bar_close_at"))),
                                ("Contract", plain(t.get("contract") or "")), ("Delay", _seconds(t.get("delay_s")))),
            "why": plain(why, 160) or None, "at": t.get("bar_close_at")}


def watch_row(t: dict, i: int) -> dict:
    """A level of the day's watch list the price never crossed (no candle closed past it)."""
    root, side = t.get("root") or t.get("symbol") or "Index", str(t.get("side") or "")
    return {"key": f"watch:{i}", "band": WATCH, "group": "level", "kind": "replay",
            "label": plain(f"{root} {side} {_side_words(side)} {price(t.get('level')) or ''}".strip()),
            "status": "Not crossed", "numbers": _numbers(("Level", price(t.get("level")))),
            "why": "No candle closed past this level in the replayed session.", "at": None}


def idea_row(idea: dict, entered: bool) -> dict:
    """A replayed idea: entered (it alerted) or watched only."""
    facts = idea.get("facts") or {}
    targets = facts.get("targets") or []
    paper = idea.get("paper") or {}
    rupees = _num(paper.get("net_rupees_1_lot"))
    return {"key": f"idea:{idea.get('idea_id')}", "band": ACT if entered else WATCH, "group": "idea", "kind": "replay",
            "label": plain(f"{idea.get('side') or ''} {idea.get('tradingsymbol') or idea.get('symbol') or 'Idea'}".strip()),
            "status": "Alert" if entered else "Not entered",
            "numbers": _numbers(("Entry", price(facts.get("entry"))), ("Stop", price(facts.get("stop"))),
                                ("T1", price(targets[0]) if targets else None), ("Seen", _hm(idea.get("entry_seen") or idea.get("first_seen"))),
                                ("Paper", f"{rupees:+,.0f} (1 lot)" if rupees is not None else None),
                                ("Outcome", plain(idea.get("outcome") or ""))),
            "why": plain(" · ".join(x for x in (plain(idea.get("family") or ""), plain(facts.get("regime") or ""),
                                               plain(idea.get("held_reason") or "")) if x), 160) or None,
            "at": idea.get("entry_seen") or idea.get("first_seen")}


def regime_rows(lane: list[dict]) -> list[dict]:
    """NIFTY's regime and the rule the lane judged each trigger by (the lane's decisions whose facts name a regime, the
    T-3291 router): one row per regime with its first and last candle, how many decisions and how many it refused."""
    seen: dict[str, dict] = {}
    for r in lane:
        q = r.get("quote") if isinstance(r.get("quote"), dict) else {}
        regime = q.get("regime")
        if not regime:
            continue
        row = seen.setdefault(str(regime), {"first": r.get("bar_close_at"), "last": r.get("bar_close_at"), "n": 0,
                                            "refused": 0, "rule": q.get("rule")})
        row["last"], row["n"] = r.get("bar_close_at"), row["n"] + 1
        row["refused"] += (r.get("failed_check") or (r.get("check") or {}).get("failed_check")) == "regime"
    return [{"key": f"regime:{name}", "band": INFO, "group": "regime", "kind": "replay", "label": plain(f"NIFTY {name}"),
             "status": "Regime", "numbers": _numbers(("From", _hm(v["first"])), ("To", _hm(v["last"])),
                                                     ("Decisions", v["n"]), ("Refused", v["refused"])),
             "why": plain(f"Rule: {v['rule']}") if v.get("rule") else None, "at": v["first"]} for name, v in seen.items()]


def timings(report: dict) -> list[dict]:
    """The run's timings: wall time, the simulated span and the lane's delay from candle close to alert."""
    t = ((report.get("run") or {}).get("timing") or {})
    lane = report.get("option_lane") or {}
    d = lane.get("delay_s") or {}
    out = [("Run took", _seconds(t.get("wall_seconds"))), ("Delay p50", _seconds(d.get("p50"))),
           ("Delay p95", _seconds(d.get("p95"))), ("Delay max", _seconds(d.get("max")))]
    return [{"key": k.lower().replace(" ", "_"), "label": k, "value": v} for k, v in out if v]


def _part(rows: list | None, reason: str | None = None) -> dict:
    return {"state": "ok"} if reason is None else {"state": "error", "reason": plain(reason, 160)}


def _body(mode: str, session: str, label: str, rows: list[dict], parts: dict, kpis: list[dict], text: str | None,
          extra: dict | None = None) -> dict:
    order = {ACT: 0, WATCH: 1, INFO: 2}
    rows = sorted(rows, key=lambda r: (order[r["band"]], str(r.get("at") or "")))
    core = {"rows": rows, "parts": parts, "kpis": kpis,
            "day": {"text": text, "alert_load": None, "alert_text": None, "as_of": None}}
    version = hashlib.sha1(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return {"view": "desk", "mode": mode, "session": session, "label": label, "live_href": LIVE_HREF, **core,
            "version": version, **(extra or {}), "disclaimer": "Decision support only. Nothing here places an order."}


def replay_body(run_id: str, report: dict | None, lane: list[dict] | None, error: str | None = None) -> dict:
    """The Desk view of a finished Test a day run (labelled SIMULATED)."""
    report = report or {}
    session = str(report.get("session") or "")
    label = f"Replay of {session or 'this run'} · {SIMULATED}"
    if error:
        return _body("replay", session, label, [], {"replay": _part(None, error)}, [], None, {"run_id": run_id, "simulated": True})
    block = report.get("option_lane") or {}
    sim = report.get("sim") or {}
    rows = [lane_row(t, i) for i, t in enumerate(block.get("rows") or []) if isinstance(t, dict)]
    rows += [watch_row(t, i) for i, t in enumerate(block.get("not_crossed") or []) if isinstance(t, dict)]
    rows += [idea_row(i, True) for i in sim.get("alerts") or [] if isinstance(i, dict)]
    rows += [idea_row(i, False) for i in sim.get("watch_only") or [] if isinstance(i, dict)]
    rows += regime_rows(lane or [])
    parts = {"replay": _part(rows)}
    if block.get("state") not in (None, "RAN"):
        parts["lane"] = _part(None, "; ".join(block.get("fail_reasons") or []) or str(block.get("state")))
    lane_counts = Counter(r["status"] for r in rows if r["group"] == "lane")
    kpis = [{"key": "alerted", "label": "Lane alerts", "value": str(lane_counts.get("Alerted", 0))},
            {"key": "refused", "label": "Refused", "value": str(lane_counts.get("Refused", 0))},
            {"key": "missed", "label": "Missed", "value": str(lane_counts.get("Missed", 0) + lane_counts.get("Not on the Desk", 0))},
            {"key": "ideas", "label": "Ideas alerted", "value": str(len(sim.get("alerts") or []))},
            *timings(report)]
    verdict = block.get("result")
    text = (f"Lane check {verdict}" + (f": {'; '.join(block.get('fail_reasons') or [])}" if block.get("fail_reasons") else "")
            if verdict else None)
    return _body("replay", session, label, rows, parts, kpis, plain(text, 240) or None,
                 {"run_id": run_id, "simulated": True, "watchlist": plain(block.get("watchlist") or "") or None})


def review_row(idea: dict) -> dict:
    """One idea of the session: its alerts, its paper result and what held it."""
    fired = [f for f in idea.get("fired") or [] if isinstance(f, dict)]
    held = idea.get("held") or {}
    paper = idea.get("paper") or {}
    rupees = _num(paper.get("net_rupees_1_lot"))
    band, status = ((ACT, "Alerted") if fired else (WATCH, "Ready") if held.get("ready") else (INFO, "Not ready"))
    why = " · ".join(x for x in (plain(fired[-1].get("title") or "") if fired else "",
                                 plain(held.get("words") or ""), plain(held.get("reason") or "", 100)) if x)
    return {"key": f"review:{idea.get('idea_id')}", "band": band, "group": "idea", "kind": "review",
            "label": plain(idea.get("contract") or idea.get("symbol") or "Idea"), "status": status,
            "numbers": _numbers(("Alerts", len(fired) or None), ("First", _hm(fired[0].get("at")) if fired else None),
                                ("Paper", f"{rupees:+,.0f} (1 lot)" if rupees is not None else plain(paper.get("status") or "") or None)),
            "why": plain(why, 160) or None, "at": fired[0].get("at") if fired else held.get("since")}


def review_body(session: str, story: dict | None, error: str | None = None) -> dict:
    """The Desk view of one session's ideas and alerts (the end-of-day read of that session)."""
    label = f"Session of {session} · review"
    if error or story is None:
        return _body("review", session, label, [], {"review": _part(None, error or "the session was not read")}, [], None)
    rows = [review_row(i) for i in story.get("ideas") or [] if isinstance(i, dict)]
    alerts = sum(len(i.get("fired") or []) for i in story.get("ideas") or [] if isinstance(i, dict))
    kpis = [{"key": "ideas", "label": "Ideas", "value": str(len(rows))},
            {"key": "alerted", "label": "Alerted", "value": str(sum(1 for r in rows if r["status"] == "Alerted"))},
            {"key": "alerts", "label": "Alerts", "value": str(alerts)}]
    text = None if rows else "No idea alerted or was judged on this session."
    return _body("review", session, label, rows, {"review": _part(rows)}, kpis, text)
