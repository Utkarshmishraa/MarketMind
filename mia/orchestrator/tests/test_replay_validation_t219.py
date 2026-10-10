"""T-219 (committee findings F9-1, F9-3, F9-6, F9-7, F9-10): scoreboard notification counting and "no data",
calibration sessions kept out of every holdout, and the named 409 for a replay without universe bars.
All data here is SIMULATED (tmp dirs); nothing reads the replay store or calls Kite."""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import test_mode
from orchestrator.ideas.router import build_router
from orchestrator.ideas.store import IdeaStore
from replay_lab import replay_ideas
from replay_lab.backtest import stats
from replay_lab.splits import calibration_sessions, chronological_split, embargoed_split, load_validation, walk_forward
from replay_lab.tools import scoreboard as sb

CALIBRATION = ["2026-09-29", "2026-09-30", "2026-10-01"]


# ── F9-1: a trade is "notified" only when its entry event was sent ───────────────────────────────────────────

def _idea(idea_id, family, events, silent):
    return {"idea_id": idea_id, "kind": "OPTION", "opened_session": "2026-09-30", "symbol": "AAA", "family": family,
            "notify": True, "silent_events": silent, "entry": 100.0, "stop": 90.0, "targets": [110.0],
            "contract": {"option_type": "CE", "tradingsymbol": "AAA26OCT100CE", "lot_size": 50},
            "events": [{"event_id": f"{idea_id}-{t}", "type": t, "at": f"2026-09-30T{h}:00+05:30", "price": 100.0,
                        "detail": {}} for t, h in events]}


def test_scoreboard_counts_only_entry_notified_trades():
    staged = [("WATCHLIST", "09:30"), ("IDEA", "10:00"), ("ACTIVATED", "10:30")]
    watch_only = _idea("w", "STAGED_BREAKOUT", staged, ["w-IDEA", "w-ACTIVATED"])     # budget silenced the entry
    entry_sent = _idea("e", "STAGED_BREAKOUT", staged, [])
    direct_silent = _idea("d", "INTRADAY_BREAKOUT", [("NEW_IDEA", "11:00")], ["d-NEW_IDEA"])
    trades = {t["id"]: t for t in sb.mia_trades([watch_only, entry_sent, direct_silent], {"2026-09-30"})}
    assert trades["w"]["notified"] is False and trades["w"]["signal_notified"] is True
    assert trades["e"]["notified"] is True
    assert trades["d"]["notified"] is False and trades["d"]["signal_notified"] is False


# ── F9-10: no MIA data reads "no data", never MIA scoring zero ────────────────────────────────────────────────

def test_scoreboard_marks_sessions_without_mia_data(tmp_path):
    reference = {"staged_alerts": [], "alerts": [
        {"id": "R1", "kind": "OPTION", "event": "NEW_IDEA", "session": "2026-10-01", "symbol": "AAA", "time": "10:00",
         "contract": {"expiry": "2026-10-27", "strike": 100, "option_type": "CE"},
         "published": {"entry": 100.0, "stop": 90.0, "targets": [110.0]}}]}
    report = sb.build(["2026-10-01"], [], reference, [], sb.PremiumBars(tmp_path), sb.load_configs(), "live")
    assert report["per_session"]["2026-10-01"]["mia_data"] is False
    assert report["overall"]["sessions_without_mia_data"] == ["2026-10-01"]
    assert report["overall"]["coverage"]["reference_alerts"] == 0              # not counted as "missed"
    assert report["overall"]["reference_alerts_without_mia_data"] == 1
    text = sb.render(report)
    assert "| 2026-10-01 | MIA notified | no data |" in text and "No MIA data" in text
    assert "| Reference | 1 |" in text                                          # reference still scored
    with_data = sb.build(["2026-10-01"], [], reference, [], sb.PremiumBars(tmp_path), sb.load_configs(), "live",
                         mia_data_sessions={"2026-10-01"})                       # e.g. a recorded session, 0 ideas
    assert with_data["per_session"]["2026-10-01"]["mia_data"] is True
    assert with_data["overall"]["coverage"]["reference_alerts"] == 1


# ── F9-3: calibration sessions are never holdout ──────────────────────────────────────────────────────────────

def test_config_lists_calibration_sessions():
    assert set(CALIBRATION) <= set(calibration_sessions(load_validation()))


def test_split_keeps_calibration_sessions_out_of_holdout():
    days = [f"2026-09-{d:02d}" for d in range(10, 31)] + ["2026-10-01", "2026-10-05", "2026-10-06"]   # 24 sessions
    assert chronological_split(days, 0.25, calibration=[])[1] == days[-6:]     # without calibration: latest 25 %
    dev, hold = chronological_split(days, 0.25, calibration=CALIBRATION)
    assert hold == ["2026-09-28", "2026-10-05", "2026-10-06"]                    # 29 Sep-1 Oct were looked at
    assert set(CALIBRATION) <= set(dev) and not set(dev) & set(hold) and sorted(dev + hold) == days
    dev, hold = chronological_split(days[:-2], 0.25, calibration=CALIBRATION)   # data ends on 1 Oct
    assert hold == ["2026-09-26", "2026-09-27", "2026-09-28"]
    dates = [date.fromisoformat(d) for d in days]
    assert [d.isoformat() for d in chronological_split(dates, 0.25, calibration=CALIBRATION)[1]] ==         ["2026-09-28", "2026-10-05", "2026-10-06"]
    guarded = embargoed_split(days, 0.25, calibration=CALIBRATION, embargo=2)
    assert guarded["holdout"] == []  # two post-calibration sessions cannot support both the 2-session gap and holdout
    assert guarded["embargo"] == ["2026-10-05", "2026-10-06"]
    assert "2026-09-28" in guarded["development"]  # holdout must follow the final calibration session
    seen = {s for train, test in walk_forward(days, 5, 2, 0.25, calibration=CALIBRATION) for s in train + test}
    assert not seen & set(guarded["embargo"] + guarded["holdout"]) and set(CALIBRATION) <= seen


