"""T-3310 (owner 12 Nov 2026: "check other such eligible candidates and make sure their alerts reach the Desk on priority"):
the ONE eligibility rule of the paper priority list and its nightly step (backtest/research/priority.py, run by the
lane_scorecard job after the session card). SIMULATED rows, a fake stress replay, no Kite, no clock of its own.

Old behaviour: no rule and no list; nothing re-scored the setups on their paper record, so a setup could neither be promoted
nor dropped. Pinned here: every check of the rule (trades, sessions, stress coverage, paper and stress net, both periods,
worst day), PROVEN only above the proven block, a modelled fill never counts, the night replays only sessions it has not
seen, a trade held overnight is not judged, the list is written with each entry's evidence, and promotion / demotion
follow the record with no code change."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from backtest.research import priority as pr

RULE = {"lookback_sessions": 40.0, "min_trades": 30.0, "min_sessions": 5.0, "min_stress_coverage": 0.8,
        "max_worst_day_share": 0.5, "valid_sessions": 2.0, "proven": {"min_trades": 100.0, "min_sessions": 20.0, "min_t": 3.0}}


def sessions(n: int, start: date = date(2026, 10, 1)) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


def row(i: int, session: str, family: str = "MY_GOOD", net: float = 500.0, **over) -> dict:
    return {"idea_id": f"{family}-{session}-{i}", "session": session, "family": family, "provenance": "LIVE", "kind": "OPTION",
            "status": "CLOSED", "entry_fill_basis": "LANE_ASK", "net_rupees_1_lot": net, "symbol": "NIFTY",
            "tradingsymbol": "NIFTY26N1825300CE", "entry_at": f"{session}T10:15:00+05:30",
            "exit_at": f"{session}T15:10:00+05:30", "entry_fill": 100.0, "card_entry": 100.0, "stop": 80.0,
            "target_1": 140.0, "lot_size": 75.0, **over}


def record(family="MY_GOOD", days=8, per_day=5, net=500.0, stress=300.0):
    rows = [row(i, s, family, net) for s in sessions(days) for i in range(per_day)]
    return rows, {r["idea_id"]: stress for r in rows}


def test_committed_rule_reads_and_is_labelled_in_the_registry():
    rule = pr.load_rule()
    assert rule == RULE
    text = (pr.ALERTS_YAML.parent / "settings_registry.yaml").read_text(encoding="utf-8")
    block = text[text.index("- id: alerts.priority_list"):][:3000]
    assert "status: UNCALIBRATED" in block and "path: priority_list" in block


def test_a_setup_that_holds_up_under_stress_is_listed_as_small_edge():
    rows, stress = record()
    m = pr.measure(rows, stress)["MY_GOOD"]
    assert (m["trades"], m["sessions"], m["stress_judged"], m["win_pct"]) == (40, 8, 40, 100.0)
    assert m["periods"]["earlier"]["stress"] == 6000.0 and m["periods"]["later"]["stress"] == 6000.0
    verdict = pr.judge(m, RULE)
    assert verdict["grade"] == pr.LEADER and verdict["listed"]
    assert any("at least 100 trades" in f for f in verdict["failing"])   # why it is not PROVEN


@pytest.mark.parametrize("change, failing", [
    (lambda rows, stress: (rows[:25], stress), "at least 30 trades judged under stress"),
    (lambda rows, stress: ([dict(r, session="2026-10-01") for r in rows], stress), "at least 5 sessions"),
    (lambda rows, stress: (rows, {k: (None if i % 3 == 0 else v) for i, (k, v) in enumerate(stress.items())}),
     "stress replay covers 80% of its trades"),
    (lambda rows, stress: (rows, {k: -50.0 for k in stress}), "stress net above zero"),
    (lambda rows, stress: ([dict(r, net_rupees_1_lot=-10.0) for r in rows], stress), "paper net above zero"),
    # the later half loses: earlier +6000, later -1000
    (lambda rows, stress: (rows, {k: (300.0 if k.split("-", 1)[1] < "2026-10-05" else -50.0) for k in stress}),
     "both periods above zero under stress"),
    # one day loses more than half of the whole stress net: net 12000 - 9000 = 3000, the bad day -7500
    (lambda rows, stress: (rows, {k: (-1500.0 if "2026-10-08" in k else v) for k, v in stress.items()}),
     "worst day loses at most 50% of the stress net"),
])
def test_each_check_of_the_rule_can_keep_a_setup_off(change, failing):
    rows, stress = change(*record())
    verdict = pr.judge(pr.measure(rows, stress)["MY_GOOD"], RULE)
    assert verdict["grade"] == pr.NOT_LISTED and not verdict["listed"]
    assert failing in verdict["failing"]


def test_proven_needs_the_proven_block():
    days = sessions(25)
    rows = [row(i, s, net=500.0) for s in days for i in range(5)]
    stress = {r["idea_id"]: 300.0 + (i % 5) * 10 for i, r in enumerate(rows)}   # spread so t is defined
    verdict = pr.judge(pr.measure(rows, stress)["MY_GOOD"], RULE)
    assert verdict["grade"] == pr.STRONG


def test_a_modelled_fill_never_counts():
    assert pr.is_proof(row(1, "2026-10-01"))
    assert not pr.is_proof(row(1, "2026-10-01", entry_fill_basis="FALLBACK"))
    assert not pr.is_proof(row(1, "2026-10-01", provenance="REPLAY"))


def test_the_night_replays_only_new_rows_and_never_judges_an_overnight_hold(tmp_path):
    calls = []

    def fake(alerts, session, data_dir, models):
        calls.append([a["trigger_id"] for a in alerts])
        assert models == ("stress",)
        return {a["trigger_id"]: {"stress": {"net": 111.0, "result": "TARGET"}} for a in alerts}

    day = "2026-10-01"
    rows = [row(1, day), row(2, day, exit_at="2026-10-02T09:20:00+05:30")]
    got = pr.stress_of_session(rows, day, tmp_path, tmp_path / "stress", simulate=fake)
    assert got == {rows[0]["idea_id"]: 111.0, rows[1]["idea_id"]: None}
    assert calls == [[rows[0]["idea_id"]]]
    kept = json.loads((tmp_path / "stress" / f"{day}.json").read_text(encoding="utf-8"))
    assert kept["rows"][rows[1]["idea_id"]]["reason"] == pr.OVERNIGHT
    again = pr.stress_of_session(rows, day, tmp_path, tmp_path / "stress", simulate=fake)
    assert again == got and len(calls) == 1   # nothing replayed twice
    more = rows + [row(3, day)]
    pr.stress_of_session(more, day, tmp_path, tmp_path / "stress", simulate=fake)
    assert calls[-1] == [more[2]["idea_id"]]


def _ledger(path, rows):
    from ideas.paper_ledger import COLUMNS, PaperLedger
    with PaperLedger(path).connect() as conn:
        for r in rows:
            full = {c: None for c in COLUMNS}
            full.update({"rule_version": "v1", "gate_verdict": "NONE", "targets_json": "[]", "levels_valid": 1,
                         "outcome": "EXPIRED", "basis": "PAPER"})
            full.update({k: v for k, v in r.items() if k in COLUMNS})
            conn.execute(f"INSERT INTO paper_ledger ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                         [full[c] for c in COLUMNS])


def test_nightly_list_promotes_and_demotes_with_no_code_change(tmp_path, monkeypatch):
    from backtest.research import scorecard
    stress_net = {"value": 300.0}
    monkeypatch.setattr(scorecard, "simulate", lambda alerts, session, data_dir, models: {
        a["trigger_id"]: {"stress": {"net": stress_net["value"] if a["trigger_id"].startswith("MY_GOOD") else -200.0}}
        for a in alerts})
    good, _ = record()
    bad, _ = record("STAGED_BREAKOUT", net=-100.0)
    ledger = tmp_path / "ledger.sqlite3"
    _ledger(ledger, good + bad + [row(9, "2026-10-08", "MY_GOOD", entry_fill_basis="FALLBACK")])
    out = tmp_path / "scorecards"
    body = pr.run("2026-10-08", ledger, tmp_path, out)
    on_disk = json.loads((out / pr.FILE_NAME).read_text(encoding="utf-8"))
    assert on_disk["listed"] == body["listed"]
    assert [e["family"] for e in body["listed"]] == ["MY_GOOD"]
    entry = body["listed"][0]
    # T-3364: its own paper words, never the library's SMALL EDGE, and how many setups it was picked from
    assert entry["label"] == "Priority: paper leader (best of 2 setups compared on paper, luck not ruled out)"
    assert entry["grade"] == "PAPER LEADER" and "EDGE" not in entry["label"].upper()
    assert "40 paper trades over 8 sessions" in entry["evidence"] and "under stress Rs +12,000" in entry["evidence"]
    assert body["session"] == "2026-10-08" and body["valid_until"] > "2026-10-08"
    assert {s["family"]: s["grade"] for s in body["setups"]} == {"MY_GOOD": pr.LEADER, "STAGED_BREAKOUT": pr.NOT_LISTED}
    # the record turns: the cached stress replay is cleared, the next night drops the setup by itself
    for f in (out / pr.STRESS_DIR).glob("*.json"):
        f.unlink()
    stress_net["value"] = -10.0
    assert pr.run("2026-10-08", ledger, tmp_path, out)["listed"] == []
    assert json.loads((out / pr.FILE_NAME).read_text(encoding="utf-8"))["listed"] == []


def test_an_invalid_rule_writes_no_list(tmp_path):
    bad = tmp_path / "alerts.yaml"
    bad.write_text("priority_list: {min_trades: 30}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pr.load_rule(bad)
    with pytest.raises(ValueError):
        pr.run("2026-10-08", tmp_path / "none.sqlite3", tmp_path, tmp_path / "out", bad)
    assert not (tmp_path / "out" / pr.FILE_NAME).exists()
