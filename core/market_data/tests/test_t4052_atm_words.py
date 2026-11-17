"""T-4052 (owner 17 Nov 2026, Option chain): the ATM +-2 answer carried two things the page showed as they were:
'NOT_APPLICABLE: signals only, no trading bot in this build' (an internal code), and a top match's rule label that said
'Option price above its OTT line' whether or not the option was above it (next to 'Option not above its OTT').
Now the answer has no bot status, the rule label states nothing about the OTT, and the OTT fact is the leg's own.
SIMULATED fixtures (test_signals.build_store); fails on the old code."""
from market_data import atm_api
from market_data.tests.test_signals import CFG, build_store, model


def _entry(tmp_path):
    return atm_api.symbol_entry(model(build_store(tmp_path, 150)), CFG)


def test_no_bot_status_and_no_internal_code(tmp_path):
    entry = _entry(tmp_path)
    assert "bot_status" not in entry
    assert "NOT_APPLICABLE" not in repr(entry)


def test_the_top_match_states_the_legs_own_ott_fact(tmp_path, monkeypatch):
    entry = _entry(tmp_path)
    trades = [entry[k] for k in ("best_buyer_trade", "best_seller_trade") if entry[k]]
    assert trades, "the fixture store must give at least one rule match"
    for t in trades:
        row = next(r for r in entry["strikes_matrix"] if r["strike"] == t["strike"])
        leg = row["call"] if t["option_type"] == "CE" else row["put"]
        assert t["option_above_ott"] == leg["opt_above_ott"]
        assert t["option_ott_confirmed"] is (leg["opt_above_ott"] is True)
        assert "OTT" not in t["rule_match"] and "unvalidated" in t["rule_match"]
