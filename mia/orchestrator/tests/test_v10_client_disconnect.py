"""T-439 (03 V10): a telemetry sender that disconnects mid-body is one log line, not a traceback or a 500."""
import asyncio

from starlette.requests import ClientDisconnect

from orchestrator.tests.test_runtime import make_settings


def test_client_disconnect_is_one_line_and_499(tmp_path, monkeypatch):
    from orchestrator import operations
    from orchestrator.api import create_app
    lines = []
    monkeypatch.setattr(operations._log, "info", lambda msg, *a, **kw: lines.append((msg, kw)))
    app = create_app(make_settings(tmp_path / "o.sqlite3", insight=False))
    route = next(r for r in app.routes if getattr(r, "path", "") == "/api/operations/events"
                 and "POST" in getattr(r, "methods", set()))

    class Gone:
        client = type("C", (), {"host": "127.0.0.1"})()
        headers = {"content-length": "10"}

        async def body(self):
            raise ClientDisconnect()

    response = asyncio.run(route.endpoint(Gone()))
    assert response.status_code == 499
    assert [m for m, _ in lines] == ["telemetry_client_disconnected"]
    assert "exc_info" not in lines[0][1]
