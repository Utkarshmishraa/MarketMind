"""T-3531 / T-3515 (owner 14 Nov 2026): capture priority for the strategy engine and the captured / not-captured record.

Old behaviour these tests fail on: the plan had no place for open positions' legs or the contracts the strategy engine
evaluates (index near the money always came first), no wing class for spreads and hedges, BSE F&O (BFO) SENSEX / BANKEX
contracts were out of scope, and the coverage record had no per underlying / expiry / strike band facts, no last-seen
time, no stored contract lists for a research report to cite, and no endpoint. Fixed data and clocks; no Kite.
"""
from __future__ import annotations

import asyncio
import csv
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from collector import instruments as ins
from collector.capture_pool import RawCapture, read_evaluating, write_evaluating
from collector.raw_capture import CaptureHealth
from shared.contracts.capture_coverage import read_coverage, used_coverage_line
from shared.observability.service_token import service_headers

try:
    from .fake_ticker import ist
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist

DAY = date(2026, 11, 16)
HEADER = ["instrument_token", "exchange_token", "tradingsymbol", "name", "last_price", "expiry", "strike", "tick_size",
          "lot_size", "instrument_type", "segment", "exchange"]
INDEX = {"NIFTY": (24000, 50), "BANKNIFTY": (52000, 100), "FINNIFTY": (23500, 50), "MIDCPNIFTY": (12500, 25),
         "NIFTYNXT50": (68000, 100)}
INDEX_EXPIRIES = ("2026-11-17", "2026-11-24", "2026-12-01", "2026-12-29")
STOCK_EXPIRIES = ("2026-11-24", "2026-12-29", "2027-01-26")
FUT_EXPIRIES = ("2026-11-24", "2026-12-29", "2027-01-26")
# BSE contracts: lots and expiry days that exist ONLY in this list (the plan must carry the list's own values)
BSE = {"SENSEX": (80000, 100, 20, ("2026-11-19", "2026-11-26", "2026-12-24")),
       "BANKEX": (60000, 100, 30, ("2026-11-23", "2026-11-30", "2026-12-28"))}
RULES = ins.PlanRules(index_expiries=2, index_strikes=15, stock_underlyings=200, stock_expiries=1, stock_strikes=5,
                      index_wing_strikes=30, stock_wing_strikes=10)


def _row(token, sym, name, expiry, strike, itype, lot, exchange):
    seg = f"{exchange}-{'FUT' if itype == 'FUT' else 'OPT'}"
    return [token, 1, sym, name, 0, expiry, strike, 0.05, lot, itype, seg, exchange]


def synthetic_master():
    """41,220 intended NFO futures and options (5 index roots x 4 expiries x 81 strikes x CE/PE + 3 futures; 294 stocks
    x (3 futures + 3 expiries x 21 strikes x CE/PE); one padding stock of 3 futures + 18 strikes x CE/PE), one expired
    contract, and BFO: SENSEX / BANKEX (3 expiries x 41 strikes x CE/PE + a future) and one BSE stock option."""
    rows, tok = [], 100_000
    for name, (spot, step) in INDEX.items():
        for e in FUT_EXPIRIES:
            tok += 1
            rows.append(_row(tok, f"{name}{e}FUT", name, e, 0, "FUT", 75, "NFO"))
        for e in INDEX_EXPIRIES:
            for k in range(-40, 41):
                for cp in ("CE", "PE"):
                    tok += 1
                    rows.append(_row(tok, f"{name}{e}{spot + step * k}{cp}", name, e, spot + step * k, cp, 75, "NFO"))
    stocks = [f"S{n:03d}" for n in range(294)]
    for s in stocks:
        for e in FUT_EXPIRIES:
            tok += 1
            rows.append(_row(tok, f"{s}{e}FUT", s, e, 0, "FUT", 500, "NFO"))
        for e in STOCK_EXPIRIES:
            for k in range(-10, 11):
                for cp in ("CE", "PE"):
                    tok += 1
                    rows.append(_row(tok, f"{s}{e}{1000 + 20 * k}{cp}", s, e, 1000 + 20 * k, cp, 500, "NFO"))
    for e in FUT_EXPIRIES:
        tok += 1
        rows.append(_row(tok, f"ZPAD{e}FUT", "ZPAD", e, 0, "FUT", 500, "NFO"))
    for k in range(18):
        for cp in ("CE", "PE"):
            tok += 1
            rows.append(_row(tok, f"ZPAD{100 + 5 * k}{cp}", "ZPAD", "2026-11-24", 100 + 5 * k, cp, 500, "NFO"))
    rows.append(_row(99, "NIFTYOLDCE", "NIFTY", "2026-11-10", 24000, "CE", 75, "NFO"))      # expired: not intended
    for name, (spot, step, lot, expiries) in BSE.items():
        tok += 1
        rows.append(_row(tok, f"{name}FUT", name, expiries[0], 0, "FUT", lot, "BFO"))
        for e in expiries:
            for k in range(-20, 21):
                for cp in ("CE", "PE"):
                    tok += 1
                    rows.append(_row(tok, f"{name}{e}{spot + step * k}{cp}", name, e, spot + step * k, cp, lot, "BFO"))
    rows.append(_row(9, "RELIANCEBSECE", "RELIANCE", "2026-11-26", 1300, "CE", 250, "BFO"))   # not a BFO underlying
    return [ins.from_master_row(dict(zip(HEADER, map(str, r)))) for r in rows]


