"""In-memory UI fan-out after durable decisions. History is the recovery source."""
import asyncio


class DecisionEvents:
    def __init__(self):
        self.listeners = set()

    def publish(self, decision):
        for queue in tuple(self.listeners):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(decision)

    async def stream(self):
        import json
        queue = asyncio.Queue(maxsize=100)
        self.listeners.add(queue)
        try:
            yield ': connected\n\n'
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"event: decision\ndata: {json.dumps(event, allow_nan=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ': heartbeat\n\n'
        finally:
            self.listeners.discard(queue)
