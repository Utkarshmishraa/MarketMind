from __future__ import annotations

import uvicorn

from orchestrator.api import create_app
from orchestrator.config import load_settings

app = create_app()


if __name__ == "__main__":
    settings = load_settings()
    uvicorn.run(app, host=settings.host, port=settings.port)
