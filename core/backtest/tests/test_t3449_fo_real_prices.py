"""T-3449: real NSE F&O daily prices (both bhavcopy layouts) into one store, Black-76 IV with flags, smile and term
structure, the REAL_PRICES / MODELLED label, the model check and the polite fetch. SIMULATED fixtures with known prices;
no network (the fetch gets a fake ``get``)."""
from __future__ import annotations

import math
import zipfile
from datetime import date, datetime, timezone

import pytest

from shared.contracts.option_facts import black76_implied_vol, black76_price
from backtest.core import MODELLED, REAL_OPTION, REAL_PRICES, one_premium_basis, premium_basis
from backtest.tools import fo_bhavcopy as fb
from backtest.tools import fo_iv
from backtest.tools import fo_model_check as check

RATE = 0.06
DAY = "2025-10-01"
MONTHLY, WEEKLY = "2025-10-28", "2025-10-07"
F_MONTH = 25000.0
SPOT = 24900.0
UDIFF_HEADER = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
                "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
                "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4")
LEGACY_HEADER = ("INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,"
                 "OPEN_INT,CHG_IN_OI,TIMESTAMP,")


def smile_vol(k: float) -> float:
    """The fixture's true smile: 14 % at the money, a put skew."""
    return 0.14 - 0.3 * k + 1.0 * k * k


def years(expiry: str, day: str = DAY) -> float:
    return (date.fromisoformat(expiry) - date.fromisoformat(day)).days / 365.0


def price(forward: float, strike: float, expiry: str, side: str) -> float:
    return round(black76_price(forward, strike, years(expiry), smile_vol(math.log(strike / forward)), RATE, side), 2)


def udiff_row(tp, sym, expiry, strike, side, close, contracts=500, lot=75, underlying=SPOT, oi=7500):
    strike_text = f"{strike:.2f}" if strike else ""
    return (f"{DAY},{DAY},FO,NSE,{tp},1,,{sym},,{expiry},{expiry},{strike_text},{side},X,{close},{close},{close},{close},"
            f"{close},{close},{underlying},{close},{oi},75,{contracts},1,1,F1,{lot},,,,,")


def udiff_file(tmp_path):
    lines = [UDIFF_HEADER, udiff_row("IDF", "NIFTY", MONTHLY, 0, "", F_MONTH)]
    for strike in range(24400, 25700, 100):
        for side in ("CE", "PE"):
            lines.append(udiff_row("IDO", "NIFTY", MONTHLY, strike, side, price(F_MONTH, strike, MONTHLY, side)))
    # a weekly expiry with no future: its forward comes from put-call parity
    f_week = SPOT * math.exp(RATE * years(WEEKLY))
    for strike in (24700, 24800, 24900, 25000, 25100):
        for side in ("CE", "PE"):
            lines.append(udiff_row("IDO", "NIFTY", WEEKLY, strike, side, price(f_week, strike, WEEKLY, side)))
    lines += [udiff_row("IDO", "NIFTY", MONTHLY, 27000, "CE", 0.05, contracts=900),      # at the tick floor
              udiff_row("IDO", "NIFTY", MONTHLY, 23000, "PE", 3.10, contracts=0),        # no trade: stale close
              udiff_row("IDO", "NIFTY", MONTHLY, 26000, "CE", price(F_MONTH, 26000, MONTHLY, "CE"), contracts=3),  # thin
              udiff_row("STF", "ABCAPITAL", "2025-11-25", 0, "", 300.0, lot=3100, underlying=299.85),
              udiff_row("STO", "ABCAPITAL", "2025-11-25", 290, "PE", 8.55, contracts=5, lot=3100, underlying=299.85),
              udiff_row("IDO", "NIFTY", MONTHLY, 22000, "PE", 1.10, contracts=0, oi=0),  # dead: no trade, no OI
              udiff_row("IDO", "nifty; rm", MONTHLY, 25000, "CE", 10.0)]                  # not an NSE symbol: skipped
    path = tmp_path / "inbox" / "BhavCopy_NSE_FO_0_0_0_20251001_F_0000.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def legacy_file(tmp_path, zipped=True):
    """1 Oct 2020 in the legacy layout (trailing comma, upper / mixed case dates, no underlying column)."""
    day, expiry, fwd = "01-OCT-2020", "29-Oct-2020", 11500.0
    y = (date(2020, 10, 29) - date(2020, 10, 1)).days / 365.0
    rows = [LEGACY_HEADER, f"FUTIDX,NIFTY,{expiry},0,XX,11400,11520,11380,{fwd},{fwd},250000,1,100,5,{day},"]
    for strike in (11300, 11400, 11500, 11600, 11700):
        for side in ("CE", "PE"):
            p = round(black76_price(fwd, strike, y, smile_vol(math.log(strike / fwd)), RATE, side), 2)
            rows.append(f"OPTIDX,NIFTY,{expiry},{strike},{side},{p},{p},{p},{p},{p},1200,1,300,10,{day},")
    rows += [f"FUTSTK,INFY,{expiry},0,XX,1000,1010,990,1005,1005,40,1,9,1,{day},",
             f"OPTSTK,INFY,{expiry},1000,CE,30,31,29,30.5,30.5,15,1,9,1,{day},",
             f"FUTIVX,INDIAVIX,{expiry},0,XX,20,21,19,20,20,1,1,1,0,{day},"]                 # not one of the four
    text = "\n".join(rows) + "\n"
    folder = tmp_path / "inbox"
    folder.mkdir(parents=True, exist_ok=True)
    if not zipped:
        path = folder / "fo01OCT2020bhav.csv"
        path.write_text(text, encoding="utf-8")
        return path
    path = folder / "fo01OCT2020bhav.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("fo01OCT2020bhav.csv", text)
    return path


