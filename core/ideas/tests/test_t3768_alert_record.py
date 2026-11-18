"""T-3768: the record chip on every idea alert (ideas/alert_record.py): how past alerts of the same kind did after the
fact, from the stored outcome records. Fixed fake records and a fixed build time; no network."""
from __future__ import annotations

import json
import re

from ideas import alert_record as ar

BUILT = "2026-11-17T20:10:00+05:30"
ADVICE = re.compile(r"\b(buy|sell|take|taken|approve[ds]?|should)\b", re.I)


def rec(i, *, family="BREAKOUT", symbol="NIFTY", ts="NIFTY26NOV24000CE", kind="OPTION", side="BUY", sent=True,
        state="TARGET_HIT", net=500.0, t1=True, provenance="REAL_OPTION", session="2026-11-16", filtered=None, paper="CLOSED", complete=True):
    path = ["GENERATED", *(["READY_FOR_REVIEW"] if sent else ["WATCH_ONLY"]), "TRIGGERED", "PAPER_OPEN", state]
    stages = [{"type": "ACTIVATED"}, *([{"type": "TARGET_1_HIT"}] if t1 else []), {"type": "STOP_HIT"}]
    return {"idea_id": f"i{i}", "session": session, "family": family, "side": side, "kind": kind, "symbol": symbol,
            "tradingsymbol": ts, "provenance": provenance, "state": state, "paper_status": paper, "horizon_complete": complete, "path_json": json.dumps(path),
            "filter_reason": filtered, "net_rupees_1_lot": net, "stages_json": json.dumps(stages), "built_at": BUILT}


KEY = "BREAKOUT|index|call|bought"


def test_kinds_are_grouped_apart():
    rows = [rec(1), rec(2, ts="NIFTY26NOV24000PE"), rec(3, symbol="SBIN", ts="SBIN26NOV800CE"),
            rec(4, side="SELL"), rec(5, family="PULLBACK"), rec(6, kind="EQUITY", symbol="SBIN", ts="SBIN")]
    kinds = ar.group(rows)["kinds"]
    assert sorted(kinds) == sorted([KEY, "BREAKOUT|index|put|bought", "BREAKOUT|stock|call|bought",
                                    "BREAKOUT|index|call|sold", "PULLBACK|index|call|bought",
                                    "BREAKOUT|stock|shares|bought"])
    assert all(cells["sent"]["n"] == 1 for cells in kinds.values())


def test_sent_and_paper_never_mixed_and_only_scored_live_results_count():
    rows = [rec(1, net=1000), rec(2, net=-400, t1=False, state="STOP_HIT"),
            rec(3, sent=False, net=-200, t1=False, state="STOP_HIT"),
            rec(4, sent=True, filtered="loss_filter", net=300),            # held back: paper, never sent
            rec(5, provenance="REPLAY"), rec(6, provenance="TEST"),        # never a live record
            rec(7, state="PAPER_OPEN", paper="OPEN"), rec(8, state="NEVER_TRIGGERED", paper="NONE"),   # open / not traded
            rec(10, complete=False),                                       # horizon not over: never a result yet
            rec(9, net=None)]                                              # not priced after costs: left out
    cells = ar.group(rows)["kinds"][KEY]
    assert cells["sent"] == {"n": 2, "t1": 1, "net_rs": 600.0, "modelled": 0, "last": "2026-11-16"}
    assert cells["paper"]["n"] == 2 and cells["paper"]["t1"] == 1 and cells["paper"]["net_rs"] == 100.0


def test_under_the_minimum_no_rate_and_no_average():
    table = ar.group([rec(i) for i in range(12)])
    v = ar.view(table, KEY, 30)
    assert [c["text"] for c in v["chips"]] == ["Past sent alerts: not enough of this kind yet (12 of 30, to 16 Nov)"]
    words = v["chips"][0]["text"] + v["chips"][0]["title"]
    assert "not enough alerts of this kind yet (12 of 30)" in words
    assert "₹" not in words and "%" not in words and "target 1" not in words


def test_from_the_minimum_counts_and_average_after_costs_with_as_of():
    rows = [rec(i, net=1000, t1=True) for i in range(14)] + [rec(100 + i, net=-1000, t1=False, state="STOP_HIT")
                                                              for i in range(26)]
    rows += [rec(200 + i, sent=False, provenance="MODELLED") for i in range(3)]
    v = ar.view(ar.group(rows), KEY, 30)
    sent, paper = v["chips"]
    assert sent["text"] == "Past sent alerts: target 1 first 14 of 40, −₹300 a lot, to 16 Nov"
    assert paper["text"] == "Past paper alerts: not enough of this kind yet (3 of 30, to 16 Nov)"
    assert "after costs" in sent["title"] and "As of 17 Nov 20:10 IST." in sent["title"]
    assert "3 of them on a modelled premium" in sent["title"] and "Not a prediction" in sent["title"]
    assert v["as_of"] == BUILT


def test_no_record_and_unknown_kind_say_so():
    table = ar.group([rec(1)])
    for key in ("PULLBACK|stock|put|sold", None):
        v = ar.view(table, key, 30)
        assert [c["text"] for c in v["chips"]] == ["Past alerts of this kind: no record yet"]


def test_no_advice_words_and_no_grade_on_any_chip():
    tables = [ar.group([rec(i) for i in range(40)]), ar.group([rec(1)]), ar.group([])]
    for table in tables:
        for c in ar.view(table, KEY, 30)["chips"]:
            for text in (c["text"], c["title"]):
                assert not ADVICE.search(text), text
                assert "PROVEN" not in text and "edge" not in text.lower()


