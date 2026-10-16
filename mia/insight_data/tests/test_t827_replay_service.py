"""T-827: the REPLAY Insight service serves a recorded tape at a replay clock, labelled REPLAY, with no Kite client.
SIMULATED tape and clock; no network."""
import subprocess
import sys
from datetime import date, datetime, time as dtime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from insight_data.options import IST
from quote_tape import DESK_TAPE_FILE, QuoteTape
from insight_data.replay import ReplayClock, create_replay_app

SESSION = date(2026, 10, 15)
TS = "RELIANCE26OCT1400CE"
ROOT = Path(__file__).resolve().parents[2]


class Tick:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def tape(tmp_path):
    t = QuoteTape(tmp_path)
    body = {"source": "KITE_LIVE", "provider": "KITE", "tradingsymbol": TS, "lot_size": 500, "timestamp": "x"}
    t.record({**body, "leg": {"bidprice": 21.4, "askPrice": 21.6}}, received=datetime(2026, 10, 15, 9, 20, tzinfo=IST))
    t.record({**body, "timestamp": "y", "leg": {"bidprice": 25.0, "askPrice": 25.2}},
             received=datetime(2026, 10, 15, 10, 0, tzinfo=IST))
    return tmp_path


def test_quotes_follow_the_replay_clock_and_are_labelled_replay(tmp_path):
    tick = Tick()
    clock = ReplayClock(SESSION, speed=60, monotonic=tick)   # 1 s wall = 1 replay minute
    assert clock.start.time() == dtime(9, 15)                 # the day's F&O open, from market_schedule
    client = TestClient(create_replay_app(tape(tmp_path), clock))
    early = client.get(f"/api/market/option-quotes?ts={TS},NOPE26OCT1CE").json()
    assert early["quotes"] == {} and early["missing"] == [TS]                # 09:15: not recorded yet
    assert early["invalid"][0]["reason"] == "NOPE26OCT1CE is not on the 2026-10-15 tape"
    tick.t = 10                                                              # 09:25
    body = client.get(f"/api/market/option-quote/{TS}").json()
    assert body["source"] == "KITE_REPLAY" and body["leg"]["askPrice"] == 21.6
    assert body["replay"]["session"] == "2026-10-15"
    tick.t = 50                                                              # 10:05
    later = client.get(f"/api/market/option-quotes?ts={TS}").json()
    assert later["provider"] == "REPLAY" and later["quotes"][TS]["leg"]["askPrice"] == 25.2
    assert later["replay"]["clock"].startswith("2026-10-15T10:05")


def test_health_never_reports_a_valid_kite_token(tmp_path):
    client = TestClient(create_replay_app(tape(tmp_path), ReplayClock(SESSION, monotonic=Tick())))
    health = client.get("/health").json()
    assert health["kite_token_state"] == "REPLAY" and health["kite_logged_in"] is False
    assert "Kite is never contacted" in health["kite_token_detail"] and health["replay"]["contracts"] == 1


def test_the_replay_merges_insight_and_desk_tapes(tmp_path):
    root = tape(tmp_path)
    desk = QuoteTape(root, DESK_TAPE_FILE)
    desk.record({"source": "KITE_WS_LIVE", "tradingsymbol": "NIFTY26OCT23000PE", "timestamp": "w", "lot_size": 65,
                 "leg": {"bidprice": 99.0, "askPrice": 99.5}}, received=datetime(2026, 10, 15, 9, 30, tzinfo=IST))
    tick = Tick()
    client = TestClient(create_replay_app(root, ReplayClock(SESSION, speed=60, monotonic=tick)))
    tick.t = 20                                                              # 09:35
    body = client.get(f"/api/market/option-quotes?ts={TS},NIFTY26OCT23000PE").json()
    assert set(body["quotes"]) == {TS, "NIFTY26OCT23000PE"}
    assert body["quotes"]["NIFTY26OCT23000PE"]["source"] == "KITE_REPLAY"


def test_a_missing_tape_is_an_error_not_an_empty_replay(tmp_path):
    with pytest.raises(FileNotFoundError, match="no recorded option-quote tape for 2026-10-15"):
        create_replay_app(tmp_path, ReplayClock(SESSION))


def test_the_replay_service_never_loads_the_kite_client():
    code = ("import sys, insight_data.replay; "
            "bad = [m for m in sys.modules if m in ('insight_data.kite', 'insight_data.chain', 'kiteconnect')]; "
            "print(bad); sys.exit(1 if bad else 0)")
    run = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
