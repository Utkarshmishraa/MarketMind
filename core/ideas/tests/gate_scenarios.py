"""Shared backtest-gate test scenarios (moved here from the deleted holding-mode tests, T-3591).

``cells`` / ``older_run``: gate caches with an eligible X cell, a negative STAGED_BREAKDOWN X cell and a positive
STAGED_BREAKDOWN Y cell (newest run for the live version, or for an older one). ``negative_store``: a live idea store
with daily bars for X, Y and Z and the night's verdict file published from them. ``held_before_d013``: cards stored
HELD_BACKTEST the way the deleted holding modes (enforce_negative, T-1357) stored them before D-011 / D-013; the
history readers (Desk held list, held approval window, idea status, live quotes) still read such rows.
SIMULATED cells, bars and ideas only; no Kite, no network, no orders.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime

import pytest

from ideas.ideas.backtest_gate import NEGATIVE_EXPECTANCY_HOLD
from ideas.ideas.series import IST
from ideas.inbox import HELD_BACKTEST
from ideas.tests.test_backtest_gate import DECISION, VIX, daily, good_cell, idea, live_store
from ideas.tests.verdict_file import publish
from shared.contracts.backtest_verdict import finite, hold_figures, rate_text

# the owner's live example of 22 Oct (STAGED_BREAKDOWN): n 406, T1 59% vs break-even 71%, -211 after costs, -391 stressed
NEGATIVE = dict(family="STAGED_BREAKDOWN", n=406, t1_rate=0.59, break_even_t1_rate=0.71, expectancy=-211.0,
                ci_low=-300.0, stressed_expectancy=-391.0, sessions=120)
POSITIVE_UNPROVEN = dict(symbol="Y", family="STAGED_BREAKDOWN", expectancy=150.0, stressed_expectancy=40.0)
OLD = "old000000001"
LABEL = f"previous build {OLD} (as of 2026-09-30)"


@pytest.fixture
def cells(gate_root):
    """A second COMPLETE run (the newest) with the eligible X cell, a negative STAGED_BREAKDOWN X cell and a positive
    STAGED_BREAKDOWN Y cell (UNPROVEN family: HOLD verdict, positive figure). Symbol Z has no cell."""
    store = gate_root["store"]
    run_id = store.begin_run(gate_root["version"])
    store.finish_run(run_id, gate_root["version"], [good_cell(), good_cell(**NEGATIVE), good_cell(**POSITIVE_UNPROVEN)],
                     [], trials=1)
    with store.connect() as conn:
        conn.execute("UPDATE runs SET finished_at = ?", ("2026-09-30T13:00:00+00:00",))
    return gate_root


@pytest.fixture
def older_run(gate_root):
    """The newest COMPLETE run was built for an older config version (a deploy changed the code afterwards): the
    eligible X cell, a negative STAGED_BREAKDOWN X cell and a positive STAGED_BREAKDOWN Y cell, all for OLD only."""
    store = gate_root["store"]
    run_id = store.begin_run(OLD)
    store.finish_run(run_id, OLD, [good_cell(), good_cell(**NEGATIVE), good_cell(**POSITIVE_UNPROVEN)], [], trials=1)
    with store.connect() as conn:
        conn.execute("UPDATE runs SET finished_at = ?", ("2026-09-30T13:00:00+00:00",))
    assert store.latest_run("COMPLETE")["config_version"] == OLD != gate_root["version"]
    return gate_root


def negative_store(path):
    """The live store with X, Y and Z daily bars and the night's verdict file published from them."""
    store = live_store(path, verdicts=False)
    for symbol in ("Y", "Z"):
        store.upsert_daily_bars(symbol, daily(2600, -2))
    import os
    if os.getenv("MIA_BACKTEST_DATA_DIR"):
        publish(DECISION, store=store, bars={"INDIA VIX": VIX})
    return store


def by_key(created):
    return {c["payload"]["idea_id"] + ":" + c["payload"]["event_type"]: c for c in created}


def scenario(stop: bool = False):
    neg = idea("STAGED_BREAKDOWN", "PE", idea_id="neg1")
    if stop:
        neg.emit("STOP_HIT", datetime(2026, 10, 1, 11, 30, tzinfo=IST), 42.0, return_pct=-17.65)
    return [idea("INTRADAY_BREAKDOWN", "PE", idea_id="good1"),            # ELIGIBLE, positive
            neg,                                                          # negative expectancy after costs
            idea("STAGED_BREAKDOWN", "PE", idea_id="pos1", symbol="Y"),   # HOLD (UNPROVEN) with a positive figure
            idea("STAGED_BREAKDOWN", "PE", idea_id="unk1", symbol="Z")]   # HOLD without any figure (no cell)


def alert_events(path, event_id):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT action FROM alert_events WHERE producer_ref = ?", (event_id,)).fetchall()
    finally:
        conn.close()


def old_hold_record(entry_event_id: str, verdict: dict) -> dict:
    """payload.backtest_hold as the deleted enforce_negative mode stored it (T-1357 / T-2010): the first negative
    figure (expectancy, upper bound, stressed) names the hold."""
    figures = hold_figures(verdict)
    record = {"gate": "BACKTEST", "status": HELD_BACKTEST, "held_by_event_id": entry_event_id,
              "mode": "enforce_negative", "code": verdict.get("code"), "reason": verdict.get("reason"),
              "figures": figures}
    for key, what in (("expectancy", "backtest expectancy after costs"),
                      ("ci_high", "backtest upper confidence bound of the expectancy after costs"),
                      ("stressed_expectancy", "backtest stressed expectancy (costs x2)")):
        value = finite(verdict.get(key))
        if value is not None and value < 0:
            record.update(code=NEGATIVE_EXPECTANCY_HOLD, reason=f"{what} {value:,.0f} rupees per lot is negative "
                                                                f"(n {figures.get('n')}{rate_text(figures)})")
            break
    return record


@contextmanager
def held_before_d013(store, *idea_ids: str):
    """Inside the block, every new card of ``idea_ids`` is stored HELD_BACKTEST with its payload.backtest_hold, as the
    holding modes stored the cards held before D-011 (history rows; the append-only event detail is left as saved)."""
    held_by: dict[str, str] = {}
    real = store.inbox.accept_in

    def accept_in(conn, **row):
        payload = row.get("payload") or {}
        if payload.get("idea_id") in idea_ids:
            entry = held_by.setdefault(payload["idea_id"], row["event_id"])
            verdict = payload.get("backtest_gate") or {}
            record = old_hold_record(entry, verdict)
            row = {**row, "payload": {**payload, "backtest_hold": record,
                                      "backtest_gate": {**verdict, "routing": HELD_BACKTEST}}, "status": HELD_BACKTEST}
        return real(conn, **row)
    store.inbox.accept_in = accept_in
    try:
        yield
    finally:
        store.inbox.accept_in = real


def save_held(store, ideas, held: tuple[str, ...] = ("neg1",)):
    """save_ideas with the negative-expectancy idea of ``scenario`` stored as a card held before D-013."""
    with held_before_d013(store, *held):
        return store.save_ideas(ideas)
