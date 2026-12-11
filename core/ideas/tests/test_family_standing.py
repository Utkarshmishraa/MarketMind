"""Paper only families (owner 19 Nov 2026 21:00): the shipped list, the automatic demotion rule, the promotion gate.

Fixed rows in a temporary paper ledger (SIMULATED); no clock, no network. Fails on the code before: no family_standing."""
from __future__ import annotations

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import pytest

from ideas import family_standing as fs
from ideas.ideas import card_readiness
from ideas.paper_ledger import PaperLedger
from shared.contracts.ideas_params import load_params


@pytest.fixture(autouse=True)
def _holding_config(monkeypatch):
    """The mechanics of the holds, on the file as it was while they were on (the shipped one lifts them, owner 11 Dec 2026)."""
    from pathlib import Path
    monkeypatch.setenv("MIA_FAMILY_STANDING_CONFIG", str(Path(__file__).parent / "fixtures" / "family_standing_holds.yaml"))

NOW = datetime(2026, 11, 19, 21, 0, tzinfo=timezone.utc)
FOUR = {"MY_DEMA_10_20_15_BREAKDOWN", "INTRADAY_44EMA_PULLBACK", "MY_EMA_9_20_30_BREAKOUT", "MY_EMA_9_20_45_BREAKOUT"}


def _days(n, first=9):
    return [f"2026-11-{first + i:02d}" for i in range(n)]


def _insert(ledger: PaperLedger, family: str, sessions: list[str], per_day: int, net) -> None:
    with ledger.connect() as conn:
        for si, session in enumerate(sessions):
            for k in range(per_day):
                value = net(si, k)
                conn.execute(
                    "INSERT INTO paper_ledger (idea_id, session, provenance, family, rule_version, gate_verdict, targets_json, "
                    "levels_valid, outcome, status, net_rupees_1_lot, net_r) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (f"{family}:{session}:{k}", session, "LIVE", family, "v1", "NONE", "[]", 1,
                     "T1_BEFORE_STOP" if value > 0 else "STOP_FIRST", "CLOSED", value, value / 2000))


@pytest.fixture()
def proof():
    return card_readiness.settings(load_params())


@pytest.fixture()
def ledger(tmp_path):
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    with ledger.connect():
        pass
    return ledger


def test_the_shipped_file_silences_exactly_the_three_losing_setups():
    cfg = fs.load(fs.DEFAULT_CONFIG)
    assert not cfg.problems and not cfg.edge_on and not cfg.auto
    assert set(cfg.owner) == {"MY_DEMA_10_20_15_BREAKDOWN", "MY_EMA_9_20_30_BREAKOUT", "MY_EMA_9_20_45_BREAKOUT"}
    assert all(v["decided"].startswith("owner, 11 Dec 2026") and v["basis"] for v in cfg.owner.values())


def test_the_holding_list_names_each_family_with_its_basis():
    cfg = fs.load()
    assert not cfg.problems and set(cfg.owner) == FOUR | {"MY_STRONG_RUNNING_TREND"}   # owner 11 Dec 2026: lost on recorded option quotes
    assert cfg.auto and cfg.since == "2026-11-09"
    assert all(v["decided"].startswith(("owner, 19 Nov 2026", "owner, 11 Dec 2026")) and v["basis"] for v in cfg.owner.values())


def test_the_automatic_rule_needs_the_sample_and_an_interval_wholly_below_zero(proof):
    losing = [{"family": "F", "provenance": "LIVE", "status": "CLOSED", "session": s, "outcome": "STOP_FIRST",
               "net_rupees_1_lot": -1000.0 - 40 * k} for s in _days(10) for k in range(4)]
    need_n, need_s = fs.need_of(proof)
    assert (need_n, need_s) == (30, 10)
    rec = fs.record_of(losing, "F", "2026-11-09")
    assert rec["n"] == 40 and rec["sessions"] == 10 and rec["ci"][1] < 0
    assert fs.measured_loss(rec, need_n, need_s)
    # one session short, or one idea short: no verdict (the sample minimum is never relaxed)
    assert not fs.measured_loss(fs.record_of([r for r in losing if r["session"] != "2026-11-18"], "F"), need_n, need_s)
    assert not fs.measured_loss(fs.record_of(losing[:29], "F"), need_n, need_s)
    # a loss whose interval reaches zero is not a measured loss
    mixed = [{**r, "net_rupees_1_lot": -50.0 if i % 2 else 900.0} for i, r in enumerate(losing)]
    assert not fs.measured_loss(fs.record_of(mixed, "F"), need_n, need_s)


