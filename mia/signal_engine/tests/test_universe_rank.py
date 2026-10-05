"""T-306: liquidity-ranked scanner universe. The default stays the current F&O list; the new mode is selectable and explained."""
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from signal_engine import universe_rank as U
from signal_engine.collector import load_universe
from signal_engine.config import ConfigError
from signal_engine.types import Bar

from .b_fixtures import make_cfg

IST = timezone(timedelta(hours=5, minutes=30))


def bars(price, vol, sessions, symbol="X", first=date(2026, 9, 1)):
    out = []
    for i in range(sessions):
        d = first + timedelta(days=i)
        for m in range(3):
            ts = datetime(d.year, d.month, d.day, 9, 15 + m, tzinfo=IST)
            out.append(Bar(symbol, "1m", ts, price, price, price, price, vol, "HIST"))
    return out


def test_turnover_is_price_times_volume_per_session_and_unknown_without_volume():
    per = U.session_turnover(bars(100.0, 10, 2) + bars(100.0, 0, 1, first=date(2026, 9, 10)))
    assert per == {date(2026, 9, 1): 3000.0, date(2026, 9, 2): 3000.0}        # the zero-volume session is unknown, not 0


def test_average_uses_the_newest_sessions_and_needs_min_sessions():
    b = bars(100.0, 10, 3) + bars(200.0, 10, 3, first=date(2026, 9, 10))
    assert U.average_turnover(b, 3, 3) == (6000.0, 3)                            # only the newest 3 sessions (the 200-price ones)
    assert U.average_turnover(b, 20, 7) == (None, 6)
    assert U.average_turnover([], 20, 1) == (None, 0)


def test_rank_orders_by_turnover_breaks_ties_by_symbol_and_explains_exclusions():
    stats = {"B": (500.0, 5), "A": (500.0, 5), "C": (900.0, 5), "D": (100.0, 5), "E": (None, 2), "F": (None, 0)}
    r = U.rank(stats, 3, 20, 5)
    assert [x["symbol"] for x in r["selected"]] == ["C", "A", "B"] and [x["rank"] for x in r["selected"]] == [1, 2, 3]
    assert [x["symbol"] for x in r["cut"]] == ["D"] and "rank 4 beyond top_n 3" in r["cut"][0]["reason"]
    assert {x["symbol"]: x["reason"] for x in r["excluded"]} == {"E": "only 2 session(s) with volume (< min_sessions 5)", "F": "no volume history"}
    assert r["pool"] == 6 and r["ranked"] == 4
    assert r["version"] == U.rank(dict(reversed(list(stats.items()))), 3, 20, 5)["version"]      # order of input does not matter
    assert r["version"] != U.rank(stats, 2, 20, 5)["version"]                                      # a different list/params is a new version


def history_dir(tmp_path):
    d = tmp_path / "minute"
    d.mkdir()
    spec = {"AAA": (10, 100.0, 1), "BBB": (500, 100.0, 2), "CCC": (50, 100.0, 3), "DDD": (1, 100.0, 4)}
    for sym, (vol, price, tok) in spec.items():
        b = bars(price, vol, 6, sym)
        (d / f"{sym}.json").write_text(json.dumps({"symbol": sym, "kind": "STOCK", "instrument_token": tok, "candles": [
            [x.ts_open.isoformat(), x.o, x.h, x.l, x.c, x.v] for x in b]}), encoding="utf-8")
    (d / "NIFTY_50.json").write_text(json.dumps({"symbol": "NIFTY 50", "kind": "INDEX", "instrument_token": 99, "candles": [
        [x.ts_open.isoformat(), 1, 1, 1, 1, 0] for x in bars(1.0, 0, 6)]}), encoding="utf-8")
    return d


def stocks_of(u):
    return sorted(s for s, k in u.kinds.items() if k == "STOCK")


def test_default_mode_keeps_the_current_alphabetical_list(tmp_path):
    cfg = make_cfg()
    assert cfg.scanner.universe.mode == "fno_all" and cfg.scanner.universe.top_n == 400
    d = history_dir(tmp_path)
    assert stocks_of(load_universe(cfg, tmp_path, None, history_dir=d)) == ["AAA", "BBB", "CCC", "DDD"]
    capped = make_cfg(**{"universe.max_symbols": 3})                           # alphabetical + cap, exactly as before
    assert stocks_of(load_universe(capped, tmp_path, None, history_dir=d)) == ["AAA", "BBB"]


def test_liquidity_mode_selects_the_top_n_by_turnover_and_ignores_max_symbols(tmp_path):
    d = history_dir(tmp_path)
    cfg = make_cfg(**{"scanner.universe.mode": "liquidity_top_n", "scanner.universe.top_n": 2, "scanner.universe.min_sessions": 3,
                      "universe.max_symbols": 3})
    u = load_universe(cfg, tmp_path, None, history_dir=d)
    assert stocks_of(u) == ["BBB", "CCC"] and "NIFTY 50" in u.tokens           # indices are always kept
    big = make_cfg(**{"scanner.universe.mode": "liquidity_top_n", "scanner.universe.top_n": 10, "scanner.universe.min_sessions": 3,
                      "universe.max_symbols": 3})
    assert len(stocks_of(load_universe(big, tmp_path, None, history_dir=d))) == 4      # max_symbols is not applied in this mode


def test_liquidity_mode_without_any_volume_falls_back_to_the_current_list(tmp_path):
    cfg = make_cfg(**{"scanner.universe.mode": "liquidity_top_n", "scanner.universe.min_sessions": 7,
                      "scanner.universe.lookback_sessions": 7})
    u = load_universe(cfg, tmp_path, None, history_dir=history_dir(tmp_path))            # every stock has only 6 sessions
    assert stocks_of(u) == ["AAA", "BBB", "CCC", "DDD"]


def test_a_config_without_the_scanner_block_is_unaffected(tmp_path):
    cfg = SimpleNamespace(universe=SimpleNamespace(indices=("NIFTY 50",), stocks="fno_all", max_symbols=300))
    assert len(load_universe(cfg, tmp_path, None, history_dir=history_dir(tmp_path)).tokens) == 5


def test_config_validation():
    with pytest.raises(ConfigError, match="scanner.universe.mode"):
        make_cfg(**{"scanner.universe.mode": "everything"})
    with pytest.raises(ConfigError, match="min_sessions must be <="):
        make_cfg(**{"scanner.universe.min_sessions": 30})
    with pytest.raises(ConfigError, match="top_n"):
        make_cfg(**{"scanner.universe.top_n": 0})


def test_cli_prints_the_proposal_and_why(tmp_path, capsys):
    d = history_dir(tmp_path)
    assert U.main(["--history-dir", str(d), "--top-n", "2"]) == 0
    out = capsys.readouterr().out
    for needle in ("nothing applied", "Configured mode: fno_all", "average daily turnover", "BBB", "CCC", "Version ",
                   "Pool: 4 stocks", "rank  symbol", "In the current list but not proposed"):
        assert needle in out, needle
    assert U.main(["--history-dir", str(d), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["pool"] == 4 and data["current_mode"] == "fno_all"
    assert U.main(["--history-dir", str(tmp_path / "nope")]) == 2
