"""T-3003 (6 Nov 2026 market-data trace): 32 of 351 entry events on 5 Nov were seen more than 10 minutes after their bar
(worst HAVELLS staged IDEA, bar 09:47, seen 14:34), all held back as missed_entry (fail closed, right). Root cause from
the 5 Nov after-close copy (orchestrator idea_events + observability): every late idea's events were saved in ONE
pass, hours after its morning bars; the setup was seen on time (the strike probe asked HAVELLS 1080/1070/1090 CE quotes
27 times from 09:49), but no strike passed the liquidity check until the afternoon, and

1. the refusal was overwritten on every pass and dropped once a strike passed, so the missed entry only said "seen
   287 min after its bar closed", never that it was held back on its bar for liquidity;
2. a side with a stored idea took the strike RULE's contract unjudged: an idea stored on a fallback strike (its rule
   strike refused) switched to the rule strike on the next pass and was withdrawn and recreated late (6 pairs on
   5 Nov: RVNL 195->197.5 CE, INDUSTOWER 390->385 PE, INOXWIND 65->66 CE, PATANJALI 380->390 CE, RBLBANK 370->375 CE,
   KFINTECH 900->940 CE; 9 of the 32 late events).

Now a stored side keeps its idea's own contract, the first refusal of the session per side is kept (with the pass
time: service.note_first_refusals), and a missed entry says why it could not be offered on its bar. Replay on fixture
bars (simulate_staged with the live pass's StrikeLiquidity) with a fixed clock; SIMULATED contracts and quotes; no
Kite, no network, no orders. Each test fails on the old code."""
from __future__ import annotations

from datetime import datetime, time

from ideas.ideas import liquidity
from ideas.ideas.entries import label_late_entries
from ideas.ideas.messages import MISSED_DETAIL_KEY
from ideas.ideas.series import IST
from ideas.ideas.service import note_first_refusals
from ideas.ideas.staged import NO_LIQUID_STRIKE, StrikeLiquidity, choose_staged_contract, simulate_staged, staged_defaults
from ideas.tests.test_staged_alerts import CONTRACTS, DAY, PREV, at, minute_bars
from ideas.tests.test_t2013_strike_liquidity import MON_19, NOW, _service, by_symbol, chain, staged

THIN = "open interest 50 lots (needs 500)"
REAL_REASON = liquidity.strike_liquidity_reason   # the conftest reads every strike as liquid outside T-2013's module


def _stored(tradingsymbol: str) -> list[dict]:
    return [{"symbol": "SIMSTOCK", "family": "STAGED_BREAKDOWN", "status": "ACTIVE",
             "contract": {"tradingsymbol": tradingsymbol, "option_type": "PE"}}]


def test_a_stored_side_keeps_its_own_contract_not_the_rule_strike(monkeypatch):
    """RVNL-like: the PE idea was stored on 510 PE (its rule strike 500 PE was thin then; now every strike is liquid).
    Old code: the next pass took the rule strike 500 PE unjudged, a new contract for the stored side."""
    monkeypatch.setattr(liquidity, "strike_liquidity_reason", REAL_REASON)
    liq, _fake, reads = _service(by_symbol(), monkeypatch)(_stored("SIMSTOCK26OCT510PE"))
    assert len(reads[0]) == 3                                            # the stored side reads no quote (as before)
    pe = choose_staged_contract(chain(), 509.5, "PE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])
    assert pe.tradingsymbol == "SIMSTOCK26OCT510PE"                      # old: SIMSTOCK26OCT500PE
    ce = choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])
    assert ce.tradingsymbol == "SIMSTOCK26OCT510CE"                      # the other side: judged as before
    # replay / backtest (no liquidity input): the strike rule alone, unchanged
    assert choose_staged_contract(chain(), 509.5, "PE", MON_19, 16.0, staged(), False).tradingsymbol == "SIMSTOCK26OCT500PE"


def test_a_stored_contract_off_the_walk_keeps_the_old_rule_strike(monkeypatch):
    monkeypatch.setattr(liquidity, "strike_liquidity_reason", REAL_REASON)
    liq, _fake, _reads = _service(by_symbol(), monkeypatch)(_stored("SIMSTOCK26NOV490PE"))   # not a strike it walks
    pe = choose_staged_contract(chain(), 509.5, "PE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])
    assert pe.tradingsymbol == "SIMSTOCK26OCT500PE"                      # never no contract for a stored idea


def test_the_first_refusal_of_the_session_is_kept_with_its_pass_time(monkeypatch):
    monkeypatch.setattr(liquidity, "strike_liquidity_reason", REAL_REASON)
    thin = {c.tradingsymbol: {"oi_lots": 50} for c in chain() if c.option_type == "PE"}
    liq, fake, _ = _service(by_symbol(**thin), monkeypatch)([])
    assert choose_staged_contract(chain(), 509.5, "PE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"]) is None
    view = fake.state["strike_liquidity"]
    first: dict = {}
    note_first_refusals(first, view["refused"], MON_19, NOW)
    assert first["SIMSTOCK PE"]["reason"] == NO_LIQUID_STRIKE and first["SIMSTOCK PE"]["at"] == NOW.isoformat()
    assert first["SIMSTOCK PE"]["tried"][0]["tradingsymbol"] == "SIMSTOCK26OCT500PE"
    view["refused"]["SIMSTOCK PE"]["tried"] = []                          # a later pass rewrites its own record ...
    note_first_refusals(first, view["refused"], MON_19, NOW.replace(hour=14))
    assert first["SIMSTOCK PE"]["at"] == NOW.isoformat() and first["SIMSTOCK PE"]["tried"]   # ... never the first


