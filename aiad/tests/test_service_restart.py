"""Session study 2026-10-05 Finding 6: AIAD instability on restart.

- aiad-api crash-looped with "Port 8766 is not available (Address already in use)" right after a stop (old
  connections in TIME_WAIT); T-168 binds with SO_REUSEADDR and waits up to 30 s. These tests pin that behaviour.
- aiad-web (Next.js) exits 143 on SIGTERM, which systemd logged as a failure on every deploy; the unit now lists
  143 as a clean exit."""
from __future__ import annotations

import socket
import time
from pathlib import Path

import pytest
import uvicorn

from aiad.cli import main as cli

UNIT = Path(__file__).resolve().parents[2] / "deploy" / "systemd" / "aiad-web.service.in"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_aiad_web_unit_treats_sigterm_exit_as_clean():
    if not UNIT.is_file():
        pytest.skip("deploy/ is not next to aiad/ in this checkout")
    lines = [line.strip() for line in UNIT.read_text(encoding="utf-8").splitlines()]
    assert "SuccessExitStatus=143" in lines


def test_serve_waits_for_a_busy_port_then_binds(tmp_path, monkeypatch):
    port = _free_port()
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", port))
    blocker.listen()
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path))
    ran = {}

    def release(_seconds):                    # the previous run lets go of the port during the wait
        blocker.close()
    monkeypatch.setattr(time, "sleep", release)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: ran.setdefault("sockets", sockets))
    cli.serve(port=port)
    sock = ran["sockets"][0]
    assert sock.getsockname()[1] == port
    assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR) or hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    assert (tmp_path / "session_token").is_file()
    sock.close()


def test_serve_gives_up_with_a_clear_message_when_the_port_stays_taken(tmp_path, monkeypatch, capsys):
    import typer
    port = _free_port()
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", port))
    blocker.listen()
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path))
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    try:
        with pytest.raises(typer.Exit) as exit_info:
            cli.serve(port=port)
    finally:
        blocker.close()
    assert exit_info.value.exit_code == 1
    assert f"Port {port} is not available" in capsys.readouterr().out
    assert not (tmp_path / "session_token").exists()       # a failed start never replaces a good token
