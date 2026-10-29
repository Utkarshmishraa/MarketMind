"""T-1642: Zerodha's MIS square-off on a special session comes only from that session's own cited broker_rules.yaml row.

Fixed clock: Muhurat Sun 8 Nov 2026 (NSE/FAOP/76940, NSE/CMTR/76941: F&O 14:20-15:40, CAS stocks continuous to 15:15).
Zerodha bulletin 461711 (27 Oct 2026, read 29 Oct 2026): F&O stocks (CAS stocks) MIS/CO squared off at 3:12 PM;
non-F&O stocks and F&O contracts keep the standard times (bulletin 249809: 3:25 PM / 3:26 PM). Expected values are
written from those notices, not derived from the code. Before 29 Oct the Muhurat square-off was UNAVAILABLE and no cash
short was planned (no Zerodha notice yet); a special session WITHOUT a cited row still fails closed that way.
"""
from __future__ import annotations

import copy
from datetime import date, datetime

import pytest
import yaml

import market_schedule
from market_contracts import broker_mis, option_facts
from orchestrator import option_guide as og
from orchestrator.ideas import cash_short
from orchestrator.tests.test_option_guide import cfg

MUHURAT, MON = date(2026, 11, 8), date(2026, 11, 9)
RULES = yaml.safe_load(cash_short.BROKER_RULES.read_text(encoding="utf-8"))["zerodha"]


def facts(day: date, hh: int, mm: int, config: dict | None = None) -> dict:
    return option_facts.time_facts(expiry=date(2026, 11, 17), now=datetime(day.year, day.month, day.day, hh, mm, tzinfo=og.IST),
                                   cfg=config or cfg(), product="MIS", strike=25000, side="CE", spot=25000, iv_pct=12,
                                   lot=65, one_r=3000)


def without_muhurat_row() -> dict:
    rules = copy.deepcopy(RULES)
    rules["special_sessions"].pop("2026-11-08")
    return rules


def test_muhurat_mis_times_are_zerodhas_cited_notice():
    assert MUHURAT.isoformat() in market_schedule.load().special      # the session itself is served (NSE circulars)
    got = {s: broker_mis.mis_square_off(RULES, MUHURAT, s).strftime("%H:%M") for s in broker_mis.SEGMENTS}
    assert got == {"fo": "15:26", "cas_stocks": "15:12", "non_cas_stocks": "15:25"}   # old: all None (fail closed)
    row = broker_mis.special_row(RULES, MUHURAT)
    assert any("461711" in e["url"] and e["retrieved"] == "2026-10-29" for e in row["evidence"])


def test_muhurat_option_card_shows_the_square_off():
    f = facts(MUHURAT, 14, 30)
    assert f["mis_square_off_at"] == "15:26" and f["minutes_to_mis_square_off"] == 56           # old: None
    assert "mis_square_off" not in f["unavailable"] and f["fo_close_at"] == "15:40"
    assert facts(MON, 10, 0)["mis_square_off_at"] == "15:26"                                    # regular Monday


def test_cash_short_on_muhurat_squares_off_at_the_cas_stock_time():
    assert cash_short.square_off_time(MUHURAT).strftime("%H:%M") == "15:12"                     # old: ValueError
    assert cash_short.square_off_time(MON).strftime("%H:%M") == "15:12"


def test_a_special_session_without_a_cited_row_fails_closed(tmp_path):
    rules = without_muhurat_row()
    assert all(broker_mis.mis_square_off(rules, MUHURAT, s) is None for s in broker_mis.SEGMENTS)
    assert broker_mis.mis_square_off(rules, MON, "fo").strftime("%H:%M") == "15:26"
    config = cfg()
    config["broker_rules"] = {"zerodha": rules}
    f = facts(MUHURAT, 14, 30, config)
    assert f["mis_square_off_at"] is None and "not published" in f["unavailable"]["mis_square_off"]
    path = tmp_path / "broker_rules.yaml"
    path.write_text(yaml.safe_dump({"zerodha": rules}), encoding="utf-8")
    with pytest.raises(ValueError, match="special session"):
        cash_short.square_off_time(MUHURAT, broker_rules=path)


@pytest.mark.parametrize("broken", [
    lambda r: r.pop("evidence"),
    lambda r: r.pop("verified_on"),
    lambda r: r["mis_square_off_ist"].pop("non_cas_stocks"),
    lambda r: r["evidence"].__setitem__(slice(None), [{"url": "https://zerodha.com/x", "title": "t"}]),   # no retrieved
])
def test_an_uncited_or_incomplete_row_is_not_used(broken):
    rules = copy.deepcopy(RULES)
    broken(rules["special_sessions"]["2026-11-08"])
    assert broker_mis.mis_square_off(rules, MUHURAT, "fo") is None
