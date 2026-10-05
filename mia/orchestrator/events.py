"""In-memory UI fan-out after durable decisions. History is the recovery source."""
import asyncio

_CLOSED = object()


class DecisionEvents:
    def __init__(self):
        self.listeners = set()
        self.closed = False

    def publish(self, decision):
        for queue in tuple(self.listeners):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(decision)

    def close(self):
        """End every open SSE stream (T-223). uvicorn waits for open responses before running the lifespan
        shutdown, so an endless event stream would otherwise hold a SIGTERM stop until systemd's SIGKILL."""
        self.closed = True
        self.publish(_CLOSED)

    async def stream(self):
        import json
        if self.closed:
            return
        queue = asyncio.Queue(maxsize=100)
        self.listeners.add(queue)
        try:
            yield ': connected\n\n'
            while not self.closed:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ': heartbeat\n\n'
                    continue
                if event is _CLOSED:
                    return
                yield f"event: decision\ndata: {json.dumps(event, allow_nan=False)}\n\n"
        finally:
            self.listeners.discard(queue)