def test_item_kind_matches_the_record_kind():
    item = {"category": "OPTION_IDEA", "payload": {"idea_id": "x", "family": "BREAKOUT", "kind": "OPTION", "symbol": "NIFTY",
                                                    "contract": {"underlying": "NIFTY", "tradingsymbol": "NIFTY26NOV24000CE",
                                                                 "option_type": "CE"}}}
    assert ar.item_kind(item) == KEY == ar.record_kind(rec(1))
    sold = {"category": "OPTION_SELL_IDEA", "payload": {**item["payload"], "kind": "OPTION_SELL"}}
    assert ar.item_kind(sold) == "BREAKOUT|index|call|sold"
    assert ar.item_kind({"payload": {"idea_id": "y", "kind": "OPTION", "symbol": "NIFTY"}}) is None   # no family: no join


def test_min_n_is_validation_yaml_reporting_min_n():
    import yaml
    from ideas.family_evidence import VALIDATION_PATH
    assert ar.min_n() == int(yaml.safe_load(VALIDATION_PATH.read_text(encoding="utf-8"))["reporting"]["min_n"])


def _write(path, rows):
    from ideas.outcome_records import ensure_schema
    from ideas.paper_ledger import PaperLedger
    with PaperLedger(path).connect() as conn:
        ensure_schema(conn)
        for r in rows:
            conn.execute("INSERT OR REPLACE INTO idea_outcome_records (idea_id, session, provenance, family, side, kind, symbol, "
                         "tradingsymbol, state, path_json, filter_reason, net_rupees_1_lot, stages_json, paper_status, "
                         "horizon_complete, built_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'CLOSED',1,?)",
                         (r["idea_id"], r["session"], r["provenance"], r["family"], r["side"], r["kind"], r["symbol"],
                          r["tradingsymbol"], r["state"], r["path_json"], r["filter_reason"], r["net_rupees_1_lot"],
                          r["stages_json"], r["built_at"]))
        if hasattr(conn, "commit"):
            conn.commit()


def test_store_read_is_cached_on_the_store_change(tmp_path, monkeypatch):
    monkeypatch.setattr(ar, "_cache", {})
    path = tmp_path / "t-paper-ledger.sqlite3"
    assert ar.table(path) == {"kinds": {}, "as_of": None}   # no store yet: every alert says no record yet
    _write(path, [rec(1)])
    reads = []
    real = ar.read_rows
    monkeypatch.setattr(ar, "read_rows", lambda p: reads.append(p) or real(p))
    assert ar.refresh(path) and ar.refresh(path) and len(reads) == 1   # unchanged store: one read, then a stat
    _write(path, [rec(2)])
    assert ar.refresh(path) and len(reads) == 2
    item = {"category": "OPTION_IDEA", "payload": {"idea_id": "x", "family": "BREAKOUT", "kind": "OPTION", "symbol": "NIFTY",
                                                    "contract": {"tradingsymbol": "NIFTY26NOV24000CE"}}}
    assert ar.current_view(item)["chips"][0]["text"] == "Past sent alerts: not enough of this kind yet (2 of 30, to 16 Nov)"
    monkeypatch.setattr(ar, "read_rows", lambda p: (_ for _ in ()).throw(OSError("locked")))
    _write(path, [rec(3)])
    assert not ar.refresh(path) and ar.current_view(item) is None    # unreadable: no chip, never a stale one


def test_before_any_refresh_no_chip_is_drawn(monkeypatch):
    monkeypatch.setattr(ar, "_cache", {})
    assert ar.current_view({"payload": {"idea_id": "x"}}) is None


def test_ideas_card_and_alert_card_carry_the_chips_and_nothing_else_changes(monkeypatch):
    from ideas import desk_view
    from ideas.ideas import desk_action
    monkeypatch.setattr(ar, "_cache", {})
    item = {"event_id": "e1", "category": "OPTION_IDEA", "status": "PENDING_APPROVAL",
            "payload": {"idea_id": "x", "family": "BREAKOUT", "kind": "OPTION", "symbol": "NIFTY", "event_type": "NEW_IDEA",
                        "contract": {"underlying": "NIFTY", "tradingsymbol": "NIFTY26NOV24000CE", "option_type": "CE"}}}
    bare = desk_view.idea_row(dict(item), "items")
    assert "record" not in desk_action._alert_card(item)
    monkeypatch.setitem(ar._cache, "current", ar.group([rec(1)]))
    monkeypatch.setitem(ar._cache, "current_min_n", 30)
    row = desk_view.idea_row(dict(item), "items")
    assert row["chips"][:len(bare["chips"])] == bare["chips"]
    assert row["chips"][-1]["text"] == "Past sent alerts: not enough of this kind yet (1 of 30, to 16 Nov)"
    assert "As of 17 Nov 20:10 IST" in row["chips"][-1]["title"]
    assert (row["status"], row["band"], row.get("rank")) == (bare["status"], bare["band"], bare.get("rank"))
    assert desk_action._alert_card(item)["record"] == ["Past sent alerts: not enough of this kind yet (1 of 30, to 16 Nov)"]
    other = {**item, "payload": {**item["payload"], "family": "PULLBACK"}}
    assert desk_action._alert_card(other)["record"] == []   # read, no record of this kind: the face says "no record yet"
