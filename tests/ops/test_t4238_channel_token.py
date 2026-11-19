"""T-4238: scripts/channel_token.py makes the owner's local channel token: random, 64 hex characters, in the secrets folder beside the service
token, created once, never printed unless asked, replaced only on request."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("channel_token", ROOT / "scripts" / "channel_token.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_created_once_random_hex_and_not_shown(tmp_path, capsys):
    assert mod.main(["--data-root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    token = (tmp_path / "secrets" / "channel-token").read_text(encoding="utf-8")
    assert re.fullmatch(r"[0-9a-f]{64}", token) and token not in out and "created" in out and "(not shown)" in out
    assert mod.main(["--data-root", str(tmp_path)]) == 0
    assert "already exists" in capsys.readouterr().out and (tmp_path / "secrets" / "channel-token").read_text(encoding="utf-8") == token


def test_show_prints_it_and_rotate_replaces_it(tmp_path, capsys):
    mod.main(["--data-root", str(tmp_path), "--show"])
    first = capsys.readouterr().out.strip().splitlines()[-1]
    assert first == (tmp_path / "secrets" / "channel-token").read_text(encoding="utf-8")
    mod.main(["--data-root", str(tmp_path), "--rotate", "--show"])
    second = capsys.readouterr().out.strip().splitlines()[-1]
    assert second != first and re.fullmatch(r"[0-9a-f]{64}", second)


def test_an_empty_file_is_not_a_token_and_the_default_folder_is_the_live_apps(tmp_path, monkeypatch):
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "channel-token").write_text("", encoding="utf-8")
    path, created = mod.ensure(tmp_path / "secrets")
    assert created and path.read_text(encoding="utf-8")
    monkeypatch.delenv("MARKETMIND_DATA_ROOT", raising=False)
    assert mod.secrets_dir(None) == ROOT / "local-data" / "docker" / "secrets"
    monkeypatch.setenv("MARKETMIND_DATA_ROOT", str(tmp_path))
    assert mod.secrets_dir(None) == tmp_path / "secrets"