@pytest.fixture(scope="module")
def master():
    return synthetic_master()


SPOT = {**{k: v[0] + 10 for k, v in INDEX.items()}, **{k: v[0] for k, v in BSE.items()}}
VALUE = {f"S{n:03d}": 1e9 * (300 - n) for n in range(294)}


def test_every_contract_is_classified_and_the_plan_never_exceeds_kites_limits(master):
    uni = ins.intended_universe(master, DAY, ("SENSEX", "BANKEX"))
    nfo = [i for i in uni if i.exchange == "NFO"]
    assert len(nfo) == 41_220
    by_sym = {i.tradingsymbol: i for i in uni}
    held = {by_sym[f"{n}2026-11-24FUT"].token for n in INDEX}               # the engine's own connection
    legs = [by_sym["S2902027-01-261200PE"], by_sym["S0012026-12-29800CE"], by_sym["SENSEX2026-12-2482000CE"],
            by_sym["S2902027-01-26FUT"], by_sym["NIFTY2026-11-24FUT"]]        # the last one is on the engine's socket
    positions = {i.token for i in legs}
    evaluating = ins.resolve_ids(uni, ["NFO:S1002026-12-29900PE", "NFO:UNKNOWN", "nfo:s1002026-12-29900ce"])
    assert len(evaluating) == 2                                         # an unknown id is never guessed
    ranked = ins.tiers(uni, held, RULES, SPOT, VALUE, positions, evaluating)
    for engine_conns, other_conns, per in ((2, 3, 3000), (1, 1, 1000), (9, 9, 99_999)):
        lists, other = ins.split(ranked, engine_conns, other_conns, per)
        assert len(lists) <= ins.KITE_CONNECTIONS_PER_KEY - 1 and len(other) <= ins.KITE_CONNECTIONS_PER_KEY
        assert all(len(x) <= ins.KITE_INSTRUMENTS_PER_CONNECTION for x in lists + other)
        flat = [i.token for x in lists + other for i in x]
        assert len(flat) == len(set(flat)) and not set(flat) & held
        # class 1 first: every position leg not on the engine's socket opens the first extra connection
        assert set(flat[:4]) == positions - held and lists[0][4].token in evaluating
        classes = ins.classify(uni, held, ranked, lists, other, positions)
        assert set(classes) == {i.token for i in uni}                   # every contract classified
        assert sum(c["planned"] for c in classes.values()) == len(flat) + len(held)
        assert all(classes[t]["capture_class"] == 1 and classes[t]["planned"] for t in positions)
        assert classes[by_sym["NIFTY2026-11-24FUT"].token]["where"] == "engine"
        order = [classes[t]["capture_class"] for t in flat]
        assert order == sorted(order)                                   # classes 1..5 strictly in priority order
    assert len(flat) == 5 * 3000                                        # 41,220 + BFO never fit: the rest named
    assert sum(not c["planned"] for c in classes.values()) == len(uni) - 15_000 - len(held)


def test_a_capture_connection_above_3000_or_a_contract_on_two_lists_is_refused(tmp_path, master):
    uni = ins.intended_universe(master, DAY)
    raw = RawCapture(tmp_path, extra_connections=2, per_connection=3000, other_key_connections=1)
    with pytest.raises(ValueError):
        raw.set_plan(DAY, uni, [uni[:3001]])
    with pytest.raises(ValueError):
        raw.set_plan(DAY, uni, [uni[:10]], other_lists=[uni[5:15]])
    raw.set_plan(DAY, uni, [uni[:3000], uni[3000:6000]], other_lists=[uni[6000:9000]])
    assert raw.planned == 9000


