"""T-3415: the ai service routes its logging through core's shared.observability as service AI when the package is
there (its Docker image), and runs as before without it (ai alone, no core dependency). No network."""
import sys
import types

from aiad import central_logs


def test_without_shared_observability_nothing_changes(monkeypatch):
    monkeypatch.setitem(sys.modules, "shared", None)   # import of shared.* fails as on a machine without core
    monkeypatch.setitem(sys.modules, "shared.observability", None)
    monkeypatch.setitem(sys.modules, "shared.observability.client", None)
    assert central_logs.configure() is None


def test_with_shared_observability_the_ai_service_is_configured_as_ai(monkeypatch):
    """Old code: aiad had no central_logs and serve() never configured the shared transport."""
    asked = []
    fake = types.ModuleType("shared.observability.client")
    fake.configure = lambda service: asked.append(service) or "client"
    monkeypatch.setitem(sys.modules, "shared", types.ModuleType("shared"))
    monkeypatch.setitem(sys.modules, "shared.observability", types.ModuleType("shared.observability"))
    monkeypatch.setitem(sys.modules, "shared.observability.client", fake)
    assert central_logs.configure() == "client" and asked == ["AI"]
