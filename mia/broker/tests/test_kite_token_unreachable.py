"""F7 (committee 5 Oct): a Kite outage while verifying the token is 'unverified', not 'expired'. Fake values only."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.services import kite_auth_service as auth


def _setup(monkeypatch, tmp_path):
    saved = tmp_path / ".env.local"
    saved.write_text("ZERODHA_API_KEY=fake-key\nZERODHA_ACCESS_TOKEN=fake-token\n")
    monkeypatch.setattr(auth, "_ENV_LOCAL", saved)
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_CACHE", {"valid": None, "at": 0, "fingerprint": ""})
    monkeypatch.setattr(auth, "_VERIFY_STATE", {"unreachable": False})
    monkeypatch.setattr(auth, "_VERIFY_FAILURES", auth.FailureMemory())   # G1: each case starts without back-off


def test_network_failure_is_unverified_not_expired(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    def boom(*a, **k): raise OSError("network down")
    monkeypatch.setattr(auth.httpx, "get", boom)
    st = auth.get_status()
    assert st["tokenExpired"] is False and st["tokenUnverified"] is True and st["connected"] is False


def test_kite_5xx_is_unverified(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    class R:
        status_code = 502
        def json(self): return {}
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: R())
    st = auth.get_status()
    assert st["tokenExpired"] is False and st["tokenUnverified"] is True


def test_rejected_token_is_expired(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    class R:
        status_code = 403
        def json(self): return {"status": "error"}
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: R())
    st = auth.get_status()
    assert st["tokenExpired"] is True and st["tokenUnverified"] is False


def test_tick_stream_stub_routes_are_retired():
    """F8 / orphan sweep 22 Oct: the tick-stream module never existed; the stub ws-status/ws-start routes are gone."""
    from src.controllers import broker_controller as bc
    paths = {getattr(r, "path", "") for r in bc.router.routes}
    assert not {"/broker/kite/ws-status", "/broker/kite/ws-start"} & paths
    assert "kite_ws_client" not in Path(bc.__file__).read_text(encoding="utf-8")


def test_no_order_capable_sdk_client_is_built_in_zerodha_service():
    """F-8 (committee 5 Oct): the unused authenticated KiteConnect builder was removed; keep the surface at zero."""
    from src.services import zerodha_service
    assert not hasattr(zerodha_service, "_kite_client")
    source = Path(zerodha_service.__file__).read_text(encoding="utf-8")
    assert "KiteConnect(" not in source


def test_login_before_the_06_00_reset_gets_a_warning():
    from datetime import datetime, timedelta, timezone
    ist = timezone(timedelta(hours=5, minutes=30))
    assert "06:00" in auth.early_login_warning(datetime(2026, 10, 5, 5, 37, tzinfo=ist))
    assert auth.early_login_warning(datetime(2026, 10, 5, 6, 0, tzinfo=ist)) == ""
    assert auth.early_login_warning(datetime(2026, 10, 5, 8, 30, tzinfo=ist)) == ""
    # a UTC clock is converted: 00:30 UTC = 06:00 IST (no warning), 00:00 UTC = 05:30 IST (warning)
    assert auth.early_login_warning(datetime(2026, 10, 5, 0, 0, tzinfo=timezone.utc)) != ""
    assert auth.early_login_warning(datetime(2026, 10, 5, 0, 30, tzinfo=timezone.utc)) == ""
