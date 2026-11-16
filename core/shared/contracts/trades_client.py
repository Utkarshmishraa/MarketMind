"""T-2838 (finish the modular cleanup: one trades HTTP client rule): where the trades service answers.

Every reader outside trades (ideas, broker, jobs, backtest tools) reaches it over HTTP. Its base URL was resolved by
eight copies of ``os.getenv("TRADE_TRACKER_URL", "http://127.0.0.1:8002")``, some stripping blanks or the trailing
slash and some not. This is the one rule: the env ``URL_ENV`` (compose sets ``http://trades:8002``), else the loopback
``DEFAULT_URL``; blanks and a trailing slash are dropped; an env set to blank answers "" (not configured), and each
caller keeps its own answer to that (no read, or the default). Read on every call (tests and the CLIs set the env).
Guard: tests/ops/architecture/test_t2838_trades_url_one_rule.py."""
from __future__ import annotations

import os

URL_ENV = "TRADE_TRACKER_URL"
DEFAULT_URL = "http://127.0.0.1:8002"


def base_url() -> str:
    """The trades service's base URL, no trailing slash; "" when the env is set blank."""
    return os.getenv(URL_ENV, DEFAULT_URL).strip().rstrip("/")
