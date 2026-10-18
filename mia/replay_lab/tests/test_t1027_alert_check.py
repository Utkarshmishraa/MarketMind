"""T-1027: the replay alert check. A small recorded-style day (SIMULATED ideas, TEST / HISTORICAL REPLAY) goes through
the production row builder (IdeaStore.save_ideas into a temporary replay store) and the one alert service on the
replayed clock; the written-rule expectation is compared with what the service did. No network, no Kite, no orders,
no live store."""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from orchestrator.ideas.lifecycle import Idea, IdeaEvent, stable_id
from orchestrator.ideas.store import IdeaStore
from replay_lab import alert_check

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 10, 16)


def _at(hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(DAY.year, DAY.month, DAY.day, h, m, tzinfo=IST)


def _idea(symbol: str, events: list[tuple[str, str, float, dict]]) -> Idea:
    entry_at = _at(events[0][1])
    idea_id = stable_id("T1027-SIM", symbol)
    idea = Idea(idea_id=idea_id, kind="EQUITY", symbol=symbol, side="BUY", family="BREAKOUT", horizon="FLASH",
                entry=100.0, entry_at=entry_at, stop=95.0, targets=[105.0, 110.0], reasons=["SIMULATED fixture"],
                opened_session=DAY)
    for n, (type_, hhmm, price, detail) in enumerate(events):
        idea.events.append(IdeaEvent(stable_id(idea_id, type_, n), idea_id, type_, _at(hhmm), price, detail))
    return idea


ENTRY = {"stop": 95.0, "targets": [105.0, 110.0], "horizon": "FLASH", "reasons": ["SIMULATED"]}


def fixture_ideas() -> list[Idea]:
    return [
        _idea("SIMA", [("NEW_IDEA", "09:45", 100.0, ENTRY),
                       ("STOP_HIT", "11:00", 95.0, {"stop": 95.0, "return_pct": -5.0, "final": True})]),
        _idea("SIMB", [("NEW_IDEA", "10:15", 100.0, ENTRY),
                       ("TARGET_1_HIT", "11:30", 105.0, {"return_pct": 5.0, "new_stop": 100.0})]),
        # a THIN entry card (the live quote read is simulated by the test's verdict)
        _idea("SIMC", [("NEW_IDEA", "12:00", 100.0, ENTRY)]),
    ]


def tracker_events() -> list[tuple[str, str]]:
    """The Tracker's own alerts on a held SIMULATED position: stop near; the same again inside its cooldown; again
    after it; then the stop is hit (critical, resolves the open stop-near)."""
    return [("STOP_NEAR", "10:00"), ("STOP_NEAR", "10:35"), ("STOP_NEAR", "10:50"), ("STOP_HIT", "11:05")]


def _accept_tracker(store: IdeaStore, n: int, event_type: str, hhmm: str) -> None:
    at = _at(hhmm).isoformat()
    payload = {"event_type": event_type, "position_id": "P-SIM-1", "tradingsymbol": "SIMD26OCT100CE",
               "event_timestamp": at, "message": "SIMULATED"}
    store.inbox.accept(event_id=f"sim-tracker-{n}", source="TRACKER", category="PERSONAL_TRADE",
                       title=f"{event_type} (SIMULATED)", message="SIMULATED", payload=payload, symbol="SIMD",
                       event_at=at, status="ALERT_ONLY")


@pytest.fixture
def day(tmp_path, monkeypatch):
    live = tmp_path / "live"
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(live / "orchestrator.sqlite3"))
    ideas = fixture_ideas()
    store = IdeaStore(tmp_path / "ideas_replay.sqlite3", "REPLAY")
    store.initialize()
    store.save_ideas(ideas, label=alert_check.LABEL)   # the production row builder
    for n, (event_type, hhmm) in enumerate(tracker_events()):
        _accept_tracker(store, n, event_type, hhmm)
    rows = alert_check.inbox_rows(store.database_path)
    thin = {ideas[2].idea_id}
    work = tmp_path / "work"
    work.mkdir()
    return {"rows": rows, "thin": thin, "work": work, "ideas": ideas, "live": live, "tmp": tmp_path}


def _by(result, symbol, event_type, nth=0):
    found = [r for r in result["rows"] if r["symbol"] == symbol and r["event_type"] == event_type]
    return found[nth]


