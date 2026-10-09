"""T-290 framing headers, T-289 clock check, config snapshot (ADR-11) and the import-boundary scan (ADR-8)."""
from __future__ import annotations

import ast
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from orchestrator import security_guards as sg
from orchestrator.config_snapshot import ConfigSnapshot, EVENT

MIA = Path(__file__).resolve().parents[2]


def test_framing_headers_set_and_not_overridden():
    app = FastAPI()
    sg.install_security_headers(app)

    @app.get("/a")
    def a():
        return {}

    @app.get("/b")
    def b():
        return JSONResponse({}, headers={"X-Frame-Options": "DENY"})

    client = TestClient(app)
    r = client.get("/a")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    csp = r.headers["content-security-policy"]
    assert csp.startswith("frame-ancestors 'self'") and "http://127.0.0.1:3000" in csp
    assert client.get("/b").headers["x-frame-options"] == "DENY"


def test_clock_parsing_and_status():
    assert sg.parse_chrony_tracking("System time     : 0.000123456 seconds fast of NTP time") > 0
    assert sg.parse_chrony_tracking("System time : 3.5 seconds slow of NTP time") == -3.5
    assert sg.parse_chrony_tracking("garbage") is None
    now = datetime(2026, 10, 6, 4, 0, 10, tzinfo=timezone.utc)
    assert sg.offset_from_date_header("Tue, 06 Oct 2026 04:00:00 GMT", now) == 10
    assert sg.offset_from_date_header("nonsense") is None
    never = lambda args: None  # noqa: E731
    assert sg.clock_status("Tue, 06 Oct 2026 04:00:00 GMT", runner=never, env={})["status"] == "WARN"
    assert sg.clock_status(runner=never, env={})["status"] == "UNKNOWN"
    chrony = lambda args: "System time : 5.0 seconds fast of NTP time" if args[0] == "chronyc" else None  # noqa: E731
    assert sg.clock_status(runner=chrony, env={"MIA_CLOCK_WARN_SECONDS": "2"})["status"] == "WARN"
    assert sg.clock_status(runner=chrony, env={"MIA_CLOCK_WARN_SECONDS": "10"})["status"] == "OK"
    nosync = lambda args: "no" if args[0] == "timedatectl" else None  # noqa: E731
    assert sg.clock_status(runner=nosync, env={})["status"] == "WARN"
    assert sg.clock_warn_seconds({"MIA_CLOCK_WARN_SECONDS": "bad"}) == 2.0


class _Ctx:
    def __init__(self, path):
        # T-457 (14-safety): the same pragmas as connect_db() / Repository.connect() (WAL + busy_timeout)
        self.c = sqlite3.connect(path, timeout=30)
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.execute("PRAGMA busy_timeout=30000")

    def __enter__(self):
        return self.c

    def __exit__(self, et, ev, tb):
        if et is None:
            self.c.commit()
        self.c.close()


def test_config_snapshot_baseline_once_then_event_on_change(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "risk.yaml").write_text("a: 1\n", encoding="utf-8")
    db = tmp_path / "o.db"

    def connect():
        return _Ctx(db)

    events = []
    snap = ConfigSnapshot(connect, lambda e, **d: events.append((e, d)), cfg, throttle_seconds=0)
    assert snap.check() == "BASELINE"
    assert snap.check() is None and events == []          # unchanged: idempotent
    (cfg / "risk.yaml").write_text("a: 2\n", encoding="utf-8")
    assert snap.check() == "CHANGED"
    assert snap.check() is None                            # one event per distinct change
    assert [e for e, _ in events] == [EVENT] and events[0][1]["changed_files"] == ["risk.yaml"]
    assert ConfigSnapshot(connect, None, cfg, throttle_seconds=0).check() is None   # new process, same session
    rows = sqlite3.connect(db).execute("SELECT kind FROM config_snapshots ORDER BY snapshot_id").fetchall()
    assert rows == [("BASELINE",), ("CHANGED",)]


def test_config_snapshot_failure_never_raises(tmp_path):
    def broken():
        raise RuntimeError("db down")
    assert ConfigSnapshot(broken, None, tmp_path, throttle_seconds=0).check() is None


# ---- ADR-8: import boundaries (static AST scan) ----
def _imports(root: Path):
    for path in root.rglob("*.py"):
        if {"tests", "node_modules", "__pycache__"} & set(path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    yield path, a.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                yield path, node.module.split(".")[0]


def test_orchestrator_never_imports_athena_or_aiad():
    athena_top = {"src", "athena", "aiad", "routers", "strategies"}
    bad = sorted({f"{p.relative_to(MIA)}: {m}" for p, m in _imports(MIA / "orchestrator") if m in athena_top})
    assert not bad, bad


def test_athena_never_imports_orchestrator():
    # athena/app/ai/tools/verify_equity_references.py is an offline developer script (not a service) that reuses
    # Orchestrator replay code; it is the one known exception and is listed so any NEW import is caught.
    known = {"athena/app/ai/tools/verify_equity_references.py"}
    bad = sorted({f"{p.relative_to(MIA)}: {m}" for p, m in _imports(MIA / "athena" / "app" / "ai")
                  if m in {"orchestrator", "trade_tracker", "aiad"} and p.relative_to(MIA).as_posix() not in known})
    assert not bad, bad


def test_t457_ctx_uses_wal_and_busy_timeout(tmp_path):
    with _Ctx(tmp_path / "x.sqlite3") as c:
        assert c.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
