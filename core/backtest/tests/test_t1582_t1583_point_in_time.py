"""T-1582 / T-1583: point-in-time stock universe from NSE CM bhavcopy files and point-in-time option catalogue from the
captured contracts. Before both, every stock-session before the first NIFTY Total Market snapshot (14 Oct 2026) and
every option session before the first NFO catalogue snapshot was NOT_EVALUATED (1,417,230 and 106,670 on 22 Oct).
Fixtures are SIMULATED files with known values."""
import gzip
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

from ideas.ideas.options import choose_contract
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.core import data, engine
from backtest.tests.test_nightly_reports_and_catalogue_gaps import with_previous_sessions
from backtest.tools import cm_bhavcopy as cm

UDIFF = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
         "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
         "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4")
LEGACY = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,"
CR = 1e7


def _udiff(day: date, rows: list[tuple]) -> str:
    lines = [UDIFF]
    for symbol, series, close, value, isin in rows:
        lines.append(f"{day.isoformat()},{day.isoformat()},CM,NSE,STK,1,{isin},{symbol},{series},,,,,X,1,1,1,{close},"
                     f"1,1,,,,,{int(value / close)},{value},1,F1,1,,,,,")
    return "\n".join(lines) + "\n"


def _legacy(day: date, rows: list[tuple]) -> str:
    stamp = day.strftime("%d-%b-%Y").upper()
    lines = [LEGACY] + [f"{s},{series},1,1,1,{close},1,1,{int(value / close)},{value},{stamp},1,{isin},"
                        for s, series, close, value, isin in rows]
    return "\n".join(lines) + "\n"


def _days(n: int, start: date = date(2018, 1, 1)) -> list[date]:
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


# ── T-1582: the CM bhavcopy liquidity universe ──────────────────────────────────────────────────────────────────

