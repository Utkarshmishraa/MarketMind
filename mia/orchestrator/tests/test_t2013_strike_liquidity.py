"""T-2013 (expert review 26 Oct 2026 #3): the staged chooser picked the first-OTM strike with no liquidity input, so the
gate then called it THIN (SONACOMS 780CE OI 86 lots, IREDA spread 2.48 %, IDEA 11PE premium 0.46 whose costs were about
its whole loss). Now, with a StrikeLiquidity judge (live pass), it takes only a strike with OI >= 500 lots, spread
<= 1.5 % and a premium >= 100 ticks, trying the next strikes nearest the spot; none = no idea (NO_LIQUID_STRIKE).
Contracts and quotes are SIMULATED; the clock is fixed (``NOW``); no Kite, no network, no orders. Each test fails on the
code before the change."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from orchestrator.ideas import liquidity
from orchestrator.ideas.options import Contract
from orchestrator.ideas.params import DEFAULT_PATH, load_params
from orchestrator.ideas.series import IST
from orchestrator.ideas.simulate import contract_payload
from orchestrator.ideas.staged import NO_LIQUID_STRIKE, StrikeLiquidity, choose_staged_contract

OCT, NOV = date(2026, 10, 27), date(2026, 11, 23)
MON_19, FRI_23 = date(2026, 10, 19), date(2026, 10, 23)
NOW = datetime(2026, 10, 19, 11, 0, tzinfo=IST)
LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 250}   # risk.yaml shape
CFG = liquidity.strike_liquidity_settings({})
LOT = 1000


def chain() -> list[Contract]:
    """SIMSTOCK both months, strikes 490-530, lot 1000 (spot 509.5: first OTM CE 510, first OTM PE 500)."""
    out, token = [], 100
    for expiry, tag in ((OCT, "OCT"), (NOV, "NOV")):
        for strike in range(490, 531, 10):
            for side in ("CE", "PE"):
                token += 1
                out.append(Contract(f"SIMSTOCK26{tag}{strike}{side}", token, "SIMSTOCK", expiry, float(strike), side,
                                    LOT))
    return out


def staged() -> dict:
    return load_params()["staged"]


def quote(c: Contract, oi_lots: float = 900, bid: float = 9.95, ask: float = 10.05, ltp: float = 10.0,
          volume_lots: float = 500, age_s: float = 5) -> tuple[dict, None]:
    leg = {"tradingsymbol": c.tradingsymbol, "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
           "totalTradedVolume": volume_lots * LOT, "openInterest": oi_lots * LOT}
    return ({"tradingsymbol": c.tradingsymbol, "source": "KITE_LIVE", "timestamp": (NOW - timedelta(seconds=age_s))
             .isoformat(), "option_type": c.option_type, "strike": c.strike, "lot_size": LOT, "leg": leg}, None)


def judge_from(answers: dict) -> StrikeLiquidity:
    def judge(c: Contract) -> str | None:
        return liquidity.strike_liquidity_reason(answers.get(c.tradingsymbol), contract_payload(c), LIMITS, CFG, NOW)
    return StrikeLiquidity(judge, CFG["max_strikes"])


def by_symbol(**overrides) -> dict:
    """Every contract liquid unless overridden: {tradingsymbol: dict of quote() keyword overrides | None (no quote)}."""
    out = {}
    for c in chain():
        o = overrides.get(c.tradingsymbol, {})
        out[c.tradingsymbol] = (None, "Kite returned no quote for this contract") if o is None else quote(c, **o)
    return out


def test_the_rule_strike_is_kept_when_it_is_liquid():
    pick = choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, judge_from(by_symbol()))
    assert pick.tradingsymbol == "SIMSTOCK26OCT510CE"


def test_a_thin_rule_strike_moves_to_the_next_strike_nearest_the_spot():
    answers = by_symbol(SIMSTOCK26OCT510CE={"oi_lots": 86})              # SONACOMS-like: OI 86 lots
    pick = choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, judge_from(answers))
    assert pick.tradingsymbol == "SIMSTOCK26OCT500CE"                    # old: 510 CE (no liquidity input)


def test_oi_between_the_gate_minimum_and_500_is_not_enough():
    answers = by_symbol(SIMSTOCK26OCT510CE={"oi_lots": 300})              # passes risk.yaml 250, not the chooser's 500
    pick = choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, judge_from(answers))
    assert pick.strike == 500.0


def test_a_wide_spread_or_a_premium_under_the_floor_is_refused():
    wide = quote(chain()[0], bid=9.8, ask=10.2)                          # 4 % > 1.5 % (and the gate's 2 %)
    assert "spread" in liquidity.strike_liquidity_reason(wide, contract_payload(chain()[0]), LIMITS, CFG, NOW)
    mid = quote(chain()[0], bid=9.9, ask=10.07)                          # 1.7 %: under the gate's 2 %, over 1.5 %
    assert "spread" in liquidity.strike_liquidity_reason(mid, contract_payload(chain()[0]), LIMITS, CFG, NOW)
    cheap = quote(chain()[0], bid=0.45, ask=0.455, ltp=0.45)             # IDEA 11PE-like: 0.45 < 100 ticks of 0.05
    reason = liquidity.strike_liquidity_reason(cheap, contract_payload(chain()[0]), LIMITS, CFG, NOW)
    assert reason.startswith("premium 0.45 below floor 5")
    assert liquidity.strike_liquidity_reason(quote(chain()[0]), contract_payload(chain()[0]), LIMITS, CFG, NOW) is None


def test_no_liquid_strike_means_no_idea_with_the_reason_recorded():
    thin = {c.tradingsymbol: {"oi_lots": 50} for c in chain()}
    thin["SIMSTOCK26OCT520CE"] = None                                     # no quote at all: fails closed too
    liq = judge_from(by_symbol(**thin))
    assert choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, liq) is None   # old: 510 CE
    refused = liq.refused["SIMSTOCK CE"]
    assert refused["reason"] == NO_LIQUID_STRIKE and refused["session"] == "2026-10-19"
    assert [t["tradingsymbol"] for t in refused["tried"]] == ["SIMSTOCK26OCT510CE", "SIMSTOCK26OCT500CE",
                                                              "SIMSTOCK26OCT520CE"]   # rule strike, then nearest spot
    assert "open interest 50 lots below minimum 500" in refused["tried"][0]["reason"]
    assert refused["tried"][2]["reason"].startswith("no live quote")


def test_within_two_sessions_of_expiry_the_next_expiry_is_judged():
    pick = choose_staged_contract(chain(), 509.5, "PE", FRI_23, 16.0, staged(), False, judge_from(by_symbol()))
    assert pick.tradingsymbol == "SIMSTOCK26NOV500PE"                    # 23 Oct: 2 sessions to 27 Oct -> November


def test_without_a_judge_the_strike_rule_alone_decides_replay_and_backtest():
    assert choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False).tradingsymbol == \
        "SIMSTOCK26OCT510CE"


def test_shipped_config_and_registry():
    shipped = yaml.safe_load(Path(DEFAULT_PATH).read_text(encoding="utf-8"))["strike_liquidity"]
    assert shipped == {"enabled": True, "max_strikes": 3, "min_oi_lots": 500, "max_spread_pct": 1.5,
                       "min_premium_ticks": 100}
    assert liquidity.strike_liquidity_settings({"strike_liquidity": shipped}) == shipped
    assert liquidity.strike_liquidity_settings({"strike_liquidity": {"min_oi_lots": "x"}})["min_oi_lots"] == 500
    registry = yaml.safe_load((Path(DEFAULT_PATH).parent / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = next(r for r in registry["settings"] if r["id"] == "rules.strike_liquidity") \
        if isinstance(registry, dict) else next(r for r in registry if r["id"] == "rules.strike_liquidity")
    assert row["status"] == "UNCALIBRATED" and row["default"] == shipped


def _service(answers: dict, monkeypatch):
    """The live pass's wiring (IdeasService._strike_liquidity) on a stand-in service: ONE quote read for every
    candidate strike, the risk.yaml limits, the state record. The quote read is stubbed with SIMULATED answers."""
    import asyncio
    from types import SimpleNamespace

    from orchestrator.ideas import monitor
    from orchestrator.ideas.service import IdeasService
    monkeypatch.setattr(monitor, "option_quality", lambda: LIMITS)
    real = liquidity.build_quote
    monkeypatch.setattr(liquidity, "build_quote", lambda chain_, contract, limits, now=None: real(chain_, contract,
                                                                                                    limits, NOW))
    reads: list[list[str]] = []

    async def option_quotes(contracts):
        reads.append([c["tradingsymbol"] for c in contracts])
        return {c["tradingsymbol"]: answers[c["tradingsymbol"]] for c in contracts}
    fake = SimpleNamespace(_strike_quotes=option_quotes, state={}, clock=lambda: NOW)
    prev = SimpleNamespace(atr=16.0)

    def run(ideas_today: list[dict]):
        plans = [("SIMSTOCK", "SIMSTOCK", prev, [], [("CE", 509.5), ("PE", 509.5)], None)]
        liq = asyncio.run(IdeasService._strike_liquidity(fake, plans, {"SIMSTOCK": chain()}, MON_19, load_params(),
                                                         ideas_today, frozenset()))
        return liq, fake, reads
    return run


def test_live_pass_reads_quotes_once_and_records_the_refusal(monkeypatch):
    thin = {c.tradingsymbol: {"oi_lots": 50} for c in chain() if c.option_type == "PE"}
    liq, fake, reads = _service(by_symbol(**thin), monkeypatch)([])
    assert len(reads) == 1 and len(reads[0]) == 6                        # 3 CE + 3 PE candidates, one read
    ce = choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])
    pe = choose_staged_contract(chain(), 509.5, "PE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])
    assert ce.tradingsymbol == "SIMSTOCK26OCT510CE" and pe is None       # old: 500 PE named despite OI 50
    assert fake.state["strike_liquidity"]["refused"]["SIMSTOCK PE"]["reason"] == NO_LIQUID_STRIKE


def test_live_pass_keeps_a_stored_ideas_contract_on_its_side(monkeypatch):
    thin = {c.tradingsymbol: {"oi_lots": 50} for c in chain() if c.option_type == "PE"}
    stored = [{"symbol": "SIMSTOCK", "family": "STAGED_BREAKDOWN", "status": "ACTIVE",
               "contract": {"tradingsymbol": "SIMSTOCK26OCT500PE", "option_type": "PE"}}]
    liq, _fake, reads = _service(by_symbol(**thin), monkeypatch)(stored)
    assert len(reads[0]) == 3                                            # only the CE side is judged
    pe = choose_staged_contract(chain(), 509.5, "PE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])
    assert pe.tradingsymbol == "SIMSTOCK26OCT500PE"                      # the stored idea re-derives unchanged


# ── T-2396 (live 30 Oct 09:55): 36 of 55 refused sides were 'no live quote (no quote read)', i.e. late quotes ─────────
PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)


def test_t2396_a_late_quote_is_pending_not_illiquid_and_the_pass_never_waits(monkeypatch):
    """Old code: the probe waited for Insight (held here, its 2 s cap live) and then refused every strike as 'no live
    quote (no quote read)' (NO_LIQUID_STRIKE). Now the pass returns at once, the side is QUOTE_PENDING ('quote still
    coming', no idea: fail closed), and once the quote has landed a later pass judges the strike on it. SIMULATED
    Insight: its first answer is 'pending' (Kite still fetching), its next one the quotes; fixed clock (NOW)."""
    import asyncio
    from types import SimpleNamespace
    from urllib.parse import unquote

    from orchestrator.ideas import monitor, ws_quotes
    from orchestrator.ideas.service import IdeasService
    from orchestrator.ideas import staged as staged_mod
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    monkeypatch.setattr(monitor, "option_quality", lambda: LIMITS)
    real = liquidity.build_quote
    monkeypatch.setattr(liquidity, "build_quote", lambda chain_, contract, limits, now=None: real(chain_, contract,
                                                                                                    limits, NOW))
    monkeypatch.setattr(liquidity._TAPE, "record", lambda quote: None)

    async def no_stream(contracts, client_factory=None, timeout=1.5, **_kw):
        return {}
    monkeypatch.setattr(ws_quotes, "fetch", no_stream)
    book = {c.tradingsymbol: quote(c)[0] for c in chain()}
    insight = {"calls": [], "held": None}

    async def get_json(factory, timeout, url, lenient=False, error_detail=False):
        asked = unquote(url.split("?ts=", 1)[1]).split(",")
        insight["calls"].append(asked)
        if len(insight["calls"]) == 1:   # Kite still fetching: Insight's cap runs out and it answers 'pending'
            await insight["held"].wait()
            return 200, {"quotes": {}, "invalid": [], "missing": [], "pending": asked}
        return 200, {"quotes": {s: book[s] for s in asked}, "invalid": [], "missing": [], "pending": []}
    monkeypatch.setattr(liquidity, "_get_json", get_json)
    fake = SimpleNamespace(state={}, clock=lambda: NOW)
    fake._option_quotes = lambda cs: IdeasService._option_quotes(fake, cs)   # the waiting read (the old probe's)
    strike_quotes = getattr(IdeasService, "_strike_quotes", None)
    fake._strike_quotes = lambda cs: strike_quotes(fake, cs)
    plans = [("SIMSTOCK", "SIMSTOCK", SimpleNamespace(atr=16.0), [], [("CE", 509.5)], None)]

    async def one_pass():
        liq = await IdeasService._strike_liquidity(fake, plans, {"SIMSTOCK": chain()}, MON_19, load_params(), [],
                                                   frozenset())
        return choose_staged_contract(chain(), 509.5, "CE", MON_19, 16.0, staged(), False, liq["SIMSTOCK"])

    async def landed():
        for flight in liquidity._FLIGHTS.tasks():
            await flight

    async def run():
        insight["held"] = asyncio.Event()
        first = asyncio.create_task(one_pass())
        for _ in range(10):
            await asyncio.sleep(0)
        assert first.done(), "the pass waited for Insight's quote"            # old: blocked behind the held request
        assert first.result() is None                                          # no idea from a quote not seen
        refused = fake.state["strike_liquidity"]["refused"]["SIMSTOCK CE"]
        assert refused["reason"] == staged_mod.QUOTE_PENDING != NO_LIQUID_STRIKE
        assert refused["tried"] == [{"tradingsymbol": "SIMSTOCK26OCT510CE", "reason": "quote still coming"}]
        insight["held"].set()
        await landed()                                                         # Insight: 'pending' (Kite still busy)
        assert await one_pass() is None                                        # still coming: still QUOTE_PENDING
        assert fake.state["strike_liquidity"]["refused"]["SIMSTOCK CE"]["reason"] == staged_mod.QUOTE_PENDING
        await landed()                                                         # the quotes land
        picked = await one_pass()
        assert picked.tradingsymbol == "SIMSTOCK26OCT510CE"                    # judged on the quote that arrived
        assert "SIMSTOCK CE" not in fake.state["strike_liquidity"]["refused"]
        assert len(insight["calls"]) == 2
    asyncio.run(run())
