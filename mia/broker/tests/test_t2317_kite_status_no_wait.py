"""T-2317: /broker/kite/status (0.52 s): every 5 minutes one status read waited for the live Kite profile check.
Fake credentials and SIMULATED Kite answers only; no network."""
from __future__ import annotations

import threading
import time

from src.services import kite_auth_service as auth


def _credentials(monkeypatch, tmp_path):
    saved = tmp_path / ".env.local"
    saved.write_text("ZERODHA_API_KEY=fake-key\nZERODHA_ACCESS_TOKEN=fake-token\n")
    monkeypatch.setattr(auth, "_ENV_LOCAL", saved)
    monkeypatch.setattr(auth, "_VERIFY_STATE", {"unreachable": False})
    monkeypatch.setattr(auth, "_VERIFY_FAILURES", auth.FailureMemory())
    monkeypatch.setattr(auth, "_RECHECK", {"running": False})
    return auth._credential_fingerprint("fake-key", "fake-token")


def test_a_held_valid_token_is_answered_at_once_while_one_background_check_runs(monkeypatch, tmp_path):
    """Old code: the status read 6 minutes after the last check waited for the live Kite call (here 2 s)."""
    fingerprint = _credentials(monkeypatch, tmp_path)
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_CACHE", {"valid": True, "at": time.time() - auth._TOKEN_VALIDITY_TTL - 60,
                                                        "fingerprint": fingerprint})
    release, calls = threading.Event(), []

    class Accepted:
        status_code = 200

        def json(self):
            return {"status": "success"}

    def slow_get(*a, **k):
        calls.append(threading.current_thread().name)
        release.wait(2)
        return Accepted()
    monkeypatch.setattr(auth.httpx, "get", slow_get)
    held_at = auth._TOKEN_VALIDITY_CACHE["at"]
    answers = [auth.get_status() for _ in range(3)]
    answered_before_the_check = not release.is_set() and auth._TOKEN_VALIDITY_CACHE["at"] == held_at
    release.set()
    for thread in threading.enumerate():
        if thread.name == "kite-token-check":
            thread.join(5)
    assert answered_before_the_check, "a status read waited for the Kite check"
    assert all(a["connected"] is True and a["tokenExpired"] is False for a in answers)
    assert calls == ["kite-token-check"]                         # ONE background check, never on the reader's thread
    assert auth._TOKEN_VALIDITY_CACHE["at"] > held_at             # its verdict replaced the held one


def test_a_rejection_found_by_the_background_check_lands_on_the_next_read(monkeypatch, tmp_path):
    fingerprint = _credentials(monkeypatch, tmp_path)
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_CACHE", {"valid": True, "at": time.time() - auth._TOKEN_VALIDITY_TTL - 60,
                                                        "fingerprint": fingerprint})

    class Rejected:
        status_code = 403

        def json(self):
            return {"status": "error"}
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: Rejected())
    assert auth.get_status()["connected"] is True                 # the held answer, while the check runs
    for thread in threading.enumerate():
        if thread.name == "kite-token-check":
            thread.join(5)
    after = auth.get_status()
    assert after["connected"] is False and after["tokenExpired"] is True


def test_an_answer_older_than_the_stale_window_still_waits_for_the_check(monkeypatch, tmp_path):
    fingerprint = _credentials(monkeypatch, tmp_path)
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_CACHE", {"valid": True, "at": time.time() - auth._TOKEN_VALIDITY_STALE - 1,
                                                        "fingerprint": fingerprint})
    seen = []

    class Rejected:
        status_code = 403

        def json(self):
            return {"status": "error"}
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: seen.append(threading.current_thread().name) or Rejected())
    assert auth.get_status()["tokenExpired"] is True and seen == [threading.current_thread().name]