def _universe_files(tmp_path: Path) -> tuple[Path, list[date]]:
    """30 sessions. LIQUID: 6 cr a day, price 100. GONE: liquid, then delisted after day 24 (a stock that left later).
    CHEAP: 6 cr a day at price 40 (below min_price). THIN: 2 cr a day. OLDNAME renamed NEWNAME on day 15 (same ISIN).
    Days 0-14 are legacy files, 15-29 UDiFF (both formats in one history)."""
    days = _days(30)
    folder = tmp_path / "cm_bhavcopy"
    folder.mkdir()
    for k, day in enumerate(days):
        rows = [("LIQUID", "EQ", 100.0, 6 * CR, "INE000A01001"), ("CHEAP", "EQ", 40.0, 6 * CR, "INE000C01001"),
                ("THIN", "EQ", 100.0, 2 * CR, "INE000D01001"), ("LIQUID", "BL", 100.0, 900 * CR, "INE000A01001"),
                ("OLDNAME" if k < 15 else "NEWNAME", "EQ", 200.0, 7 * CR, "INE000E01001")]
        if k <= 24:
            rows.append(("GONE", "EQ", 100.0, 6 * CR, "INE000B01001"))
        if k < 15:
            (folder / f"cm{day.strftime('%d%b%Y').upper()}bhav.csv").write_text(_legacy(day, rows), encoding="utf-8")
        else:
            (folder / f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv").write_text(_udiff(day, rows), encoding="utf-8")
    return folder, days


def _build(folder: Path) -> data.LiquidityUniverse:
    files = cm.bhavcopy_files(folder)
    result = cm.build((cm.normalise(cm.read_rows(p)) for p in files), 50, 5, ["EQ"])
    return data.LiquidityUniverse(result)


def test_house_rule_applies_as_of_each_open_from_earlier_sessions_only(tmp_path):
    folder, days = _universe_files(tmp_path)
    universe = _build(folder)
    assert universe.days == days
    # 20 earlier sessions are needed for the turnover average: day 19 has 19 before it, day 20 has 20
    assert not universe.member("LIQUID", days[19]) and universe.member("LIQUID", days[20])
    assert universe.members(days[25]) == {"LIQUID", "NEWNAME", "GONE"}   # GONE traded on day 24, before this open
    assert universe.members(days[26]) == {"LIQUID", "NEWNAME"}
    assert "CHEAP" not in universe.runs and "THIN" not in universe.runs
    assert not universe.defined(days[0]) and universe.defined(days[1])


def test_a_stock_that_left_later_still_enters_on_past_days(tmp_path):
    """No survivorship: GONE is delisted after day 24 but was liquid before, so it is a member at the opens of days 20-25."""
    folder, days = _universe_files(tmp_path)
    universe = _build(folder)
    assert [d for d in days if universe.member("GONE", d)] == days[20:26]


def test_a_renamed_stock_carries_its_current_name_back_through_history(tmp_path):
    folder, days = _universe_files(tmp_path)
    universe = _build(folder)
    assert universe.member("NEWNAME", days[20]) and "OLDNAME" not in universe.runs
    result = cm.build((cm.normalise(cm.read_rows(p)) for p in cm.bhavcopy_files(folder)), 50, 5, ["EQ"])
    assert result["renamed"] == {"OLDNAME": "NEWNAME"}


def test_the_built_file_is_read_by_the_backtest_from_the_configured_path(tmp_path):
    folder, days = _universe_files(tmp_path)
    result = cm.build((cm.normalise(cm.read_rows(p)) for p in cm.bhavcopy_files(folder)), 50, 5, ["EQ"])
    cm.write(result, tmp_path / "catalogue" / "liq.json.gz", files=30)
    config = {"engine": {"equity": {"point_in_time_universe": {"file": "catalogue/liq.json.gz"}}}}
    universe = data.liquidity_universe(tmp_path, config)
    assert universe is not None and universe.member("LIQUID", days[21])
    assert data.liquidity_universe(tmp_path, {}) is None
    with gzip.open(tmp_path / "catalogue" / "liq.json.gz", "rt", encoding="utf-8") as fh:
        assert json.load(fh)["files"] == 30


def _equity_ctx(monkeypatch, universe, sessions):
    bars = [Bar(datetime.combine(s, time(9, 15), IST), 100, 101, 99, 100, 10) for s in sessions]
    daily = [Bar(datetime.combine(sessions[0] - timedelta(days=i), time(15, 30), IST), 100, 101, 99, 100, 1)
             for i in range(70, 0, -1)]
    daily = with_previous_sessions(daily, sessions)

    class Cache:
        root = Path(".")

        def bars(self, interval, symbol):
            return bars if interval == "15minute" else []

        def daily(self, symbol):
            return daily

    eligible = []
    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 1})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "total_market_symbols", lambda root, config, as_of: [])   # no snapshot yet
    monkeypatch.setattr(engine, "liquidity_universe", lambda root, config: universe)
    monkeypatch.setattr(engine, "simulate_equity",
                        lambda *a, eligible_sessions, allow_sell: eligible.append(eligible_sessions) or [])
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, horizon=1, params={}, families=set(), members_memo={},
                          equity={"source_interval": "15minute", "bar_minutes": 1, "universe": "total_market",
                                  "notional_rupees": 100000, "min_daily_sessions": 60})
    return ctx, eligible


def test_equity_replay_uses_the_liquidity_universe_before_the_first_snapshot(monkeypatch, tmp_path):
    folder, days = _universe_files(tmp_path)
    universe = _build(folder)
    ctx, eligible = _equity_ctx(monkeypatch, universe, days[18:23])
    gaps: dict = {}
    assert engine.equity_trades(ctx, "GONE", lambda s: None, [], gaps) == []
    assert eligible == [set(days[20:23])]                                    # members only, from day 20
    assert gaps == {}                                                         # every session had a universe


