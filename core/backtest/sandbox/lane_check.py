"""The options alert lane's replay check (owner 8 Nov 2026): EXPECTED triggers (lane_expected, from the recorded tape)
against what the lane did in the run (lane.jsonl) and what reached the Desk (the run's sandbox database), one block per
day, with the design's pass rule:

  each expected trigger is judged at the lane's FIRST decision of it: REACHED (a Desk row and a fired alert; delay =
  that decision's time minus the candle close, p95 within ``option_lane.target_delay_s``, max within ``hard_delay_s``),
  REFUSED by one of the four checks with its quote on record, or NO TAPE: the day's quote tape (only what the old lanes
  asked for) held no usable quote of the lane's contract at that instant, neither a pass nor a fail (its price from the
  bars fetched after the session is shown when there is one). Nothing expected may be missed; no alert outside the
  session window and none the tape does not show; a special session (Muhurat) with a priced trigger gives at least one
  alert. The old option lanes' alerts are shown for information only.

    python -m backtest.sandbox.lane_check --days 2026-11-06,2026-11-08 --data-dir D --orchestrator-db DB --out DIR

runs each day's replay (run_day, the lane only; two days at once) and prints the per-day table; ``block(run_dir)`` is the
report's option_lane block. SIMULATED; no Kite, no network in the replays, no order.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest.sandbox.words import hm as _hm
from ideas.ideas.option_lane.check import BARS_ESTIMATED
from shared.session import IST

CHECK_FILE = "lane_check.json"
FINAL = ("ALERTED", "REFUSED", "NO_CONTRACT", "NO_LEVELS", "MISSED", "SAME_SIDE")
SAME_SIDE = "SAME_SIDE"   # T-3286: a My strategy signal on a stock and side already alerted that session joins that alert
SAME_SIDE_CHECK = "same_side"   # its failed_check in the lane log (stored REFUSED)
SEEN_LATE = "SEEN_LATE"   # the lane first saw the trigger too long after its candle (its own MISSED decision)
JUDGED_ON_BARS = "JUDGED_ON_BARS"   # the tape had no quote: bar-priced, every check run on estimated liquidity (F-1)
CHECK_WORDS = {"price": "price", "spread": "spread", "oi": "open interest", "time": "time left"}
DELAY_NOTE = ("each trigger is judged at the lane's first decision of it; delay = that decision's time minus the candle "
              "close, on the replay clock (the live settle wait); the lane's own work seconds in the replay are shown "
              "apart (they include reading the recorded files, not a live figure). NO TAPE: the day's quote tape held "
              "no usable quote of the lane's contract at that instant (it holds only what the old lanes asked for): "
              "neither a pass nor a fail; its price from the bars fetched after the session is shown when there is one")


def _iso(value) -> str | None:
    if value is None:
        return None
    at = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return at.astimezone(IST).isoformat()


def _key(row: dict) -> tuple:
    return row["source"], row["root"], row["side"], row["family"], _iso(row["bar_close_at"])


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))], 1)


def p50(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[(len(ordered) - 1) // 2], 1)


def desk_rows(db: Path) -> tuple[dict, set]:
    """{event_id: inbox status} of the run's option rows, and the event ids the alert service fired."""
    from backtest.sandbox.run_day import _repository
    with _repository(db).connect() as conn:
        inbox = {r["event_id"]: r["status"] for r in conn.execute(
            "SELECT event_id, status FROM notification_inbox WHERE category='OPTION_IDEA'")}
        fired = {r["producer_ref"] for r in conn.execute(
            "SELECT producer_ref FROM alert_events WHERE action='FIRED' AND producer_ref IS NOT NULL")}
    return inbox, fired


