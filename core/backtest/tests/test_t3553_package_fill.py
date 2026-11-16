"""T-3553: multi-leg package fills over recorded order books (backtest.research.package_fill) and the Test-a-day block
(backtest.sandbox.package_replay).

Old behaviour this fails on: there was no package fill at all; the only depth walk (execution.fill_from_offers) could
buy only, so a sold leg could never be filled from recorded bids, and nothing synchronised two legs' books, consumed
depth leg by leg, reported a partial package or refused a package whose leg had no recorded book. Mocked books, fixed
times; no Kite, no store, no order.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backtest.research import execution as ex
from backtest.research import package_fill as pf
from backtest.sandbox import package_replay as pr

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 11, 12, 10, 0, 0, tzinfo=IST)
CFG = {"sync": {"max_skew_ms": 1000, "window_seconds": 60}, "fill": {"limit_ticks": 2, "leg_order": "BUY_FIRST"}}
LONG, SHORT = "NFO:NIFTY26NOV24000CE", "NFO:NIFTY26NOV24200CE"
LOT = 75.0


def legs(ratio_short=1):
    return [pf.PackageLeg(SHORT, "SELL", ratio_short, LOT, 0.05), pf.PackageLeg(LONG, "BUY", 1, LOT, 0.05)]


def book(at_ms, bids, asks):
    return ex.Quote(T0 + timedelta(milliseconds=at_ms), tuple(bids), tuple(asks))


def deep(at_ms=0):
    return {LONG: [book(at_ms, [(119.9, 750)], [(120.0, 150), (120.05, 600)])],
            SHORT: [book(at_ms, [(60.0, 150), (59.95, 600)], [(60.1, 750)])]}


def test_committed_config_is_valid_and_uncalibrated():
    cfg = pf.load_config()
    assert cfg["fill"]["leg_order"] in pf.LEG_ORDERS
    out = pf.replay(legs(), deep(), T0, 1, cfg)
    assert out["conventions"]["status"] == "UNCALIBRATED"


def test_sell_leg_walks_the_bids_and_buy_leg_the_offers_in_whole_lots():
    filled, avg, rest = ex.fill_from_book(((60.0, 75), (59.95, 75), (59.0, 500)), 59.9, LOT, 3, "SELL")
    assert filled == 2 and avg == pytest.approx(59.975) and (59.0, 500) in rest
    filled, avg, _ = ex.fill_from_book(((120.05, 75), (120.0, 75)), 120.1, LOT, 2, "BUY")
    assert filled == 2 and avg == pytest.approx(120.025)


def test_full_package_fills_at_one_synchronised_moment_with_depth_cost():
    out = pf.replay(legs(), deep(), T0, 3, CFG)
    assert out["state"] == pf.FILLED and out["units_filled"] == 3 and out["skew_ms"] == 0
    long_leg = next(r for r in out["legs"] if r["key"] == LONG)
    assert [r["side"] for r in out["legs"]] == ["BUY", "SELL"]     # BUY_FIRST
    assert long_leg["avg_price"] == pytest.approx((120.0 * 150 + 120.05 * 75) / 225, abs=1e-4)
    assert out["net_per_unit"] > 0 and out["depth_cost_rupees"] > 0     # a debit spread; depth walked past the touch


def test_short_depth_on_the_second_leg_leaves_a_partial_package_with_the_unhedged_lots():
    books = deep()
    books[SHORT] = [book(0, [(60.0, 75)], [(60.1, 750)])]     # one lot bid only
    out = pf.replay(legs(), books, T0, 3, CFG)
    assert out["state"] == pf.PARTIAL and out["units_filled"] == 1
    assert out["unhedged"] == [{"key": LONG, "side": "BUY", "lots": 2}]


def test_a_later_leg_on_the_same_contract_sees_only_the_depth_left():
    same = [pf.PackageLeg(LONG, "BUY", 1, LOT, 0.05), pf.PackageLeg(LONG, "BUY", 1, LOT, 0.05)]
    books = {LONG: [book(0, [(119.9, 75)], [(120.0, 75)])]}
    out = pf.replay(same, books, T0, 1, CFG)
    assert out["state"] == pf.PARTIAL and [r["filled_lots"] for r in out["legs"]] == [1, 0]


def test_no_offer_at_all_is_no_fill():
    books = deep()
    books[LONG] = [book(0, [(119.9, 750)], [])]
    books[SHORT] = [book(0, [], [(60.1, 750)])]
    assert pf.replay(legs(), books, T0, 1, CFG)["state"] == pf.NO_FILL


def test_books_further_apart_than_the_skew_limit_are_incomplete_never_interpolated():
    books = {LONG: [book(0, [(119.9, 750)], [(120.0, 750)])], SHORT: [book(5000, [(60.0, 750)], [(60.1, 750)])]}
    out = pf.replay(legs(), books, T0, 1, CFG)
    assert out["state"] == pf.INCOMPLETE and "1000 ms" in out["reason"]
    books[LONG].append(book(5400, [(119.9, 750)], [(120.0, 750)]))     # a fresh long book 400 ms later
    out = pf.replay(legs(), books, T0, 1, CFG)
    assert out["state"] == pf.FILLED and out["skew_ms"] == 400 and out["at"].endswith("10:00:05.400000+05:30")


def test_a_book_after_the_moment_is_never_used():
    books = deep(at_ms=0)
    books[LONG] = [book(70_000, [(119.9, 750)], [(120.0, 750)])]      # only after the window
    out = pf.replay(legs(), books, T0, 1, CFG)
    assert out["state"] == pf.INCOMPLETE and LONG in out["reason"]


def _packet(at_ms, depth=True):
    p = {"exchange_timestamp": int((T0 + timedelta(milliseconds=at_ms)).timestamp() * 1_000_000)}
    if depth:
        p["depth"] = {"buy": [{"price": 60.0, "quantity": 750}], "sell": [{"price": 60.1, "quantity": 750}]}
    return p


def _packages():
    return pr.parse([{"id": "bull-call", "at": T0.isoformat(), "legs": [
        {"instrument_id": LONG, "side": "BUY", "lot_size": LOT, "tick": 0.05},
        {"instrument_id": SHORT, "side": "SELL", "lot_size": LOT, "tick": 0.05}]}])


def test_block_names_uncaptured_and_depthless_legs_and_counts_them_apart(tmp_path):
    def read(_root, key, _start, _end):
        return [_packet(0, depth=False)] if key == SHORT else []
    out = pr.block(tmp_path, _packages(), CFG, read=read)
    assert out["counts"][pf.INCOMPLETE] == 1 and out["fill_rate"] is None
    assert {(g["key"], g["kind"]) for g in out["data_gaps"]} == {(LONG, pr.NOT_CAPTURED), (SHORT, pr.NO_DEPTH)}
    assert any("not captured" in line for line in pr.lines(out))


def test_a_day_past_the_raw_keep_window_says_where_its_ticks_went(tmp_path):
    # storage audit 16 Nov 2026 (P3): the whole raw capture stays 3 sessions; an older day keeps only its reduced set
    # and its originals are on the external drive. Old code said "not captured", which was not true
    from backtest.tools import raw_ticks
    day_dir = tmp_path / pr.RAW_ROOT / "raw" / "date=2026-11-12"
    (day_dir / "reduced").mkdir(parents=True)
    (day_dir / "reduced" / "kept-ticks.parquet").write_bytes(b"")
    out = pr.block(tmp_path, _packages(), CFG, read=lambda _r, _k, _s, _e: [])
    row = out["packages"][0]
    assert row["state"] == pf.INCOMPLETE and "archived on the external drive" in row["reason"]
    assert "not captured" not in row["reason"]
    assert raw_ticks.day_note(tmp_path / pr.RAW_ROOT, T0.date()).startswith("raw ticks for 2026-11-12 are archived")
    (day_dir / "reduced" / "kept-ticks.parquet").unlink()
    assert "no longer kept here" in raw_ticks.day_note(tmp_path / pr.RAW_ROOT, T0.date())
    (day_dir / "raw-0001.parquet").write_bytes(b"")
    assert raw_ticks.day_note(tmp_path / pr.RAW_ROOT, T0.date()) is None          # the originals are here
    assert raw_ticks.day_note(tmp_path / pr.RAW_ROOT, T0.date().replace(day=13)) is None   # never captured


def test_block_fills_a_package_from_recorded_packets(tmp_path):
    out = pr.block(tmp_path, _packages(), CFG, read=lambda _r, _k, _s, _e: [_packet(100)])
    assert out["counts"][pf.FILLED] == 1 and out["fill_rate"] == 1.0 and not out["data_gaps"]
    assert "SIMULATED" in out["label"] and any("FILLED 1/1 units" in line for line in pr.lines(out))


def test_no_packages_given_says_so_and_malformed_packages_are_refused():
    assert pr.block(None, None)["state"] == "NOT_GIVEN"
    with pytest.raises(pr.PackageError):
        pr.parse([{"id": "x", "at": "2026-11-12T10:00:00", "legs": [{"instrument_id": LONG, "side": "BUY",
                                                                      "lot_size": LOT, "tick": 0.05}]}])
