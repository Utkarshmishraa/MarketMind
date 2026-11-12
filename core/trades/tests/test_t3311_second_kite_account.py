"""T-3311 (owner 12 Nov 2026, a second Kite account): each account spends its own Kite request budget, keeps its own
personal legs (no mixing, no double count) and old rows default to the primary account. Mocked data, fixed clock."""
from __future__ import annotations

import sqlite3

import pytest

import kite_limiter
from shared.contracts import kite_session
from shared.observability.sqlite_migrations import migrate
from trades.migrations import MIGRATIONS
from trades.personal_config import account_of_key, position_key, stable_id


class Clock:
    def __init__(self, at: float = 1_000.0):
        self.at, self.slept = at, []

    def now(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 3))
        self.at += seconds


def test_t3311_each_account_has_its_own_rate_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    step = kite_limiter.interval("quote")
    clock = Clock()

    kite_limiter.acquire_sync("quote", clock.now, clock.sleep)                     # primary key, slot 1: no wait
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep, account="second")  # the second key: its own budget
    assert clock.slept == []                                                        # one shared limiter would wait here
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep)                     # primary again: waits its own step
    assert clock.slept == [round(step, 3)]

    # the primary account keeps the file names it always had; the second account's are its own
    assert (tmp_path / "quote.next").is_file() and (tmp_path / "second.quote.next").is_file()
    assert kite_limiter.usage(now=clock.at + 60, account="second")["families"]["quote"]["requests_last_hour"] == 1
    assert kite_limiter.usage(now=clock.at + 60)["families"]["quote"]["requests_last_hour"] == 2


def test_t3311_bad_account_id_never_names_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    with pytest.raises(ValueError):
        kite_limiter.acquire_sync("quote", Clock().now, Clock().sleep, account="../x")


def test_t3311_old_legs_default_to_the_primary_account(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    migrate(path, [m for m in MIGRATIONS if m.version < 11], foreign_keys=False)    # the live file before T-3311
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO personal_positions (id, position_key, status, first_seen, updated_at, payload) "
                     "VALUES ('a1', 'NFO|NIFTY25N1324000CE|NRML', 'OPEN', '2026-11-11', '2026-11-11', '{}')")

    result = migrate(path, [m for m in MIGRATIONS if m.version <= 11], foreign_keys=False)   # T-3420: 12 is later

    assert result.applied == [11]
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT account_id FROM personal_positions WHERE id='a1'").fetchone()[0] == "primary"
        conn.execute("INSERT INTO personal_positions (id, position_key, status, first_seen, updated_at, payload) "
                     "VALUES ('a2', 'x', 'OPEN', '2026-11-12', '2026-11-12', '{}')")
        assert conn.execute("SELECT account_id FROM personal_positions WHERE id='a2'").fetchone()[0] == "primary"


ROW = {"exchange": "NFO", "tradingsymbol": "NIFTY25N1324000CE", "product": "NRML", "quantity": 75}


def test_t3311_same_contract_in_two_accounts_is_two_positions_and_never_double_counted():
    primary = position_key(ROW)
    assert primary == "NFO|NIFTY25N1324000CE|NRML"                  # unchanged: stored rows and ids keep their key
    assert position_key({**ROW, "account_id": "primary"}) == primary
    second = position_key({**ROW, "account_id": "second"})
    assert second != primary and account_of_key(second) == "second" and account_of_key(primary) == "primary"
    assert stable_id(primary, "2026-11-12") != stable_id(second, "2026-11-12")

    # one read of each account, and the primary account's read seen twice: one position per (account, contract)
    reads = [[ROW], [{**ROW, "account_id": "second"}], [ROW]]
    book = {}
    for rows in reads:
        book.update({position_key(r): r for r in rows})
    assert sorted(book) == sorted([primary, second])
    assert sum(r["quantity"] for r in book.values()) == 150         # 75 each, not 225 (double) and not 75 (mixed)


def test_t3311_account_registry_holds_ids_and_labels_only(tmp_path, monkeypatch):
    assert kite_session.account_ids()[0] == kite_session.PRIMARY_ACCOUNT
    good = tmp_path / "ok.yaml"
    good.write_text("accounts:\n  - {id: primary, label: Account A}\n  - {id: second, label: Account B}\n")
    assert [a.id for a in kite_session.load_accounts(good)] == ["primary", "second"]
    for bad in ("accounts:\n  - {id: second, label: B}\n",                                       # primary not first
                "accounts:\n  - {id: primary, label: A}\n  - {id: primary, label: B}\n",          # duplicate
                "accounts:\n  - {id: primary, label: A, api_key: x}\n"):                         # never a key
        path = tmp_path / "bad.yaml"
        path.write_text(bad)
        with pytest.raises(ValueError):
            kite_session.load_accounts(path)

    # a second account reads only its own session file, never the primary's environment values
    monkeypatch.delenv("SERVER_KITE_ENV_FILE_SECOND", raising=False)
    monkeypatch.setenv("ZERODHA_API_KEY", "primary-key")
    assert kite_session.session_env_var("second") == "SERVER_KITE_ENV_FILE_SECOND"
    assert kite_session.read_session_credentials(account="second") == (None, None)
    session = tmp_path / "second.env"
    session.write_text("ZERODHA_API_KEY=k2\nZERODHA_ACCESS_TOKEN=t2\n")
    monkeypatch.setenv("SERVER_KITE_ENV_FILE_SECOND", str(session))
    assert kite_session.read_session_credentials(account="second") == ("k2", "t2")
