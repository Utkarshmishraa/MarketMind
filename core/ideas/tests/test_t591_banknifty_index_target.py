"""T-591 (user decision 9 Oct 2026): BANKNIFTY is a staged index target next to NIFTY 50.

Contract facts come from the Kite NFO instrument list (R-068), never from NIFTY's: a BANKNIFTY idea carries the
BANKNIFTY contract's own lot size and expiry. The index rules apply as for NIFTY: ban-list exemption (D-35) and
``staged.index_min_sessions_to_expiry`` (not the stock minimum). Expiry schedule (monthly only, last Tuesday) verified in
docs/reviews/2026-10/postsession-2026-10-09/T-591-banknifty.md.
"""
from __future__ import annotations

import asyncio
from datetime import date, timezone

import pytest

from ideas.ideas import service as service_module
from ideas.ideas.index_targets import NIFTY, index_targets
from ideas.ideas.params import load_params
from ideas.ideas.pacing import PassTuning
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc
BN_TOKEN = 260105            # config/instruments.yaml NIFTY BANK zerodha_token
FAKE_INDEX = 51              # the fake's underlying slot that drives the BANKNIFTY spot and option prices


def test_banknifty_is_a_configured_index_target_with_the_spot_from_instruments_yaml():
    targets, skipped = index_targets(load_params()["staged"])
    assert skipped == []
    assert [t.root for t in targets][:2] == ["NIFTY", "BANKNIFTY"]
    bank = targets[1]
    assert (bank.symbol, bank.token, bank.daily_key, bank.quote) == ("BANKNIFTY", BN_TOKEN, "BANKNIFTY",
                                                                     "NSE:NIFTY BANK")
    assert targets[0] == NIFTY                       # NIFTY keeps its stored names (NIFTY 50 / NIFTY_50)


def test_index_targets_fail_closed_and_default_to_nifty_only(tmp_path):
    assert index_targets({})[0] == [NIFTY]                       # key absent: exactly the old behaviour
    assert index_targets({"index_targets": []})[0] == []
    empty = tmp_path / "instruments.yaml"
    empty.write_text("instruments: []\n", encoding="utf-8")
    targets, skipped = index_targets({"index_targets": ["NIFTY", "BANKNIFTY"]}, empty)
    assert targets == [NIFTY] and skipped and skipped[0].startswith("BANKNIFTY")


def _contract_rows(root: str, slot: int, expiries: list[tuple[date, int]]) -> list[dict]:
    rows = []
    for expiry, lot in expiries:
        for kind in ("CE", "PE"):
            for strike in (95, 100, 105):
                token = 100_000 + slot * 100 + strike // 5 + (1_000_000 if kind == "PE" else 0) + expiry.day * 10_000
                rows.append({"symbol": f"{root}{expiry:%y%b}{strike}{kind}".upper(), "instrument_token": token,
                             "exchange": "NFO", "underlying": root, "expiry": expiry.isoformat(),
                             "strike": float(strike), "option_type": kind, "lot_size": lot, "segment": "NFO-OPT"})
    return rows


def _service_with_banknifty(tmp_path, monkeypatch, *, breakout: bool = True, ban_loaded: bool | None = None):
    service, kite, names = build_service(tmp_path, symbols=3, watch=1, scale=100.0, monkeypatch=monkeypatch)
    # SESSION is 6 Oct 2026. BANKNIFTY: a 7 Oct series (1 session, below the index floor 3), a 9 Oct series (3 sessions:
    # allowed for an index, refused by the stock minimum of 6) and the 27 Oct monthly; lot 30 from the catalogue.
    # NIFTY: a 13 Oct weekly with lot 65, so a BANKNIFTY idea that borrowed NIFTY's facts would show 65 / 13 Oct.
    service.watch_market.rows += _contract_rows("BANKNIFTY", FAKE_INDEX, [(date(2026, 10, 7), 30), (date(2026, 10, 9), 30),
                                                                           (date(2026, 10, 27), 30)])
    service.watch_market.rows += _contract_rows("NIFTY", 52, [(date(2026, 10, 13), 65)])
    service.store.upsert_daily_bars("BANKNIFTY", service.store.daily_bars("NIFTY_50"))
    original = kite.price_at
    kite.price_at = lambda token, minutes, today: original(FAKE_INDEX if token == BN_TOKEN else token, minutes, today)
    kite.breakout = {FAKE_INDEX} if breakout else set()
    kite.prices = {"NIFTY BANK": 101.5 if breakout else 100.0}
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    if ban_loaded is not None:
        from ideas.ban_list import BanListStore
        store = BanListStore(tmp_path / "ban.sqlite3")
        store.initialize()
        if ban_loaded:
            store.set_ban_list(["BANKNIFTY", "S000"], as_of=SESSION, source="NSE")
        service.ban_list = store
    return service, kite, names