def test_the_record_counts_only_live_closed_priced_rows_since_the_start(proof):
    rows = [{"family": "F", "provenance": "LIVE", "status": "CLOSED", "session": "2026-11-05", "net_rupees_1_lot": -9.0},
            {"family": "F", "provenance": "REPLAY", "status": "CLOSED", "session": "2026-11-10", "net_rupees_1_lot": -9.0},
            {"family": "F", "provenance": "LIVE", "status": "OPEN", "session": "2026-11-10", "net_rupees_1_lot": -9.0},
            {"family": "F", "provenance": "LIVE", "status": "CLOSED", "session": "2026-11-10", "net_rupees_1_lot": None},
            {"family": "G", "provenance": "LIVE", "status": "CLOSED", "session": "2026-11-10", "net_rupees_1_lot": -9.0},
            {"family": "F", "provenance": "LIVE", "status": "CLOSED", "session": "2026-11-10", "net_rupees_1_lot": -3.0}]
    assert fs.record_of(rows, "F", "2026-11-09")["n"] == 1
    assert fs.record_of(rows, "H", "2026-11-09") is None


def test_the_lines_say_the_measured_record_and_what_promotion_takes(proof):
    rec = {"n": 138, "sessions": 6, "mean_net": -1024.0, "t1_share": 0.17, "ci": (-1422.0, -627.0), "by_session": {}}
    assert fs.record_line(rec) == "138 ideas, 17 % reached target 1, −₹1,024 per lot after costs, no edge"
    assert fs.record_line(None).startswith("Not measured yet")
    line = fs.promote_line(proof, 30)
    assert "at least 30 priced ideas over 10 or more trading days" in line and "above zero" in line


def test_nightly_demotion_appends_a_row_and_never_touches_the_owners_list(ledger, proof):
    cfg = fs.load()
    _insert(ledger, "STAGED_BREAKDOWN", _days(10), 4, lambda si, k: -1000.0 - 40 * k)          # a measured loss
    _insert(ledger, "STAGED_BREAKOUT", _days(10), 4, lambda si, k: 100.0 if (si + k) % 2 else -90.0)   # no verdict
    _insert(ledger, "MY_DEMA_10_20_15_BREAKDOWN", _days(10), 4, lambda si, k: -1000.0)         # the owner's list: not written
    wrote = fs.refresh(ledger, proof, cfg, NOW)
    assert [(w["family"], w["state"]) for w in wrote] == [("STAGED_BREAKDOWN", fs.PAPER_ONLY)]
    got = fs.paper_families(ledger, cfg)
    assert got["STAGED_BREAKDOWN"]["source"] == fs.AUTO and got["MY_DEMA_10_20_15_BREAKDOWN"]["source"] == fs.OWNER
    assert "STAGED_BREAKOUT" not in got
    assert fs.refresh(ledger, proof, cfg, NOW) == []           # idempotent: one row, not one a night
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError), ledger.connect() as conn:   # append-only
        conn.execute("DELETE FROM family_standing")


def test_a_demoted_family_comes_back_only_when_the_gate_passes_on_later_days(ledger, proof):
    cfg = fs.load()
    _insert(ledger, "F1", _days(10), 4, lambda si, k: -1000.0 - 40 * k)
    assert [w["state"] for w in fs.refresh(ledger, proof, cfg, NOW)] == [fs.PAPER_ONLY]
    # a better looking week, too short for the gate: still paper only
    _insert(ledger, "F1", _days(3, first=19), 4, lambda si, k: 400.0 + 10 * k)
    assert fs.refresh(ledger, proof, cfg, NOW) == [] and "F1" in fs.paper_families(ledger, cfg)
    # ten later days with a positive result after costs on every day: the gate passes, the family is promoted
    _insert(ledger, "F1", [f"2026-12-{d:02d}" for d in range(1, 11)], 4, lambda si, k: 300.0 + 20 * k + 5 * si)
    (back,) = fs.refresh(ledger, proof, cfg, NOW)
    assert (back["family"], back["state"]) == ("F1", fs.LIVE) and "F1" not in fs.paper_families(ledger, cfg)
    # what it lost before the gate let it back never demotes it again
    assert fs.refresh(ledger, proof, cfg, NOW) == []


