"""Nightly batch failures of 17 Oct 2026 (session 2026-10-16, 18 attempts each, INCIDENT on Operations).

1. scoreboard: ``OSError: Read-only file system: '/opt/mia/replay_lab/reports'`` - reports were written into the
   code tree, which is read-only in the containers. One configured home (backtest.paths.reports_dir) now resolves
   to the writable data location.
2. backtest_run: ``ValueError: No NFO catalogue snapshot for 360ONE was available by 2026-08-31T09:15`` - one
   session before the first catalogue snapshot (14 Oct 2026) aborted the whole run. Such a session is now
   NOT_EVALUATED with its reason, counted in the run summary, and skipped; a later catalogue is still never used.
"""
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from backtest import paths
from backtest.core import engine
from shared.data_dirs import BACKTEST_REPORTS_DIR

LAB = Path(paths.__file__).resolve().parent


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


# ── 1. reports home ─────────────────────────────────────────────────────────────────────────────────────────────

def test_reports_dir_follows_the_configured_data_dir_not_the_code_tree(tmp_path, monkeypatch):
    monkeypatch.delenv("MIA_REPORTS_DIR", raising=False)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "replay-data"))
    assert paths.reports_dir() == tmp_path / "replay-data" / "reports"
    assert not _inside(paths.reports_dir(), LAB)
    monkeypatch.setenv("MIA_REPORTS_DIR", str(tmp_path / "explicit"))
    assert paths.reports_dir() == tmp_path / "explicit"


def test_reports_dir_falls_back_to_the_checkout_only_without_any_configured_data_dir(monkeypatch):
    monkeypatch.delenv("MIA_REPORTS_DIR", raising=False)
    monkeypatch.delenv("MIA_BACKTEST_DATA_DIR", raising=False)
    assert paths.reports_dir() == BACKTEST_REPORTS_DIR   # T-2508: the checkout's reports folder keeps its name


def test_scoreboard_writes_its_report_under_the_configured_data_dir(tmp_path, monkeypatch):
    """The 17 Oct failure: the default --out was replay_lab/reports (read-only code tree in the container)."""
    from backtest.tools import scoreboard
    data = tmp_path / "replay-data"
    data.mkdir()
    monkeypatch.delenv("MIA_REPORTS_DIR", raising=False)
    monkeypatch.delenv("BATCH_RESULT_FILE", raising=False)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(data))
    reference = tmp_path / "reference.json"
    reference.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(scoreboard, "load_configs", lambda: {})
    monkeypatch.setattr(scoreboard, "load_ideas", lambda db, mode, sessions: [])
    monkeypatch.setattr(scoreboard, "mia_data_sessions", lambda *a: [])
    monkeypatch.setattr(scoreboard, "build", lambda *a: {"trades": []})
    monkeypatch.setattr(scoreboard, "render", lambda report: "# scoreboard\n")
    monkeypatch.setattr(sys, "argv", ["scoreboard", "--sessions", "2026-10-16", "--mode", "live",
                                      "--data-dir", str(data), "--reference", str(reference)])
    legacy = BACKTEST_REPORTS_DIR / "scoreboard_2026-10-16_2026-10-16_live.json"
    before = legacy.stat().st_mtime_ns if legacy.exists() else None

    scoreboard.main()

    written = data / "reports" / "scoreboard_2026-10-16_2026-10-16_live.json"
    assert json.loads(written.read_text(encoding="utf-8")) == {"trades": []}
    assert (data / "reports" / "scoreboard_2026-10-16_2026-10-16_live.md").is_file()
    assert (legacy.stat().st_mtime_ns if legacy.exists() else None) == before   # code tree untouched


def test_every_report_writer_defaults_to_the_one_reports_home():
    for rel in ("tools/scoreboard.py", "tools/promote.py", "replay_ideas.py", "selection/cli.py"):
        source = (LAB / rel).read_text(encoding="utf-8")
        assert '/ "reports"' not in source, rel
        assert "reports_dir()" in source, rel


# ── 2. point-in-time catalogue gaps ─────────────────────────────────────────────────────────────────────────────

D1, D2, D3 = date(2026, 8, 31), date(2026, 10, 14), date(2026, 10, 15)   # D1: before the first snapshot
FIRST_SNAPSHOT = datetime(2026, 10, 14, 9, 0, tzinfo=IST)
CONTRACT = Contract("TEST26OCT100CE", 1, "TEST", date(2026, 10, 27), 100, "CE", 50)


