"""T-409: NIFTY option evidence (premium, bid/ask spread, OI, volume) is read only from MIA's Kite-built Insight data
service on loopback (:8004). Owner 20 Oct: INSIGHT_DATA_BASE_URL (Settings.insight_data_url) is the one Insight setting;
the remote reference feed and its INSIGHT_API_BASE_URL are retired, and a non-local address is refused.

Live evidence (decision evidence 5-7 Oct 2026, every NIFTY cycle): insight_option_evidence = UNAVAILABLE
'Insight option chain failed: Provider returned HTTP 404' -> OPTION_PREMIUM/SPREAD/OI/VOLUME_UNAVAILABLE, while :8004
recorded a full NIFTY chain every session minute. The old code sent the request to
`insight_option_base_url or insight_base_url`. All payloads below are SIMULATED; no network is used."""
import asyncio
from dataclasses import replace


from orchestrator.instruments import insight_contract_fetch
from orchestrator.market_client import INSIGHT_DATA_DEFAULT, insight_data_base
from orchestrator.tests.test_runtime import make_settings

REMOTE = "http://137.23.42.11:8000"   # the retired remote reference feed
OPTION_CODES = ('OPTION_PREMIUM_UNAVAILABLE', 'OPTION_SPREAD_UNAVAILABLE', 'OPTION_OI_UNAVAILABLE',
                'OPTION_VOLUME_UNAVAILABLE')


def test_explicit_loopback_option_base_is_used_and_non_loopback_is_refused(tmp_path):
    base = make_settings(tmp_path / 'x.db')
    assert insight_data_base(replace(base, insight_data_url="http://127.0.0.1:9104/")) == "http://127.0.0.1:9104"
    assert insight_data_base(replace(base, insight_data_url=REMOTE)) == INSIGHT_DATA_DEFAULT
    assert insight_data_base(replace(base, insight_data_url="")) == INSIGHT_DATA_DEFAULT


def test_contract_facts_fetch_uses_the_same_loopback_base(tmp_path):
    seen = []

    class Manager:
        settings = replace(make_settings(tmp_path / 'x.db'), insight_data_url=REMOTE)

        async def _get_json(self, url):
            seen.append(url)
            return {}
    asyncio.run(insight_contract_fetch(Manager())('NIFTY'))
    assert seen == [f"{INSIGHT_DATA_DEFAULT}/api/instruments/NIFTY"]
