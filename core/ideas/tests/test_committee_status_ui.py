"""Committee 5 Oct (areas 6, 7, 4) closing tests: one wording for an expired Kite token (F7-02)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from ideas.candles import fetch_zerodha_candles
from ideas.kite_messages import KITE_LOGIN_MESSAGE


def test_candle_fetch_rejection_uses_the_one_kite_login_message():
    async def run():
        transport = httpx.MockTransport(lambda request: httpx.Response(403, json={"error_type": "TokenException"}))
        async with httpx.AsyncClient(transport=transport) as client:
            now = datetime.now(timezone.utc)
            await fetch_zerodha_candles(client, 256265, "5minute", now - timedelta(days=1), now)
    with pytest.raises(PermissionError) as raised:
        asyncio.run(run())
    assert KITE_LOGIN_MESSAGE in str(raised.value)
    assert str(raised.value).startswith("Kite session expired")


def test_every_user_facing_surface_shares_the_message():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    api = (root / "api.py").read_text(encoding="utf-8")
    providers = (root / "market_client.py").read_text(encoding="utf-8")
    # T-2525: chart-data's two uses went with the deleted route; the import and the Zerodha quotes error remain
    assert api.count("KITE_LOGIN_MESSAGE") >= 2 and "detail=KITE_LOGIN_MESSAGE" in api
    assert providers.count("KITE_LOGIN_MESSAGE") >= 3
    for old in ("Refresh the token via the server auth page", "each machine logs in daily"):
        assert old not in api and old not in (root / "candles.py").read_text(encoding="utf-8")


def test_personal_event_message_states_the_rule_levels_label_once(tmp_path):
    """F4-3: 'MIA rule levels — decision support' was printed twice in every personal-trade message."""
    from datetime import datetime, timezone
    from ideas.tests.test_personal_levels import _app
    client, store = _app(tmp_path)
    event = {"event_id": "p9", "category": "PERSONAL_TRADE", "source": "PERSONAL", "event_type": "STOP_NEAR",
             "tradingsymbol": "APLAPOLLO26OCT2140PE", "underlying": "APLAPOLLO", "message": "Near the stop 42.",
             "event_timestamp": datetime.now(timezone.utc).isoformat()}
    assert client.post("/api/ideas/inbox/personal-events", json=event).status_code == 200
    message = store.inbox.get("p9")["message"]
    assert message.count("MIA rule levels") == 1 and message.endswith("Near the stop 42.")
