from __future__ import annotations

import faulthandler
import signal

import uvicorn

from ideas.api import create_app
from ideas.config import load_settings
from shared.observability.packed_read import short_switch_interval

short_switch_interval()   # T-3589 / T-4199: sqlite rows wait for the interpreter lock; 1 ms, not 5 ms, here

app = create_app()

# T-793: `docker kill -s USR1 <orchestrator>` writes every thread's stack to the container log, so a hang (15 Oct 11:19:
# all writers 'database is locked', /health unanswered) can be diagnosed before the restart that ends it.
if hasattr(signal, "SIGUSR1"):
    faulthandler.register(signal.SIGUSR1, all_threads=True)


if __name__ == "__main__":
    settings = load_settings()
    uvicorn.run(app, host=settings.host, port=settings.port)
