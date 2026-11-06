"""T-2402 follow-up (runtime review 4 Nov, item 13): option ideas arrive within a minute at the median, but lifecycle
notices had a tail up to 260 min on 2-4 Nov (after-close copy, inbox latency_s and idea_events bar_time/detected_at):

* APPROACHING: 25 of 33 over 30 min, every one first saved TOGETHER with the idea's later WATCHLIST / entry (ICICIGI
  APPROACHING 10:35 shown 14:55 with the 14:55 entry). Root cause: the live pass probes strike quotes only for sides
  with a watch / signal; an APPROACHING-only side's strike had no quote, the liquidity chooser refused it (fail closed)
  and no idea existed until the setup came, which then replayed the old notice. Fix: the pass probes that side's
  strike too (staged.approach_spot), and a late early notice already superseded by a later stage of the same
  derivation is stored as evidence, never routed (IdeaStore._superseded_notice).
* ENTRY_MISSED: 17 of 31 over 30 min, all on an idea first seen hours after its bar (UNIONBANK IDEA 11:10 + CANCELLED
  11:11 first seen 14:32). A MISSED row for an idea that already ended in that same derivation is not posted.
* TIME_EXIT: 13 of 137 over 30 min, 12 of them 'levels corrected' replacements (0 of 77 other staged ideas): from the
  F&O close phase (CLOSING_AUCTION) the pass is exits-only, and _commit filtered the derivations by stored open id
  BEFORE the successor walk re-keyed the replacement's derivation (it carries the withdrawn original's id), so its
  15:15 plan exit was dropped until the 16:00 sweep. Fix: filter after the walk.

Every bar, contract and idea here is SIMULATED; fixed clocks, no Kite, no network, no orders."""
from __future__ import annotations

from datetime import date, datetime

from ideas.ideas import service as service_module
from ideas.ideas.lifecycle import PLAN_EXIT_REASON, Idea
from ideas.ideas.series import IST
from ideas.ideas.staged import StrikeLiquidity, approach_spot, choose_staged_contract, simulate_staged, stable_id
from ideas.ideas.store import IdeaStore, successor_id
from ideas.tests.fake_kite import SESSION, at_ist
from ideas.tests.test_t1339_history_conflict_chain import (  # noqa: F401 - the autouse fixture pins the chain rules
    BASE, _chain_rows, _chain_rules_only, _commit, _service, derivation_a, derivation_b)
from ideas.tests.test_t1428_approaching_moves_away import PARAMS, spot_bars
from ideas.tests.test_staged_alerts import CONTRACTS, PREV, at

DAY = date(2026, 11, 3)


def at3(hm: str, second: int = 0) -> datetime:
    h, m = (int(x) for x in hm.split(":"))
    return datetime(DAY.year, DAY.month, DAY.day, h, m, second, tzinfo=IST)


# ── APPROACHING: the APPROACHING-only side's strike is probed on the pass that sees the approach ──────────────────

def test_approach_spot_is_the_spot_the_approaching_only_idea_chooses_its_contract_at():
    bars = spot_bars("10:20")
    assert approach_spot("X", PREV, bars, "CE", PARAMS, at("10:04"), None) is None          # no approach closed yet
    spot = approach_spot("X", PREV, bars, "CE", PARAMS, at("10:21"), None)
    (idea,) = [i for i in simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], PARAMS, now=at("10:21"))
               if i.contract["option_type"] == "CE"]
    assert idea.events[0].type == "APPROACHING" and spot == idea.events[0].price
    stored = {stable_id("STAGED", "X", "CE", bars[0].session, 1): None}
    assert approach_spot("X", PREV, bars, "CE", PARAMS, at("10:21"), stored) is None          # stored: rule alone
    off = {**PARAMS, "entry_timing": {**PARAMS["entry_timing"],
                                      "approaching": {**PARAMS["entry_timing"]["approaching"], "enabled": False}}}
    assert approach_spot("X", PREV, bars, "CE", off, at("10:21"), None) is None