def test_banknifty_is_scanned_in_the_armed_lane_like_nifty(tmp_path, monkeypatch):
    service, kite, _ = _service_with_banknifty(tmp_path, monkeypatch, breakout=False)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    one_minute = [r[0] for r in kite.requests if r[1] == "1m"]
    assert BN_TOKEN in one_minute and 256265 in one_minute
    assert service.state["timeliness"]["fast_armed"] == 2                  # NIFTY 50 + BANKNIFTY, always armed
    assert kite.quote_requests >= 1


def test_banknifty_idea_uses_its_own_lot_size_and_the_index_expiry_minimum(tmp_path, monkeypatch):
    service, _, _ = _service_with_banknifty(tmp_path, monkeypatch)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    stored = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
    bank = [i for i in stored if i["symbol"] == "BANKNIFTY"]
    assert bank, sorted({i["symbol"] for i in stored})
    for idea in bank:
        contract = idea["contract"]
        assert contract["underlying"] == "BANKNIFTY" and contract["lot_size"] == 30
        # index minimum (3 sessions), not the stock minimum (6 days): the 9 Oct series, never the 7 Oct one
        assert contract["expiry"] == "2026-10-09", contract
        assert contract["strike"] % 100 == 0                                 # the index strike rule


def test_banknifty_is_exempt_from_the_ban_gate_like_nifty(tmp_path, monkeypatch):
    # today's ban list is NOT loaded: stocks fail closed, the indices stay (D-35)
    unknown, _, _ = _service_with_banknifty(tmp_path / "u", monkeypatch, ban_loaded=False)
    asyncio.run(unknown.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert unknown.state["timeliness"]["fast_universe"] == 2               # NIFTY 50 + BANKNIFTY, no stock
    assert any(i["symbol"] == "BANKNIFTY" for i in unknown.store.ideas(None, 5000, SESSION.isoformat(), False, 0,
                                                                       "none"))
    # a loaded list that (wrongly) names the index still never blocks it
    listed, _, _ = _service_with_banknifty(tmp_path / "l", monkeypatch, ban_loaded=True)
    asyncio.run(listed.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert any(i["symbol"] == "BANKNIFTY" for i in listed.store.ideas(None, 5000, SESSION.isoformat(), False, 0,
                                                                      "none"))


def test_an_index_root_without_nfo_contracts_is_not_scanned(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=3, watch=1, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert BN_TOKEN not in {r[0] for r in kite.requests}                   # no BANKNIFTY series in the catalogue


@pytest.mark.parametrize("staged", [None, {"index_targets": ["NIFTY", "BANKNIFTY"]}])
def test_daily_refresh_covers_every_index_target(tmp_path, monkeypatch, staged):
    service, _, _ = build_service(tmp_path, symbols=2, watch=1, scale=100.0, monkeypatch=monkeypatch)
    seen = {}

    async def refresh(symbols, tokens, target, recheck=None, reread_closes=None):
        seen.update({s: tokens[s] for s in symbols})
        raise RuntimeError("stop after the refresh call")

    params = load_params()
    if staged is not None:
        params["staged"] = {**params["staged"], **staged}
    monkeypatch.setattr(service, "params", lambda: params)
    monkeypatch.setattr(service, "refresh_daily", refresh)

    async def members():
        return {"S000": {"symbol": "S000"}}
    monkeypatch.setattr(service, "members", members)
    with pytest.raises(RuntimeError, match="stop after the refresh call"):
        asyncio.run(service.scan())
    assert seen.get("NIFTY_50") == 256265 and seen.get("BANKNIFTY") == BN_TOKEN


def test_hot_symbols_quote_the_index_by_its_kite_name(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=1, watch=1, scale=100.0, monkeypatch=monkeypatch)
    service.store.upsert_daily_bars("BANKNIFTY", service.store.daily_bars("NIFTY_50"))
    asked = []

    async def quotes(client, api_base, api_key, access_token, symbols):
        asked.extend(symbols)
        return [{"symbol": "NIFTY BANK", "last_price": 101.5, "status": "VALID"}]
    monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", quotes)
    out = asyncio.run(service._hot_symbols(SESSION, [("BANKNIFTY", BN_TOKEN, "BANKNIFTY")],
                                           {"BANKNIFTY": "NSE:NIFTY BANK"}))
    assert asked == ["NSE:NIFTY BANK"] and out["BANKNIFTY"] == 0.0         # beyond the previous-day high


# ── T-540 desk line covers BANKNIFTY ────────────────────────────────────────────────────────────────────────────────
