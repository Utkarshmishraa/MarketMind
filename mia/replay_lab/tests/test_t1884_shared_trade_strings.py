"""T-1884 (25 Oct: a one-worker backtest rebuild held 4.3 GB): every trade came back from its own JSON round trip or
unpickling with private copies of its keys and repeated texts (6,063 bytes per trade in a 2-symbol live-data sample,
2,216 with one copy each). The run now keeps one copy of each key and string across all its trades; the values, every
written file and the digest are unchanged. Synthetic data root (the T-971 fixture); the real engines run on it."""
from __future__ import annotations

import json

from replay_lab.backtest import engine
from test_t971_parallel_incremental import _config, _root, _sessions


def _canon(trades):
    return [json.dumps(t, separators=(",", ":"), default=str) for t in trades]


def test_share_strings_keeps_values_and_order_and_shares_equal_strings():
    memo: dict = {}
    a = engine.share_strings({"layer": "MODELLED", "bar_fill": {"sessions": ["2026-10-23"]}, "n": 1.5}, memo)
    b = engine.share_strings(json.loads('{"layer": "MODELLED", "bar_fill": {"sessions": ["2026-10-23"]}, "n": 1.5}'),
                             memo)
    assert a == b and list(a) == ["layer", "bar_fill", "n"]
    assert a["layer"] is b["layer"] and a["bar_fill"]["sessions"][0] is b["bar_fill"]["sessions"][0]
    assert next(iter(a)) is next(iter(b))


def test_a_run_shares_keys_and_texts_across_units_and_writes_the_same_trades(tmp_path, monkeypatch):
    root = tmp_path / "root"
    _root(root, _sessions(60))
    config = _config()
    params = engine.load_params()   # string sharing across units only: the T-1006 loss filters have their own test
    params["staged"]["loss_filters"] = {"mode": "off"}
    monkeypatch.setattr(engine, "load_params", lambda: params)
    real = engine.share_strings
    monkeypatch.setattr(engine, "share_strings", lambda value, memo: value)   # the old merge: private copies
    plain = engine.run(config, root, workers=1, incremental=False)
    monkeypatch.setattr(engine, "share_strings", real)
    shared = engine.run(config, root, workers=1, incremental=False)
    assert shared and _canon(shared) == _canon(plain)          # byte-identical output
    by_unit = {}
    for t in shared:
        by_unit.setdefault((t["layer"], t["symbol"]), t)
    first, second = list(by_unit.values())[:2]
    assert first["symbol"] != second["symbol"] or first["layer"] != second["layer"]
    keys_a = {k: k for k in first}
    assert all(keys_a[k] is k for k in second if k in keys_a)   # one key object across units
    for field in ("layer", "session", "regime_key"):            # one object per distinct text
        assert len({id(t[field]) for t in shared}) == len({t[field] for t in shared}), field
    old_first = next(t for t in plain if (t["layer"], t["symbol"]) == (first["layer"], first["symbol"]))
    old_second = next(t for t in plain if (t["layer"], t["symbol"]) == (second["layer"], second["symbol"]))
    old_keys = {k: k for k in old_first}
    # old code: each unit's trades carried their own key objects
    assert not all(old_keys[k] is k for k in old_second if k in old_keys)