def test_bfo_sensex_and_bankex_enter_near_the_money_with_the_lists_own_expiry_and_lot(master):
    nse_only = ins.intended_universe(master, DAY)
    assert {i.exchange for i in nse_only} == {"NFO"}
    uni = ins.intended_universe(master, DAY, ("SENSEX", "BANKEX"))
    assert "RELIANCE" not in {i.underlying for i in uni if i.exchange == "BFO"}
    lists = ins.plan(uni, set(), 1, 1000, RULES, SPOT, VALUE)
    bse = [i for i in lists[0] if i.exchange == "BFO"]
    # 2 nearest expiries x 31 listed strikes (ATM +-15) x CE/PE, per BSE root, all inside the first 1000
    assert {i.underlying for i in bse} == {"SENSEX", "BANKEX"} and len(bse) == 2 * 2 * 31 * 2
    for name, (spot, step, lot, expiries) in BSE.items():
        mine = [i for i in bse if i.underlying == name]
        assert {i.expiry for i in mine} == set(expiries[:2]) and {i.lot_size for i in mine} == {lot}
        assert {i.strike for i in mine} == {float(spot + step * k) for k in range(-15, 16)}
    first_ring = lists[0][: 2 * 7 * 2]                                  # the ATM strike of every index root, 2 expiries
    assert {"SENSEX", "BANKEX"} <= {i.underlying for i in first_ring}


