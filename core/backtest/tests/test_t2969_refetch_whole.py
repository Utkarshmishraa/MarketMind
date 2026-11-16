"""T-2969 (from T-2811, 5 Nov coverage report): NIFTY NEXT 50 and PIIND 5-minute stores hold another instrument's bars
for whole spans, refused session by session. ``fetch --refetch-whole`` stages the T-2798 whole-span refetch for named
series, so one off-market command replaces them; refused in the change freeze and the fetch blackout. Fixture data only
(SIMULATED candles in a temporary data root, a fake market-data with a fixed clock); no Kite, no network, no orders."""
from __future__ import annotations

from types import SimpleNamespace

from backtest.core import cli
from backtest.core import data as bt_data
from backtest.tests.test_t2797_t2798_night_fetch import NOW, WINDOW, Market, config, root_with, run

ASKED = {"asked": [[WINDOW[0].isoformat(), WINDOW[-1].isoformat()]], "held_to": WINDOW[-1].isoformat()}


def test_a_whole_store_of_another_instruments_bars_is_refetched_once_staged(tmp_path):
    cache = root_with(tmp_path, WINDOW, own_close=lambda d: 900.0, meta=dict(ASKED))
    plain = Market(price=lambda d: 100.0)
    run(tmp_path, plain)
    assert plain.windows == [] and {r[4] for r in cache.candles("day", "AAA")} == {900.0}   # old code: never asked again
    assert bt_data.stage_whole_refetch(cache, "day", "AAA", NOW) is True
    assert bt_data.stage_whole_refetch(cache, "day", "AAA", NOW) is False                  # a staged one is continued
    market = Market(price=lambda d: 100.0)
    run(tmp_path, market)
    cache = bt_data.Cache(tmp_path, config())
    assert [r[4] for r in cache.candles("day", "AAA")] == [100.0] * len(WINDOW)
    assert cache.own_meta("day", "AAA")["readjusted"]["basis"] == bt_data.CONTAMINATION_BASIS
    assert not (cache.own / bt_data.READJUST_DIR / "day" / "AAA").exists()                 # staging swapped in


def test_the_refetch_is_refused_in_session_and_without_named_series(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_root", lambda _config: tmp_path)
    args = SimpleNamespace(symbols=["PIIND"], only=["5minute"])
    monkeypatch.setattr(bt_data, "fetch_refusal", lambda now, cfg: "change freeze 08:15-15:45 IST")
    assert cli._stage_refetch(config(), args) == "change freeze 08:15-15:45 IST"
    assert not (tmp_path / "backtest" / bt_data.READJUST_DIR).exists()
    assert "needs --symbols" in cli._stage_refetch(config(), SimpleNamespace(symbols=None, only=["5minute"]))
    assert "intervals only" in cli._stage_refetch(config(), SimpleNamespace(symbols=["PIIND"], only=["options"]))
    monkeypatch.setattr(bt_data, "fetch_refusal", lambda now, cfg: None)
    assert cli._stage_refetch(config(), args) is None
    assert (tmp_path / "backtest" / bt_data.READJUST_DIR / "5minute" / "PIIND" / "meta.json").is_file()
