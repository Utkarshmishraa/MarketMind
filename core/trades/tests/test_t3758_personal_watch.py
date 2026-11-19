"""T-3758: your own watch list kept on the server (table user_watch in the Tracker's SQLite), so Charts, Home and the feed can
read the same names on every device. Evidence only. Old behaviour: the list lived in one browser's localStorage, nothing on
the server knew it and a name added on the phone never showed on the PC."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from trades.api import create_app
from trades.personal_watch import MAX_WATCHED, WatchStore, clean, watch_key
from trades.storage import TradeRepository

T0 = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)


def _repo(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    return repo


def _client(tmp_path):
    return TestClient(create_app(_repo(tmp_path)))   # no `with`: the lifespan workers poll other services


def test_a_name_is_cleaned_like_the_browser_cleans_it_and_a_non_name_is_refused():
    assert clean({"kind": "stock", "symbol": " reliance ", "label": " Reliance "}) == {
        "kind": "stock", "exchange": "", "symbol": "RELIANCE", "label": "Reliance", "note": ""}
    assert clean({"kind": "stock", "symbol": "NIFTY26NOV25400CE", "exchange": "nfo"})["exchange"] == "NFO"
    assert clean({"kind": "index", "symbol": "NIFTY", "exchange": "NSE"})["exchange"] == ""     # an index has no exchange key
    assert clean({"kind": "stock", "symbol": "BAD SYMBOL"}) is None and clean({"kind": "trade", "symbol": "X"}) is None
    assert clean("RELIANCE") is None and clean({"kind": "stock", "symbol": "A" * 31}) is None
    assert watch_key(clean({"kind": "stock", "symbol": "INFY", "exchange": "NSE"})) == "stock:NSE:INFY"


def test_a_read_never_writes_the_database(tmp_path):
    """Every Tracker GET leaves the database unchanged (test_t977): before the first write the list is empty and no table exists.
    Old code: the first GET made its two tables."""
    repo = _repo(tmp_path)

    def tables():
        with repo.connect() as conn:
            return sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"))
    before = tables()
    listed = WatchStore(repo).listing()
    assert listed["items"] == [] and listed["imported"] is False and tables() == before
    assert "user_watch" not in before
    WatchStore(repo).add([{"kind": "stock", "symbol": "INFY"}], "MANUAL", T0)      # the first write makes them
    assert {"user_watch", "user_watch_meta"} <= set(tables())


def test_add_list_newest_first_and_remove(tmp_path):
    store = WatchStore(_repo(tmp_path))
    assert store.listing()["items"] == [] and store.listing()["imported"] is False
    store.add([{"kind": "stock", "symbol": "INFY", "label": "Infosys"}], "MANUAL", T0)
    store.add([{"kind": "index", "symbol": "NIFTY"}], "MANUAL", T0 + timedelta(minutes=1))
    listed = store.listing()
    assert [i["key"] for i in listed["items"]] == ["index::NIFTY", "stock::INFY"]          # newest first
    assert listed["evidence_only"] is True and "never an idea, an alert or an order" in listed["label"]
    assert store.remove("index::NIFTY") is True and store.remove("index::NIFTY") is False and store.remove("nonsense") is False
    assert [i["symbol"] for i in store.listing()["items"]] == ["INFY"]


def test_a_name_already_listed_keeps_its_time_and_takes_a_new_note(tmp_path):
    store = WatchStore(_repo(tmp_path))
    store.add([{"kind": "stock", "symbol": "INFY", "note": "results 21 Nov"}], "MANUAL", T0)
    out = store.add([{"kind": "stock", "symbol": "infy", "label": "Infosys"}, {"kind": "stock", "symbol": "TCS"}], "MANUAL", T0 + timedelta(hours=1))
    assert out == {"added": 1, "kept": 1, "refused": 0, "full": 0}
    infy = next(i for i in store.listing()["items"] if i["symbol"] == "INFY")
    assert infy["added_at"] == T0.isoformat() and infy["note"] == "results 21 Nov" and infy["label"] == "Infosys"   # an empty note keeps the old one


def test_the_list_is_bounded_and_says_what_was_left_out(tmp_path):
    store = WatchStore(_repo(tmp_path))
    names = [{"kind": "stock", "symbol": f"S{i}"} for i in range(MAX_WATCHED + 3)]
    out = store.add(names + [{"kind": "stock", "symbol": "BAD NAME"}], "MANUAL", T0)
    assert out == {"added": MAX_WATCHED, "kept": 0, "refused": 1, "full": 3} and store.listing()["count"] == MAX_WATCHED


def test_the_browsers_old_list_is_imported_once_even_when_it_was_empty(tmp_path):
    store = WatchStore(_repo(tmp_path))
    assert store.listing()["imported"] is False
    store.add([], "BROWSER_IMPORT", T0)                    # an empty browser list still marks the import done
    assert store.listing()["imported"] is True and store.listing()["items"] == []


def test_the_routes_list_add_and_remove_and_survive_a_restart(tmp_path):
    client = _client(tmp_path)
    assert client.get("/api/trades/personal/watch").json()["items"] == []
    done = client.post("/api/trades/personal/watch", json={"item": {"kind": "stock", "symbol": "INFY", "label": "Infosys"}})
    assert done.status_code == 201 and done.json()["added"] == 1 and done.json()["items"][0]["key"] == "stock::INFY"
    imported = client.post("/api/trades/personal/watch", json={"source": "BROWSER_IMPORT", "items": [
        {"kind": "index", "symbol": "NIFTY"}, {"kind": "stock", "symbol": "INFY"}, {"kind": "bad"}]}).json()
    assert (imported["added"], imported["kept"], imported["refused"], imported["imported"]) == (1, 1, 1, True)
    assert client.post("/api/trades/personal/watch", json={}).status_code == 422            # nothing to add
    assert client.post("/api/trades/personal/watch", json={"item": {"kind": "stock", "symbol": "X"}, "extra": 1}).status_code == 422
    again = TestClient(create_app(_repo(tmp_path)))                                          # a restart: the file is the list
    assert sorted(i["symbol"] for i in again.get("/api/trades/personal/watch").json()["items"]) == ["INFY", "NIFTY"]
    gone = client.delete("/api/trades/personal/watch/stock::INFY").json()
    assert gone["status"] == "removed" and [i["symbol"] for i in gone["items"]] == ["NIFTY"]
    assert client.delete("/api/trades/personal/watch/stock::INFY").json()["status"] == "not on the list"
