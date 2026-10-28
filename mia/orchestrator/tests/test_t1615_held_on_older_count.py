"""T-1615: backtest_version_watch.todays_share counts the entries held on the older build's negative figure.

The count is read from the verdicts frozen into the stored idea events (the real save path, mode enforce_negative,
a gate cache built for an older config version). Synthetic bars, cells and ideas only (SIMULATED test data); nothing
reaches Kite or any network and nothing places orders.
"""
from datetime import datetime

from orchestrator import backtest_version_watch as watch
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, negative_store, scenario
from orchestrator.tests.test_t1358_older_version_hold import older_run  # noqa: F401


def _sessions(store) -> set:
    with store.connect() as conn:
        rows = conn.execute("SELECT at FROM idea_events").fetchall()
    return {datetime.fromisoformat(str(r[0]).replace("Z", "+00:00")).astimezone(IST).date() for r in rows}


def test_held_on_older_counts_the_stored_held_verdicts(tmp_path, older_run, monkeypatch):   # noqa: F811
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    assert created["neg1:NEW_IDEA"]["status"] == "HELD_BACKTEST"
    verdicts = [v for day in _sessions(store) for v in watch.todays_verdicts(store.connect, day)]
    held = [v for v in verdicts if watch.is_blind(v) and v.get("routing") == "HELD_BACKTEST"]
    counts = watch.todays_share(verdicts)
    assert counts["blind"] >= 1
    # T-2077 (owner 26 Oct 2026): the other blind entries are held too, as having no figure, not on the older one
    assert len(held) == counts["blind"] == 4
    assert counts["held_on_older"] == 1, (counts, [(v.get("event_id"), v.get("routing")) for v in verdicts])


def test_a_mismatch_held_for_another_reason_is_not_held_on_the_older_figure(tmp_path, older_run, monkeypatch):  # noqa: F811
    """Mode enforce holds every non-ELIGIBLE verdict: the blind entries are HELD_BACKTEST, but only the one whose older
    build was negative is 'held on the older figure'. Old code counted every held blind verdict (here 3, not 1)."""
    set_mode(monkeypatch, "enforce", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    assert created["good1:NEW_IDEA"]["status"] == "HELD_BACKTEST"               # older figure positive: held anyway
    verdicts = [v for day in _sessions(store) for v in watch.todays_verdicts(store.connect, day)]
    held_blind = [v for v in verdicts if watch.is_blind(v) and v.get("routing") == "HELD_BACKTEST"]
    assert len(held_blind) > 1
    assert watch.todays_share(verdicts)["held_on_older"] == 1