def _trade(session, layer, interval):
    return {"layer": layer, "interval": interval, "symbol": "AAA", "family": "STAGED_BREAKOUT", "side": "CE",
            "session": session, "entry_at": f"{session}T10:00:00+05:30", "outcome": "T1_BEFORE_STOP",
            "net_rupees": 10.0, "time_to_t1_minutes": 5.0, "ambiguous": False, "regime": "TREND_UP"}


def test_backtest_stats_split_is_global_and_excludes_calibration():
    modelled = [f"2026-09-{d:02d}" for d in range(10, 31)] + ["2026-10-01", "2026-10-05", "2026-10-06"]
    real = ["2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01"]
    rows = [_trade(s, "MODELLED", "5minute") for s in modelled] + [_trade(s, "REAL_OPTION", "minute") for s in real]
    out = stats.build(rows, {"config_version": "x"}, holdout_fraction=0.25, calibration=CALIBRATION)
    m, r = out["layers"]["MODELLED|5minute"], out["layers"]["REAL_OPTION|minute"]
    assert m["holdout"] == {"from": None, "to": None, "sessions": 0}
    # Calibration remains development; the two post-calibration sessions are embargo, leaving no holdout.
    assert m["development"]["from"] == "2026-09-10" and m["development"]["to"] == "2026-10-01"
    assert r["holdout"] == {"from": None, "to": None, "sessions": 0}
    assert r["development"] == {"from": "2026-09-28", "to": "2026-10-01", "sessions": 4}
    holdout_n = out["universe"]["STAGED_BREAKOUT|CE"]["REAL_OPTION|minute"]["holdout"]["n"]
    assert holdout_n == 0
    assert out["split"]["scope"] == "global_calendar" and out["split"]["calibration_sessions"] == CALIBRATION
    assert out["split"]["embargo"]["sessions"] == 2 and out["split"]["holdout"]["sessions"] == 0


# ── F9-6 / F9-7: POST /replay/ideas without universe bars → named 409, nothing overwritten ───────────────────

def _replay_client(tmp_path, monkeypatch, catalogue=True, daily=False):
    data, reports = tmp_path / "data", tmp_path / "reports"
    (data / "catalogue").mkdir(parents=True)
    if catalogue:
        (data / "catalogue" / "nifty_total_market.json").write_text(json.dumps(
            {"rows": [{"symbol": "AAA", "industry": "X", "company": "A"}]}), encoding="utf-8")
    if daily:
        (data / "universe" / "day").mkdir(parents=True)
        (data / "universe" / "day" / "AAA.json").write_text(json.dumps(
            {"candles": [["2026-09-28T00:00:00+0530", 100, 101, 99, 100, 1000]]}), encoding="utf-8")
    gate = {"enabled": True, "active": True, "reason": "ENABLED", "label": "TEST / HISTORICAL REPLAY",
            "database": str(tmp_path / "replay.sqlite3"), "settings_file": "test"}
    monkeypatch.setattr(test_mode, "status", lambda *a, **k: gate)
    monkeypatch.setattr(replay_ideas, "test_mode_status", lambda *a, **k: gate)
    monkeypatch.setattr(replay_ideas, "DATA", data)
    monkeypatch.setattr(replay_ideas, "UNIVERSE", data / "universe")
    monkeypatch.setattr(replay_ideas, "REPORTS", reports)
    monkeypatch.setattr(replay_ideas, "option_underlyings", lambda: set())

    async def no_kite(*a, **k):
        raise AssertionError("a replay without universe bars must not fetch from Kite")
    monkeypatch.setattr(replay_ideas, "fetch_option_history", no_kite)

    def no_clear(*a, **k):
        raise AssertionError("stored replay ideas must not be cleared when the replay is refused")
    monkeypatch.setattr(IdeaStore, "clear_replay", no_clear)
    live = IdeaStore(tmp_path / "live.sqlite3", "LIVE")
    live.initialize()
    app = FastAPI()
    app.include_router(build_router(SimpleNamespace(), SimpleNamespace(state={}), live))
    return TestClient(app), reports


def test_replay_409_when_catalogue_missing(tmp_path, monkeypatch):
    client, reports = _replay_client(tmp_path, monkeypatch, catalogue=False)
    res = client.post("/api/orchestrator/replay/ideas", json={"sessions": ["2026-09-30"]})
    assert res.status_code == 409
    assert "Replay data is not installed on this machine (nifty_total_market.json)" in res.json()["detail"]
    assert not reports.exists()


def test_replay_409_when_catalogue_present_but_no_universe_bars(tmp_path, monkeypatch):
    client, reports = _replay_client(tmp_path, monkeypatch)
    res = client.post("/api/orchestrator/replay/ideas", json={"sessions": ["2026-09-30"]})
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "Replay data is not installed on this machine (universe day bars)" in detail
    assert "fetch_universe" in detail
    assert not reports.exists()                                       # report not overwritten


def test_replay_409_when_requested_session_has_no_intraday_bars(tmp_path, monkeypatch):
    client, reports = _replay_client(tmp_path, monkeypatch, daily=True)
    res = client.post("/api/orchestrator/replay/ideas", json={"sessions": ["2026-09-30"]})
    assert res.status_code == 409
    assert "universe 15minute bars for 2026-09-30" in res.json()["detail"]
    assert not reports.exists()
