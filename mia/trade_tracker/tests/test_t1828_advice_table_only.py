"""T-1828 (T-1185 slices 2+3): the advisory levels can live only in personal_trade_advice.

Old code: every save wrote the levels, levels at entry, trailed stop, trail state and user plan into
personal_positions.payload too, and the replay archive / day snapshot copied only that payload. Now, with
PERSONAL_ADVICE_TABLE_ONLY on (default off until proven live), the payload keeps the fill facts only, every view reads
the same, and the archive and the snapshot carry the advice table. SIMULATED positions on a fixed clock."""
from __future__ import annotations

import json
import sqlite3

import httpx

from trade_tracker import trade_advice
from trade_tracker.personal_trades import PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository
from trade_tracker.tests.test_personal_trades import NOW, Upstream, run, sync

KEYS = ("facts", "advice", "levels", "current_stop", "avg_price", "realised", "status")


def _tracker(path, table_only):
    repo = TradeRepository(path)
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds, cfg.advice_table_only = "/api/orchestrator/inbox/personal-events", 0, table_only
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream, repo


def _payloads(path):
    with sqlite3.connect(path) as conn:
        return [json.loads(r[0]) for r in conn.execute("SELECT payload FROM personal_positions")]


def test_the_switch_is_off_by_default_and_the_payload_keeps_its_copy(tmp_path):
    assert PersonalConfig().advice_table_only is False
    tracker, upstream, repo = _tracker(tmp_path / "t.sqlite3", False)
    run(sync(upstream, tracker, NOW))
    assert all("levels" in p and "levels_at_entry" in p for p in _payloads(repo.database_path))


def test_table_only_stores_no_advice_in_the_payload_and_every_view_reads_the_same(tmp_path):
    old, up_old, _ = _tracker(tmp_path / "old.sqlite3", False)
    new, up_new, repo = _tracker(tmp_path / "new.sqlite3", True)
    run(sync(up_old, old, NOW))
    run(sync(up_new, new, NOW))
    stored = _payloads(repo.database_path)
    assert stored and not any(k in p for p in stored for k in trade_advice.ADVICE_KEYS)
    a, b = old.positions(NOW)["items"], new.positions(NOW)["items"]
    assert len(a) == len(b) == 1 and b[0]["advice"]["levels"]["stop"] == 42.0
    assert {k: a[0].get(k) for k in KEYS} == {k: b[0].get(k) for k in KEYS}


def test_payload_of_strips_only_the_advice_keys():
    pos = {"id": "P1", "avg_price": 51.0, **{k: {"x": 1} for k in trade_advice.ADVICE_KEYS}}
    assert trade_advice.payload_of(pos, False) is pos
    assert trade_advice.payload_of(pos, True) == {"id": "P1", "avg_price": 51.0}
