"""T-3200 (owner 7 Nov 2026: "range of confidence"): the confidence label on every option idea alert, its table, its nightly
job and how it reaches the alert line (a label only: nothing reads it to decide)."""
from __future__ import annotations

from ideas import alert_budget
from ideas.alerts import alert_confidence as ac
from ideas.alerts import service as alert_service
from ideas.ideas import desk_action
from ideas.tests.test_t2014_side_cap_and_direction import _config, _option, _save, store  # noqa: F401

REAL = alert_budget.load_config()


# ── the confidence label ──
def _cells(wins_per_day=4, n_per_day=10, days=8, net=100.0, key="my stock cross|all|stock|CE") -> dict:
    return {key: {f"2026-10-{10 + d:02d}": [n_per_day, wins_per_day + (d % 2), net * n_per_day] for d in range(days)}}


def test_the_label_says_a_range_a_sample_and_sessions_never_a_promise():
    table = ac.build(_cells(), "2026-11-06")
    said = ac.label(table, "MY_EMA_9_20_45_BREAKOUT", ac.ALL_TIERS, False, "CE")
    low, high = said["band"]
    assert low % 5 == 0 and high % 5 == 0 and low <= 45 <= high and said["alerts"] == 80
    assert f"Right about {low}-{high} % on 80 like this" in said["line"] and "8 sessions" in said["line"] and "A label, not a promise" in said["line"] and "net +₹100 a lot" in said["line"]


def test_under_the_minimum_it_says_too_few_to_say():
    table = ac.build(_cells(n_per_day=2), "2026-11-06")
    said = ac.label(table, "MY_EMA_9_20_45_BREAKOUT", ac.ALL_TIERS, False, "CE")
    assert said["band"] is None and said["line"] == f"{ac.TOO_FEW}."
    assert ac.label(None, "X", ac.ALL_TIERS, True, "PE")["line"] == f"{ac.TOO_FEW}."


def test_a_thin_row_falls_to_its_own_stream_never_the_other():
    rows = [{"session": f"2026-10-{10 + d}", "group": "my index", "tier": "all", "is_index": False, "side": "CE", "t1": d % 2, "net_rs": 10.0} for d in range(6) for _ in range(10)]
    table = ac.build(ac.accumulate(rows), "x")
    assert ac.find(table, "my stock cross", "all", False, "CE")["bucket"] == "my *|all|stock|CE"
    assert ac.find(table, "staged", "all", False, "CE") is None


def test_the_label_has_a_regime_line_where_the_sample_allows():
    rows = [{"session": f"2026-10-{10 + d}", "group": "staged", "tier": "all", "is_index": False, "side": "CE", "t1": k < 4, "net_rs": 10.0, "regime": "up"} for d in range(6) for k in range(10)]
    table = ac.build(ac.accumulate(rows), "x")
    said = ac.label(table, "STAGED_BREAKOUT", ac.ALL_TIERS, False, "CE")["line"]
    assert "in up markets" in said and "sideways and down: too few to say" in said


def test_widening_widens():
    narrow = ac.summarise(next(iter(_cells().values())))
    wide = ac.summarise(next(iter(_cells().values())), widen=3.0)
    assert wide["band"][1] - wide["band"][0] > narrow["band"][1] - narrow["band"][0]


def test_the_forward_record_replaces_a_session_and_adds_new_ones():
    seed = {"s|t|stock|CE": {"2026-10-10": [10, 5, 0.0]}}
    merged = ac.merge(seed, {"s|t|stock|CE": {"2026-10-10": [12, 6, 0.0], "2026-11-09": [3, 1, 0.0]}})
    assert merged["s|t|stock|CE"] == {"2026-10-10": [12, 6, 0.0], "2026-11-09": [3, 1, 0.0]}
    assert ac.build(merged, "x")["sessions"] == 2


def test_the_nightly_job_counts_only_priced_live_rows(monkeypatch):
    from ideas import alert_confidence_job as job
    from ideas import paper_scores
    monkeypatch.setattr(paper_scores, "proof_provenance", lambda row: row["provenance"])
    monkeypatch.setattr("shared.contracts.provenance.counts_as_paper_proof", lambda p: True)
    rows = [{"idea_id": "a", "kind": "OPTION", "provenance": paper_scores.LIVE, "net_rupees_1_lot": 100.0, "tradingsymbol": "XCE", "session": "2026-11-09", "family": "STAGED_BREAKOUT", "symbol": "X"},
            {"idea_id": "b", "kind": "OPTION", "provenance": "REPLAY", "net_rupees_1_lot": 100.0, "tradingsymbol": "XCE", "session": "2026-11-09", "family": "STAGED_BREAKOUT", "symbol": "X"},
            {"idea_id": "c", "kind": "OPTION", "provenance": paper_scores.LIVE, "net_rupees_1_lot": None, "tradingsymbol": "XCE", "session": "2026-11-09", "family": "STAGED_BREAKOUT", "symbol": "X"}]
    got = job.forward_rows(rows, {"a"}, {"a": "C tight"}, {"2026-11-09": "up"})
    assert [(r["tier"], r["t1"], r["regime"]) for r in got] == [("all", True, "up"), ("C tight", True, "up")]


def test_the_nightly_job_writes_the_table_beside_the_ledger(store, tmp_path):  # noqa: F811
    from ideas import alert_confidence_job as job
    from ideas.paper_ledger import PaperLedger
    ledger = tmp_path / "o-paper-ledger.sqlite3"
    with PaperLedger(ledger).connect():
        pass
    assert job.main(["--session", "2026-11-09", "--db", str(store.database_path), "--ledger", str(ledger)]) == 0
    table = ac.read_table(ledger)
    assert table["as_of"] == "2026-11-09" and table["sessions"] >= 16     # no forward row yet: the seed alone
    assert job.main(["--session", "2026-11-09", "--db", str(tmp_path / "missing"), "--ledger", str(ledger)]) == job.EXIT_CONFIG_ERROR


def test_the_shipped_seed_gives_a_table():
    assert ac.SEED.exists()
    table = ac.read_table(None)
    assert table and table["sessions"] >= 16 and any(b.get("enough") for b in table["buckets"].values())


def test_the_label_reaches_the_alert_line_when_on(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**REAL, "alert_confidence": True})
    a = _option(1)
    _save(store, a)
    rows = [r for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50) if r["payload"].get("idea_id") == a.idea_id]
    assert any("Right" in line for line in rows[0]["payload"]["idea_lines"]) and rows[0]["payload"]["detail"][ac.DETAIL_KEY]["tier"] == ac.ALL_TIERS


def test_the_label_leaves_the_status_last_and_never_reads_ready(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**REAL, "alert_confidence": True})
    a = _option(1)
    _save(store, a)
    rows = [r for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50) if r["payload"].get("idea_id") == a.idea_id]
    said = desk_action.intake_verification(rows[0])
    assert said["ready"] is False and said["text"].index("A label, not a promise") < said["text"].index("Not verified: ")