def with_previous_sessions(daily: list[Bar], sessions) -> list[Bar]:
    """T-2797: a daily series without holes before ``sessions``: each session and its exchange previous session
    (shared.session) get a flat SIMULATED day bar when missing (the replay refuses a session after a hole)."""
    import shared.session
    have = {b.session for b in daily}
    extra = {d for s in sessions for d in (s, shared.session.previous_session(s))} - have
    return sorted(daily + [Bar(datetime.combine(d, time(15, 30), IST), 100, 101, 99, 100, 1) for d in extra],
                  key=lambda b: b.ts)


def _option_fixture(monkeypatch):
    sessions = [D1, D2, D3]
    minutes = [Bar(datetime.combine(s, time(9, 15), IST), 100, 101, 99, 100, 10) for s in sessions]
    daily = [Bar(datetime.combine(D1 - timedelta(days=1), time(15, 30), IST), 100, 101, 99, 100, 1)] + \
            [Bar(datetime.combine(s, time(15, 30), IST), 100, 101, 99, 100, 1) for s in sessions]
    daily = with_previous_sessions(daily, sessions)
    requested = []

    class Cache:
        def bars(self, interval, symbol):
            return minutes if interval == "minute" else []

        def daily(self, symbol):
            return daily

        def option_minutes(self, tradingsymbol):
            return minutes          # premium history reaches back to D1: only the catalogue is missing there

        def contracts(self, as_of=None):
            requested.append(as_of)
            return {"TEST": [CONTRACT]} if as_of is not None and as_of >= FIRST_SNAPSHOT else {}

    seen = []
    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, bars: [SimpleNamespace(session=b.session)
                                                                        for b in bars])
    monkeypatch.setattr(engine, "_has_file", lambda cache, tradingsymbol: True)
    monkeypatch.setattr(engine, "trial_day_ideas",
                        lambda ctx, u, session, bars, sessions_bars, sessions, prev, interval, contracts, *rest:
                        seen.append((session, list(contracts))) or [])
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, families=set(), horizon=1, params={})
    return ctx, requested, seen


def test_real_option_replay_skips_a_session_without_a_point_in_time_catalogue_and_records_it(monkeypatch):
    ctx, requested, seen = _option_fixture(monkeypatch)
    gaps: dict = {}

    trades = engine.real_option_trades(ctx, "TEST", lambda s: None, [], gaps)

    assert trades == []
    # the run continued: the later sessions were evaluated on their own snapshot
    assert [s for s, _ in seen] == [D2, D3]
    assert all(contracts == [CONTRACT] for _, contracts in seen)
    # never a later catalogue: every lookup was point in time (as of that session's open), D1 included
    assert requested == [datetime.combine(s, time(9, 15), IST) for s in (D1, D2, D3)]
    rows = list(gaps.values())
    assert rows == [{"layer": "REAL_OPTION", "symbol": "TEST", "status": "NOT_EVALUATED",
                     "reason_code": "NO_POINT_IN_TIME_CATALOGUE",
                     "reason": engine.NOT_EVALUATED_REASONS["NO_POINT_IN_TIME_CATALOGUE"],
                     "sessions": 1, "from": "2026-08-31", "to": "2026-08-31"}]
    summary = engine.not_evaluated_summary(rows)
    assert summary["status"] == "NOT_EVALUATED"
    assert summary["symbol_sessions"] == 1 and summary["by_reason"] == {"NO_POINT_IN_TIME_CATALOGUE": 1}


def test_without_a_gap_sink_the_point_in_time_guard_still_refuses(monkeypatch):
    ctx, _, seen = _option_fixture(monkeypatch)
    with pytest.raises(ValueError, match="refusing a backtest that would use a later catalogue"):
        engine.real_option_trades(ctx, "TEST", lambda s: None)
    assert seen == []


