"""T-2981 (owner decision 6 Nov 2026 05:40 IST): a paper trial earns evidence by recording its contract's real quotes.

A trial idea has no inbox card, so the ledger could price its entry only from the recorded tape, and nothing taped its
contract at the entry: plan() answers only once the entry slot's first index minute has closed (60 s or more after the
entry time), and the ledger takes a tape quote within 60 s of it. So every trial fill was FALLBACK = MODELLED and never
counted. Fails on the old code: no lease and no quote read before plan() answered, no read of the open idea's contract,
and open trials leased in the positions' tier D. SIMULATED bars and quotes; fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace

from ideas import paper_ledger as pl
from ideas import paper_scores
from ideas.ideas import liquidity, service
from ideas.ideas import paper_trials as pt
from ideas.ideas.store import IdeaStore
from ideas.ideas.stream_leases import lease_targets
from ideas.tests.test_t2960_paper_trials import DAY, ORB, PARAMS, at, contracts, option_bars, orb_day, run
from option_charges import load_costs
from quote_tape import DESK_TAPE_FILE, QuoteTape

CHAIN = contracts("NIFTY", range(23900, 24300, 50))
NIFTY = SimpleNamespace(symbol="NIFTY 50", token=256265, root="NIFTY")
ONE = orb_day(200)
ENTRY_CONTRACT = 100000 + 24050     # the near-expiry 24050 CE of the fixture day
REAL_READ = liquidity.prefetch_contract_quotes   # conftest stubs it for every test; this file tests the real read


def _first_waiting_minute():
    """The pass time at which the trial has its signal and the entry slot has no closed minute yet (the entry time)."""
    now = at(DAY, 10, 0)
    while now < at(DAY, 13, 0):
        _, why, _ = run(ORB, ONE, now, CHAIN)
        if why == pt.WAITING_ENTRY:
            return now
        now += timedelta(minutes=1)
    raise AssertionError("the fixture day has no waiting minute")


def _pass(now, open_ids=None):
    """IdeasService._paper_trials at ``now`` with the pass's collaborators recorded."""
    seen = {"leased": [], "taped": [], "committed": []}

    class Cache:
        def bars(self, token, interval, start):
            closed = [b for b in ONE if b.ts + timedelta(minutes=1) <= now]
            if token == NIFTY.token and interval == "1m":
                return closed
            return option_bars(closed, 24071.0) if token == ENTRY_CONTRACT and interval == "1m" else []

    async def prefetch(requests, when, urgent, deadline=None):
        return [True] * len(requests)

    async def lease(picks, params):
        seen["leased"].append(dict(picks))

    async def commit(ideas, staged, when, params, sectors, bars_for):
        seen["committed"].extend(ideas)
        return len(ideas)

    async def tape(chosen):
        seen["taped"].append([c.tradingsymbol for c in chosen])
        return {c.tradingsymbol: "recorded" for c in chosen}

    fake = SimpleNamespace(cache=Cache(), _prefetch=prefetch, _lease_picks=lease, _commit=commit, state={},
                           _tape_trial_quotes=tape, _prev_context=lambda symbol, today: SimpleNamespace(low=23000.0))
    asyncio.run(service.IdeasService._paper_trials(fake, now, [NIFTY], {"NIFTY": CHAIN}, at(DAY, 9, 15), 1e18, PARAMS,
                                                   open_ids))
    return seen, fake.state["paper_trials"]


def test_the_contract_is_leased_and_quoted_at_the_entry_time_before_the_plan_can_answer():
    entry_time = _first_waiting_minute()
    seen, state = _pass(entry_time)
    assert state["trials"]["T-2960"] == pt.WAITING_ENTRY and seen["committed"] == []
    symbol = next(c.tradingsymbol for c in CHAIN if c.instrument_token == ENTRY_CONTRACT)
    assert seen["leased"] == [{ENTRY_CONTRACT: symbol}]
    assert seen["taped"] == [[symbol]] and state["quotes"] == {symbol: "recorded"}


def test_an_exits_only_pass_starts_no_new_trial_quote():
    seen, _ = _pass(_first_waiting_minute(), open_ids=set())
    assert seen["leased"] == [] and seen["taped"] == [[]]


def test_an_open_trial_keeps_recording_and_a_closed_one_stops():
    symbol = next(c.tradingsymbol for c in CHAIN if c.instrument_token == ENTRY_CONTRACT)
    still_open, _ = _pass(_first_waiting_minute() + timedelta(minutes=2))
    assert still_open["committed"][0].status == "ACTIVE" and still_open["taped"] == [[symbol]]
    closed, _ = _pass(at(DAY, 13, 30))
    assert closed["committed"][0].status == "CLOSED" and closed["taped"] == [[]]


