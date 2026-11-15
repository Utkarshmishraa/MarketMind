"""T-2421 (owner 30 Oct 2026 18:00: certify what the card tells the trader to do): the gate cells (the live verdict's
input), the certification and the track record judge the managed exit (validation.yaml labelling.certify_exit: half at
T1, stop to entry, flat by the plan exit), not T1-or-stop; T1-or-stop stays in the backtest results as information,
and the card's backtest line names the exit it judged. Fails on the old code: no certify_exit / judged_rows, every
verdict read the T1-or-stop net. SIMULATED trades and cards; nothing reaches Kite, nothing places orders."""
from __future__ import annotations

import copy

import pytest

from ideas.ideas import desk_action
from ideas.tests.test_backtest_gate import BT, GATE, LIBRARY, trades
from backtest.core import stats
from backtest.core.certify import certify
from backtest.outcomes import MANAGED_EXIT
from backtest.splits import load_validation

FAMILY = ("INTRADAY_BREAKDOWN", "PE")


def _swap(rows: list[dict], managed_wins: bool) -> list[dict]:
    """Every trade with a managed label. ``managed_wins``: the managed exit carries the fixture's winning pattern and
    T1-or-stop loses every trade; otherwise the reverse."""
    out = []
    for t in rows:
        good = {"outcome": t["outcome"], "net_rupees": t["net_rupees"], "gross_rupees": t["net_rupees"] + 60.0,
                "cost_rupees": 60.0, "exit_reason": "T1_THEN_PLAN_EXIT"}
        bad = {"outcome": "STOP_FIRST", "net_rupees": -600.0, "gross_rupees": -540.0, "cost_rupees": 60.0,
               "exit_reason": "STOP"}
        managed, plain = (good, bad) if managed_wins else (bad, good)
        out.append({**t, **{k: v for k, v in plain.items() if k != "exit_reason"}, MANAGED_EXIT: managed})
    return out


def _validation(exit_name: str | None = None) -> dict:
    v = copy.deepcopy(load_validation())
    if exit_name is not None:
        v["labelling"]["certify_exit"] = exit_name
    return v


def _verdict(rows, validation) -> tuple[str, dict]:
    result = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", lambda k: None)
    cell = [c for c in result["cells"] if (c["family"], c["side"]) == FAMILY][0]
    return cell["status"], result


def test_the_committed_switch_judges_the_managed_exit():
    assert stats.certify_exit(load_validation()) == MANAGED_EXIT


@pytest.mark.parametrize("managed_wins", [True, False])
def test_certification_follows_the_managed_exit(managed_wins):
    status, result = _verdict(_swap(trades(), managed_wins), _validation())
    assert result["certify_exit"] == MANAGED_EXIT
    if managed_wins:          # T1-or-stop loses every trade, the managed exit wins: CERTIFIED
        assert status == "CERTIFIED", status
        assert result["records"][0]["dev"]["certify_exit"] == MANAGED_EXIT
    else:                     # T1-or-stop wins, the managed exit loses every trade: never certified
        assert status in ("DEVELOPMENT_FAIL", "FAILED"), status
        assert result["records"] == []


def test_the_t1_or_stop_switch_gives_the_opposite_verdict():
    status, _ = _verdict(_swap(trades(), managed_wins=True), _validation("t1_or_stop"))
    assert status in ("DEVELOPMENT_FAIL", "FAILED")


@pytest.mark.parametrize("managed_wins", [True, False])
def test_gate_cells_judge_the_managed_exit_and_build_keeps_t1_or_stop_as_information(managed_wins):
    rows = _swap(trades(), managed_wins)
    cells = stats.gate_cells(rows, BT)
    assert cells["certify_exit"] == MANAGED_EXIT
    universe = [c for c in cells["cells"] if c["scope"] == "UNIVERSE" and (c["family"], c["side"]) == FAMILY]
    assert universe and all((c["expectancy"] > 0) == managed_wins for c in universe)
    built = stats.build(rows, {"config_version": "x"})
    assert built["certify_exit"] == MANAGED_EXIT
    layer = next(iter(built["universe"]["|".join(FAMILY)]))
    plain = built["universe"]["|".join(FAMILY)][layer]["development"]["expectancy_rupees"]
    managed = built["exit_policies"][MANAGED_EXIT]["universe"]["|".join(FAMILY)][layer]["development"]
    assert (plain > 0) is (not managed_wins) and (managed["expectancy_rupees"] > 0) is managed_wins


def test_a_trade_without_a_managed_label_is_not_judged():
    rows = _swap(trades(sessions=4, per_session=1), managed_wins=True)
    rows[0] = {k: v for k, v in rows[0].items() if k != MANAGED_EXIT}
    assert len(stats.judged_rows(rows, _validation())) == len(rows) - 1
    assert len(stats.judged_rows(rows, _validation("t1_or_stop"))) == len(rows)
    once = stats.judged_rows(rows, _validation())
    assert stats.judged_rows(once, _validation()) == once          # idempotent


def test_a_broken_switch_fails_loudly():
    with pytest.raises(ValueError):
        stats.certify_exit({"labelling": {"certify_exit": "whatever"}})
    with pytest.raises(ValueError):
        stats.certify_exit({"labelling": {"certify_exit": MANAGED_EXIT, MANAGED_EXIT: {"enabled": False}}})


def test_the_card_line_names_the_managed_exit():
    from ideas.tests.test_t2111_desk_action import take_card
    from ideas.tests.test_t2261_backtest_advisory import LOSING
    line = desk_action.backtest_advisory(take_card(payload__backtest_gate={**LOSING, "judged_exit": "managed exit"}))
    assert line["text"].startswith("Backtest (managed exit): loses ₹186 / lot after costs"), line