def test_equity_replay_records_sessions_without_a_point_in_time_universe(monkeypatch):
    bars = [Bar(datetime.combine(s, time(9, 15), IST), 100, 101, 99, 100, 10) for s in (D1, D2)]
    daily = [Bar(datetime.combine(D1 - timedelta(days=i), time(15, 30), IST), 100, 101, 99, 100, 1)
             for i in range(70, 0, -1)]
    daily = with_previous_sessions(daily, (D1, D2))

    class Cache:
        root = Path(".")

        def bars(self, interval, symbol):
            return bars if interval == "15minute" else []

        def daily(self, symbol):
            return daily

    eligible = []
    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 1})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "total_market_symbols",
                        lambda root, config, as_of: ["TEST"] if as_of.date() >= D2 else [])
    monkeypatch.setattr(engine, "simulate_equity",
                        lambda *a, eligible_sessions, allow_sell: eligible.append(eligible_sessions) or [])
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, horizon=1, params={}, families=set(),
                          equity={"source_interval": "15minute", "bar_minutes": 1, "universe": "total_market",
                                  "notional_rupees": 100000, "min_daily_sessions": 60})
    gaps: dict = {}

    assert engine.equity_trades(ctx, "TEST", lambda s: None, [], gaps) == []
    assert eligible == [{D2}]
    assert [(r["layer"], r["reason_code"], r["sessions"]) for r in gaps.values()] == \
        [("EQUITY", "NO_POINT_IN_TIME_UNIVERSE", 1)]


def test_backtest_run_reports_not_evaluated_in_the_summary_and_the_job_result(tmp_path, monkeypatch, capsys):
    from backtest.core import cli, stats
    gap = {"layer": "REAL_OPTION", "symbol": "360ONE", "status": "NOT_EVALUATED",
           "reason_code": "NO_POINT_IN_TIME_CATALOGUE",
           "reason": engine.NOT_EVALUATED_REASONS["NO_POINT_IN_TIME_CATALOGUE"],
           "sessions": 31, "from": "2026-08-31", "to": "2026-10-13"}
    trade = {"session": "2026-10-15", "symbol": "NIFTY"}

    def fake_run(config, root, symbols, intervals, layers, progress, regime_rows, rejected_candidates,
                 not_evaluated, **compute):   # T-971: workers / incremental / full / summary
        not_evaluated.append(dict(gap))
        return [trade]

    written = {}
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    result_file = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result_file))
    monkeypatch.setattr(engine, "run", fake_run)
    monkeypatch.setattr(stats, "build", lambda trades, config, meta: {**meta, "layers": {}, "universe": {},
                                                                       "regime": {}, "symbols": {}})
    monkeypatch.setattr(stats, "write", lambda result, path: written.update(result))

    assert cli.main(["run", "--layers", "REAL_OPTION"]) == 0

    block = written["not_evaluated"]
    assert block["symbol_sessions"] == 31 and block["by_reason"] == {"NO_POINT_IN_TIME_CATALOGUE": 31}
    assert block["rows"][0]["symbol"] == "360ONE" and block["rows"][0]["status"] == "NOT_EVALUATED"
    # T-3805: the job result says it in words; the raw codes are in the run's detail file
    detail = json.loads(result_file.read_text(encoding="utf-8"))["detail"]
    assert "31 stock-days could not be tested" in detail and "NO_POINT_IN_TIME_CATALOGUE" not in detail
    out = capsys.readouterr().out
    assert "  no list of option contracts was saved for that day: 31" in out and "NO_POINT_IN_TIME_CATALOGUE" not in out
    raw = (tmp_path / "backtest" / "run-detail.txt").read_text(encoding="utf-8")
    assert "31 symbol-sessions across 1 symbols (NO_POINT_IN_TIME_CATALOGUE 31)" in raw


def test_lookup_shows_the_symbol_not_evaluated_rows(tmp_path):
    from backtest.core import lookup
    path = tmp_path / "stats.json"
    row = {"layer": "REAL_OPTION", "symbol": "360ONE", "status": "NOT_EVALUATED",
           "reason_code": "NO_POINT_IN_TIME_CATALOGUE", "sessions": 31}
    path.write_text(json.dumps({"generated_at": "2026-10-17T00:00:00+00:00", "symbols": {}, "universe": {},
                                "not_evaluated": {"rows": [row, {**row, "symbol": "OTHER"}]}}), encoding="utf-8")
    result = lookup.backtest_for("360ONE", "STAGED_BREAKOUT", "CE", config={"lookup": {}}, stats_path=path)
    assert result["status"] == "UNAVAILABLE"
    assert result["not_evaluated"] == [row]
