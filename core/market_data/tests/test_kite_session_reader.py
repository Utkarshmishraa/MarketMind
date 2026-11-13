"""Structure A2 (29 Oct 2026): market-data and the tick collector read the server's Kite session file with ONE reader
(shared.contracts.kite_session.read_session_credentials), so both see the same key and token from the same file. T-3391:
the collector reads it through active_session_credentials (the key that runs the app; one account: the same file)."""
import inspect
import logging

from market_data import kite as kite_mod
from shared.contracts import kite_session
from collector import collector


def _collector_reader():
    return inspect.signature(collector.KiteTickerAdapter.__init__).parameters["credentials"].default


def test_both_callers_use_the_one_reader_and_give_the_same_answer(tmp_path, monkeypatch, caplog):
    session = tmp_path / "session.env"
    session.write_text("export ZERODHA_API_KEY='SIMULATED-key'\nKITE_ACCESS_TOKEN=\"SIMULATED-token\"\n",
                       encoding="utf-8")
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(session))
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    assert kite_mod.read_session_credentials is kite_session.read_session_credentials
    # T-3391: the collector reads the key that runs the app (one account: the same file, the same reader inside)
    assert _collector_reader() is kite_session.active_session_credentials
    assert inspect.signature(collector.Collector.__init__).parameters["credentials"].default \
        is kite_session.active_session_credentials

    with caplog.at_level(logging.DEBUG):
        market_data = kite_mod.read_session_credentials()
        feed = _collector_reader()()
    assert market_data == feed == ("SIMULATED-key", "SIMULATED-token")
    assert kite_session.session_file() == session
    assert "SIMULATED-token" not in caplog.text          # the reader never logs the file's values


def test_no_session_file_falls_back_to_the_environment_for_both(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(tmp_path / "missing.env"))
    monkeypatch.setenv("KITE_API_KEY", "env-key")
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert kite_mod.read_session_credentials() == ("env-key", None)
    assert _collector_reader()() == (None, None)          # T-3391: a key without a token is not a logged-in key