def test_wings_come_after_near_the_money_and_before_the_rest():
    rows = []
    tok = 1
    for e in ("2026-11-17", "2026-11-24", "2026-12-29"):
        for k in range(-40, 41):
            for cp in ("CE", "PE"):
                tok += 1
                rows.append(_row(tok, f"NIFTY{e}{24000 + 50 * k}{cp}", "NIFTY", e, 24000 + 50 * k, cp, 75, "NFO"))
    rows.append(_row(1, "NIFTYFUT", "NIFTY", "2026-11-24", 0, "FUT", 75, "NFO"))
    uni = ins.intended_universe([ins.from_master_row(dict(zip(HEADER, map(str, r)))) for r in rows], DAY)
    ranked = ins.tiers(uni, set(), RULES, {"NIFTY": 24000}, {})
    assert len(ranked["index_near_atm"]) == 2 * 31 * 2 and len(ranked["wings"]) == 2 * 30 * 2
    assert {abs(i.strike - 24000) // 50 for i in ranked["wings"]} == set(range(16, 31))
    assert {abs(i.strike - 24000) for i in ranked["wings"][:4]} == {800.0}   # ring 16 (the nearest wing) first
    flat = [i for x in ins.plan(uni, set(), 2, 3000, RULES, {"NIFTY": 24000}, {}) for i in x]
    tiers = {i.token: t for t in ins.TIERS for i in ranked[t]}
    assert [ins.CLASSES[tiers[i.token]] for i in flat] == sorted(ins.CLASSES[tiers[i.token]] for i in flat)
    bands = ins.bands(uni, RULES, {"NIFTY": 24000})
    assert bands[1] == "future" and sum(b == "near" for b in bands.values()) == 3 * 31 * 2
    assert sum(b == "wings" for b in bands.values()) == 3 * 30 * 2 and sum(b == "far" for b in bands.values()) == 3 * 20 * 2


def test_coverage_counts_per_exchange_underlying_expiry_and_band_with_last_seen(master):
    uni = ins.intended_universe(master, DAY, ("SENSEX", "BANKEX"))
    by_sym = {i.tradingsymbol: i for i in uni}
    band = ins.bands(uni, RULES, SPOT)
    a, b = by_sym["NIFTY2026-11-1724000CE"], by_sym["NIFTY2026-11-1724000PE"]       # near
    c = by_sym["NIFTY2026-11-1722000CE"]                                            # far (40 strikes away)
    s = by_sym["SENSEX2026-11-1980000CE"]                                           # BSE near
    t0 = ist(2026, 11, 16, 10, 0).timestamp()
    seen = {a.token: t0, s.token: t0 + 30, 424242: t0}                              # 424242 is not intended
    cov = ins.coverage(uni, {a.token, b.token, s.token, 5}, set(seen), DAY, planned=3, band_map=band,
                       planned_tokens={a.token, b.token, s.token}, last_seen=seen, full=True)
    assert (cov["intended"], cov["subscribed"], cov["received"]) == (len(uni), 3, 2)
    assert cov["complete"] is False and "never a claim" in cov["basis"]
    assert cov["by_exchange"]["BFO"] == {"intended": 2 * (1 + 3 * 41 * 2), "subscribed": 1, "received": 1}
    assert "BFO" in cov["unjudged"] and "NFO" not in cov["unjudged"]
    rows = {(r["exchange"], r["band"]): r for r in cov["bands"]}
    assert rows[("NFO", "near")]["subscribed"] == 2 and rows[("NFO", "near")]["seen"] == 1
    assert rows[("NFO", "far")]["subscribed"] == 0 and rows[("BFO", "near")]["seen"] == 1
    assert sum(r["intended"] for r in cov["bands"]) == len(uni)
    groups = {(g["exchange"], g["underlying"], g["expiry"], g["band"]): g for g in cov["groups"]}
    near = groups[("NFO", "NIFTY", "2026-11-17", "near")]
    assert (near["intended"], near["planned"], near["subscribed"], near["seen"]) == (31 * 2, 2, 2, 1)
    assert near["last_seen"] == "2026-11-16T10:00:00+05:30"
    assert groups[("NFO", "NIFTY", "2026-11-17", "far")]["last_seen"] is None and c.token not in seen
    assert groups[("BFO", "SENSEX", "2026-11-19", "near")]["last_seen"] == "2026-11-16T10:00:30+05:30"
    assert cov["contracts"] == {"subscribed": sorted([a.instrument_id, b.instrument_id, s.instrument_id]),
                                "seen": sorted([a.instrument_id, s.instrument_id])}
    slim = ins.coverage(uni, {a.token}, set(), DAY, band_map=band)
    assert "groups" not in slim and "contracts" not in slim and slim["bands"]


def test_a_quiet_bse_contract_is_never_judged_because_bse_session_hours_are_not_verified():
    health = CaptureHealth(clock=lambda: 0, in_session=lambda _e: True, silent_after_s=60)
    now = ist(2026, 11, 16, 11, 0).timestamp()
    health.note(now - 5, 1, [{"instrument_token": 1}])
    view = health.view(now, expected=3, subscribed={1, 2, 3}, connections=[{"state": "connected"}], spool={},
                       since=None, unjudged={3})
    assert view["instruments"]["silent"] == 1 and view["instruments"]["silent_sample"] == [2]


def test_the_stored_record_is_written_by_the_collector_and_read_back(tmp_path, master):
    clock = lambda: ist(2026, 11, 16, 10, 5).timestamp()                  # noqa: E731
    uni = ins.intended_universe(master, DAY, ("SENSEX", "BANKEX"))[:200]
    raw = RawCapture(tmp_path, extra_connections=1, per_connection=100, clock=clock, coverage_every_s=300)
    raw.set_plan(DAY, uni, [uni[:100]], band_map=ins.bands(uni, RULES, SPOT))
    raw.housekeep(clock())                                              # the periodic write in the writer thread
    body = read_coverage(tmp_path, DAY.isoformat())
    assert body["schema"] == "mm.capture_coverage.v2" and body["intended"] == 200 and body["groups"]
    assert body["contracts"] == {"subscribed": [], "seen": []}           # planned, nothing held yet: never claimed
    assert "groups" not in raw.stats(clock())["coverage"]                # /health stays small
    assert read_coverage(tmp_path, "2026-11-13") is None


def test_research_reports_state_the_coverage_of_the_contracts_they_used():
    records = {"2026-11-16": {"contracts": {"subscribed": ["NFO:A", "NFO:B"], "seen": ["NFO:A"]}},
               "2026-11-13": None}
    line = used_coverage_line(records,{"2026-11-16": {"A", "B", "C"}, "2026-11-13": {"A"}})
    assert line.startswith("Quote coverage: 4 contract-sessions used over 2 sessions; of the 3 with a capture "
                           "coverage record, 2 were subscribed by the capture and 1 were seen")
    assert "1 sessions have no coverage record (2026-11-13)" in line and "never a claim of complete" in line
    assert used_coverage_line({}, {}) == "Quote coverage: no option contracts were used."


# --- the engine: positions' legs and the evaluating hook in the morning plan; the read-only endpoint ---------------------
def _write(folder: Path, exchange: str, rows):
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"instruments-{exchange}-{DAY.isoformat()}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        w.writerows(rows)


def _engine(tmp_path):
    from collector.config import load_config
    from collector.service import Engine
    cache = tmp_path / "insight"
    _write(cache, "NFO", [_row(5000 + k, f"NIFTY{24000 + 50 * k}CE", "NIFTY", "2026-11-17", 24000 + 50 * k, "CE", 75,
                               "NFO") for k in range(-20, 21)]
           + [_row(6001, "AAA1200CE", "AAA", "2026-11-24", 1200, "CE", 500, "NFO"),
              _row(6002, "AAA1300CE", "AAA", "2026-11-24", 1300, "CE", 500, "NFO")])
    _write(cache, "BFO", [_row(7000 + k, f"SENSEX{80000 + 100 * k}CE", "SENSEX", "2026-11-19", 80000 + 100 * k, "CE",
                               20, "BFO") for k in range(-20, 21)])
    engine = Engine.__new__(Engine)
    engine.insight_cache, engine.mia_root, engine.universe, engine.cfg = cache, tmp_path, None, load_config()
    engine.collector = SimpleNamespace(_watch_tier={6002: ("D", 0.0), 5000: ("C", 0.0)}, _bar_lease={})
    return engine


def test_the_morning_plan_takes_position_legs_then_evaluated_contracts_then_near_the_money_with_bfo(tmp_path):
    engine = _engine(tmp_path)
    raw = RawCapture(tmp_path / "data", extra_connections=1, per_connection=6)
    raw.keep.note([6001], "D", ist(2026, 11, 16, 9, 0).timestamp())     # a leg seen earlier today (keep ledger)
    write_evaluating(raw.root, ["NFO:NIFTY24500CE", "BFO:SENSEX82000CE"], ist(2026, 11, 15, 20, 0).timestamp())
    engine._plan_raw_capture(raw, DAY)
    by_token = {i.token: i for i in raw.universe}
    assert {i.exchange for i in raw.universe} == {"NFO", "BFO"}
    first = [by_token[t].tradingsymbol for t in raw.conns[0].tokens]
    assert set(first[:2]) == {"AAA1200CE", "AAA1300CE"}                  # class 1: the open positions' legs
    assert set(first[2:4]) == {"NIFTY24500CE", "SENSEX82000CE"}          # class 2: the evaluated contracts
    assert set(first[4:6]) == {"NIFTY24000CE", "SENSEX80000CE"}          # class 3: at the money, NSE and BSE
    assert "2 position legs and 2 evaluated contracts first" in raw.plan_note
    assert raw.unjudged == {i.token for i in raw.universe if i.exchange == "BFO"}


def test_the_coverage_endpoint_is_read_only_and_the_evaluating_hook_is_bounded(tmp_path):
    from collector import service
    engine = _engine(tmp_path)
    clock = lambda: ist(2026, 11, 16, 10, 0).timestamp()                  # noqa: E731
    raw = RawCapture(tmp_path / "data", extra_connections=1, per_connection=6, clock=clock)
    engine._plan_raw_capture(raw, DAY)
    engine.raw_capture, engine.disabled = raw, False

    async def call(method, path, **kw):
        app = service.create_app(engine)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await getattr(c, method)(path, headers=service_headers(), **kw)
    live = asyncio.run(call("get", "/capture/coverage"))
    assert live.status_code == 200 and live.json()["stored"] is False and live.json()["groups"]
    assert asyncio.run(call("get", "/capture/coverage", params={"day": "2026-11-13"})).status_code == 404
    raw.write_coverage(clock())
    old = asyncio.run(call("get", "/capture/coverage", params={"day": DAY.isoformat()}))
    assert old.json()["intended"] == len(raw.universe)
    ok = asyncio.run(call("post", "/capture/evaluating", json={"contracts": ["NFO:NIFTY24100CE"] * 2}))
    assert ok.status_code == 200 and ok.json()["accepted"] == 1 and read_evaluating(raw.root) == ["NFO:NIFTY24100CE"]
    bad = asyncio.run(call("post", "/capture/evaluating", json={"contracts": ["NSE:RELIANCE"]}))
    assert bad.status_code == 422
    too_many = ["NFO:X"] * (engine.cfg.capture.evaluating_max + 1)
    assert asyncio.run(call("post", "/capture/evaluating", json={"contracts": too_many})).status_code == 422
    assert json.loads((raw.root / "capture" / "evaluating.json").read_text())["contracts"] == ["NFO:NIFTY24100CE"]
