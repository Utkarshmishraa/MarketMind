"""T-2248 (perf sweep 30 Oct: family-evidence 0.85 s in the session probe): every read re-parsed the basis and globbed
and decoded every study report. The answer is now kept; a basis edit is read at once. SIMULATED fixture files (the
T-870 `root` fixture), fixed monotonic clock; no network."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import clock as clk
from orchestrator import family_evidence as fe
from orchestrator.tests.test_t870_family_evidence import root  # noqa: F401  (pytest fixture)

ROUTE = "/api/orchestrator/family-evidence"


def test_t2248_repeat_reads_build_once_and_a_basis_edit_is_read_at_once(root, monkeypatch):  # noqa: F811
    builds = []
    real = fe.build
    monkeypatch.setattr(fe, "build", lambda *a, **k: builds.append(1) or real(*a, **k))
    now = {"t": 10.0}
    monkeypatch.setattr(clk, "monotonic", lambda: now["t"])
    app = FastAPI()
    app.include_router(fe.build_router(root / "basis.yaml", root))
    client = TestClient(app)
    first = client.get(ROUTE)
    assert first.status_code == 200 and client.get(ROUTE).json() == first.json()
    assert builds == [1]                                   # old code: one full build (glob + decode) per read
    now["t"] += fe.KEEP_SECONDS + fe.SERVE_STALE_SECONDS   # long past both windows: built while the read waits
    assert client.get(ROUTE).status_code == 200 and builds == [1, 1]
    (root / "basis.yaml").write_text("families: {}\n", encoding="utf-8")
    assert client.get(ROUTE).status_code == 503            # the edited basis is read at once, its error never kept