def test_the_read_tapes_a_real_quote_and_says_why_when_there_is_none(tmp_path, monkeypatch):
    tape = QuoteTape(tmp_path, DESK_TAPE_FILE)
    monkeypatch.setattr(liquidity, "_TAPE", tape)
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: None)
    near, far = CHAIN[0], CHAIN[1]
    body = {"source": "KITE_WS_LIVE", "tradingsymbol": near.tradingsymbol, "timestamp": "2026-11-06T10:20:05+05:30",
            "leg": {"askPrice": 101.5, "bidprice": 101.0, "lastPrice": 101.2}}

    async def stream(symbols, wanted, ws_factory=None, timeout=None, quiet=False):
        return {near.tradingsymbol: body}, None

    async def rest(symbols, client_factory):
        return {s: (None, "no live quote") for s in symbols}
    monkeypatch.setattr(liquidity, "_stream_answers", stream)
    monkeypatch.setattr(liquidity, "_prefetch", rest)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", REAL_READ)
    out = asyncio.run(service.IdeasService._tape_trial_quotes(SimpleNamespace(), [near, far]))
    assert out == {near.tradingsymbol: "recorded", far.tradingsymbol: "no live quote"}
    lines = [json.loads(x) for f in tmp_path.rglob(DESK_TAPE_FILE) for x in f.read_text(encoding="utf-8").splitlines()]
    assert [x["q"]["tradingsymbol"] for x in lines] == [near.tradingsymbol]     # nothing is written without a quote


def _ledger_row(tmp_path, roots):
    idea, _, _ = run(ORB, ONE, at(DAY, 13, 30), CHAIN, lambda c: option_bars(ONE, 24071.0))
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    store.save_ideas([idea], detected_at=at(DAY, 13, 30), live_session=DAY)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(store, ledger, DAY, load_costs(), tape_roots=roots)
    with ledger.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_ledger")]
    assert len(rows) == 1
    return idea, rows[0], paper_scores.type_records(rows)


def test_a_recorded_quote_at_the_entry_counts_toward_the_proof_rule(tmp_path):
    idea, _, _ = run(ORB, ONE, at(DAY, 13, 30), CHAIN, lambda c: option_bars(ONE, 24071.0))
    root = tmp_path / "tape"
    QuoteTape(root, DESK_TAPE_FILE).record(
        {"source": "KITE_WS_LIVE", "tradingsymbol": idea.contract["tradingsymbol"],
         "timestamp": idea.entry_at.isoformat(), "leg": {"askPrice": idea.entry + 0.5, "bidprice": idea.entry}},
        received=idea.entry_at + timedelta(seconds=20))
    _, row, records = _ledger_row(tmp_path, [str(root)])
    assert row["entry_fill_basis"] == "TAPE" and row["entry_fill"] == idea.entry + 0.5
    assert paper_scores.proof_provenance(row).name == "PAPER_OUTCOME"
    assert records[("TRIAL_NIFTY_ORB60", "BUY", "OPTION")]["n"] == 1


def test_without_a_quote_at_that_time_the_fill_stays_modelled_and_never_counts(tmp_path):
    idea, _, _ = run(ORB, ONE, at(DAY, 13, 30), CHAIN, lambda c: option_bars(ONE, 24071.0))
    root = tmp_path / "tape"
    QuoteTape(root, DESK_TAPE_FILE).record(        # a real quote, but 61 s after the entry: not a quote "at that time"
        {"source": "KITE_WS_LIVE", "tradingsymbol": idea.contract["tradingsymbol"],
         "timestamp": idea.entry_at.isoformat(), "leg": {"askPrice": idea.entry + 0.5, "bidprice": idea.entry}},
        received=idea.entry_at + timedelta(seconds=61))
    _, row, records = _ledger_row(tmp_path, [str(root)])
    assert row["entry_fill_basis"] == "FALLBACK"
    assert paper_scores.proof_provenance(row).name != "PAPER_OUTCOME" and records == {}


def _item(family, token, symbol, status="ACTIVE"):
    return {"kind": "OPTION", "status": status, "family": family,
            "contract": {"instrument_token": token, "tradingsymbol": symbol, "exchange": "NFO"}}


def test_an_open_trial_is_leased_below_positions_so_it_can_never_starve_one():
    trial, real = _item("TRIAL_NIFTY_ORB60", 11, "NIFTYTRIAL"), _item("ORB", 22, "NIFTYREAL")
    assert lease_targets([trial, real], [], []) == {"D": {22: "NIFTYREAL"}, "C": {11: "NIFTYTRIAL"}}


def test_a_contract_also_held_as_a_position_stays_in_the_position_tier():
    trial = _item("TRIAL_NIFTY_ORB60", 11, "NIFTYHELD")
    link = {"state": "ENTERED", "instrument_token": 11, "tradingsymbol": "NIFTYHELD", "exchange": "NFO"}
    assert lease_targets([trial], [], [link]) == {"D": {11: "NIFTYHELD"}, "C": {}}
