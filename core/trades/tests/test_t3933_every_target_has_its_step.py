"""T-3933 (17 Nov 2026 click audit, Trades > Open > Targets and stop): the ladder's "Net / lot" cell was filled for
Target 1-3 and empty for Target 4..12.

Root cause: the open leg's profit steps asked the one builder (shared.contracts.option_facts.profit_steps) once, and it
words three targets a call, while the ladder also lists the rule's extended targets and the planned grid
(view_file.targets). Now every target the ladder lists has its step: the same builder, three at a time, numbered on.
Fails on the old code: the steps stop at T3. Mocked server and ideas service, fixed clock, SIMULATED prices; no Kite,
no orders."""
from __future__ import annotations

from trades import view_parts
from trades.tests.test_owner_5nov_targets_extend import at_price, env, opened  # noqa: F401 - the fixture


def _target_steps(view: dict) -> dict:
    return {s["label"]: s for s in view["profit_steps"]["steps"] if s["kind"] == "TARGET"}


def test_every_planned_target_has_its_net_per_lot_from_the_start(env):  # noqa: F811
    tracker, up = env
    opened(up)
    view = at_price(tracker, up, 0, 121.5)                 # entry 120, T1-T3 150 / 170 / 190, planned 214 / 238 / 262
    steps = _target_steps(view)
    assert list(steps) == ["T1", "T2", "T3", "T4", "T5", "T6"]            # old code: T1-T3 only
    assert [steps[k]["premium"] for k in steps] == [150.0, 170.0, 190.0, 214.0, 238.0, 262.0]
    assert all(isinstance(s["net_per_lot"], float) for s in steps.values())
    nets = [s["net_per_lot"] for s in steps.values()]
    assert nets == sorted(nets) and nets[3] > (214.0 - 120.0) * 65 * 0.9  # one lot of 65, after the charges


def test_every_extended_target_of_the_ladder_has_its_step(env):  # noqa: F811
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)
    view = at_price(tracker, up, 1, 250.0)                 # a gap past T5: the plan is extended to T8
    file = view_parts.open_row(view)["file"]
    listed = [f"T{t['n']}" for t in file["targets"]]
    with_net = {s["label"] for s in file["profit_steps"]["steps"] if s.get("net_per_lot") is not None}
    assert len(listed) >= 8 and set(listed) <= with_net                   # old code: T4.. had no step at all
    rupee_steps = [s for s in file["profit_steps"]["steps"] if s["kind"] == "RUPEES"]
    assert len(rupee_steps) == 2                                          # the rupee milestones are not repeated
