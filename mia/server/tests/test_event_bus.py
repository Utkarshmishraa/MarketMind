import asyncio
import sys
from pathlib import Path


AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))


from src.events import EventBus, MarketIngestedEvent  # noqa: E402


async def _publish_once(flag: dict) -> None:
    bus = EventBus()

    async def handler(event):
        flag["event_type"] = event.event_type
        flag["sender"] = event.sender
        flag["source_count"] = event.payload.get("sourceCount")

    bus.subscribe("MarketIngested", handler)
    await bus.publish(MarketIngestedEvent(sender="test", payload={"sourceCount": 4}))


def test_event_bus_publish_subscribe_smoke():
    flag = {}
    asyncio.run(_publish_once(flag))

    assert flag["event_type"] == "MarketIngested"
    assert flag["sender"] == "test"
    assert flag["source_count"] == 4