def judge_trigger(expected: dict, rows: list[dict], inbox: dict, fired: set, max_age_s: float) -> dict:
    """One expected trigger, judged at the lane's FIRST decision of it (rows oldest first); what came later is shown."""
    out = {**expected, "bar_close_at": _iso(expected["bar_close_at"]), "attempts": len(rows)}
    first, last = rows[0], rows[-1]
    quote, check = first.get("quote") or {}, first.get("check") or {}
    out.update(contract=first.get("contract"), quote=quote, words=check.get("words"), fired_at=first.get("fired_at"),
               delay_s=float(first["delay_s"]), work_s=first.get("work_s"), tape=first.get("tape"))
    if last is not first:
        out["later"] = f"{last['state']} at {_hm(last.get('fired_at'))}: {(last.get('check') or {}).get('words')}"
    state, failed = first["state"], check.get("failed_check")
    age = quote.get("quote_age_s")
    on_bars = first.get("tape") == "BARS"
    if state == SAME_SIDE or failed == SAME_SIDE_CHECK:   # joined the session's first My strategy alert: decided, no new alert
        out.update(status=SAME_SIDE, why=check.get("words"))
        return out
    if on_bars and state != "ALERTED":   # bar-priced, checks estimated (lane_pass.BarEstimates): counted apart
        out.update(status=JUDGED_ON_BARS, outcome=f"refused: {CHECK_WORDS.get(failed, failed)}" if failed else state,
                   failed_check=failed)
        return out
    if state == "MISSED":   # the lane's late sighting: logged once, no quote, no alert
        out.update(status=SEEN_LATE, why=check.get("words"))
        return out
    if state == "ALERTED":
        on_desk = first.get("event_id") in inbox and inbox[first["event_id"]] != "ALERT_ONLY"
        sent = first.get("event_id") in fired
        out["status"] = (JUDGED_ON_BARS if on_bars else "REACHED") if on_desk and sent else "NOT_ON_DESK"
        if on_bars:
            out["outcome"] = "reached"
        if out["status"] != "REACHED":
            out["why"] = " and ".join(w for w, bad in (("no Ideas row", not on_desk), ("no alert fired", not sent)) if bad)
    elif state == "RETRY" and failed == "price" and (first.get("tape") == "NO_TAPE"
                                                      or (age is not None and age > max_age_s)):
        # the day's tape holds only the contracts the old lanes asked for: no quote of this one at that instant
        out.update(status="NO_TAPE", why="no recorded quote at that instant" if first.get("tape") == "NO_TAPE" else
                   f"the newest recorded quote was {age:g} s old")
    elif state in ("REFUSED", "RETRY"):   # refused by one of the four checks, its quote on record
        out.update(status="REFUSED", failed_check=failed)
    elif state in ("NO_CONTRACT", "NO_LEVELS"):   # recorded and shown in Ideas ("Not alerted: ..."), never silent
        out.update(status=state, why=check.get("words"))
    else:
        out.update(status="MISSED", why=check.get("words"))
    return out


def after_session_price(data_dir: Path, contract: str | None, at: str) -> dict | None:
    """A NO_TAPE contract's price from the 1-minute bars fetched after the session (universe/options_minute): the first
    minute from the candle close on. No spread, no open interest (a bar has neither)."""
    from backtest.sandbox.ports import AFTER_SESSION_FOLDER, file_name
    from ideas.candles import parse_zerodha_candles
    if not contract:
        return None
    path = Path(data_dir) / AFTER_SESSION_FOLDER / f"{file_name(contract)}.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    except (OSError, ValueError, AttributeError):
        return None
    since = datetime.fromisoformat(at)
    far = datetime.max.replace(tzinfo=IST)
    bar = next((c for c in parse_zerodha_candles(rows, "1m", 1, now=far) if c.open_time >= since), None)
    if bar is None:
        return None
    return {"price": float(bar.close), "minute": bar.open_time.astimezone(IST).isoformat(),
            "label": "fetched after the session; no recorded spread or open interest"}

def chains(lane: list[dict]) -> dict[tuple, list[dict]]:
    """The lane's decisions grouped per trigger (its ``trigger_id`` in the run's lane log), keyed by the trigger's FIRST
    candle: a My strategy trigger whose price read is retried is carried by the lane on the newer candle when its setup
    signals again, and stays one trigger."""
    out: dict[tuple, list[dict]] = {}
    first: dict[str, tuple] = {}
    for row in lane:
        key = _key({**row, "root": row["symbol"]})
        tid = row.get("trigger_id")
        if tid is not None:
            key = first.setdefault(tid, key)
        out.setdefault(key, []).append(row)
    return out