@pytest.mark.parametrize("reader", ["paper_families", "views"])
def test_external_wal_demotion_and_promotion_refresh_the_reader(ledger, proof, reader):
    """T-4406: jobs writes independently; its local cache clear cannot reach the ideas service."""
    cfg = fs.Config(auto=True)

    def append(state):
        with ledger.connect() as conn:
            conn.execute(
                "INSERT INTO family_standing (family, state, decided_at, session, reason) VALUES (?,?,?,?,?)",
                ("F1", state, NOW.isoformat(), "2026-11-18", "synthetic standing"))

    def read():
        return (fs.paper_families(ledger, cfg) if reader == "paper_families"
                else fs.views(ledger, cfg, proof))

    with ledger.connect() as conn:
        conn.executescript(fs.TABLE)
        conn.execute("PRAGMA wal_autocheckpoint=0")
    # A separate thread gets a separate pooled connection, retained until both reads finish.
    with ThreadPoolExecutor(max_workers=1) as writer:
        assert "F1" not in read()
        stamp = ledger.database_path.stat().st_mtime_ns
        writer.submit(append, fs.PAPER_ONLY).result()
        assert ledger.database_path.stat().st_mtime_ns == stamp
        assert read()["F1"]["source"] == fs.AUTO
        writer.submit(append, fs.LIVE).result()
        assert ledger.database_path.stat().st_mtime_ns == stamp
        assert "F1" not in read()


def test_external_wal_results_refresh_the_displayed_record(ledger, proof):
    """The standing need not change for newly priced ideas to invalidate its displayed record."""
    cfg = fs.load()
    family = "MY_DEMA_10_20_15_BREAKDOWN"
    with ledger.connect() as conn:
        conn.execute("PRAGMA wal_autocheckpoint=0")
    with ThreadPoolExecutor(max_workers=1) as writer:
        assert fs.views(ledger, cfg, proof)[family]["record"].startswith("Not measured yet")
        stamp = ledger.database_path.stat().st_mtime_ns
        writer.submit(_insert, ledger, family, ["2026-11-20"], 1, lambda *_: -1000.0).result()
        assert ledger.database_path.stat().st_mtime_ns == stamp
        assert fs.views(ledger, cfg, proof)[family]["record"].startswith("1 ideas")


def test_the_gate_fails_closed_without_a_record_and_on_one_dominating_day(proof):
    assert not fs.gate_passed(None, proof)
    rows = [{"family": "F", "provenance": "LIVE", "status": "CLOSED", "session": s, "net_rupees_1_lot": 500.0}
            for s in _days(10) for _ in range(3)]
    assert fs.gate_passed(fs.record_of(rows, "F"), proof)
    heavy = rows + [{**rows[0], "session": "2026-11-09"} for _ in range(30)]
    assert not fs.gate_passed(fs.record_of(heavy, "F"), proof)     # one day over 20 % of the ideas


def test_view_of_gives_the_page_and_the_day_review_their_words(ledger, proof):
    cfg = fs.load()
    rows = [{"family": "MY_DEMA_10_20_15_BREAKDOWN", "provenance": "LIVE", "status": "CLOSED", "session": s,
             "outcome": "STOP_FIRST", "net_rupees_1_lot": -1000.0} for s in _days(6) for _ in range(5)]
    view = fs.view_of("MY_DEMA_10_20_15_BREAKDOWN", cfg, {}, rows, proof)
    assert view["label"] == "Paper only: no edge yet" and view["source"] == fs.OWNER
    assert view["record"].startswith("30 ideas") and "per lot after costs, no edge" in view["record"]
    assert view["promote"].startswith("Needs a variant") and view["gate"] == "Does not pass the gate yet"
    assert fs.view_of("STAGED_BREAKOUT", cfg, {}, rows, proof) is None
    assert fs.view_of("MY_DEMA_10_20_15_BREAKDOWN", cfg, {}, None, proof)["record"].startswith("Not measured yet")


def test_a_broken_config_pauses_nothing_and_says_why(tmp_path):
    bad = tmp_path / "c.yaml"
    bad.write_text("paper_only: [{family: A, decided: x}, {family: A, decided: y}]\n", encoding="utf-8")
    cfg = fs.load(bad)
    assert cfg.owner == {} and cfg.problems


