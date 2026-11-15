"""T-2688 (owner decision 2 Nov 2026 night, 2 Nov alerts-vs-trades review: "I take ready cards and the stock moves the
opposite way"): an idea type (family + side + segment kind) is WATCH ONLY until its paper record in the ONE paper ledger
is positive after costs over at least card_readiness.type_proof_min_ideas (30) priced ideas. D-013 (owner 12 Nov 2026:
no alert blocked for backtest or proof reasons): the verdict is now a plain line on the card and its alert (idea_lines);
the card is Ready when its live checks pass, and the verify route no longer refuses on it.

Old code: a card of a type with 412 paper ideas averaging −₹210 after costs was Ready to take and approvable.
SIMULATED ledger rows and cards, fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime

import pytest

from ideas.ideas import card_readiness, desk_action
from shared.contracts.ideas_params import load_params
from shared.session import IST
from ideas.paper_ledger import COLUMNS, PaperLedger, ledger_path
from ideas.paper_scores import type_records, type_records_of
from ideas.tests.proof_fixtures import figures, with_days
from ideas.tests.test_t2111_desk_action import take_card
from ideas.tests.test_t362_fail_closed import app, verify, seed  # noqa: F401

NOW = datetime(2026, 11, 2, 11, 0, tzinfo=IST)
STAGED = ("STAGED_BREAKOUT", "BUY", "OPTION")
WHY_412 = ("Type not proven yet: 412 paper ideas, -0.21 R, −₹210 avg, but the rupee average after costs is not "
           "positive and the R average after costs is not positive")
# T-2878: the backtest rows the proof rule reads (a CE row of the family that makes money after costs supports it)
SUPPORTED = [{"family": "STAGED_BREAKOUT", "side": "CE", "trades": 1200, "expectancy_rs": 40.0,
              "certification": "NOT_CERTIFIED"}]


def rec(n: int, rupees: float, r: float | None = None) -> dict:
    """A type record as paper_scores.type_records gives it (R mean defaults to the rows' net / 1000, as ``row``; T-2766:
    spread over 10 trading days)."""
    return with_days({"n": n, "mean_net_rupees": rupees, "mean_net_r": round(rupees / 1000, 4) if r is None else r})


def row(i: int, net: float, family="STAGED_BREAKOUT", side="BUY", kind="OPTION", provenance="LIVE",
        status="CLOSED", fill="ALERT_QUOTE") -> dict:
    base = {c: None for c in COLUMNS}   # T-2642 Part 8: an option priced from a recorded quote (a live-data paper outcome)
    base.update(idea_id=f"{family}-{side}-{kind}-{provenance}-{i}", session=f"2026-10-{1 + i % 10:02d}", provenance=provenance,
                basis="PAPER", family=family, rule_version="v1", gate_verdict="NONE", targets_json="[]",
                levels_valid=1, kind=kind, side=side, entry_fill_basis=fill, outcome="STOP_FIRST" if net < 0 else "T1_BEFORE_STOP",
                status=status, net_rupees_1_lot=net if status == "CLOSED" else None,
                net_r=(net / 1000) if status == "CLOSED" else None)
    return base


@pytest.fixture
def cfg() -> dict:
    return card_readiness.settings(load_params())


def _verdict(records, cfg, idea=None, card=None, families=SUPPORTED):
    card = card or take_card()
    fact = card_readiness.annotate(card, idea or {"family": "STAGED_BREAKOUT", "side": "BUY", "kind": "OPTION",
                                                  "events": []}, NOW, cfg, None, records, families)
    return fact, desk_action.verdict({**card, card_readiness.NOW_KEY: fact}, "items")


def test_the_thresholds_are_named_settings(cfg):
    assert cfg["type_proof_min_ideas"] == 30 and cfg["type_proof_min_mean_net_rupees"] == 0.0


def test_the_record_reads_the_ledgers_own_net_after_costs():
    rows = [row(i, -210.0) for i in range(412)] + [row(0, 999.0, provenance="REPLAY"),
                                                   row(1, 0.0, status="OPEN")]
    out = type_records(rows)
    assert list(out) == [STAGED] and figures(out[STAGED]) == {"n": 412, "mean_net_rupees": -210.0, "mean_net_r": -0.21}
    assert len(out[STAGED]["sessions"]) == 10 and sum(map(len, out[STAGED]["sessions"].values())) == 412


def _ready_with_line(out: dict, words: str) -> bool:
    """D-013: the card is Ready and states the proof verdict as one of its lines."""
    return out["desk_action"] == desk_action.TAKE and any(words in line for line in out.get("idea_lines") or [])


def test_an_unproven_type_is_ready_with_the_reason_as_a_line(cfg):
    fact, out = _verdict({STAGED: rec(412, -210.0)}, cfg)
    assert fact["unproven"] == WHY_412
    assert _ready_with_line(out, WHY_412), out
    assert "not_actionable" not in out


def test_a_proven_type_is_ready(cfg):
    fact, out = _verdict({STAGED: rec(30, 45.5)}, cfg)
    assert "unproven" not in fact
    assert out["desk_action"] == desk_action.TAKE, out


def test_fewer_than_30_ideas_is_too_few_to_judge(cfg):
    fact, out = _verdict({STAGED: rec(29, 900.0)}, cfg)
    assert _ready_with_line(out, "Type not proven yet: 29 of 30 paper ideas")   # owner 5 Nov wording
    _, none = _verdict({}, cfg)
    assert _ready_with_line(none, "0 of 30 paper ideas")


def test_a_break_even_record_is_not_positive(cfg):
    _, out = _verdict({STAGED: rec(50, 0.0)}, cfg)
    assert _ready_with_line(out, "₹0 avg, but the rupee average after costs is not positive")


def test_the_type_is_family_side_and_segment(cfg):
    records = {STAGED: rec(40, 100.0)}
    _, other_family = _verdict(records, cfg, {"family": "STAGED_BREAKDOWN", "side": "BUY", "kind": "OPTION"})
    _, other_segment = _verdict(records, cfg, {"family": "STAGED_BREAKOUT", "side": "BUY", "kind": "EQUITY"})
    assert _ready_with_line(other_family, "Type not proven yet") and _ready_with_line(other_segment, "Type not proven yet")


def test_an_unreadable_record_proves_nothing(cfg):
    _, out = _verdict(None, cfg)
    assert _ready_with_line(out, "paper record could not be read")


def test_the_desk_line_names_the_proven_types(cfg):
    records = {STAGED: rec(41, 120.0), ("INTRADAY_BREAKDOWN", "BUY", "OPTION"): rec(412, -210.0)}
    out = card_readiness.proven_types(records, SUPPORTED, cfg)
    assert out["text"] == "Proven idea types: Staged breakout (option buy) 41 ideas, +0.12 R, +₹120 avg"
    assert [p["label"] for p in out["proven"]] == ["Staged breakout (option buy)"]
    assert card_readiness.proven_types({}, SUPPORTED, cfg)["text"].startswith("Proven idea types: none yet (each needs 30+")
    assert card_readiness.proven_types(None, SUPPORTED, cfg)["text"].startswith("Proven idea types: unknown")


def _build_ledger(trading_db, rows: list[dict], built_at: str) -> None:
    with PaperLedger(ledger_path(trading_db)).connect() as conn:
        conn.execute("DELETE FROM paper_ledger")
        conn.executemany(f"INSERT INTO paper_ledger ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                         [tuple(r[c] for c in COLUMNS) for r in rows])
        conn.execute("INSERT OR REPLACE INTO paper_ledger_runs VALUES ('2026-11-02', ?, ?, ?, 0, 'f', NULL, NULL)",
                     (built_at, len(rows), len(rows)))


def test_the_ledger_read_follows_each_build(tmp_path):
    db = tmp_path / "orch.sqlite3"
    assert card_readiness.type_records(db) is None   # not built yet: nothing proven
    _build_ledger(db, [row(i, -210.0) for i in range(412)], "2026-11-02T16:00:00+05:30")
    assert figures(type_records_of(PaperLedger(ledger_path(db)))[STAGED]) == {"n": 412, "mean_net_rupees": -210.0,
                                                                              "mean_net_r": -0.21}
    _build_ledger(db, [row(i, 50.0) for i in range(30)], "2026-11-03T16:00:00+05:30")   # the next build: proven
    built = card_readiness.type_records(db)[STAGED]
    assert figures(built) == {"n": 30, "mean_net_rupees": 50.0, "mean_net_r": 0.05}
    assert built["sessions"] == {f"2026-10-{d:02d}": [50.0] * 3 for d in range(1, 11)}   # T-2766: the ledger's days


def test_the_verify_route_no_longer_refuses_an_unproven_card(app, monkeypatch):   # noqa: F811
    from ideas.ideas import type_lifecycle
    client, store, _ = app
    # T-2878: the backtest rows the page route kept support the (UNKNOWN, BUY, OPTION) type
    monkeypatch.setitem(type_lifecycle._KEPT, "families", [{**SUPPORTED[0], "family": "UNKNOWN"}])
    # the seeded SIMULATED card carries no family: its type is (UNKNOWN, BUY, OPTION), as the ledger keys it
    seed(store, "take")
    _build_ledger(store.database_path, [row(i, -210.0, family=None) for i in range(412)], "2026-10-07T09:00:00+05:30")
    ok = verify(client, "take")   # D-013: old code answered 409 with WHY_412
    assert ok.status_code == 200, ok.text