def trigger_ids(db: Path, session: date, lane: list[dict]) -> None:
    """Put each decision's trigger id (the run's option_lane_log) on its lane.jsonl row."""
    from backtest.sandbox.run_day import _repository
    with _repository(db).connect() as conn:
        logged = {(r["family"], r["symbol"], r["side"], r["state"], _iso(r["bar_close_at"]), _iso(r["fired_at"])):
                  r["trigger_id"] for r in conn.execute(
                      "SELECT trigger_id, family, symbol, side, state, bar_close_at, fired_at FROM option_lane_log"
                      " WHERE session=?", (session.isoformat(),))}
    for row in lane:
        row["trigger_id"] = logged.get((row["family"], row["symbol"], row["side"], row["state"],
                                        _iso(row["bar_close_at"]), _iso(row["fired_at"])))

def compare(expected: list[dict], lane: list[dict], inbox: dict, fired: set, win, run_end: datetime,
            max_age_s: float, run_start: datetime | None = None) -> dict:
    """The per-trigger table, the lane's decisions nobody expected and the counts."""
    by_key = chains(lane)
    table, matched = [], set()
    for e in expected:
        if e.get("bar_close_at") is None:
            continue
        if datetime.fromisoformat(_iso(e["bar_close_at"])) + timedelta(minutes=1) > run_end:
            continue   # a partial run judges only the candles it had a close after
        key = _key(e)
        if key in matched or any(_key(t) == key for t in table):
            continue   # two setups of one family on one candle: one trigger
        rows = by_key.get(key)
        if rows is None:
            other = sorted(_hm(k[4]) for k in by_key if k[:4] == key[:4])
            table.append({**e, "bar_close_at": _iso(e["bar_close_at"]), "status": "MISSED", "attempts": 0,
                          "why": f"the lane decided another candle ({', '.join(other)})" if other else
                          "the lane never decided this trigger"})
            continue
        matched.add(key)
        judged = judge_trigger(e, rows, inbox, fired, max_age_s)
        if judged["status"] == SEEN_LATE and run_start is not None and \
                datetime.fromisoformat(judged["bar_close_at"]) < run_start:
            judged["status"] = "SEEN_LATE_RUN_START"   # the replay itself started after the candle: not the lane's
        table.append(judged)
    # owner 16 Nov 2026: a refused index level is tried again on a later candle beyond it (fire.RETRIED_AFTER): a
    # decision on a later candle of an expected index level is that level's retry, not a trigger the tape does not show
    levels = {k[:4] for k in matched if k[0] == "index"}
    extra = [{"source": rows[-1]["source"], "root": rows[-1]["symbol"], "side": rows[-1]["side"],
              "family": rows[-1]["family"], "bar_close_at": rows[-1]["bar_close_at"], "state": rows[-1]["state"],
              "words": (rows[-1].get("check") or {}).get("words"), "retry": key[:4] in levels}
             for key, rows in by_key.items() if key not in matched]
    alerted = [r for r in lane if r["state"] == "ALERTED"]
    outside = [r for r in alerted if not (win.first_close <= datetime.fromisoformat(r["bar_close_at"]) <= win.last_close)
               or datetime.fromisoformat(r["fired_at"]) >= win.fo_close]
    return {"table": table, "unexpected": extra, "alerted": alerted, "outside": outside}