def test_fixture_day_matches_the_written_rules(day):
    assert len(day["rows"]) == 9   # every SIMULATED event reached the replay inbox (TEST rows)
    assert all(r["test"] for r in day["rows"])
    result = alert_check.check_rows(day["rows"], day["work"], day["thin"])
    v = result["verdicts"]
    assert v.get("MISSING", 0) == v.get("UNEXPECTED", 0) == v.get("MISMATCH", 0) == 0, result
    assert _by(result, "SIMA", "NEW_IDEA")["verdict"] == "MATCH"
    assert _by(result, "SIMD", "STOP_NEAR", 0)["verdict"] == "MATCH"
    assert _by(result, "SIMD", "STOP_NEAR", 0)["actual"]["tier"] == "action"
    repeat = _by(result, "SIMD", "STOP_NEAR", 1)
    assert repeat["verdict"] == "SUPPRESSED-AS-EXPECTED"
    assert repeat["actual"]["decision"] == "SUPPRESSED"
    assert _by(result, "SIMD", "STOP_NEAR", 2)["actual"]["decision"] == "REFIRED"   # cooldown passed (replayed time)
    assert _by(result, "SIMD", "STOP_HIT")["actual"]["tier"] == "critical"
    stop = _by(result, "SIMA", "STOP_HIT")
    assert stop["verdict"] == "MATCH" and stop["actual"]["tier"] == "action"         # T-502 idea_action
    assert _by(result, "SIMB", "TARGET_1_HIT")["actual"]["tier"] == "info"
    thin = _by(result, "SIMC", "NEW_IDEA")
    assert thin["verdict"] == "MATCH" and thin["expected"]["decision"] == "WITHDRAWN_THIN"
    # supersede and THIN withdrawal show in the state at the session close
    states = {s["alert"].split("|")[0] + "|" + s["alert"].split("|")[1]: s for s in result["state_checks"]}
    assert all(s["ok"] for s in result["state_checks"]), result["state_checks"]
    sima = f"idea:{day['ideas'][0].idea_id}"
    assert states["STOP_NEAR|pos:P-SIM-1"]["actual"] == {"state": "RESOLVED", "reason": "SUPERSEDED"}
    assert states["STOP_HIT|pos:P-SIM-1"]["actual"]["state"] == "FIRING"          # critical TTL 72 h
    assert states[f"NEW_IDEA|{sima}"]["actual"]["state"] == "EXPIRED"            # action TTL = session end
    simc = f"idea:{day['ideas'][2].idea_id}"
    assert states[f"NEW_IDEA|{simc}"]["actual"] == {"state": "RESOLVED", "reason": "WATCH_ONLY_THIN"}


def test_replayed_time_not_the_wall_clock_drives_fire_cooldown_and_expiry(day):
    result = alert_check.check_rows(day["rows"], day["work"], day["thin"])
    entry = _by(result, "SIMA", "NEW_IDEA")
    assert alert_check._parse(entry["actual"]["fired_at"]) == _at("09:45")
    near = _by(result, "SIMD", "STOP_NEAR", 0)
    assert alert_check._parse(near["actual"]["expires_at"]) == _at("10:30")      # ttl_by_kind STOP_NEAR 1800 s
    assert "2026-10-16T" in _by(result, "SIMD", "STOP_NEAR", 1)["actual"]["reason"]   # "cooldown until <replay day>"
    assert all(t["delay_s"] == 0 for t in result["timing"])
    assert result["session_closes"] and result["session_closes"][0].startswith("2026-10-16 15:")


def test_missing_unexpected_and_mismatch_are_reported(day):
    rules = alert_check.load_rules()
    no_cooldown = copy.deepcopy(rules)
    no_cooldown["cooldown_by_kind"]["STOP_NEAR"] = 0.0        # the rules now say the repeat should fire
    result = alert_check.check_rows(day["rows"], day["work"], day["thin"], rules=no_cooldown)
    assert _by(result, "SIMD", "STOP_NEAR", 1)["verdict"] == "MISSING"

    retired = copy.deepcopy(rules)
    retired["retired"].add("TARGET_1_HIT")                     # the rules now say TARGET_1_HIT is no alert
    other = day["tmp"] / "work2"
    other.mkdir()
    result = alert_check.check_rows(day["rows"], other, day["thin"], rules=retired)
    assert _by(result, "SIMB", "TARGET_1_HIT")["verdict"] == "UNEXPECTED"

    tier = copy.deepcopy(rules)
    tier["idea_action_events"] = set()                         # STOP_HIT would be INFO for an idea the user does not hold
    third = day["tmp"] / "work3"
    third.mkdir()
    result = alert_check.check_rows(day["rows"], third, day["thin"], rules=tier)
    assert _by(result, "SIMA", "STOP_HIT")["verdict"] == "MISMATCH"


def test_thin_card_left_open_is_unexpected():
    exp = {"decision": "WITHDRAWN_THIN", "at": "2026-10-16T06:30:00+00:00"}
    act = {"decision": "FIRED", "state_after_read": "FIRING", "resolve_reason_after_read": None}
    assert alert_check.classify(exp, act)[0] == "UNEXPECTED"
    assert alert_check.classify({"decision": "FIRED", "tier": "action", "at": exp["at"]},
                                {"decision": "NOT_ALERT"})[0] == "MISSING"


