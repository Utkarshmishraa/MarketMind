"""Who writes news: ONE switch for the whole system (T-1159, owner 22 Oct: "one writer at a time").

MARKETMIND_NEWS_WRITER = "server" puts the MIA server's old collector back in charge (rollback); any other value,
or none, makes AIAD the writer. MIA's server resolves the same variable with the same rule
(`core/broker/src/services/news_writer.py`), so for every configuration exactly one of the two registers a writer
(tests/ops/test_news_single_writer.py). Keep the two files identical in behaviour; they cannot import each other
(separate images).
"""
from __future__ import annotations

import os

ENV = "MARKETMIND_NEWS_WRITER"
SERVER = "server"
AIAD = "aiad"


def news_writer(env: dict[str, str] | None = None) -> str:
    value = (os.environ if env is None else env).get(ENV, "").strip().lower()
    return SERVER if value == SERVER else AIAD


def aiad_writes(env: dict[str, str] | None = None) -> bool:
    return news_writer(env) == AIAD
