"""T-1143 (owner 20 Oct: "keep check if we are not hitting limit on kite api"): the shared limiter counts every grant per
family and minute, with the wait for the slot, and reports each family against the DOCUMENTED Kite limit
(https://kite.trade/docs/connect/v3/exceptions/, read 20 Oct 2026: quote 1 req/s, historical 3 req/s, other 10 req/s).
Expected values are computed here from those limits and fixed minutes, not read from the production code."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("fcntl")    # the shared counts use the same POSIX lock as the slots (the services run in WSL / Linux)

import kite_limiter  # noqa: E402

NOW = 1_760_000_000.0                  # a fixed instant; MINUTE is the minute it falls in
MINUTE = int(NOW // 60) * 60


def _write(tmp_path, family, rows):
    (tmp_path / f"{family}.usage").write_text(json.dumps(rows), encoding="utf-8")


def test_every_grant_is_counted_in_the_shared_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    monkeypatch.setenv("KITE_LIMIT_OTHER_PER_SECOND", "1000")   # no real waiting in the test
    for _ in range(3):
        kite_limiter.acquire_sync("other")
    rows = json.loads((tmp_path / "other.usage").read_text(encoding="utf-8"))
    assert sum(r[1] for r in rows) == 3
    assert all(len(r) == 4 and r[0] % 60 == 0 for r in rows)


def test_last_minute_and_busiest_minute_against_the_documented_limit(tmp_path):
    # quote: 51 grants in the last complete minute = 0.85 req/s = 85 % of 1 req/s -> NEAR_LIMIT (from 80 %)
    _write(tmp_path, "quote", [[MINUTE - 120, 12, 3.0, 1.2], [MINUTE - 60, 51, 40.5, 4.0], [MINUTE, 7, 0.0, 0.0]])
    # historical: busiest minute 174 grants = 2.9 req/s = 96.7 % of 3 req/s -> AT_LIMIT (from 95 %)
    _write(tmp_path, "historical", [[MINUTE - 600, 174, 9.0, 0.5]])
    # other: an entry older than an hour is ignored
    _write(tmp_path, "other", [[MINUTE - 3700, 590, 0.0, 0.0], [MINUTE - 60, 30, 0.0, 0.0]])
    u = kite_limiter.usage(now=NOW, base=tmp_path)
    q = u["families"]["quote"]
    assert q["last_minute"]["requests"] == 51 and q["last_minute"]["per_second"] == 0.85
    assert q["last_minute"]["percent_of_limit"] == 85.0 and q["status"] == "NEAR_LIMIT"
    assert q["last_minute"]["waited_s"] == 40.5 and q["last_minute"]["longest_wait_s"] == 4.0
    assert q["requests_last_hour"] == 63          # the running minute is not counted until it is complete
    h = u["families"]["historical"]
    assert h["last_minute"]["requests"] == 0 and h["busiest_minute_last_hour"]["percent_of_limit"] == 96.7
    assert h["status"] == "AT_LIMIT"
    o = u["families"]["other"]
    assert o["busiest_minute_last_hour"]["requests"] == 30 and o["status"] == "OK"
    assert u["status"] == "AT_LIMIT"
    assert u["limits_source"].startswith("https://kite.trade/docs/connect/v3/exceptions/")


def test_nothing_recorded_reads_as_zero_use_not_an_error(tmp_path):
    u = kite_limiter.usage(now=NOW, base=tmp_path)
    assert u["status"] == "OK"
    assert {f: v["requests_last_hour"] for f, v in u["families"].items()} == {"quote": 0, "historical": 0, "other": 0}


def test_operations_summary_serves_the_limiter_counts_without_symbols(tmp_path, monkeypatch):
    from orchestrator.operations import Operations
    from orchestrator.storage import Repository
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    monkeypatch.setenv("KITE_LIMIT_QUOTE_PER_SECOND", "1000")
    kite_limiter.acquire_sync("quote")
    usage = Operations(Repository(tmp_path / "ops.db"), {}).summary()["market_data_requests"]
    assert set(usage["families"]) == {"quote", "historical", "other"}
    assert usage["source"].startswith("kite_limiter")
    assert "instrument" not in json.dumps(usage).lower() and "symbol" not in json.dumps(usage).lower()