def test_nothing_is_written_to_a_live_store(day, monkeypatch):
    from orchestrator import test_mode
    replay_db = Path(test_mode.status()["database"])
    before = replay_db.stat().st_mtime_ns if replay_db.exists() else None
    alert_check.check_rows(day["rows"], day["work"], day["thin"])
    assert not day["live"].exists()                                         # the live Orchestrator DB path
    assert (replay_db.stat().st_mtime_ns if replay_db.exists() else None) == before   # the shared replay DB
    made = {p.name for p in day["work"].iterdir()}
    assert "alerts_replay.sqlite3" in made
    with pytest.raises(SystemExit, match="live store"):
        alert_check._fresh_db(day["live"] / "orchestrator.sqlite3")
    with pytest.raises(SystemExit, match="live store"):
        alert_check._fresh_db(replay_db)
    with pytest.raises(SystemExit, match="existing database"):
        alert_check._fresh_db(day["work"] / "alerts_replay.sqlite3")


def test_t1054_every_replayed_idea_is_listed_with_its_outcome_stops_and_open_ones_included(tmp_path):
    """T-1054 (owner 18 Oct: "are we hiding the results where stop loss was hit?"): wins, stops, ideas held out of the
    queue and ideas still open when the data ends are all listed; an earlier session's idea is not."""
    import json
    import sqlite3
    db = tmp_path / "ideas.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE ideas (idea_id TEXT, kind TEXT, symbol TEXT, side TEXT, family TEXT, status TEXT, opened_session TEXT,
                            entry_at TEXT, payload_json TEXT);
        CREATE TABLE idea_events (idea_id TEXT, type TEXT, at TEXT, price REAL);
        CREATE TABLE idea_notify_log (idea_id TEXT, shown INTEGER, reason TEXT);""")
    def idea(i, sym, session, at):
        conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?)", (i, "EQUITY", sym, "BUY", "BREAKOUT", "CLOSED", session, at,
                     json.dumps({"entry": 100, "stop": 95, "targets": [110], "horizon": "FLASH"})))
    idea("w", "WIN", "2026-10-16", "2026-10-16T09:30:00+05:30")
    idea("s", "LOSS", "2026-10-16", "2026-10-16T10:00:00+05:30")
    idea("o", "OPEN", "2026-10-16", "2026-10-16T14:00:00+05:30")
    idea("x", "OLD", "2026-10-15", "2026-10-15T10:00:00+05:30")
    conn.executemany("INSERT INTO idea_events VALUES (?,?,?,?)", [
        ("w", "NEW_IDEA", "2026-10-16T09:30:00+05:30", 100), ("w", "TARGET_HIT", "2026-10-16T11:00:00+05:30", 110),
        ("s", "NEW_IDEA", "2026-10-16T10:00:00+05:30", 100), ("s", "STOP_HIT", "2026-10-16T10:40:00+05:30", 95),
        ("o", "NEW_IDEA", "2026-10-16T14:00:00+05:30", 100)])
    conn.executemany("INSERT INTO idea_notify_log VALUES (?,?,?)", [("w", 1, None), ("s", 0, "min_score"), ("o", 1, None)])
    conn.commit()
    conn.close()
    got = {i["symbol"]: i for i in alert_check.idea_summaries(db, [date(2026, 10, 16)])}
    assert set(got) == {"WIN", "LOSS", "OPEN"}
    assert got["WIN"]["outcome"] == "TARGET_HIT" and got["WIN"]["alerted"] is True
    assert got["LOSS"]["outcome"] == "STOP_HIT" and got["LOSS"]["held_out"] == "min_score"
    assert got["LOSS"]["outcome_at"] == "2026-10-16 10:40:00 IST" and got["LOSS"]["stop"] == 95
    assert got["OPEN"]["outcome"] == "OPEN_AT_END" and got["OPEN"]["outcome_at"] is None


def test_t1030_replay_reads_the_recorded_minute_option_bars_as_five_minute_bars(tmp_path, monkeypatch):
    """T-1030: replay read only universe/options/ (its own 5-minute download); the recorder and the backtest write
    universe/options_minute/ (1-minute), so no option idea could be replayed. Minute bars now load, resampled to 5 min."""
    import json
    from types import SimpleNamespace
    from replay_lab import replay_ideas
    monkeypatch.setattr(replay_ideas, "UNIVERSE", tmp_path)
    (tmp_path / "options_minute").mkdir()
    candles = [[f"2026-10-16T09:{15 + i:02d}:00+0530", 100 + i, 101 + i, 99 + i, 100.5 + i, 10] for i in range(10)]
    (tmp_path / "options_minute" / "ABB26OCT6600PE.json").write_text(json.dumps({"candles": candles}), encoding="utf-8")
    path, minute = replay_ideas.option_file("ABB26OCT6600PE")
    assert path.name == "ABB26OCT6600PE.json" and minute is True
    assert replay_ideas.option_file("MISSING26OCT1CE") == (None, False)
    bars = replay_ideas.option_bars({"ABB26OCT6600PE"}, [SimpleNamespace(tradingsymbol="ABB26OCT6600PE", instrument_token=7)])[7]
    assert len(bars) == 2                                  # 09:15-09:19 and 09:20-09:24
    assert (bars[0].open, bars[0].high, bars[0].close, bars[0].volume) == (100, 105, 104.5, 50)