def verdict(table: list[dict], unexpected: list[dict], outside: list, lane_errors: int, special: bool,
            target_s: float, hard_s: float) -> dict:
    counts = Counter(t["status"] for t in table)
    delays = [t["delay_s"] for t in table if t["status"] == "REACHED" or t.get("outcome") == "reached"]
    p95_s, worst = p95(delays), (round(max(delays), 1) if delays else None)
    reasons = []
    bad = [t for t in table if t["status"] in ("MISSED", "NOT_ON_DESK")]
    if bad:
        reasons.append(f"{len(bad)} expected trigger(s) neither reached nor refused by a check")
    if counts.get(SEEN_LATE):
        reasons.append(f"{counts[SEEN_LATE]} trigger(s) the lane first saw too long after the candle")
    if p95_s is not None and p95_s > target_s:
        reasons.append(f"delay p95 {p95_s} s over {target_s:g} s")
    if worst is not None and worst > hard_s:
        reasons.append(f"delay max {worst} s over {hard_s:g} s")
    if outside:
        reasons.append(f"{len(outside)} alert(s) outside the session window")
    # a scenario alert (option_lane.scenarios, owner 16 Nov 2026: S1 / S2A / S3 on) has no row in the expected table,
    # which models the list, index and My strategy rows only: it stays listed as unexpected, never a FAIL; so does a
    # T-3704 shock alert (option_lane.shock: any F&O stock, judged by its own rule the table does not model) and an
    # index expansion alert (owner 16 Nov 2026, option_lane.index_expansion: its own intraday rule on each index)
    sent_unexpected = [u for u in unexpected if u["state"] == "ALERTED" and not u.get("retry")
                       and u.get("source") not in ("scenario", "shock", "index_expansion")]
    if sent_unexpected:
        reasons.append(f"{len(sent_unexpected)} alert(s) the tape does not show")
    if lane_errors:
        reasons.append(f"the lane failed on {lane_errors} close(s)")
    if special and any(t["status"] != "NO_TAPE" for t in table) and not counts.get("REACHED") \
            and not any(t.get("outcome") == "reached" for t in table):
        reasons.append("special session: the tape shows a priced trigger but no alert reached Ideas")
    refused = Counter(t.get("failed_check") or "?" for t in table if t["status"] == "REFUSED")
    return {"result": "FAIL" if reasons else "PASS", "fail_reasons": reasons, "expected": len(table),
            "reached": counts.get("REACHED", 0), "refused": dict(sorted(refused.items())),
            "no_tape": counts.get("NO_TAPE", 0), "missed": len(bad), "seen_late": counts.get(SEEN_LATE, 0),
            "no_contract": counts.get("NO_CONTRACT", 0) + counts.get("NO_LEVELS", 0),
            "same_side": counts.get(SAME_SIDE, 0),
            "judged_on_bars": dict(sorted(Counter(t["outcome"] for t in table if t["status"] == JUDGED_ON_BARS).items())),
            "delay_s": {"p50": p50(delays), "p95": p95_s, "max": worst, "n": len(delays),
                        "target": target_s, "hard": hard_s}}


def old_lane_alerts(db: Path, session: date, manifest: dict) -> dict:
    """Information only: the old option lanes' alert rows in the run (none in a lane-only run) and in the live record."""
    from backtest.sandbox.run_day import _repository
    with _repository(db).connect() as conn:
        rows = conn.execute("SELECT payload_json, event_at FROM notification_inbox WHERE category='OPTION_IDEA'"
                            " AND status != 'ALERT_ONLY'").fetchall()
    run = 0
    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except ValueError:
            continue
        if "option_lane" not in payload and str(r["event_at"] or "")[:10] == session.isoformat():
            run += 1
    return {"run": run, "live_record": ((manifest.get("live") or {}).get("inbox") or {}).get("OPTION_IDEA", 0)}


