"""The contract display-name parity (Python half). A contract's name has two implementations: Python
``shared.contracts.kite_names`` (kite_display_name, contract_name, short_contract) and the web (lib/personal-trades
kiteDisplayName and contractName, components/trades/trades-words contractWords). Both run ONE list of cases,
KITE_NAME_CASES (core/web/tests/fixtures/kite-name-cases.json); the Vitest half is core/web/tests/t4309-kite-name-parity.test.js.
A case one side cannot meet is a drift to fix, never a case to drop. Pure; no clock, no network."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared.contracts.kite_names import contract_name, kite_display_name, short_contract

KITE_NAME_CASES = json.loads((Path(__file__).resolve().parents[2] / "web" / "tests" / "fixtures" / "kite-name-cases.json")
                             .read_text(encoding="utf-8"))["KITE_NAME_CASES"]
KEYS = ("underlying", "expiry", "strike", "option_type", "tradingsymbol", "monthly")


@pytest.mark.parametrize("case", KITE_NAME_CASES["display"], ids=lambda c: str(c["in"]["tradingsymbol"] or c["in"]["underlying"]))
def test_kite_display_name(case):
    assert kite_display_name(*(case["in"][k] for k in KEYS)) == case["out"]


@pytest.mark.parametrize("case", KITE_NAME_CASES["contract"], ids=lambda c: f"{c['tradingsymbol']}|{c.get('display')}")
def test_contract_name(case):
    assert contract_name(case["tradingsymbol"], case.get("underlying"), case.get("display")) == case["out"]


@pytest.mark.parametrize("case", KITE_NAME_CASES["short"], ids=lambda c: c["in"])
def test_short_contract(case):
    assert short_contract(case["in"]) == case["out"]