# ── loader ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_both_layouts_normalise_to_one_schema(tmp_path):
    fmt, rows, skipped = fb.normalise(fb.read_rows(udiff_file(tmp_path)))
    assert fmt == "UDIFF" and skipped == 1
    fut = next(r for r in rows if r["instrument"] == "FUTIDX")
    assert (fut["symbol"], fut["expiry"], fut["strike"], fut["option_type"], fut["close"]) == ("NIFTY", MONTHLY, 0.0, "XX", F_MONTH)
    sto = next(r for r in rows if r["instrument"] == "OPTSTK")
    assert (sto["contracts"], sto["open_interest"], sto["lot_size"], sto["underlying"]) == (5, 7500, 3100, 299.85)
    assert {r["instrument"] for r in rows} == {"OPTIDX", "OPTSTK", "FUTIDX", "FUTSTK"}

    fmt, legacy, skipped = fb.normalise(fb.read_rows(legacy_file(tmp_path)))
    assert fmt == "LEGACY" and skipped == 1                       # FUTIVX is not loaded
    assert set(legacy[0]) == set(fb.COLUMNS)
    assert {r["trade_date"] for r in legacy} == {"2020-10-01"} and {r["expiry"] for r in legacy} == {"2020-10-29"}
    opt = next(r for r in legacy if r["instrument"] == "OPTIDX")
    assert opt["contracts"] == 1200 and opt["underlying"] is None and opt["source_format"] == "LEGACY"


def test_a_file_of_another_layout_is_refused_not_guessed(tmp_path):
    cm = tmp_path / "inbox" / "BhavCopy_NSE_CM_0_0_0_20251001_F_0000.csv"
    cm.parent.mkdir(parents=True)
    cm.write_text("TradDt,TckrSymb,SctySrs,ClsPric,TtlTrfVal,ISIN\n2025-10-01,INFY,EQ,1500,1,X\n", encoding="utf-8")
    with pytest.raises(ValueError):
        fb.normalise(fb.read_rows(cm))
    store = fb.Store(tmp_path / "fo.sqlite3")
    assert [r["status"] for r in fb.load_folder(cm.parent, store)] == ["REFUSED"]


def test_the_store_loads_each_day_once_and_replaces_a_changed_file(tmp_path):
    store = fb.Store(tmp_path / "fo_eod" / "fo_eod.sqlite3")
    udiff, legacy = udiff_file(tmp_path), legacy_file(tmp_path)
    loaded = {r["file"]: r for r in fb.load_folder(udiff.parent, store)}
    assert {k: r["status"] for k, r in loaded.items()} == {udiff.name: "LOADED", legacy.name: "LOADED"}
    assert loaded[udiff.name]["dead"] == 1 and loaded[udiff.name]["skipped"] == 1   # counted, never stored
    assert {r["status"] for r in fb.load_folder(udiff.parent, store)} == {"UNCHANGED"}
    assert store.dates() == ["2020-10-01", DAY]
    nifty = store.day(DAY, "NIFTY")
    assert len(nifty) == 1 + 26 + 10 + 3 and all(r["source_format"] == "UDIFF" for r in nifty)
    legacy.unlink()
    plain = legacy_file(tmp_path, zipped=False)
    plain.write_text(plain.read_text(encoding="utf-8").replace("FUTSTK,INFY", "FUTSTK,TCS"), encoding="utf-8")
    again = {r["file"]: r["status"] for r in fb.load_folder(udiff.parent, store)}
    assert again["fo01OCT2020bhav.csv"] == "LOADED"
    assert {r["symbol"] for r in store.day("2020-10-01")} == {"NIFTY", "INFY", "TCS"}   # the day was replaced, not added
    assert not [r for r in store.day("2020-10-01") if r["symbol"] == "INFY" and r["instrument"] == "FUTSTK"]