def block(run_dir: Path) -> dict:
    """The option_lane block of one replay run folder (also written to its lane_check.json)."""
    import shared.session
    from backtest.sandbox import lane_expected as lx
    from backtest.sandbox.lane_pass import read_lane
    from backtest.sandbox.ports import RecordedBars, ReplayCatalogue
    from backtest.sandbox.run_day import OVERRIDE_FILE, SANDBOX_DB
    from ideas import tomorrow_watchlist_read as twr
    from shared.contracts.ideas_params import load_params
    from ideas.paper_ledger import PaperLedger, ledger_path
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    session = date.fromisoformat(manifest["session"])
    lane_info = manifest.get("option_lane") or {}
    if not (run_dir / "lane.jsonl").is_file():
        return {"state": "NOT_RUN", "result": "FAIL", "fail_reasons": ["the run holds no lane decisions file"]}
    override = run_dir / OVERRIDE_FILE
    params = load_params(override if override.is_file() else None)
    cfg, delays = lx.lane_settings(params), params["option_lane"]
    win = lx.window(session, cfg["minutes"], cfg["min_minutes_left"])
    if win is None:
        return {"state": "NO_SESSION", "result": "FAIL", "fail_reasons": [f"{session} is not a verified session"]}
    data_dir = Path(manifest["inputs"]["data_dir"])
    recorded = RecordedBars(data_dir, session)
    db = run_dir / SANDBOX_DB
    ledger = ledger_path(db)
    row = twr.read(PaperLedger(ledger), session.isoformat()) if ledger.is_file() else None
    watchlist = "read" if row else ("no list for this session" if ledger.is_file() else "no evening list in the inputs")
    catalogue = ReplayCatalogue(data_dir, session)
    spot = lx.Spots(catalogue.names())
    stored = lx.StoredDays(db)   # the day candles the run's store held at the open (what the live lane read)
    rows, notes = lx.level_rows(recorded, session, row["body"] if row else None, cfg["index_roots"], spot, stored)
    expected = lx.level_triggers(recorded, session, rows, win, cfg["minutes"], spot)
    mine, mine_notes = lx.mine_triggers(recorded, catalogue.nfo(), session, win, params, spot, stored=stored)
    expected += mine
    inbox, fired = desk_rows(db)
    lane = read_lane(run_dir)
    trigger_ids(db, session, lane)
    found = compare(expected, lane, inbox, fired, win, datetime.fromisoformat(manifest["window"]["end"]),
                    float(delays["quote_max_age_s"]), datetime.fromisoformat(manifest["window"]["start"]))
    for row in found["table"]:
        if row["status"] == "NO_TAPE":
            row["after_session"] = after_session_price(data_dir, row.get("contract"), row["bar_close_at"])
    special = shared.session.load().special_session(session) is not None
    out = {"state": "RAN", "label": f"SIMULATED: replay of {session}", "session": session.isoformat(),
           **verdict(found["table"], found["unexpected"], found["outside"], int(lane_info.get("failed_closes") or 0),
                     special, float(delays["target_delay_s"]), float(delays["hard_delay_s"])),
           "special_session": special, "watchlist": watchlist, "notes": notes + mine_notes,
           "not_crossed": [{**e, "bar_close_at": None} for e in expected if e.get("bar_close_at") is None],
           "window": {"open": win.opened.isoformat(), "first_close": win.first_close.isoformat(),
                      "last_close": win.last_close.isoformat(), "fo_close": win.fo_close.isoformat()},
           "alerts_sent": len(found["alerted"]), "outside_window": len(found["outside"]),
           "old_lane_alerts": old_lane_alerts(db, session, manifest), "lane_run": lane_info,
           "rows": found["table"], "unexpected": found["unexpected"], "delay_note": DELAY_NOTE}
    (run_dir / CHECK_FILE).write_text(json.dumps(out, indent=1, sort_keys=True, default=str), encoding="utf-8")
    return out


