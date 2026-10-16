"""T-827: live option quotes are taped for the off-hours replay; the replay serves them labelled KITE_REPLAY.
SIMULATED Kite and clock; no network."""
import json
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from insight_data import chain as chain_mod
from insight_data.api import create_app
from insight_data.chain import InsightData
from insight_data.options import IST
from insight_data.quote_tape import REPLAY_SOURCE, TAPE_FILE, QuoteTape, TapeReplay
from insight_data.snapshots import SnapshotStore
from insight_data.tests.test_option_quote import NOW, StockKite

TS = "RELIANCE26OCT1400CE"


def app_with_tape(monkeypatch, tmp_path, now=NOW, tape_root=None):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: now)}))
    data = InsightData(StockKite(), ttl=0)
    data.tape = QuoteTape(tape_root)
    return TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False)), data


def tape_lines(root, day="2026-10-05"):
    path = root / day / TAPE_FILE
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_a_live_quote_is_taped_once_per_kite_timestamp(monkeypatch, tmp_path):
    client, data = app_with_tape(monkeypatch, tmp_path, tape_root=tmp_path / "live_sessions")
    data._optquote_ttl = lambda: 0.0   # every read refetches from (SIMULATED) Kite
    for _ in range(3):
        assert client.get(f"/api/market/option-quote/{TS}").status_code == 200
    lines = tape_lines(tmp_path / "live_sessions", day=datetime.now(IST).date().isoformat())
    assert len(data.kite.quotes) >= 2 and len(lines) == 1          # same Kite timestamp and book: one line
    body = lines[0]["q"]
    assert body["source"] == "KITE_LIVE" and body["tradingsymbol"] == TS
    assert (body["leg"]["bidprice"], body["leg"]["askPrice"], body["leg"]["openInterest"]) == (21.4, 21.6, 1_250_000)


def test_off_by_default_and_closed_quotes_are_not_taped(monkeypatch, tmp_path):
    monkeypatch.delenv("INSIGHT_QUOTE_TAPE_DIR", raising=False)
    assert not QuoteTape.from_env().enabled
    evening = datetime(2026, 10, 5, 18, 0, tzinfo=IST)
    client, data = app_with_tape(monkeypatch, tmp_path, now=evening, tape_root=tmp_path / "live_sessions")
    assert client.get(f"/api/market/option-quote/{TS}").json()["source"] == "KITE_CLOSED"
    assert not (tmp_path / "live_sessions").exists()               # only live session quotes are replayable


def test_a_tape_write_failure_never_breaks_the_quote(monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    client, data = app_with_tape(monkeypatch, tmp_path, tape_root=blocker)
    assert client.get(f"/api/market/option-quote/{TS}").json()["source"] == "KITE_LIVE"
    assert "tape write failed" in data.tape.last_error


def test_replay_serves_the_latest_quote_at_the_clock_labelled_replay(tmp_path):
    tape = QuoteTape(tmp_path)
    base = {"source": "KITE_LIVE", "tradingsymbol": TS, "lot_size": 500, "leg": {"bidprice": 21.4, "askPrice": 21.6}}
    t0 = datetime(2026, 10, 15, 10, 0, tzinfo=IST)
    assert tape.record({**base, "timestamp": "a"}, received=t0)
    assert tape.record({**base, "timestamp": "b", "leg": {"bidprice": 22.0, "askPrice": 22.4}}, received=t0 + timedelta(minutes=1))
    path = tmp_path / "2026-10-15" / TAPE_FILE
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"r": "2026-10-15T10:05')   # a torn last line (power cut)
    replay = TapeReplay(path)
    assert replay.bad_lines == 1 and replay.symbols == [TS] and replay.session == "2026-10-15"
    assert replay.quote_at(TS, t0 - timedelta(seconds=1)) is None   # nothing before the first recorded quote
    first = replay.quote_at(TS, t0 + timedelta(seconds=30))
    assert first["source"] == REPLAY_SOURCE == "KITE_REPLAY" and first["timestamp"] == "a"
    assert first["replay"] == {"session": "2026-10-15", "recorded_at": t0.isoformat()}
    later = replay.quote_at(TS, t0 + timedelta(hours=2))
    assert later["leg"]["askPrice"] == 22.4
    later["leg"]["askPrice"] = 0
    assert replay.quote_at(TS, t0 + timedelta(hours=2))["leg"]["askPrice"] == 22.4   # the tape is never edited
    assert replay.quote_at("NOPE26OCT1CE", t0) is None
