"""T-458 (audit P-001 leftover, T-365): picks rows and events carry the code commit and config id that wrote them;
an old database gains the columns without losing rows."""
import sqlite3

from shared.observability import provenance
from ideas.ideas import picks_rows, picks_store
from ideas.ideas.store import IdeaStore
from ideas.tests.test_picks import at, lv, make_cfg, source


def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "stamp", lambda data_source=None, config_dir=None:
                        {"code_commit": "abc1234", "config_id": "cfg-77", "data_source": data_source})
    live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    live.initialize()
    store = picks_store.PicksStore(live)
    store.initialize()
    return live, store


def test_new_rows_and_events_carry_both_stamps(tmp_path, monkeypatch):
    live, store = _store(tmp_path, monkeypatch)
    state = picks_rows.new_state("2026-10-09")
    picks_rows.step(state, {("AAA", "BUY"): source("AAA")}, {}, {"AAA": lv(100.3)}, None, at(10, 0),
               make_cfg(confirm_on_close=False))
    store.save(state, at(10, 0))
    with live.connect() as conn:
        rows = conn.execute("SELECT code_commit, config_id FROM picks_rows").fetchall()
        events = conn.execute("SELECT code_commit, config_id FROM picks_events").fetchall()
    assert rows and all(tuple(r) == ("abc1234", "cfg-77") for r in rows)
    assert events and all(tuple(e) == ("abc1234", "cfg-77") for e in events)


def test_an_old_database_migrates_and_keeps_its_rows(tmp_path, monkeypatch):
    db = tmp_path / "o.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript(picks_store._SCHEMA)
    conn.execute("INSERT INTO picks_rows(session, symbol, side, listed, status, row_json, updated_at) "
                 "VALUES ('2026-10-08','OLD','BUY','PICK','LISTED','{}','x')")
    conn.commit(); conn.close()
    live, store = _store(tmp_path, monkeypatch)
    store.initialize()   # idempotent
    with live.connect() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(picks_rows)")}
        ev_cols = {r[1] for r in conn.execute("PRAGMA table_info(picks_events)")}
        old = conn.execute("SELECT symbol, code_commit FROM picks_rows").fetchone()
    assert {"code_commit", "config_id"} <= cols and {"code_commit", "config_id"} <= ev_cols
    assert tuple(old) == ("OLD", None)