# ── Black-76 IV, flags, smile and term structure ──────────────────────────────────────────────────────────────

def test_black76_round_trip():
    p = black76_price(25000, 25500, 27 / 365, 0.17, RATE, "CE")
    assert abs(black76_implied_vol(p, 25000, 25500, 27 / 365, RATE, "CE") - 0.17) < 1e-4
    assert black76_implied_vol(1.0, 25000, 24000, 27 / 365, RATE, "CE") is None      # below intrinsic: no IV


def _surface(tmp_path):
    store = fb.Store(tmp_path / "fo.sqlite3")
    store.load(udiff_file(tmp_path))
    return fo_iv.surface(store.day(DAY), RATE)


def test_iv_is_recovered_off_the_same_expiry_future_and_parity_for_weeklies(tmp_path):
    result = _surface(tmp_path)
    by = {(p["expiry"], p["strike"], p["option_type"]): p for p in result["points"] if p["symbol"] == "NIFTY"}
    atm = by[(MONTHLY, 25000.0, "CE")]
    assert atm["forward"] == F_MONTH and atm["forward_basis"] == fo_iv.FUTURE and not atm["flags"]
    for strike in (24600, 25000, 25400):
        for side in ("CE", "PE"):
            p = by[(MONTHLY, float(strike), side)]
            assert abs(p["iv"] - smile_vol(math.log(strike / F_MONTH))) < 0.003, (strike, side, p["iv"])
    weekly = by[(WEEKLY, 24900.0, "PE")]
    assert weekly["forward_basis"] == fo_iv.PARITY
    assert abs(weekly["forward"] - SPOT * math.exp(RATE * years(WEEKLY))) < 1.0
    assert abs(weekly["iv"] - smile_vol(math.log(24900 / weekly["forward"]))) < 0.01
    stock = next(p for p in result["points"] if p["symbol"] == "ABCAPITAL")
    assert stock["forward"] == 300.0 and stock["forward_basis"] == fo_iv.FUTURE and stock["flags"] == ["THIN"]


def test_stale_and_illiquid_rows_are_flagged_and_kept_out_of_the_smile(tmp_path):
    result = _surface(tmp_path)
    by = {(p["strike"], p["option_type"]): p for p in result["points"] if p["expiry"] == MONTHLY and p["symbol"] == "NIFTY"}
    assert "TICK_FLOOR" in by[(27000.0, "CE")]["flags"]
    assert "NO_TRADES" in by[(23000.0, "PE")]["flags"]
    assert by[(26000.0, "CE")]["flags"] == ["THIN"]
    smile = result["smiles"][("NIFTY", MONTHLY)]
    ks = [k for k, _ in smile]
    assert ks == sorted(ks) and len(smile) == 13                      # one out-of-the-money point per liquid strike
    assert max(ks) < math.log(26000 / F_MONTH)                       # thin and tick-floor strikes left out


def test_the_smile_is_never_extrapolated_beyond_liquid_strikes(tmp_path):
    smile = _surface(tmp_path)["smiles"][("NIFTY", MONTHLY)]
    lo, hi = smile[0][0], smile[-1][0]
    assert fo_iv.smile_iv(smile, lo - 0.01) is None and fo_iv.smile_iv(smile, hi + 0.01) is None
    mid = fo_iv.smile_iv(smile, (smile[0][0] + smile[1][0]) / 2)
    assert min(smile[0][1], smile[1][1]) <= mid <= max(smile[0][1], smile[1][1])
    assert fo_iv.smile_iv([], 0.0) is None