def test_a_probed_approach_strike_gives_the_approaching_idea_on_its_own_pass():
    """The live pass's liquidity judge passes only strikes whose quote it asked for (a strike never probed has no
    quote: refused, fail closed). Probing at approach_spot is what lets the APPROACHING-only idea exist at 10:21."""
    bars = spot_bars("10:20")
    asked: set[str] = set()

    def probe(contract):
        asked.add(contract.tradingsymbol)
        return "probe"
    for side in ("CE", "PE"):   # the pass's probe step: watch / signal spots (none here) + the approach spot
        spot = approach_spot("X", PREV, bars, side, PARAMS, at("10:21"), None)
        if spot is not None:
            choose_staged_contract(CONTRACTS, spot, side, bars[0].session, PREV.atr, PARAMS, False,
                                   StrikeLiquidity(probe, 3))
    assert asked                                                       # old: nothing probed for this side

    def judge(contract):
        return None if contract.tradingsymbol in asked else "no live quote (no quote read)"
    ideas = simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], PARAMS, now=at("10:21"),
                            strike_liquidity=StrikeLiquidity(judge, 3))
    assert [(i.status, [e.type for e in i.events]) for i in ideas if i.contract["option_type"] == "CE"] == [
        ("APPROACHING", ["APPROACHING"])]
    refused = simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], PARAMS, now=at("10:21"),
                              strike_liquidity=StrikeLiquidity(lambda c: "no live quote (no quote read)", 3))
    assert [i for i in refused if i.contract["option_type"] == "CE"] == []   # the 2-4 Nov state: no idea at all


# ── late early notices superseded in the same derivation; MISSED rows of an idea that already ended ─────────────

CONTRACT = {"tradingsymbol": "SIM26NOV100CE", "instrument_token": 7, "expiry": "2026-11-24", "exchange": "NFO",
            "label": "SIM 100 CE", "display_name": "SIM 100 CE", "option_type": "CE", "lot_size": 100,
            "strike": 100.0, "underlying": "SIM", "strike_display": "100", "expiry_display": "24 Nov 2026"}
LEVELS = dict(stop=8.0, targets=[13.0, 16.0], reasons=["SIMULATED"], underlying_invalidation=98.0)


def _idea(idea_id: str, steps, status: str) -> Idea:
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol=idea_id, side="BUY", family="STAGED_BREAKOUT",
                horizon="OPTION", entry=10.0, entry_at=at3(steps[0][1]), stop=8.0, targets=[13.0, 16.0],
                reasons=["SIMULATED"], opened_session=DAY, contract={**CONTRACT, "underlying": idea_id},
                status=status)
    for kind, hm, price, detail in steps:
        idea.emit(kind, at3(hm), price, **detail)
    return idea


def _store(tmp_path, monkeypatch) -> IdeaStore:
    from ideas import aiad_validation
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    return store


def _inbox(store: IdeaStore) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in store.inbox.items(limit=100):
        out.setdefault(row["payload"]["idea_id"], []).append(row["payload"]["event_type"])
    return out


