import sys
from pathlib import Path


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import kite_auth_service as kas  # noqa: E402


def test_exchange_request_token_short_circuits_when_already_connected(monkeypatch, tmp_path):
    env_local = tmp_path / ".env.local"
    env_local.write_text(
        "ZERODHA_API_KEY=abc123\nZERODHA_ACCESS_TOKEN=token-1\nZERODHA_API_SECRET=secret-1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kas, "_ENV_LOCAL", env_local)
    monkeypatch.setattr(kas, "verify_token", lambda: True)

    called = {"count": 0}

    def fail_post(*_args, **_kwargs):
        called["count"] += 1
        raise AssertionError("Kite token exchange should not run for an already connected account")

    monkeypatch.setattr(kas.httpx, "post", fail_post)

    result = kas.exchange_request_token("abc123", "secret-1", "request-token-1")

    assert result["connected"] is True
    assert result["already_connected"] is True
    assert result["message"] == "Kite is already connected; reusing the existing token."
    assert called["count"] == 0


def test_save_credentials_is_idempotent_and_atomic(monkeypatch, tmp_path):
    env_local = tmp_path / ".env.local"
    env_local.write_text(
        "ZERODHA_API_KEY=abc123\nZERODHA_ACCESS_TOKEN=token-1\nZERODHA_API_SECRET=secret-1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kas, "_ENV_LOCAL", env_local)

    kas._save_credentials("abc123", "token-1", api_secret="secret-1")

    assert env_local.read_text(encoding="utf-8") == (
        "ZERODHA_API_KEY=abc123\nZERODHA_ACCESS_TOKEN=token-1\nZERODHA_API_SECRET=secret-1\n"
    )


def test_verify_token_cache_is_keyed_by_credentials(monkeypatch):
    calls = {"count": 0}

    def fake_get(*_args, **_kwargs):
        calls["count"] += 1

        class _Resp:
            status_code = 200

            @staticmethod
            def json():
                return {"status": "success"}

        return _Resp()

    monkeypatch.setattr(kas._time, "time", lambda: 1000.0)
    # T-3488: the frozen clock is the whole time module, so the shared Kite budget's next slot would never come; the
    # budget itself is covered by test_t3488_auth_kite_budget.py
    monkeypatch.setattr(kas, "_kite_slot", lambda *_a, **_k: None)
    monkeypatch.setattr(kas, "_read_env", lambda name: {
        "ZERODHA_API_KEY": "abc123",
        "KITE_API_KEY": "",
        "ZERODHA_ACCESS_TOKEN": "token-1",
        "KITE_ACCESS_TOKEN": "",
    }.get(name, ""))
    monkeypatch.setattr(kas.httpx, "get", fake_get)
    kas._invalidate_token_cache()

    assert kas.verify_token() is True
    assert kas.verify_token() is True
    assert calls["count"] == 1

    monkeypatch.setattr(kas, "_read_env", lambda name: {
        "ZERODHA_API_KEY": "abc123",
        "KITE_API_KEY": "",
        "ZERODHA_ACCESS_TOKEN": "token-2",
        "KITE_ACCESS_TOKEN": "",
    }.get(name, ""))

    assert kas.verify_token() is True
    assert calls["count"] == 2