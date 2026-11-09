"""T-3268 (live 8 Nov: /api/oi/analytics/BANKNIFTY 5.9 s once, p50 35 ms): the first chain read after the close waited
for a whole Kite build, because the held chain was built in session (served only LIVE_MAX_AGE_SECONDS) and nothing
rebuilt it after the close. The Recorder now prepares the final chains once the bars are final, so that read is
answered at once. SIMULATED Kite, fixed clock, no network, no orders."""
from __future__ import annotations

import asyncio

from market_data.chain import LIVE_MAX_AGE_SECONDS
from market_data.final_chains import prepare_final_chains
from market_data.tests.test_t1175_chain_freshness import _router, clock  # noqa: F401 - fixture
from market_data.tests.test_t1690_quiet_market_serve import FRI_LIVE, SAT, QuietKite
from shared.session import settled_since


def _nifty_only(kite, tmp_path):
    data, router = _router(kite, tmp_path)
    data.symbols = {"NIFTY": data.symbols["NIFTY"]}   # the SIMULATED Kite lists NIFTY contracts only
    return data, router


def test_after_the_close_the_first_read_is_answered_from_the_prepared_chain(clock, tmp_path):  # noqa: F811
    """Old code (no prepare): this read waited for the blocked Kite build (test_t1690's in-session case)."""
    kite = QuietKite()
    data, router = _nifty_only(kite, tmp_path)

    async def run():
        clock.now = FRI_LIVE
        await router.option_chain("NIFTY")                   # the Recorder's in-session build
        clock.now, clock.t = SAT, clock.t + LIVE_MAX_AGE_SECONDS + 1
        prepared = await prepare_final_chains(data, SAT, None)
        kite.block = True                                     # Kite slow or the quote budget full
        clock.t += 1800
        served = await asyncio.wait_for(router.oi_analytics("NIFTY"), timeout=0.5)
        return prepared, served

    prepared, served = asyncio.run(run())
    assert prepared == settled_since(SAT) and prepared is not None
    assert served["atm_strike"] is not None and served["source"] == "KITE_CLOSED"   # labelled, never live off-market


def test_once_per_quiet_spell_and_nothing_in_session(clock, tmp_path):  # noqa: F811
    kite = QuietKite()
    data, _ = _nifty_only(kite, tmp_path)
    clock.now = SAT
    first = asyncio.run(prepare_final_chains(data, SAT, None))
    calls = kite.quote_calls
    assert calls > 0
    assert asyncio.run(prepare_final_chains(data, SAT, first)) == first and kite.quote_calls == calls   # done: no Kite
    assert asyncio.run(prepare_final_chains(data, FRI_LIVE, None)) is None and kite.quote_calls == calls   # in session


def test_a_chain_already_built_after_the_close_is_not_rebuilt(clock, tmp_path):  # noqa: F811
    kite = QuietKite()
    data, router = _nifty_only(kite, tmp_path)
    clock.now = SAT
    asyncio.run(router.option_chain("NIFTY"))                 # e.g. the start-up warm after a restart
    calls = kite.quote_calls
    assert asyncio.run(prepare_final_chains(data, SAT, None)) == settled_since(SAT)
    assert kite.quote_calls == calls


def test_a_failed_build_is_logged_with_its_reason_and_not_retried(clock, tmp_path, caplog):  # noqa: F811
    kite = QuietKite()
    data, _ = _router(kite, tmp_path)                         # every other symbol has no contracts in this Kite
    clock.now = SAT
    done = asyncio.run(prepare_final_chains(data, SAT, None))
    assert done == settled_since(SAT)
    failed = [r for r in caplog.records if getattr(r, "log_event", "") == "insight_final_chains_failed"]
    assert failed and "BANKNIFTY" in failed[0].getMessage()


def test_the_recorder_prepares_them_on_its_off_market_pass(monkeypatch):
    from market_data import snapshots

    seen = []

    async def prepare(data, now, done):
        seen.append((data, now, done))
        return "settled"

    monkeypatch.setattr(snapshots, "prepare_final_chains", prepare)
    recorder = snapshots.Recorder(data="data", store=None)
    assert asyncio.run(recorder.record_once(SAT)) == 0
    asyncio.run(recorder.record_once(SAT))
    assert seen == [("data", SAT, None), ("data", SAT, "settled")]
