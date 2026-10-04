from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Awaitable, Callable

from .schemas import AthenaEvent


EventHandler = Callable[[AthenaEvent], Awaitable[None]]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        self._handlers[event_type].append(handler)

    async def publish(self, event: AthenaEvent) -> None:
        handlers = self._handlers.get(event.event_type, [])
        if not handlers:
            return
        await asyncio.gather(*(handler(event) for handler in handlers), return_exceptions=True)
