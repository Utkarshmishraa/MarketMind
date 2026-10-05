"""Machine-local signal engine mode override (`marketmind engine mode`): resolution is shared by the engine and the
Orchestrator router; an override file wins over the repo yaml, a damaged one means observe."""
import sys
from pathlib import Path

import pytest

MIA = Path(__file__).resolve().parents[2]
if str(MIA) not in sys.path:
    sys.path.insert(0, str(MIA))

import signal_mode  # noqa: E402
from signal_engine import config as C  # noqa: E402
from orchestrator.signal_router import engine_settings  # noqa: E402


def override(tmp_path, monkeypatch, text):
    f = tmp_path / "override.yaml"
    if text is not None:
        f.write_text(text, encoding="utf-8")
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(f))
    return f


def test_no_override_file_keeps_the_yaml(tmp_path, monkeypatch):
    override(tmp_path, monkeypatch, None)
    assert signal_mode.resolve_mode("observe") == "observe"
    assert signal_mode.resolve_mode("submit") == "submit"


@pytest.mark.parametrize("yaml_mode,file_mode", [("observe", "submit"), ("submit", "observe"), ("observe", "observe"), ("submit", "submit")])
def test_valid_override_wins(tmp_path, monkeypatch, yaml_mode, file_mode):
    override(tmp_path, monkeypatch, f"gateway:\n  mode: {file_mode}\n")
    assert signal_mode.resolve_mode(yaml_mode) == file_mode


@pytest.mark.parametrize("text", ["gateway: [", "gateway:\n  mode: SUBMIT\n", "gateway:\n  mode: go\n", "nothing: 1\n", "", "- a\n"])
def test_damaged_override_means_observe(tmp_path, monkeypatch, text):
    override(tmp_path, monkeypatch, text)
    assert signal_mode.resolve_mode("submit") == "observe"


def test_unknown_yaml_mode_means_observe(tmp_path, monkeypatch):
    override(tmp_path, monkeypatch, None)
    assert signal_mode.resolve_mode("bogus") == "observe"


def test_engine_config_uses_override_only_for_the_runtime_default_path(tmp_path, monkeypatch):
    override(tmp_path, monkeypatch, "gateway:\n  mode: submit\n")
    assert C.load_config().gateway.mode == "submit"                       # runtime (no explicit path)
    assert C.load_config(C.DEFAULT_CONFIG).gateway.mode == "observe"      # tools / replay see the repo yaml
    override(tmp_path, monkeypatch, "gateway: [")
    assert C.load_config().gateway.mode == "observe"


def test_router_settings_agree_with_the_engine(tmp_path, monkeypatch):
    override(tmp_path, monkeypatch, "gateway:\n  mode: submit\n")
    assert engine_settings()["mode"] == "submit"
    assert engine_settings(C.DEFAULT_CONFIG)["mode"] == "observe"
    override(tmp_path, monkeypatch, "gateway:\n  mode: observe\n")
    assert engine_settings()["mode"] == "observe"
    override(tmp_path, monkeypatch, "{{{")
    assert engine_settings()["mode"] == "observe"
