"""T-3612 (owner 14 Nov 2026): the Desk proposes ready multi-leg setups (iron condor, spreads, straddle) as labelled
"Strategy idea" alerts in plain words, on a fixture NIFTY chain with a fixed clock. SIMULATED data only.

Old code: there was no proposer, no STRATEGY_IDEA kind and no Desk row for it (every import below fails), and the
research chooser lived only in the backtest (backtest.core.multileg.choose_legs)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas.alerts import feed, service
from ideas.alerts.kinds import spec_kind_of
from ideas import desk_view
from ideas import desk_view_words
from shared.contracts.option_contract import Contract
from ideas.ideas.store import IdeaStore
from ideas.ideas.strategy_ideas import card as card_mod, live, post, propose as pp
from shared.contracts import strategy_math as sm

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 17, 10, 0, tzinfo=IST)        # a Tuesday session, 10:00 IST (fixed clock, SIMULATED)
NEAR, EXPIRY = date(2026, 11, 19), date(2026, 11, 26)   # 2 days (under the 4-day minimum) and 9 days away
SPOT, LOT, VOL, RATE = 24000.0, 75, 0.13, 0.065
TEMPLATES = live.load_templates()
CFG = {"enabled": True, "underlyings": ["NIFTY", "SENSEX"], "every_minutes": 15, "min_days_to_expiry": 4,
       "templates": ["IRON_CONDOR", "LONG_STRADDLE", "BULL_CALL_DEBIT", "BEAR_PUT_DEBIT", "BULL_PUT_CREDIT",
                     "BEAR_CALL_CREDIT"], "lots": 1, "max_loss_share_of_room": 1.0}


def _chain() -> list[Contract]:
    out = []
    for expiry in (NEAR, EXPIRY):
        for k in range(23000, 25001, 50):
            for t in ("CE", "PE"):
                out.append(Contract(f"NIFTY{expiry:%y%m%d}{k}{t}", len(out) + 1, "NIFTY", expiry, float(k), t, LOT,
                                    0.05, "NFO"))
    return out


CHAIN = _chain()


def _book(c: Contract, age_s: float = 2.0) -> pp.Book:
    years = (datetime.combine(c.expiry, datetime.min.time(), IST) + timedelta(hours=15, minutes=30) - NOW).total_seconds() / (365 * 86400)
    mid = max(sm.bsm_price(SPOT, c.strike, years, VOL, RATE, 0.0, c.option_type), 1.0)
    return pp.Book(round(mid - 0.5, 2), round(mid + 0.5, 2), NOW - timedelta(seconds=age_s))


BOOKS = {c.tradingsymbol: _book(c) for c in CHAIN}


def _iv() -> float:
    iv, why = pp.atm_iv("NIFTY", CHAIN, BOOKS, session=NOW.date(), now=NOW, spot=SPOT, rate=RATE, min_days=4,
                        stale_after=60.0)
    assert iv is not None, why
    return iv


def _propose(name: str, books=BOOKS) -> dict:
    return pp.propose(name, TEMPLATES[name], underlying="NIFTY", spot=SPOT, contracts=CHAIN, books=books, now=NOW,
                      rate=RATE, min_days=4, lots=1, stale_after=60.0, iv=_iv())


def test_the_research_chooser_is_the_one_shared_chooser():
    from backtest.core import multileg
    from shared.contracts import strike_rules
    assert multileg.choose_legs is strike_rules.choose_legs   # one rule for researched and proposed strikes


def test_an_iron_condor_from_the_live_chain_sells_at_the_bid_buys_at_the_ask_and_states_its_numbers():
    idea = _propose("IRON_CONDOR")
    assert idea["state"] == "PROPOSED" and idea["expiry"] == EXPIRY.isoformat()   # the 2-day expiry is skipped
    legs = idea["legs"]
    assert [(leg["side"], leg["type"]) for leg in legs] == [("SELL", "PE"), ("BUY", "PE"), ("SELL", "CE"), ("BUY", "CE")]
    assert legs[0]["strike"] - legs[1]["strike"] == 200 and legs[3]["strike"] - legs[2]["strike"] == 200
    assert legs[0]["strike"] < SPOT < legs[2]["strike"]
    for leg in legs:
        book = BOOKS[leg["tradingsymbol"]]
        assert leg["price"] == (book.ask if leg["side"] == "BUY" else book.bid)
    credit = (legs[0]["price"] - legs[1]["price"] + legs[2]["price"] - legs[3]["price"]) * LOT
    assert idea["net"] == "CREDIT" and idea["net_rupees"] == pytest.approx(credit)
    assert idea["max_loss"] == pytest.approx(200 * LOT - credit) and idea["max_profit"] == pytest.approx(credit)
    low, high = idea["breakevens"]
    assert low == pytest.approx(legs[0]["strike"] - credit / LOT) and high == pytest.approx(legs[2]["strike"] + credit / LOT)


def test_a_stale_or_one_sided_leg_means_no_idea_never_an_old_price():
    stale = {k: pp.Book(b.bid, b.ask, NOW - timedelta(minutes=10)) for k, b in BOOKS.items()}
    idea = pp.propose("LONG_STRADDLE", TEMPLATES["LONG_STRADDLE"], underlying="NIFTY", spot=SPOT, contracts=CHAIN,
                      books=stale, now=NOW, rate=RATE, min_days=4, lots=1, stale_after=60.0, iv=None)
    assert idea["state"] == "NOT_PROPOSED" and "stale" in idea["reason"]
    one_sided = {**BOOKS, **{k: pp.Book(None, b.ask, b.at) for k, b in BOOKS.items()}}
    assert _propose("IRON_CONDOR", one_sided)["state"] == "NOT_PROPOSED"


def test_fits_budget_is_an_advisory_yes_no_or_unknown():
    ok = {"state": "ok", "final": 100000.0}
    assert pp.fits_budget(9000.0, ok, {"state": "OK", "left": 10000.0}, 150000.0, 1.0)["answer"] == pp.YES
    over = pp.fits_budget(12000.0, ok, {"state": "OK", "left": 10000.0}, 150000.0, 1.0)
    assert over["answer"] == pp.NO and "max loss is over today's room" in over["why"] and over["blocking"] is False
    assert pp.fits_budget(9000.0, ok, {"state": "OK", "left": 10000.0}, 50000.0, 1.0)["answer"] == pp.NO   # margin
    assert pp.fits_budget(9000.0, ok, {"state": "NO_LIMIT", "left": None}, 150000.0, 1.0)["answer"] == pp.UNKNOWN
    assert pp.fits_budget(9000.0, {"state": "not_read", "reason": "x"}, {"state": "OK", "left": 1e5}, 1e6, 1.0)["answer"] == pp.UNKNOWN


def test_the_grade_is_never_certified_and_untested_says_so():
    assert pp.grade_of("IRON_CONDOR", None)["grade"] == pp.NOT_TESTED
    research = {"rows": [{"name": "FLAG_POLE_IRON_CONDOR", "template": "IRON_CONDOR", "screen_only": True,
                          "splits": {"development": {"signal": {"n": 12}}, "confirmation": {"signal": {"n": 5}}}}],
                "proposals": []}
    g = pp.grade_of("IRON_CONDOR", research)
    assert g["grade"] == pp.NOT_CERTIFIED and g["units"] == 17 and "modelled prices only" in g["words"]


def _attached(name="IRON_CONDOR", events=None) -> dict:
    return pp.attach(_propose(name), margin={"state": "ok", "final": 110000.0, "initial": 100000.0},
                     room={"state": "OK", "left": 20000.0}, free_cash=200000.0,
                     events=events or {"state": "EVENT_IN_WINDOW",
                                       "events": [{"kind": "RBI_POLICY", "date": "2026-11-20", "label": "RBI policy"}]},
                     research=None, share=1.0)


def test_the_card_is_plain_words_under_100_characters_with_every_fact_and_the_event_risk():
    idea = _attached()
    c = card_mod.card(idea)
    text = "\n".join(c["lines"] + c["risks"])
    assert all(len(line) < 100 for line in c["lines"] + c["risks"]), [x for x in c["lines"] + c["risks"] if len(x) >= 100]
    assert c["label"] == "Strategy idea · NIFTY iron condor" and c["status"] == "Not certified"
    assert sum(line.startswith(("Sell ", "Buy ")) for line in c["lines"]) == 4
    for words in ("You receive", "Max loss", "Max profit", "Breakevens at expiry", "Margin ₹1,10,000",
                  "Fits your budget: Yes", "Evidence: Not tested yet", "Never an order"):
        assert words in text, words
    assert "Event before expiry: RBI policy on 20 Nov" in text
    assert "_" not in text and "T-" not in text   # no codes, no ticket numbers
    quiet = card_mod.card(_attached(events={"state": "NO_EVENT_FOUND", "events": []}))
    assert not any("Event" in r for r in quiet["risks"])


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _run(store, direction, calls):
    async def spots(root):
        return SPOT

    async def quotes(payloads):
        calls["quotes"] += 1
        return {p["tradingsymbol"]: ({"leg": {"bidprice": BOOKS[p["tradingsymbol"]].bid,
                                              "askPrice": BOOKS[p["tradingsymbol"]].ask},
                                      "timestamp": BOOKS[p["tradingsymbol"]].at.isoformat()}, None) for p in payloads}

    async def margin(legs):
        calls["margin"] += 1
        assert all(isinstance(leg, sm.Leg) for leg in legs)
        return {"state": "ok", "final": 110000.0}

    async def events(root, expiry):
        assert expiry == EXPIRY
        return {"state": "NO_EVENT_FOUND", "events": []}

    async def room():
        return {"room": {"state": "OK", "left": 20000.0}, "free_cash": 500000.0}

    return asyncio.run(live.run_close(NOW, contracts={"NIFTY": CHAIN}, spots=spots, quote_reader=quotes, margin=margin,
                                      events=events, room=room, direction=direction, research=None,
                                      connect=store.connect, cfg=CFG, templates=TEMPLATES, rate=RATE, stale_after=60.0))


def test_a_close_posts_info_strategy_ideas_through_the_one_alert_service_once_per_session(store):
    calls = {"quotes": 0, "margin": 0}
    out = _run(store, None, calls)
    assert {p["template"] for p in out["posted"]} == {"IRON_CONDOR", "LONG_STRADDLE"}   # neutral only: no trend known
    assert {"underlying": "SENSEX", "reason": "no chain listed today"} in out["skipped"]
    assert calls["margin"] == 2
    with store.connect() as conn:
        alerts = [a for a in service.read(conn, now=NOW) if a["kind"] == "STRATEGY_IDEA"]
        assert len(alerts) == 2 and {a["severity"] for a in alerts} == {"info"}   # no sound, never Ready
        assert all(a["detail"]["takeable"] is False for a in alerts) and spec_kind_of("STRATEGY_IDEA") == "strategy_idea"
        assert not service.ready_alerts(conn, NOW.date().isoformat())
        rows = [r for r in feed.service_only(conn, NOW) if r["kind"] == "STRATEGY_IDEA"]
    assert len(rows) == 2
    again = _run(store, 1, calls)   # no-retract: a later close never rewrites a posted idea; the new trend side adds its own
    assert {p["template"] for p in again["posted"]} == {"BULL_CALL_DEBIT", "BULL_PUT_CREDIT"} and calls["margin"] == 4
    assert _run(store, 1, calls)["posted"] == [] and calls["margin"] == 4   # nothing left: no Kite calculation at all


def test_the_desk_shows_a_strategy_idea_as_a_watch_row_with_its_lines_and_what_could_go_wrong(store):
    _run(store, None, {"quotes": 0, "margin": 0})
    with store.connect() as conn:
        rows = feed.service_only(conn, NOW)
    served = desk_view._alerts({"alerts": rows}, set())
    ideas = [r for r in served if r["kind"] == "strategy"]
    assert len(ideas) == 2
    condor = next(r for r in ideas if "iron condor" in r["label"])
    assert condor["band"] == desk_view_words.WATCH and condor["group"] == "strategy" and condor["status"] == "Not certified"
    assert [n["name"] for n in condor["numbers"]] == ["Credit", "Max loss"]
    assert any(line.startswith("Fits your budget: Yes") for line in condor["lines"])
    assert all(len(line) < 100 for line in condor["lines"] + condor["case"]["why"])
    assert condor["case"]["why"][0].startswith("If NIFTY ends outside the breakevens")
    assert [lv["name"] for lv in condor["case"]["levels"]] == ["Breakeven", "Breakeven"]


def test_the_grid_close_runs_only_in_session():
    assert live.due(NOW, 15) == NOW
    assert live.due(NOW + timedelta(minutes=1), 15) is None
    assert live.due(datetime(2026, 11, 17, 16, 0, tzinfo=IST), 15) is None   # after the close