def test_sessions_with_neither_universe_stay_not_evaluated(monkeypatch, tmp_path):
    folder, days = _universe_files(tmp_path)
    universe = _build(folder)
    later = [days[-1] + timedelta(days=3)]                                    # after the last bhavcopy file
    ctx, eligible = _equity_ctx(monkeypatch, universe, later)
    gaps: dict = {}
    engine.equity_trades(ctx, "LIQUID", lambda s: None, [], gaps)
    assert [(r["reason_code"], r["sessions"]) for r in gaps.values()] == [("NO_POINT_IN_TIME_UNIVERSE", 1)]


def test_members_without_replay_bars_are_counted_not_dropped(monkeypatch, tmp_path):
    folder, days = _universe_files(tmp_path)
    universe = _build(folder)
    monkeypatch.setattr(engine, "liquidity_universe", lambda root, config: universe)
    monkeypatch.setattr(engine, "total_market_symbols", lambda root, config, as_of: [])
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=SimpleNamespace(root=Path(".")), config={}, members_memo={})
    gaps: dict = {}
    engine.record_unreplayed_members(ctx, ["LIQUID", "NEWNAME"], gaps)       # GONE has no replay bars (delisted)
    assert [(r["symbol"], r["reason_code"], r["sessions"]) for r in gaps.values()] == [("GONE", "NO_REPLAY_BARS", 6)]


# ── T-1583: the catalogue evidenced by the captured contracts ───────────────────────────────────────────────────

D0, D1, D2 = date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 3)
EXPIRY = date(2026, 9, 29)


def _minute(day: date, hh: int = 9, mm: int = 15) -> Bar:
    return Bar(datetime.combine(day, time(hh, mm), IST), 10, 11, 9, 10, 100)


def test_a_contract_is_listed_from_its_first_traded_open_until_expiry():
    at_open = Contract("T26SEP100CE", 1, "T", EXPIRY, 100, "CE", 50)
    late = Contract("T26SEP110CE", 2, "T", EXPIRY, 110, "CE", 50)           # first traded 11:00 on D1
    expired = Contract("T26AUG100CE", 3, "T", date(2026, 8, 25), 100, "CE", 50)
    first = {at_open: _minute(D1), late: _minute(D1, 11, 0), expired: _minute(date(2026, 8, 3))}
    listed = lambda day: engine.traded_catalogue([at_open, late, expired], first.get, day)   # noqa: E731
    assert listed(D0) == []                                                   # nothing traded yet
    assert listed(D1) == [at_open]                                            # intraday newcomer waits a session
    assert listed(D2) == [at_open, late]


def test_the_rule_never_gets_a_substitute_strike_or_expiry():
    """Only 110 / 120 CE were captured. The first OTM strike above 101 is 105 (grid step 5 from the PE chain):
    the completed chain hands the rule an UNCAPTURED 105, never the captured 110."""
    captured = [Contract("T26SEP110CE", 1, "T", EXPIRY, 110, "CE", 50),
                Contract("T26SEP120CE", 2, "T", EXPIRY, 120, "CE", 50),
                Contract("T26SEP95PE", 3, "T", EXPIRY, 95, "PE", 50), Contract("T26SEP100PE", 4, "T", EXPIRY, 100, "PE", 50)]
    step = engine.captured_step(captured)
    assert step == 5
    chain = engine.complete_chain(captured, step, "T", D1, 101.0, {})
    params = {"options": {"min_sessions_to_expiry": 2}}
    pick = choose_contract(chain, 101.0, "CE", D1, params)
    assert (pick.strike, pick.tradingsymbol.endswith(engine.UNCAPTURED)) == (105, True)
    assert choose_contract(captured, 101.0, "CE", D1, params).strike == 110   # what substitution would have done
    # an October contract captured, but September's monthly expiry (the nearest) was not: the rule gets a placeholder
    october = [Contract("T26OCT105CE", 5, "T", date(2026, 10, 27), 105, "CE", 50),
               Contract("T26OCT110CE", 6, "T", date(2026, 10, 27), 110, "CE", 50)]
    model = {"expiry_weekday": [{"from": "2025-09-01", "weekday": 1}], "weekly_expiries": {}}
    pick = choose_contract(engine.complete_chain(october, 5, "T", D1, 101.0, model), 101.0, "CE", D1, params)
    assert (pick.expiry, pick.tradingsymbol.endswith(engine.UNCAPTURED)) == (EXPIRY, True)