def _quote_words(q: dict) -> str:
    if q and q.get("judged_on") == "bars" and q.get("ask") is not None:   # a run before F-1 (17 Nov 2026)
        age = f", {q['quote_age_s']:g} s old" if q.get("quote_age_s") is not None else ""
        return f"bar close {q['ask']:g}{age}; spread and open interest not recorded"
    if q and q.get("judged_on") == BARS_ESTIMATED:
        close = (q.get("estimated") or {}).get("bar_close")
        parts = [f"bar close {close:g}" if close is not None else "bar close -"]
        if q.get("half_spread_pct") is not None:
            parts.append(f"est. spread {q['half_spread_pct']:g}%")
        if q.get("oi_lots") is not None:
            parts.append(f"est. OI {q['oi_lots']:g} lots")
        if q.get("quote_age_s") is not None:
            parts.append(f"{q['quote_age_s']:g} s old")
        return ", ".join(parts) + f" ({BARS_ESTIMATED})"
    if not q or q.get("bid") is None:
        return "-"
    parts = [f"bid {q['bid']:g} ask {q['ask']:g}" if q.get("ask") is not None else f"bid {q['bid']:g}"]
    if q.get("half_spread_pct") is not None:
        parts.append(f"spread {q['half_spread_pct']:g}%")
    if q.get("oi_lots") is not None:
        parts.append(f"OI {q['oi_lots']:g} lots")
    if q.get("quote_age_s") is not None:
        parts.append(f"{q['quote_age_s']:g} s old")
    return ", ".join(parts)


