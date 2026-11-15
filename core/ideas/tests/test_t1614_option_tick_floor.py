"""T-1614: the modelled slippage floor is one tick of THE CONTRACT. NSE/FAOP/70382 (23 Sep 2025, "Revision in tick size
of Stock Options in F&O Segment", https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf, retrieved
2026-10-24): stock options on underlyings below Rs 250 tick at 0.01 from 3 Nov 2025 (0.05 at Rs 250 or above). Old code:
every caller floored slippage at costs.yaml's flat 0.05, five private copies of the same rule, so a 0.01-tick contract
quoted one tick wide paid 0.05 per side (five times its real one-tick cost).

Synthetic numbers only; nothing reaches Kite or places orders.
"""
from datetime import date

import option_charges
from ideas import option_guide, risk_budget
from shared.contracts import risk_config
from shared.contracts import daily_budget
from shared.contracts.option_contract import Contract
from ideas.ideas.simulate import contract_payload

COSTS = __import__('option_charges').costs_on_base(risk_budget.load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table


def test_the_floor_is_the_contract_tick_when_known_else_the_costs_yaml_floor():
    assert option_charges.slippage_floor(COSTS, 0.01) == 0.01
    assert option_charges.slippage_floor(COSTS, None) == COSTS["slippage"]["min_rupees_per_unit_per_side"] == 0.05
    assert option_charges.slippage_floor(COSTS, 0) == 0.05            # a zero / bad tick is not a tick
    assert option_charges.slippage_floor({}, None) is None            # no floor anywhere: UNAVAILABLE, never 0
    # quoted one tick wide (0.01): half-spread 0.005 floors at the contract tick, not 0.05
    assert option_charges.slippage_per_unit(4.0, 0.01, COSTS, tick=0.01) == 0.01
    assert option_charges.slippage_per_unit(4.0, 0.01, COSTS) == 0.05
    # unquoted: 0.5 % of a Rs 1 premium = 0.005, floored at one tick of the contract
    assert option_charges.slippage_per_unit(1.0, None, COSTS, tick=0.01) == 0.01
    assert option_charges.slippage_per_unit(1.0, None, {"slippage": {"min_rupees_per_unit_per_side": 0.05}}) is None


def test_card_sizing_and_budget_slippage_use_the_contract_tick():
    budget = {"one_r": 5000.0, "confirmed": True, "live_cash": 100000.0}
    cfg = risk_config.load_config()

    def sizing(contract):
        return risk_budget.item_sizing(budget, cfg, {"kind": "OPTION", "side": "BUY", "entry": 4.0, "stop": 3.0,
                                                     "targets": [6.0], "contract": contract}, spread=0.01)

    base = {"lot_size": 1000, "exchange": "NFO", "tradingsymbol": "IDEA26NOV10CE"}
    small = sizing({**base, "tick_size": 0.01})
    old = sizing(base)
    assert small["slippage_per_lot"] == round((0.01 + 0.042) * 1000, 2) == 52.0    # entry tick; T-3369 stop side 0.042 R
    assert old["slippage_per_lot"] == 100.0                                   # no tick carried: the 0.05 floor
    assert daily_budget.fallback_slippage(1.0, 1000, COSTS, tick=0.01) == 10.0
    assert daily_budget.fallback_slippage(1.0, 1000, COSTS) == 50.0
    assert risk_budget.slippage(4.0, 3.0, 1000, COSTS, 0.01, tick=0.01) == 20.0


def test_the_card_contract_carries_its_tick():
    c = Contract("IDEA26NOV10CE", 1, "IDEA", date(2026, 11, 24), 10.0, "CE", 1000, tick_size=0.01, exchange="NFO")
    assert contract_payload(c)["tick_size"] == 0.01
    assert contract_payload(Contract("X", 2, "X", date(2026, 11, 24), 10.0, "CE", 100))["tick_size"] is None


def test_no_private_copy_of_the_floor_rule_is_left():
    """One helper (option_charges.slippage_per_unit): no caller reads the floor key itself any more."""
    from pathlib import Path
    mia = Path(option_charges.__file__).resolve().parent
    readers = [p.relative_to(mia).as_posix() for p in mia.rglob("*.py")
               if "tests" not in p.parts and p.name != "option_charges.py"
               and "min_rupees_per_unit_per_side" in p.read_text(encoding="utf-8", errors="ignore")]
    assert readers == []
    assert option_guide.option_charges is option_charges