def test_the_gate_reads_only_the_paper_only_period_of_an_owner_family(proof):
    fam = "MY_DEMA_10_20_15_BREAKDOWN"
    cfg = fs.load()
    before = [{"family": fam, "provenance": "LIVE", "status": "CLOSED", "session": s, "net_rupees_1_lot": -1000.0}
              for s in _days(6) for _ in range(5)]
    later = [{"family": fam, "provenance": "LIVE", "status": "CLOSED", "session": f"2026-12-{d:02d}", "net_rupees_1_lot": 400.0 + k}
             for d in range(1, 11) for k in range(4)]
    assert fs.view_of(fam, cfg, {}, before + later, proof)["gate"] == "Passes the gate: ready to be promoted"
    assert fs.view_of(fam, cfg, {}, before, proof)["gate"] == "Does not pass the gate yet"


def test_ideas_holds_back_what_was_never_takeable_and_keeps_a_sent_card(proof):
    from ideas import desk_view
    cfg = fs.load()
    rows = [{"family": "MY_EMA_9_20_30_BREAKOUT", "provenance": "LIVE", "status": "CLOSED", "session": s,
             "outcome": "STOP_FIRST", "net_rupees_1_lot": -700.0} for s in _days(8) for _ in range(7)]
    view = fs.view_of("MY_EMA_9_20_30_BREAKOUT", cfg, {}, rows, proof)
    paper = {"kind": "idea", "family": "MY_EMA_9_20_30_BREAKOUT", "band": "watch", "status": "Paper", "lines": ["x"]}
    sent = {"kind": "idea", "family": "MY_EMA_9_20_30_BREAKOUT", "band": "act", "status": "Ready", "lines": []}
    other = {"kind": "idea", "family": "STAGED_BREAKOUT", "band": "watch", "status": "Watch", "lines": []}
    standing = {"MY_EMA_9_20_30_BREAKOUT": view}
    assert desk_view.held_back(paper, standing)
    assert not desk_view.held_back(sent, standing) and not desk_view.held_back(other, standing)
    for row in ({"kind": "setup", "band": "info", "status": "Not alerted"}, {"kind": "strategy", "band": "watch"},
                {"kind": "alert", "band": "info", "status": "New", "held_back": True}):
        assert desk_view.held_back(row)
    assert not desk_view.held_back({"kind": "setup", "band": "info", "status": "Ended"})


def test_the_day_review_labels_a_paper_only_card_only_on_sessions_after_the_decision(ledger):
    from ideas import day_review
    _insert(ledger, "MY_DEMA_10_20_15_BREAKDOWN", _days(6), 5, lambda si, k: -1000.0)
    card = {"family": "MY_DEMA_10_20_15_BREAKDOWN"}
    same_day, next_day, other = [dict(card)], [dict(card)], [{"family": "STAGED_BREAKOUT"}]
    day_review._paper_only_labels(same_day, ledger, "2026-11-19")      # alerted as before: the decision came that evening
    day_review._paper_only_labels(next_day, ledger, "2026-11-20")
    day_review._paper_only_labels(other, ledger, "2026-11-20")
    assert "paper_only" not in same_day[0] and "paper_only" not in other[0]
    assert next_day[0]["paper_only"]["label"] == "Paper only: no edge yet"
    assert next_day[0]["state_words"] == "Paper only: no edge yet" and "state_words" not in same_day[0]
    assert next_day[0]["paper_only"]["record"].startswith("30 ideas") and next_day[0]["paper_only"]["promote"]


def test_the_nightly_ledger_run_applies_the_rule_and_states_a_failure(ledger, monkeypatch):
    from ideas import paper_ledger
    _insert(ledger, "STAGED_BREAKDOWN", _days(10), 4, lambda si, k: -1000.0 - 40 * k)
    out = [{"rows": 1}]
    paper_ledger._family_standing(ledger, out)
    assert out[0]["family_standing"] == [("STAGED_BREAKDOWN", fs.PAPER_ONLY)]
    monkeypatch.setattr(fs, "refresh", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    out = [{"rows": 1}]
    paper_ledger._family_standing(ledger, out)
    assert out[0]["family_standing_error"] == "ValueError"      # said in the run summary, never hidden


def test_the_served_ideas_view_leaves_out_and_counts_what_was_never_takeable():
    from ideas import desk_view
    result = {"queue": {"why_none": {"lane_rows": [
        {"trigger_id": "a", "symbol": "SIMSTOCK", "side": "CE", "status": "Not alerted", "words": "spread 1.3% (max 1%)"},
        {"trigger_id": "b", "symbol": "SIMCO", "side": "PE", "status": "Missed", "words": "seen late"}]}}}
    body = desk_view.build(result, only_takeable=True)
    assert [r["key"] for r in body["rows"]] == ["lane:b"]
    assert next(k for k in body["kpis"] if k["key"] == "held")["value"] == "1"