def test_term_structure_per_date_has_each_expiry_atm_iv(tmp_path):
    term = {t["expiry"]: t for t in _surface(tmp_path)["term"]["NIFTY"]}
    assert set(term) == {WEEKLY, MONTHLY}
    assert term[MONTHLY]["days"] == 27 and term[WEEKLY]["days"] == 6
    assert abs(term[MONTHLY]["atm_iv"] - 0.14) < 0.003 and abs(term[WEEKLY]["atm_iv"] - 0.14) < 0.01
    assert term[MONTHLY]["forward_basis"] == fo_iv.FUTURE and term[WEEKLY]["forward_basis"] == fo_iv.PARITY


def test_legacy_options_price_off_the_future_without_an_underlying_column(tmp_path):
    store = fb.Store(tmp_path / "fo.sqlite3")
    store.load(legacy_file(tmp_path))
    result = fo_iv.surface(store.day("2020-10-01"), RATE)
    atm = next(p for p in result["points"] if p["symbol"] == "NIFTY" and p["strike"] == 11500 and p["option_type"] == "CE")
    assert atm["forward"] == 11500.0 and abs(atm["iv"] - 0.14) < 0.003
    assert fo_iv.write(store, "2020-10-01", result) == len(result["points"])
    assert fo_iv.done_dates(store) == {"2020-10-01"}


def test_stale_points_are_not_stored(tmp_path):
    store = fb.Store(tmp_path / "fo.sqlite3")
    store.load(udiff_file(tmp_path))
    result = fo_iv.surface(store.day(DAY), RATE)
    stale = sum("NO_TRADES" in p["flags"] for p in result["points"])
    assert stale == 1 and fo_iv.write(store, DAY, result) == len(result["points"]) - stale


# ── REAL_PRICES vs MODELLED ───────────────────────────────────────────────────────────────────────────────

def test_option_results_carry_their_premium_basis_and_are_never_ranked_together():
    assert premium_basis(REAL_OPTION) == REAL_PRICES and premium_basis(f"{MODELLED}|5minute") == MODELLED
    assert premium_basis("EQUITY|15minute") is None
    assert one_premium_basis([{"layer": REAL_OPTION}, {"premium_basis": REAL_PRICES}]) == REAL_PRICES
    with pytest.raises(ValueError):
        one_premium_basis([{"layer": REAL_OPTION}, {"layer": MODELLED}])


def test_engine_trade_rows_and_stats_layers_say_their_premium_basis():
    from shared.contracts.option_contract import Contract
    from shared.session import IST
    from shared.contracts.bar import Bar
    from option_charges import costs_on_base, load_costs
    from backtest.core import engine, load_config, stats
    day = date(2026, 10, 1)
    contract = Contract("NIFTY26OCT25000CE", 1, "NIFTY", date(2026, 10, 27), 25000.0, "CE", 75)
    at = datetime(2026, 10, 1, 10, 0, tzinfo=IST)
    bars = [Bar(at, 100, 101, 99, 100, 1), Bar(at.replace(minute=5), 101, 120, 100, 118, 1)]
    costs = costs_on_base(load_costs(), None)
    rows = {layer: engine._trade(layer, "5minute", "NIFTY", "TEST", "CE", day, at, 100.0, 80.0, [115.0], contract,
                                 bars, 5, costs, {}, 1, {}) for layer in (REAL_OPTION, MODELLED)}
    assert rows[REAL_OPTION]["premium_basis"] == REAL_PRICES and rows[MODELLED]["premium_basis"] == MODELLED
    trades = [{**rows[layer], "session": f"2026-10-{d:02d}", "entry_at": f"2026-10-{d:02d}T10:00:00+05:30",
               "horizon_complete": True} for layer in (REAL_OPTION, MODELLED) for d in range(1, 13)]
    built = stats.build(trades, load_config(), calibration=[], holdout_fraction=0.25)
    assert built["layers"]["REAL_OPTION|5minute"]["premium_basis"] == REAL_PRICES
    assert built["layers"]["MODELLED|5minute"]["premium_basis"] == MODELLED


# ── the model check ───────────────────────────────────────────────────────────────────────────────────────

