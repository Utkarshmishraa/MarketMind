"""T-936 (FT-47): a replay idea stored before contract_payload carried display_name reads with the same Kite name a
new row gets (read-time, from the stored contract fields; the stored row is not rewritten)."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, time

from ideas.ideas.lifecycle import Idea
from shared.contracts.option_contract import Contract
from shared.session import IST
from ideas.ideas.simulate import contract_payload
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_rows import with_display_name

SESSION = date(2026, 10, 5)
MONTHLY = Contract("HDFCBANK26OCT730CE", 101, "HDFCBANK", date(2026, 10, 27), 730.0, "CE", 550)
WEEKLY = Contract("NIFTY26O0622400PE", 202, "NIFTY", date(2026, 10, 6), 22400.0, "PE", 75)


def _old_shape(contract: Contract, old_label: str) -> dict:
    """The stored shape before display_name existed: raw tradingsymbol fields plus an older-style label."""
    payload = contract_payload(contract)
    payload.pop("display_name")
    payload["label"] = old_label
    return payload


def _idea(idea_id: str, contract: dict) -> Idea:
    at = datetime.combine(SESSION, time(10, 30), IST)
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol=contract["underlying"], side="BUY", family="STAGED_BREAKOUT",
                horizon="OPTION", entry=12.0, entry_at=at, stop=9.0, targets=[14.0, 16.0, 18.0], reasons=["r"],
                opened_session=SESSION, contract=contract, status="PENDING")
    idea.emit("IDEA", at, 12.0, horizon="OPTION", stop=9.0, targets=[14.0, 16.0, 18.0], reasons=["r"],
              underlying_invalidation=None, score=None, condition="above", cycle=1)
    return idea


def _store(tmp_path, ideas: list[Idea]) -> IdeaStore:
    store = IdeaStore(tmp_path / "replay.sqlite3", "REPLAY")
    store.initialize()
    store.save_ideas(ideas)
    return store


def test_old_replay_row_reads_with_the_name_a_new_row_gets(tmp_path):
    store = _store(tmp_path, [_idea("old-monthly", _old_shape(MONTHLY, "HDFCBANK 27 OCT 730 CE")),
                              _idea("old-weekly", _old_shape(WEEKLY, "NIFTY 06 OCT 22400 PE")),
                              _idea("new", contract_payload(MONTHLY))])

    by_id = {i["idea_id"]: i for i in store.ideas()}

    assert by_id["old-monthly"]["contract"]["display_name"] == contract_payload(MONTHLY)["display_name"] \
        == "HDFCBANK OCT 730 CE"
    assert by_id["old-weekly"]["contract"]["display_name"] == contract_payload(WEEKLY)["display_name"] \
        == "NIFTY 6th w OCT 22400 PE"
    assert by_id["new"]["contract"]["display_name"] == "HDFCBANK OCT 730 CE"
    assert store.idea("old-weekly")["contract"]["display_name"] == "NIFTY 6th w OCT 22400 PE"
    assert store.ideas_by_id(["old-monthly"])["old-monthly"]["contract"]["display_name"] == "HDFCBANK OCT 730 CE"


def test_read_time_name_never_rewrites_the_stored_row(tmp_path):
    store = _store(tmp_path, [_idea("old", _old_shape(MONTHLY, "HDFCBANK 27 OCT 730 CE"))])
    store.ideas()

    with sqlite3.connect(tmp_path / "replay.sqlite3") as conn:
        stored = json.loads(conn.execute("SELECT payload_json FROM ideas WHERE idea_id='old'").fetchone()[0])
    assert "display_name" not in stored["contract"]
    assert stored["contract"]["label"] == "HDFCBANK 27 OCT 730 CE"


def test_contract_without_enough_fields_is_left_unchanged():
    partial = {"tradingsymbol": "HDFCBANK26OCT730CE", "label": "HDFCBANK 27 OCT 730 CE", "exchange": "NFO",
               "underlying": "HDFCBANK", "instrument_token": 101}
    idea = {"idea_id": "partial", "contract": dict(partial)}

    assert with_display_name(idea)["contract"] == partial          # no expiry/strike: nothing is guessed
    assert with_display_name({"idea_id": "cash", "contract": None})["contract"] is None
