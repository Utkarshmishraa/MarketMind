"""T-3856 remainder (17 Nov 2026: the owner could not see which Kite key runs the live stream): the collector's own
status now says the account of its engine connection (the stream row and the capture status' connection 0), a move of
that connection to another account's key is one event naming both accounts and is kept in the status, and an idle
capture connection names the account that is not logged in instead of "the second Kite key". Account ids and labels
only, never a key or token. Each test fails on the old code. Fake ports, fixed clock; no Kite."""
import logging

from collector.capture_pool import RawCapture, other_key_idle
from shared.contracts.kite_session import account_ids, account_meta

try:
    from .fake_ticker import FakeTicker, ist, kite_tick
    from .test_collector import drain_now, make
    from .test_mvp_raw_capture import Clock
except ImportError:                                                     # pragma: no cover
    from fake_ticker import FakeTicker, ist, kite_tick
    from test_collector import drain_now, make
    from test_mvp_raw_capture import Clock

T0 = ist(2026, 11, 17, 11, 13).timestamp()


def test_the_engine_connection_reports_its_account_in_both_statuses(tmp_path):
    port = FakeTicker()
    port.account = "second"
    c, fake, _ = make(tmp_path, port=port, clock=lambda: T0)
    assert c.stats()["ws"]["account"] is None                         # not started: on no key
    c._apply_states()
    c._supervise()
    c._apply_states()
    fake.push([kite_tick(11, ist(2026, 11, 17, 11, 13), 100.0, 10)])
    drain_now(c, lambda t: None)
    assert c.stats()["ws"]["account"] == "second"                     # old: no account in the stream's status
    raw = RawCapture(tmp_path / "raw", clock=Clock(T0), in_session=lambda e: True)
    raw.step(T0, "connected", {11}, main_account="second")
    row = raw.stats(T0)["connections"][0]
    assert row["connection"] == 0 and row["account"] == "second" and row["key"] == "the engine's key"   # old: neither
    raw.step(T0, "idle", set())
    assert raw.stats(T0)["connections"][0]["account"] is None         # the market is quiet: the socket is on no key


def test_a_key_move_is_one_event_naming_both_accounts_and_stays_in_the_status(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="collector.capture_pool")
    raw = RawCapture(tmp_path, clock=Clock(T0), in_session=lambda e: True)
    raw.step(T0, "connected", {11}, main_account="second")
    assert raw.stats(T0)["key_moves"] == []                           # the first key is not a move
    raw.step(T0 + 60, "connected", {11}, main_account="primary")
    moved = [r for r in caplog.records if getattr(r, "log_event", None) == "raw_capture_engine_key_moved"]
    assert len(moved) == 1
    assert (moved[0].log_fields["from_account"], moved[0].log_fields["to_account"]) == ("second", "primary")   # old: no accounts
    from shared.observability.console_text import sentence
    line = sentence("raw_capture_engine_key_moved", "raw_capture_engine_key_moved", moved[0].log_fields)
    assert line.startswith(f"Live stream moved from {account_meta('second')['label']} to "
                           f"{account_meta('primary')['label']} (another Kite key)")   # the owner's log names both
    move, = raw.stats(T0 + 60)["key_moves"]
    assert (move["from_account"], move["to_account"]) == ("second", "primary") and move["at"].startswith("2026-11-17T")
    raw.release_key("second")                                         # the engine about to reconnect on B's key again
    assert [m["to_account"] for m in raw.stats(T0 + 60)["key_moves"]] == ["primary", "second"]
    raw.release_key("second")
    assert len(raw.stats(T0 + 60)["key_moves"]) == 2                  # the same key again is no move


def test_an_idle_connection_names_the_account_that_is_not_logged_in():
    ids = account_ids()
    for engine in ids:
        text = other_key_idle(engine)
        assert "second Kite key" not in text                          # old: "the second Kite key is not logged in"
        for other in ids:
            assert (account_meta(other)["label"] in text) == (other != engine)
    if len(ids) == 1:
        assert "no other Kite account is registered" in other_key_idle(ids[0])
    assert "not captured" in other_key_idle(ids[0])
