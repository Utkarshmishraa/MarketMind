"""T-3075: a new paper family that reaches PROVEN comes to the owner's review, with its evidence; it still never becomes an
approvable alert by itself (alert-quality gates fail closed; a family goes live only when certified AND owner approved).

Fails on the old code: the forward paper trials (TRIAL_*) had no row in the strategy register at all (not in
rule_sets.yaml, not in strategies.yaml), the 44 EMA row never read its paper stage, and no ``owner_review`` list existed,
so a type at PROVEN reached no screen where the owner decides. Also pins: the paper mark is unconditional (policy), and a
trial's entry quote is read and taped with pick leases off. SIMULATED fixtures; fixed clock; no Kite, no network, no
orders."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

from ideas import strategy_register as sr
from ideas.ideas import service
from ideas.ideas import paper_trials as pt
from ideas.ideas import type_lifecycle as L
from ideas.ideas.policy import apply_notification_budget
from ideas.tests.proof_fixtures import RULE, with_days
from ideas.tests.test_t2960_paper_trials import DAY, ORB, PARAMS, at, contracts, option_bars, orb_day, run

ORB_TYPE = ("TRIAL_NIFTY_ORB60", "BUY", "OPTION")
EMA_TYPE = (sr.ENGINE_FAMILY, "BUY", "OPTION")
SUMMARY = {"state": "OK", "families": [
    {"family": "TRIAL_NIFTY_ORB60", "side": "CE", "trades": 140, "expectancy_rs": 60.0, "certification": "NOT_CERTIFIED"},
    {"family": sr.ENGINE_FAMILY, "side": "CE", "trades": 239, "expectancy_rs": 25.0, "certification": "NOT_CERTIFIED"}],
    "recent_only_families": []}
PROVEN_RECORD = with_days({"n": 30, "mean_net_rupees": 45.0, "mean_net_r": 0.05})
TESTING_RECORD = with_days({"n": 12, "mean_net_rupees": 45.0, "mean_net_r": 0.05})


def register(records):
    families = L.families_of(SUMMARY)
    return sr.build(backtest=lambda: SUMMARY, stages=lambda: L.stages(families, records, RULE))


def rows(body) -> dict:
    return {r["family"]: r for r in body["families"]}


def test_a_trial_family_proven_on_paper_is_in_the_owner_review_with_its_evidence():
    body = register({ORB_TYPE: PROVEN_RECORD})
    row = rows(body)["TRIAL_NIFTY_ORB60"]
    assert row["kind"] == "PAPER_TRIAL" and row["stage"] == sr.PAPER
    assert row["paper"]["state"] == sr.PROVEN_ON_PAPER
    assert [t["state"] for t in row["paper"]["types"]] == [L.PROVEN]
    assert row["paper"]["types"][0]["paper_n"] == 30 and row["paper"]["types"][0]["backtest_trades"] == 140
    # the card's next step is the owner's (the page marks it act-now)
    assert row["test_status"]["state"] == sr.PROVEN_ON_PAPER and row["test_status"]["owner"]
    review = body["owner_review"]
    assert [r["family"] for r in review] == ["TRIAL_NIFTY_ORB60"]
    assert "Proven: 30 paper ideas" in review[0]["why"] and review[0]["step"] == row["test_status"]["owner"]
    # unmapped: not in strategies.yaml, said in words, never silently nothing
    assert row["paper"]["mapped"] is False and sr.NO_CLASS_WORDS in row["paper"]["why"]
    assert row["evidence"]["class"]["state"] == "NOT_LISTED"
    # still no go-live: the backtest is not certified, so the owner's switch cannot be pressed for it
    assert row["backtest"]["sides"][0]["certification"] == "NOT_CERTIFIED"


def test_every_trial_has_a_row_and_one_still_testing_is_not_in_the_review():
    body = register({ORB_TYPE: TESTING_RECORD})
    got = rows(body)
    assert {t.family for t in pt.TRIALS} <= set(got)
    orb = got["TRIAL_NIFTY_ORB60"]
    assert orb["paper"]["state"] == sr.PAPER_TESTING and orb["paper"]["owner"] is None
    assert "Paper testing: 12 of 30 ideas" in orb["paper"]["why"] and sr.NO_CLASS_WORDS in orb["paper"]["why"]
    assert orb["test_status"]["state"] != sr.PROVEN_ON_PAPER and body["owner_review"] == []
    assert "paper" not in got["STAGED_BREAKOUT"]          # a family that is not on paper is unchanged


def test_the_44_ema_engine_family_proven_on_paper_comes_to_the_review_too():
    body = register({EMA_TYPE: PROVEN_RECORD})
    row = rows(body)[sr.ENGINE_FAMILY]
    assert row["paper"]["state"] == sr.PROVEN_ON_PAPER and row["test_status"]["owner"]
    assert [r["family"] for r in body["owner_review"]] == [sr.ENGINE_FAMILY]


def test_unreadable_stages_are_stated_never_a_review():
    body = sr.build(backtest=lambda: SUMMARY)
    row = rows(body)["TRIAL_NIFTY_ORB60"]
    assert row["paper"]["state"] == sr.PAPER_TESTING and "could not be read" in row["paper"]["why"]
    assert body["owner_review"] == [] and body["sources"]["type_stages"] == sr.UNAVAILABLE


def test_the_review_text_carries_no_code_or_hash():
    for row in rows(register({ORB_TYPE: PROVEN_RECORD, EMA_TYPE: PROVEN_RECORD})).values():
        status = row["test_status"]
        text = " ".join(str(status[k]) for k in ("short", "why", "next", "next_short"))
        assert "@" not in text and "UNCALIBRATED" not in text and "HOLD" not in text


def test_a_proven_trial_still_never_becomes_an_approvable_alert(tmp_path):
    """The register's PROVEN changes no gate: the trial idea keeps no slot, notify false, and its only inbox row is the
    labelled ALERT_ONLY paper alert (nothing to approve, never Ready)."""
    from ideas.ideas.store import IdeaStore
    assert register({ORB_TYPE: PROVEN_RECORD})["owner_review"]
    one = orb_day(120)
    idea, _, _ = run(ORB, one, at(DAY, 11, 0), contracts("NIFTY", range(23900, 24300, 50)),
                     lambda c: option_bars(one, 24071.0))
    idea.notify = True
    idea.silent_reasons.clear()
    apply_notification_budget([idea], PARAMS)
    assert idea.notify is False and idea.silent_reasons["*"]["reason"] == pt.SILENT_REASON
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    routed = store.save_ideas([idea], detected_at=at(DAY, 11, 0), live_session=DAY)
    assert [r["status"] for r in routed] == ["ALERT_ONLY"]


def test_with_pick_leases_off_the_trial_entry_quote_is_still_read_and_taped():
    """Follow-up 3 checked: the pick lease only puts a contract on the stream; the trial's waiting quote read
    (_tape_trial_quotes: stream, else one REST batch, taped either way) runs whether or not a lease was taken."""
    from ideas.tests import test_t2981_trial_recorded_fills as t2981
    entry_time = t2981._first_waiting_minute()
    taped: list = []
    leases_off = SimpleNamespace(option_bars="kite_history", engine_bars=None, manager=SimpleNamespace(client=None))

    class Cache:
        def bars(self, token, interval, start):
            closed = [b for b in t2981.ONE if b.ts + timedelta(minutes=1) <= entry_time]
            return closed if token == t2981.NIFTY.token and interval == "1m" else []

    async def prefetch(requests, when, urgent, deadline=None):
        return [True] * len(requests)

    async def lease(picks, params):   # the real method: with pick leases off it leases nothing
        await service.IdeasService._lease_picks(leases_off, picks, {**params, "option_bars_lease_picks": False})

    async def tape(chosen):
        taped.append([c.tradingsymbol for c in chosen])
        return {c.tradingsymbol: "recorded" for c in chosen}

    async def commit(*_a):
        return 0

    fake = SimpleNamespace(cache=Cache(), _prefetch=prefetch, _lease_picks=lease, _commit=commit, state={},
                           _tape_trial_quotes=tape, _prev_context=lambda symbol, today: SimpleNamespace(low=23000.0))
    asyncio.run(service.IdeasService._paper_trials(fake, entry_time, [t2981.NIFTY], {"NIFTY": t2981.CHAIN},
                                                   at(DAY, 9, 15), 1e18, PARAMS, None))
    symbol = next(c.tradingsymbol for c in t2981.CHAIN if c.instrument_token == t2981.ENTRY_CONTRACT)
    assert taped == [[symbol]] and fake.state["paper_trials"]["quotes"] == {symbol: "recorded"}