def test_model_check_splits_the_error_by_moneyness_dte_and_vix(tmp_path):
    store = fb.Store(tmp_path / "fo.sqlite3")
    store.load(udiff_file(tmp_path))
    points = check.real_points(store, "2025-01-01", None, RATE)
    assert points and all(p["spot"] == SPOT for p in points if p["symbol"] == "NIFTY")

    def model(p):                                   # a model 10 % rich at a flat 20 % IV
        return p["price"] * 1.1, 0.20, "TEST_MODEL"
    out = check.compare(points, model, lambda day: 13.0)
    assert out["points"] == sum(1 for p in points if not p["flags"]) and out["model_basis"] == {"TEST_MODEL": out["points"]}
    assert abs(out["level_error"]["moneyness"]["ALL"]["median"] - 0.1) < 1e-9
    assert set(out["level_error"]["vix"]) == {"LOW", "ALL"}
    assert {"ATM", "OTM"} <= set(out["level_error"]["moneyness"]) and "14-29" in out["level_error"]["dte"]
    assert "REAL_PRICES" in out["label"] and "MODELLED" in out["label"]
    assert check.compare(points, lambda p: None, lambda day: None)["not_modelled"] == out["points"]


def test_engine_model_prices_a_point_from_closes_before_its_date():
    from types import SimpleNamespace
    from backtest.core import load_config
    config = load_config()
    days = [date(2025, 8, 1).toordinal() + i for i in range(60)]
    series = {}
    for name, level in (("NIFTY 50", 24000.0), ("INDIA VIX", 13.0)):
        series[name] = [SimpleNamespace(session=date.fromordinal(d), close=level * (1 + 0.004 * ((i % 5) - 2)))
                        for i, d in enumerate(days)]
    cache = SimpleNamespace(daily=lambda symbol: series.get(symbol, []))
    model = check.engine_model(cache, config)
    point = {"symbol": "NIFTY", "trade_date": DAY, "expiry": MONTHLY, "strike": 25000.0, "option_type": "CE",
             "spot": SPOT, "years": years(MONTHLY)}
    premium, iv, basis = model(point)
    assert premium > 0 and 0.05 < iv < 1.5 and basis in ("VIX_PATH", "REALISED_PROXY")
    assert model({**point, "trade_date": "2025-08-02"}) is None          # too little history before that date


# ── the fetch (no network: a fake get) ────────────────────────────────────────────────────────────────────────

AFTER_CLOSE = datetime(2026, 11, 13, 14, 0, tzinfo=timezone.utc)      # 19:30 IST


def test_file_names_follow_the_layout_of_their_date():
    assert fb.file_url(date(2024, 7, 5))[0] == "fo05JUL2024bhav.csv.zip"
    name, url = fb.file_url(date(2024, 7, 8))
    assert name == "BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip" and url.endswith("/content/fo/" + name)
    assert "/DERIVATIVES/2016/JAN/fo04JAN2016bhav.csv.zip" in fb.file_url(date(2016, 1, 4))[1]


def test_fetch_is_polite_skips_what_it_has_and_stops_on_a_refusal(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / fb.file_url(date(2025, 10, 1))[0]).write_bytes(b"PK old")
    calls, sleeps = [], []

    def get(url):
        calls.append(url)
        return (404, b"") if "20251002" in url else (200, b"PK\x03\x04zip")
    out = fb.fetch(date(2025, 9, 30), date(2025, 10, 6), inbox, get=get, pause=3.0, sleep=sleeps.append,
                   may_be_session=lambda d: d.weekday() < 5, now=AFTER_CLOSE)
    assert out == {"status": "DONE", "fetched": 3, "already": 1, "no_file": ["2025-10-02"]}
    assert len(calls) == 4 and sleeps == [3.0] * 3                  # weekend skipped, one pause between requests
    assert (inbox / fb.file_url(date(2025, 10, 6))[0]).read_bytes().startswith(b"PK")

    refused = fb.fetch(date(2025, 10, 7), date(2025, 10, 9), inbox, get=lambda url: (429, b""), sleep=lambda s: None,
                       may_be_session=lambda d: True, now=AFTER_CLOSE)
    assert refused["status"] == "STOPPED" and "429" in refused["reason"]


def test_fetch_in_market_hours_is_slower_not_refused(tmp_path):
    """Owner 13 Nov 2026: downloads may run in market hours, at SESSION_PAUSE_SECONDS between files."""
    waits = []
    in_session = datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)   # 10:30 IST on a trading Friday
    out = fb.fetch(date(2026, 11, 10), date(2026, 11, 11), tmp_path, get=lambda url: (404, b""), sleep=waits.append,
                   may_be_session=lambda d: True, now=in_session, pause=1.0)
    assert out["status"] != "REFUSED"
    assert waits and min(waits) >= fb.SESSION_PAUSE_SECONDS
