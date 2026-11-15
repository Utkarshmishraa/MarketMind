"""T-591 (user decision 9 Oct 2026): BANKNIFTY is a followed index next to NIFTY 50 (config/ideas.yaml
option_levels.index_targets): its spot comes from instruments.yaml and the daily refresh covers it. Expiry schedule
(monthly only, last Tuesday) verified in docs/reviews/2026-10/postsession-2026-10-09/T-591-banknifty.md.
"""
from __future__ import annotations

import asyncio
from datetime import timezone

import pytest

from ideas.ideas.index_targets import NIFTY, index_targets
from shared.contracts.ideas_params import load_params
from ideas.tests.fake_kite import build_service

UTC = timezone.utc
BN_TOKEN = 260105            # config/instruments.yaml NIFTY BANK zerodha_token


def test_banknifty_is_a_configured_index_target_with_the_spot_from_instruments_yaml():
    targets, skipped = index_targets(load_params()["option_levels"])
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


@pytest.mark.parametrize("levels", [None, {"index_targets": ["NIFTY", "BANKNIFTY"]}])
def test_daily_refresh_covers_every_index_target(tmp_path, monkeypatch, levels):
    service, _, _ = build_service(tmp_path, symbols=2, watch=1, scale=100.0, monkeypatch=monkeypatch)
    seen = {}

    async def refresh(symbols, tokens, target, recheck=None, reread_closes=None):
        seen.update({s: tokens[s] for s in symbols})
        raise RuntimeError("stop after the refresh call")

    params = load_params()
    if levels is not None:
        params["option_levels"] = {**params["option_levels"], **levels}
    monkeypatch.setattr(service, "params", lambda: params)
    monkeypatch.setattr(service, "refresh_daily", refresh)

    async def members():
        return {"S000": {"symbol": "S000"}}
    monkeypatch.setattr(service, "members", members)
    with pytest.raises(RuntimeError, match="stop after the refresh call"):
        asyncio.run(service.scan())
    assert seen.get("NIFTY_50") == 256265 and seen.get("BANKNIFTY") == BN_TOKEN


