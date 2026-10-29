"""T-377 (audit RV-002/004/006/008/009/010): rules verification fixes. Expected values are typed from the primary
sources (official NSE constituent CSV read 6 Oct 2026, NSE holiday circular FAOP71777, zerodha.com/charges, RBI
T-bill result of 9 Sep 2026), never derived from the code under test."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import yaml

import index_constituents as ic
import market_rates
from market_events import cli, sources as src
from orchestrator import option_guide
from market_contracts import option_facts
from orchestrator.instruments import InstrumentRegistry
from replay_lab.backtest import engine, load_config
from signal_engine import validation

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
OLD_NOT_MEMBERS = {"BPCL", "BRITANNIA", "DIVISLAB", "HEROMOTOCO", "INDUSINDBK", "LTIM", "TATAMOTORS", "WIPRO"}
NEW_MEMBERS = {"BEL", "BSE", "ETERNAL", "INDIGO", "JIOFIN", "MAXHEALTH", "TMPV", "TRENT"}

CSV_HEADER = "Company Name,Industry,Symbol,Series,ISIN Code\n"


def good_csv(symbols=None, industry="Services") -> str:
    symbols = symbols or [f"SYM{i:02d}" for i in range(50)]
    return CSV_HEADER + "".join(f"Co {s},{industry},{s},EQ,INE{i:06d}\n" for i, s in enumerate(symbols))


# ---------------------------------------------------------------- RV-002 constituents
def test_shipped_constituent_file_is_the_official_list():
    got = ic.load_nifty50(ic.CONFIG_FILE, today=date(2026, 10, 7))
    symbols = set(got.symbols)
    assert got.status == ic.FRESH and len(got.rows) == 50 and len(symbols) == 50
    assert not (symbols & OLD_NOT_MEMBERS)
    assert NEW_MEMBERS <= symbols
    assert got.fetched_on == date(2026, 10, 6) and got.source_url.endswith("ind_nifty50list.csv")


def test_constituent_list_goes_stale_when_a_review_was_missed():
    got = ic.load_nifty50(ic.CONFIG_FILE, today=date(2026, 10, 6) + timedelta(days=201))
    assert got.status == ic.STALE and not got.verified and got.rows        # still usable, never reported as verified


def test_constituent_parser_rejects_short_blocked_and_duplicate_bodies():
    with pytest.raises(ic.ConstituentsError):
        ic.parse_nifty50_csv(good_csv([f"S{i}" for i in range(49)]))
    with pytest.raises(ic.ConstituentsError):
        ic.parse_nifty50_csv("<html>Access Denied</html>")
    with pytest.raises(ic.ConstituentsError):
        ic.parse_nifty50_csv(good_csv(["A"] * 50))


def test_registry_serves_official_constituents_and_official_sectors():
    reg = InstrumentRegistry()
    bare = {s.removeprefix("NSE:") for s in reg.nifty50_constituents()}
    assert len(bare) == 50 and not (bare & OLD_NOT_MEMBERS) and NEW_MEMBERS <= bare
    # Official NSE industry names (niftyindices CSV, 6 Oct 2026), including the ones the old map had wrong.
    assert reg.sector_for_symbol("ADANIENT") == "Metals & Mining"
    assert reg.sector_for_symbol("ADANIPORTS") == "Services"
    assert reg.sector_for_symbol("COALINDIA") == "Oil Gas & Consumable Fuels"
    assert reg.sector_for_symbol("NSE:LT") == "Construction"
    assert reg.sector_for_symbol("TRENT") == "Consumer Services"


def test_nightly_job_writes_the_dated_file_and_rejects_a_bad_download(tmp_path, monkeypatch):
    monkeypatch.delenv("MARKET_EVENTS_DIR", raising=False)
    now = datetime(2026, 10, 7, 21, 0, tzinfo=timezone.utc)
    body = {"text": good_csv()}
    http = src.PoliteHttp({"min_interval_seconds": 0, "retries": 0}, None, 0, now=lambda: now, sleep=lambda s: None,
                          transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body["text"])))
    cfg = {"data_dir": str(tmp_path / "ev"), "fo_universe_only": False, "kite_catalogue_file": "",
           "sources": {"nifty50_constituents": {"enabled": True, "url": "https://archives.nseindia.com/content/indices/ind_nifty50list.csv",
                                                "attempts": 1}}}
    res = cli.download(cfg, http=http, now=lambda: now, push=False)
    assert res["nifty50_constituents"]["status"] == "OK" and res["nifty50_constituents"]["constituents"] == 50
    target = tmp_path / "ev" / ic.RUNTIME_FILE_NAME
    stored = json.loads(target.read_text(encoding="utf-8"))
    assert stored["fetched_on"] == "2026-10-07" and len(stored["rows"]) == 50 and stored["source_url"].startswith("https://")
    assert ic.load_nifty50(target, today=date(2026, 10, 8)).status == ic.FRESH
    body["text"] = "<html>blocked</html>"                                  # NSE answers with a block page
    res = cli.download(cfg, http=http, now=lambda: now, push=False)
    assert res["nifty50_constituents"]["status"] == "UNAVAILABLE"
    assert json.loads(target.read_text(encoding="utf-8"))["rows"] == stored["rows"]       # last good copy kept
    assert cli.exit_code(res, advisory=True) == 0


def test_the_freshest_valid_copy_wins(tmp_path):
    newer = tmp_path / "newer.json"
    rows = ic.parse_nifty50_csv(good_csv())
    ic.write_nifty50(newer, rows, fetched_on=date(2026, 10, 7), source_url="u")
    old = ic.load_nifty50(ic.CONFIG_FILE, today=date(2026, 10, 7))
    best = None
    for p in (ic.CONFIG_FILE, newer):
        got = ic.load_nifty50(p, today=date(2026, 10, 7))
        best = got if best is None or got.fetched_on > best.fetched_on else best
    assert best.fetched_on == date(2026, 10, 7) and old.fetched_on == date(2026, 10, 6)


# ---------------------------------------------------------------- RV-008 exercise style
def test_stock_options_are_labelled_european():
    assert "American" not in option_guide.MODEL_NOTE and "European" in option_guide.MODEL_NOTE
    text = (CONFIG_DIR / "option_guide.yaml").read_text(encoding="utf-8")
    assert "are American" not in text and "EUROPEAN" in text
    py = (Path(option_guide.__file__)).read_text(encoding="utf-8")
    assert "stock options are American" not in py


# ---------------------------------------------------------------- RV-009 delivery NSE charge
def test_delivery_nse_charge_is_0_00307_in_costs_and_registry():
    costs = yaml.safe_load((CONFIG_DIR / "costs.yaml").read_text(encoding="utf-8"))
    assert costs["equity_delivery"]["nse_txn_pct"] == 0.00307
    reg = yaml.safe_load((CONFIG_DIR / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = next(r for r in reg["settings"] if r["id"] == "rules.costs_equity_delivery") if "settings" in reg else \
        next(r for r in reg if isinstance(r, dict) and r.get("id") == "rules.costs_equity_delivery")
    assert row["default"]["nse_txn_pct"] == 0.00307


# ---------------------------------------------------------------- RV-010 risk-free rate
def test_risk_free_rate_is_one_dated_sourced_value_used_everywhere():
    rates = yaml.safe_load((CONFIG_DIR / "market_rates.yaml").read_text(encoding="utf-8"))
    assert rates["as_of"] >= "2026-10-22" and rates["risk_free_rate"] == 0.0552
    assert any("rbi.org.in" in s for s in rates["sources"])
    assert 0.054 < rates["risk_free_rate"] < 0.057                      # 91-day T-bill cut-off 5.5199 % (RBI, 30 Sep 2026)
    assert market_rates.risk_free_rate() == 0.0552
    assert market_rates.risk_free_rate(CONFIG_DIR / "does-not-exist.yaml") == market_rates.FALLBACK_RISK_FREE_RATE
    ideas = yaml.safe_load((CONFIG_DIR / "ideas.yaml").read_text(encoding="utf-8"))
    selection = yaml.safe_load((CONFIG_DIR / "selection.yaml").read_text(encoding="utf-8"))
    guide = yaml.safe_load((CONFIG_DIR / "option_guide.yaml").read_text(encoding="utf-8"))
    backtest = load_config()
    assert ideas["options"]["risk_free_rate"] == 0.0552
    assert selection["features"]["risk_free_rate"] == 0.0552
    assert guide["model"]["risk_free_rate"] == 0.0552
    assert backtest["engine"]["modelled"]["risk_free_rate"] == 0.0552
    assert option_facts.DEFAULTS["model"]["risk_free_rate"] == 0.0552


# ---------------------------------------------------------------- RV-006 holiday-aware expiries
HOLIDAYS_2026 = {2026: {"2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
                        "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
                        "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25"}}


def test_weekly_expiry_on_a_holiday_moves_to_the_previous_trading_day():
    model = load_config()["engine"]["modelled"]
    weekly = engine.modelled_expiries("NIFTY", date(2026, 10, 15), model, holidays=HOLIDAYS_2026)
    assert date(2026, 10, 19) in weekly and date(2026, 10, 20) not in weekly      # Tue 20 Oct 2026 is a holiday
    assert date(2026, 10, 27) in weekly
    assert date(2026, 11, 9) in weekly and date(2026, 11, 10) not in weekly       # Tue 10 Nov 2026 is a holiday
    # without any holiday list the plain weekday rule applies (history before 2026: documented approximation)
    plain = engine.modelled_expiries("NIFTY", date(2026, 10, 15), model, holidays={})
    assert date(2026, 10, 20) in plain


def test_monthly_expiry_on_a_holiday_moves_back_and_default_uses_the_calendar_file():
    model = load_config()["engine"]["modelled"]
    nov = engine.modelled_expiries("RELIANCE", date(2026, 11, 2), model)            # last Tuesday 24 Nov is a holiday
    assert nov[0] == date(2026, 11, 23)
    assert engine.modelled_expiries("RELIANCE", date(2025, 7, 1), model)[0] == date(2025, 7, 31)   # unchanged history


def test_previous_trading_day_skips_weekends_and_consecutive_holidays():
    assert engine.previous_trading_day(date(2026, 10, 20), HOLIDAYS_2026) == date(2026, 10, 19)
    assert engine.previous_trading_day(date(2026, 10, 3), {2026: {"2026-10-02", "2026-10-03"}}) == date(2026, 10, 1)  # Sat
    assert engine.previous_trading_day(date(2026, 10, 21), HOLIDAYS_2026) == date(2026, 10, 21)


def test_validation_mirror_has_the_same_holiday_shift():
    model = load_config()["engine"]["modelled"]
    for underlying, session in (("NIFTY", date(2026, 10, 15)), ("RELIANCE", date(2026, 11, 2)), ("NIFTY", date(2026, 11, 2))):
        assert validation.modelled_expiries(underlying, session, model, holidays=HOLIDAYS_2026) == \
            engine.modelled_expiries(underlying, session, model, holidays=HOLIDAYS_2026)