def _real_option_ctx(monkeypatch, captured, pick):
    sessions = [D0, D1, D2]
    minutes = [_minute(s) for s in sessions]
    daily = [Bar(datetime.combine(D0 - timedelta(days=1), time(15, 30), IST), 100, 101, 99, 100, 1)] + \
            [Bar(datetime.combine(s, time(15, 30), IST), 100, 101, 99, 100, 1) for s in sessions]
    daily = with_previous_sessions(daily, sessions)
    premium ={c.tradingsymbol: [_minute(s) for s in (D1, D2)] for c in captured}

    class Cache:
        def bars(self, interval, symbol):
            return minutes if interval == "minute" else []

        def daily(self, symbol):
            return daily

        def option_minutes(self, tradingsymbol):
            return premium[tradingsymbol]

        def contracts(self, as_of=None):
            return {}                                                          # no NFO snapshot at all

        def captured_contracts(self):
            return {"T": captured}

    seen = []

    def probe(ctx, u, session, bars, sessions_bars, sessions, prev, interval, contracts, option_bars, not_ready):
        seen.append((session, sorted(c.tradingsymbol for c in contracts)))
        option_bars(pick(contracts))                                           # the rule's own pick asks for premium
        return []

    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, bars: [SimpleNamespace(session=b.session) for b in bars])
    monkeypatch.setattr(engine, "_has_file", lambda cache, tradingsymbol: tradingsymbol in premium)
    monkeypatch.setattr(engine, "trial_day_ideas", probe)                     # an option family's per-session call
    ctx = SimpleNamespace(history_from=date(2018, 1, 1), cache=Cache(), config={}, families=set(), horizon=1, params={}, model={})
    return ctx, seen


def test_real_option_replay_runs_on_the_traded_contracts_before_any_snapshot(monkeypatch):
    captured = [Contract("T26SEP100CE", 1, "T", EXPIRY, 100, "CE", 50), Contract("T26SEP105CE", 2, "T", EXPIRY, 105, "CE", 50)]
    ctx, seen = _real_option_ctx(monkeypatch, captured, lambda contracts: captured[0])
    gaps: dict = {}
    engine.real_option_trades(ctx, "T", lambda s: None, [], gaps)
    assert [s for s, _ in seen] == [D1, D2]                                   # D0: nothing had traded yet
    assert {"T26SEP100CE", "T26SEP105CE"} <= set(seen[0][1])
    # T-3806: D0 is before the first real option bar (D1): outside the layer's data, reported apart, not an unknown
    assert [(r["reason_code"], r["sessions"]) for r in gaps.values()] == [("BEFORE_LAYER_DATA", 1)]


def test_a_pick_on_an_uncaptured_strike_makes_the_session_not_evaluated(monkeypatch):
    captured = [Contract("T26SEP100CE", 1, "T", EXPIRY, 100, "CE", 50), Contract("T26SEP105CE", 2, "T", EXPIRY, 105, "CE", 50)]
    uncaptured = lambda contracts: next(c for c in contracts if c.strike == 110 and c.option_type == "CE")  # noqa: E731
    ctx, seen = _real_option_ctx(monkeypatch, captured, uncaptured)
    gaps: dict = {}
    engine.real_option_trades(ctx, "T", lambda s: None, [], gaps)
    by_reason = {r["reason_code"]: r["sessions"] for r in gaps.values()}
    assert by_reason == {"BEFORE_LAYER_DATA": 1, "CONTRACT_NOT_CAPTURED": 2}   # T-3806: D0 precedes the first option bar