def test_a_late_approaching_superseded_by_the_entry_is_evidence_not_a_notice(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    approach = dict(level=100.0, spot=99.6, distance_atr=0.1, volume_ratio=2.0)
    # ICICIGI-like: APPROACHING 10:35 first derived with the 14:55 watch at 14:56; a lone late APPROACHING; a fresh one
    passed = _idea("PASSED", [("APPROACHING", "10:35", None, approach),
                              ("WATCHLIST", "14:55", 9.0, dict(level=100.0, spot=100.4, reasons=["SIMULATED"]))],
                   "WATCH_ONLY")
    alone = _idea("ALONE", [("APPROACHING", "10:35", None, approach)], "APPROACHING")
    fresh = _idea("FRESH", [("APPROACHING", "14:55", None, approach),
                            ("WATCHLIST", "14:55", 9.0, dict(level=100.0, spot=100.4, reasons=["SIMULATED"]))],
                  "WATCH_ONLY")
    store.save_ideas([passed, alone, fresh], screen=None, detected_at=at3("14:56"), live_session=DAY)
    rows = _inbox(store)
    assert rows["PASSED"] == ["WATCHLIST"]                    # old: APPROACHING (LATE 261 min) + WATCHLIST
    assert sorted(rows["ALONE"]) == ["APPROACHING"]           # still the newest stage: shown, labelled LATE
    assert sorted(rows["FRESH"]) == ["APPROACHING", "WATCHLIST"]
    assert store.last_save["late_notices_superseded"] == 1
    with store.connect() as conn:                              # the superseded notice stays as evidence
        assert conn.execute("SELECT COUNT(*) FROM idea_events WHERE idea_id='PASSED' AND type='APPROACHING'"
                            ).fetchone()[0] == 1


def test_a_missed_entry_of_an_idea_that_already_ended_is_a_quiet_row_not_an_entry(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    # UNIONBANK-like: IDEA 11:10 and its cancellation 11:11 first seen at 14:32; an ACTIVE missed idea still gets one
    ended = _idea("ENDED", [("IDEA", "11:10", 10.0, dict(LEVELS, condition="above")),
                            ("IDEA_CANCELLED", "11:11", 10.0, dict(reason="UNDERLYING_INVALIDATION", invalidation=98.0, underlying=97.9))],
                  "CANCELLED")
    live = _idea("LIVE", [("IDEA", "11:10", 10.0, dict(LEVELS, condition="above")),
                          ("ACTIVATED", "11:12", 10.0, dict(LEVELS))], "ACTIVE")
    store.save_ideas([ended, live], screen=None, detected_at=at3("14:32"), live_session=DAY)
    rows = _inbox(store)
    assert rows["ENDED"].count("NOT_OFFERED") == 1 and "IDEA" not in rows["ENDED"]   # T-3110: says what happened, no sound
    assert rows["LIVE"].count("IDEA") == 1 and "ACTIVATED" not in rows["LIVE"]       # one late alert per idea
    assert store.last_save["missed_ended"] == 1
    with store.connect() as conn:                              # the rule stays recorded
        reasons = {r[0] for r in conn.execute("SELECT reason FROM idea_notify_log WHERE idea_id='ENDED'")}
    assert reasons == {"missed_entry"}


# ── TIME_EXIT: a 'levels corrected' replacement gets its plan exit in the exits-only window ─────────────────────

def test_a_replacement_gets_its_plan_exit_in_the_exits_only_window(tmp_path, monkeypatch):
    now = at_ist(SESSION, "10:21").astimezone(IST)
    service = _service(tmp_path, monkeypatch, now)
    _commit(service, [derivation_b()], now)
    _commit(service, [derivation_a()], now)                    # the one replacement under the successor id
    first = successor_id(BASE)
    assert _chain_rows(service.store) == {BASE: "WITHDRAWN", first: "ACTIVE"}
    closing = derivation_a()                                   # the 15:16 pass: the derivation still carries BASE
    closing.emit("TIME_EXIT", at_ist(SESSION, "15:15"), 54.0, reason=PLAN_EXIT_REASON,
                  return_pct=1.1, targets_hit=0, plan_exit_at=at_ist(SESSION, "15:15").isoformat())
    closing.status = "CLOSED"
    later = at_ist(SESSION, "15:16")
    service.clock = lambda: later
    token = service_module._EXITS_ONLY.set(frozenset({first}))   # CLOSING_AUCTION: exits of stored open ideas only
    try:
        _commit(service, [closing], later)
    finally:
        service_module._EXITS_ONLY.reset(token)
    assert _chain_rows(service.store) == {BASE: "WITHDRAWN", first: "CLOSED"}   # old: ACTIVE until the 16:00 sweep
    with service.store.connect() as conn:
        exits = [dict(r) for r in conn.execute("SELECT type, bar_time FROM idea_events WHERE idea_id=? AND"
                                               " type='TIME_EXIT'", (first,))]
    assert exits == [{"type": "TIME_EXIT", "bar_time": at_ist(SESSION, "15:15").isoformat()}]


def test_the_exits_only_window_still_drops_new_ideas(tmp_path, monkeypatch):
    now = at_ist(SESSION, "15:16")
    service = _service(tmp_path, monkeypatch, now)
    token = service_module._EXITS_ONLY.set(frozenset({"someone-else"}))
    try:
        assert _commit(service, [derivation_b()], now) == 0
    finally:
        service_module._EXITS_ONLY.reset(token)
    assert _chain_rows(service.store) == {}
