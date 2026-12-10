"""T-1242: the user's own strategies: closed schema, immutable versions, active limit. No market data, no network."""
from __future__ import annotations

import copy
import sqlite3

import pytest

from strategy_lab.user_spec import (IndicatorCondition, UserSpecError, ValueCondition, catalogue, load_bounds,
                                    parse_spec)
from strategy_lab.user_store import ActiveLimitError, UserStrategyStore

BOUNDS = load_bounds()
GOOD = {"name": "EMA cross with RSI", "instrument": "NIFTY 50", "direction": "CE", "timeframe": "5m",
        "entry_from": "09:30", "entry_until": "14:30", "exit_by": "15:10", "stop_atr": 1.0, "target_r": 1.5,
        "conditions": [
            {"kind": "compare_indicator", "left": {"indicator": "close"}, "op": "crosses_above",
             "right": {"indicator": "ema", "length": 21}},
            {"kind": "compare_value", "left": {"indicator": "rsi", "length": 14}, "op": ">", "value": 55}]}


def spec(**over):
    raw = copy.deepcopy(GOOD)
    raw.update(over)
    return raw


def problems(raw) -> list[str]:
    with pytest.raises(UserSpecError) as err:
        parse_spec(raw, BOUNDS)
    return err.value.problems


def test_a_catalogue_spec_parses_into_typed_conditions():
    s = parse_spec(GOOD, BOUNDS)
    assert isinstance(s.conditions[0], IndicatorCondition) and isinstance(s.conditions[1], ValueCondition)
    assert s.conditions[0].label == "Close price crosses above EMA(21)"
    assert parse_spec(s.to_dict(), BOUNDS) == s                         # round trip
    assert parse_spec(spec(name="renamed"), BOUNDS).fingerprint == s.fingerprint   # the name is not the rules


@pytest.mark.parametrize("cond, needle", [
    ({"kind": "python", "code": "import os"}, "kind must be one of"),
    ({"kind": "compare_value", "left": {"indicator": "rsi", "length": 14}, "op": ">", "value": "50 or 1==1"},
     "number must be from"),
    ({"kind": "compare_value", "left": {"indicator": "rsi", "length": 14}, "op": ">", "value": 150}, "from 0 to 100"),
    ({"kind": "compare_value", "left": {"indicator": "rsi", "length": 15}, "op": ">", "value": 50}, "length must be"),
    ({"kind": "compare_value", "left": {"indicator": "macd"}, "op": ">", "value": 0}, "unknown indicator"),
    ({"kind": "compare_value", "left": {"indicator": "rsi", "length": 14}, "op": "==", "value": 50}, "comparator"),
    ({"kind": "compare_value", "left": {"indicator": "ema", "length": 21}, "op": ">", "value": 25000}, "is a price"),
    ({"kind": "compare_indicator", "left": {"indicator": "rsi", "length": 14}, "op": ">",
      "right": {"indicator": "ema", "length": 21}}, "not a price series"),
    ({"kind": "compare_indicator", "left": {"indicator": "ema", "length": 21}, "op": ">",
      "right": {"indicator": "ema", "length": 21}}, "same series"),
    ({"kind": "compare_indicator", "left": {"indicator": "close"}, "op": ">", "right": {"indicator": "vwap"}},
     "VWAP is unavailable on an index"),
    ({"kind": "compare_indicator", "left": {"indicator": "close", "expr": "x*2"}, "op": ">",
      "right": {"indicator": "sma", "length": 20}}, "takes no expr"),
    ({"kind": "compare_value", "left": {"indicator": "rsi", "length": 14}, "op": ">", "value": 50, "extra": 1},
     "unknown fields"),
])
def test_invalid_conditions_are_refused_with_a_plain_reason(cond, needle):
    found = problems(spec(conditions=[cond]))
    assert any(needle in p for p in found), found


@pytest.mark.parametrize("over, needle", [
    ({"instrument": "RELIANCE"}, "instrument must be one of"),
    ({"direction": "LONG"}, "CE or PE"),
    ({"timeframe": "60m"}, "timeframe must be one of"),
    ({"entry_from": "09:15"}, "at or after"),
    ({"entry_until": "15:25"}, "at or before"),
    ({"exit_by": "15:31"}, "at or before"),
    ({"entry_from": "14:00", "entry_until": "10:00"}, "entry_from < entry_until"),
    ({"stop_atr": 0.1}, "stop_atr"),
    ({"target_r": 9}, "target_r"),
    ({"target_r": True}, "target_r"),
    ({"conditions": []}, "1 to 5"),
    ({"conditions": GOOD["conditions"] * 3}, "1 to 5"),
    ({"name": "x; DROP TABLE"}, "name:"),
    ({"script": "print(1)"}, "unknown fields"),
])
def test_out_of_bounds_fields_are_refused(over, needle):
    assert any(needle in p for p in problems(spec(**over)))


def test_catalogue_offers_only_closed_choices():
    cat = catalogue(BOUNDS)
    ids = {i["id"] for i in cat["indicators"]}
    assert ids == {"close", "ema", "sma", "vwap", "supertrend", "rsi", "atr"}
    assert cat["comparators"] == [">", "<", ">=", "<=", "crosses_above", "crosses_below"]
    assert cat["timeframes"] == ["1m", "5m", "15m"] and cat["directions"] == ["CE", "PE"]
    assert cat["max_active"] == 5 and "NIFTY 50" in cat["instruments"]
    assert next(i for i in cat["indicators"] if i["id"] == "vwap")["unavailable"]


def test_every_save_is_a_new_immutable_version(tmp_path):
    store = UserStrategyStore(tmp_path / "u.sqlite3", BOUNDS)
    first = store.save(GOOD)
    sid = first["strategy_id"]
    second = store.save(spec(target_r=2.0), sid)
    assert [v["version"] for v in second["versions"]] == [2, 1]
    assert second["versions"][1]["spec"]["target_r"] == 1.5           # v1 unchanged
    with sqlite3.connect(store.path) as conn:
        for sql in ("UPDATE user_strategy_versions SET spec_json='{}'", "DELETE FROM user_strategy_versions"):
            with pytest.raises(sqlite3.DatabaseError, match="immutable"):
                conn.execute(sql)
    with pytest.raises(UserSpecError):
        store.save(spec(stop_atr=99), sid)                              # an invalid save stores nothing
    assert len(store.get(sid)["versions"]) == 2
    with pytest.raises(KeyError):
        store.save(GOOD, "usr_unknown")


def test_at_most_five_active(tmp_path):
    store = UserStrategyStore(tmp_path / "u.sqlite3", BOUNDS)
    ids = [store.save(spec(name=f"s{i}"))["strategy_id"] for i in range(6)]
    for sid in ids[:5]:
        assert store.set_active(sid, True)["active"]
    with pytest.raises(ActiveLimitError, match="at most 5"):
        store.set_active(ids[5], True)
    store.set_active(ids[5 - 1], True)                                  # re-activating an active one is fine
    store.set_active(ids[0], False)
    assert store.set_active(ids[5], True)["active"]
    assert len(store.active()) == 5


def test_reads_never_create_the_store(tmp_path):
    store = UserStrategyStore(tmp_path / "none" / "u.sqlite3", BOUNDS)
    assert store.list() == [] and store.runs() == [] and store.active() == [] and not store.has_run("x", "2026-10-21")
    with pytest.raises(KeyError):
        store.set_active("usr_x", True)
    assert not store.path.exists()                                       # a GET never writes (T-442)