def lines(b: dict) -> list[str]:
    """The block as REPORT.md lines."""
    out = ["## Options alert lane (SIMULATED)", ""]
    if b.get("state") != "RAN":
        return out + [f"**FAIL**: {'; '.join(b.get('fail_reasons') or [])}.", ""]
    d, old = b["delay_s"], b["old_lane_alerts"]
    refused = ", ".join(f"{CHECK_WORDS.get(k, k)} {v}" for k, v in b["refused"].items()) or "0"
    out += [f"**{b['result']}**" + (": " + "; ".join(b["fail_reasons"]) if b["fail_reasons"] else ""), "",
            f"Expected {b['expected']} | reached on the recorded quote tape {b['reached']} | refused {refused} | "
            f"{BARS_ESTIMATED} "
            f"{_counts(b['judged_on_bars'])} | no tape {b['no_tape']} | no eligible contract or levels "
            f"{b['no_contract']} | seen late {b['seen_late']} | "
            f"missed by the lane {b['missed']} | delay p50 {d['p50']} s, p95 {d['p95']} s, max {d['max']} s (n {d['n']}; limits "
            f"{d['target']:g} / {d['hard']:g} s) | alerts sent {b['alerts_sent']}, outside the window "
            f"{b['outside_window']} | old option lanes' alerts: run {old['run']}, live record {old['live_record']} "
            f"(information only) | evening list: {b['watchlist']} | priced: "
            f"{b['expected'] - b['no_tape']} of {b['expected']}" + (" | special session" if b["special_session"] else ""),
            "", f"{b['delay_note']}.", "",
            "| source | symbol | side | level | candle close | first decision | delay s | status | check | contract | quote |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in b["rows"]:
        source = r["source"] + (f" {r['family']}" if r["source"] == "my_strategy" else "")
        level = "-" if r.get("level") is None else f"{r['level']:g}"
        delay = "-" if r.get("delay_s") is None else f"{r['delay_s']:g}"
        why = r.get("why") or r.get("words") or "-"
        if r.get("after_session"):
            why += f"; {r['after_session']['price']:g} at {_hm(r['after_session']['minute'])} ({r['after_session']['label']})"
        if r.get("outcome"):
            why = f"{r['outcome']}: {why}"
        if r.get("later"):
            why += f"; later {r['later']}"
        out.append(f"| {source} | {r['root']} | {r['side']} | {level} | {_hm(r['bar_close_at'])} | "
                   f"{_hm(r.get('fired_at'))} | {delay} | {r['status']} | {str(why).replace('|', '/')} | "
                   f"{r.get('contract') or '-'} | {_quote_words(r.get('quote') or {})} |")
    if b["unexpected"]:
        out += ["", "Decided by the lane, not expected from the tape:", ""]
        out += [f"- {u['root']} {u['side']} {u['source']} {_hm(u['bar_close_at'])}: {u['state']} ({u['words']})"
                for u in b["unexpected"]]
    out += ["", f"Notes: {'; '.join(b['notes']) or 'none'}.", ""]
    return out


def _counts(c: dict) -> str:
    return ",".join(f"{k}:{v}" for k, v in c.items()) or "0"


def table(b: dict) -> str:
    """The one-line per-day summary the CLI prints."""
    if b.get("state") != "RAN":
        return f"{b.get('session', '?')} {b.get('result')} {'; '.join(b.get('fail_reasons') or [])}"
    d = b["delay_s"]
    refused = ",".join(f"{k}:{v}" for k, v in b["refused"].items()) or "0"
    return (f"{b['session']} {b['result']:4} expected {b['expected']:3} reached {b['reached']:3} refused {refused:14} "
            f"on_bars {_counts(b['judged_on_bars']):22} no_tape {b['no_tape']:3} no_contract {b['no_contract']:2} seen_late {b['seen_late']:3} missed {b['missed']:3} | delay p50 {d['p50']} p95 {d['p95']} max {d['max']} | "
            f"old lanes run {b['old_lane_alerts']['run']} live {b['old_lane_alerts']['live_record']}"
            + (f" | {'; '.join(b['fail_reasons'])}" if b["fail_reasons"] else ""))


def replay_command(day: str, args, out: Path) -> list[str]:
    cmd = [sys.executable, "-m", "backtest.sandbox.run_day", "--date", day, "--out", str(out), "--lanes", "option_lane",
           "--data-dir", args.data_dir, "--orchestrator-db", args.orchestrator_db,
           "--memory-budget-mb", str(args.memory_budget_mb), "--start", args.start, "--end", args.end]
    if args.watchlist_ledger:
        cmd += ["--watchlist-ledger", args.watchlist_ledger]
    if args.allow_during_freeze:
        cmd.append("--allow-during-freeze")
    for pair in getattr(args, "override", None) or []:   # run_day's candidate overrides (config/ideas.yaml keys)
        cmd += ["--override", pair]
    return cmd


def main(argv=None) -> int:
    from backtest.sandbox.run_day import DEFAULT_END, DEFAULT_START
    parser = argparse.ArgumentParser(description="Replay days through the options alert lane and judge it against the "
                                                 "recorded tape (SIMULATED; no Kite, no orders).")
    parser.add_argument("--days", required=True, help="comma-separated recorded sessions (two at a time), YYYY-MM-DD")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--orchestrator-db", required=True)
    parser.add_argument("--out", required=True, help="a folder for the runs (one sub-folder per day)")
    parser.add_argument("--watchlist-ledger", help="the paper ledger holding the evening lists (default: next to the db)")
    parser.add_argument("--memory-budget-mb", type=float, default=2048)
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--judge-only", action="store_true", help="judge existing runs in --out without replaying")
    parser.add_argument("--allow-during-freeze", action="store_true",
                        help="off-market only: run although the session calendar holds the whole day (a special session)")
    parser.add_argument("--override", action="append", metavar="KEY=VALUE",
                        help="passed to each run_day (repeatable), e.g. option_lane.qualification.min_agree=0")
    args = parser.parse_args(argv)
    days =[d.strip() for d in args.days.split(",") if d.strip()]
    if len(days) > 2:
        raise SystemExit("two days at a time (each replay shares the machine with the live stack)")
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not args.judge_only:
        runs = [subprocess.Popen(replay_command(d, args, out / d)) for d in days]
        codes = [p.wait() for p in runs]
        for d, code in zip(days, codes):
            if code:
                print(f"{d} the replay failed (exit {code}); see {out / d}")
    blocks = []
    for d in days:
        try:
            blocks.append(block(out / d))
        except (OSError, ValueError, KeyError) as exc:
            blocks.append({"session": d, "state": "ERROR", "result": "FAIL",
                           "fail_reasons": [f"could not be judged: {type(exc).__name__}: {exc}"]})
    for b in blocks:
        print(table(b))
        if b.get("state") == "RAN":
            (out / b["session"] / "LANE.md").write_text("\n".join(lines(b)), encoding="utf-8")
    return 0 if all(b.get("result") == "PASS" for b in blocks) else 1


if __name__ == "__main__":
    sys.exit(main())