def _judge(refuse: bool):
    return lambda contract: THIN if refuse else None


def _replay(now: datetime, liq: StrikeLiquidity) -> list:
    """The live pass's derivation of one underlying on fixture bars: a staged breakout above the previous high (100)
    from 09:41, WATCHLIST 09:56, IDEA 10:06 (test_staged_alerts' scenario), decided on bars closed by ``now``."""
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6})
    premium = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.6, "11:00": 7.5})
    params = {**staged_defaults(), "loss_filters": {"mode": "off"}}
    return simulate_staged("X", PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [], params, now=now,
                           strike_liquidity=liq)


def _pass(now: datetime, refuse: bool, refused: dict, first: dict) -> list:
    ideas = _replay(now, StrikeLiquidity(_judge(refuse), 3, refused))
    note_first_refusals(first, refused, DAY, now)   # what the live pass does after its strike choice
    return ideas


def test_replay_an_entry_refused_on_its_bar_says_why_when_it_is_found_late():
    """HAVELLS-like: the setup is seen on its bar but every strike is thin; a strike passes only at 14:34. The entry is
    still held back (missed: fail closed) and now says it was held back from the morning pass for liquidity."""
    refused: dict = {}
    first: dict = {}
    assert _pass(at("10:07"), True, refused, first) == []                # IDEA bar 10:06: no strike passes
    assert _pass(at("11:30"), True, refused, first) == []
    assert first["X CE"]["at"] == at("10:07").isoformat()                # a later refusal never moves the first one
    ideas = _pass(at("14:34"), False, refused, first)
    idea_event = next(e for e in ideas[0].events if e.type == "IDEA")
    assert idea_event.at.astimezone(IST).time() == time(10, 6)
    rows = label_late_entries(ideas, set(), at("14:34"), 600, 1800,
                              held_back=lambda idea: first.get(f"{idea.contract['underlying']} {idea.contract['option_type']}"))
    row = next(r for r in rows if r["type"] == "IDEA")
    assert row["missed"] is True                                         # still not an entry (fail closed)
    want = f"held back from 10:07 IST: no strike passed the liquidity check (X26OCT105CE: {THIN}"
    assert row["held_back"].startswith(want)
    assert want in idea_event.detail[MISSED_DETAIL_KEY]["message"]       # old: only "seen 268 min after its bar closed"


def test_without_a_refusal_record_the_missed_message_is_unchanged():
    ideas = _replay(at("14:34"), StrikeLiquidity(_judge(False), 3, {}))
    rows = label_late_entries(ideas, set(), at("14:34"), 600, 1800, held_back=lambda idea: None)
    assert rows and all("held_back" not in r for r in rows)
    message = next(e for e in ideas[0].events if e.type == "IDEA").detail[MISSED_DETAIL_KEY]["message"]
    assert "held back" not in message and "after its bar closed" in message
    # a refusal recorded only after the detection cannot explain it
    later = {"reason": NO_LIQUID_STRIKE, "at": at("15:00").isoformat(), "session": DAY.isoformat(), "tried": []}
    rows = label_late_entries(_replay(at("14:34"), StrikeLiquidity(_judge(False), 3, {})), set(), at("14:34"), 600,
                              1800, held_back=lambda idea: later)
    assert all("held_back" not in r for r in rows)


def test_the_first_refusal_is_per_session():
    first = {"X CE": {"reason": NO_LIQUID_STRIKE, "session": "2026-09-29", "at": "2026-09-29T10:00:00+05:30"}}
    refused = {"X CE": {"reason": NO_LIQUID_STRIKE, "session": DAY.isoformat(), "tried": []},
               "Y PE": {"reason": NO_LIQUID_STRIKE, "session": "2026-09-29", "tried": []}}   # yesterday's: not today's
    note_first_refusals(first, refused, DAY, at("10:07"))
    assert first["X CE"]["session"] == DAY.isoformat() and first["X CE"]["at"] == at("10:07").isoformat()
    assert "Y PE" not in first
