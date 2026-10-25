"""T-1857: the shared replay.sqlite3 TEST store has no writer since T-1851, so no config, store map or reader names it."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

MIA = Path(__file__).resolve().parents[2]
REPO = MIA.parent
CONFIGS = ["mia/config/backtest.yaml", "mia/config/selection.yaml", "mia/config/storage_stores.json",
           "deploy/docker/data-volumes.json", "docs/architecture/owners.yaml"]


@pytest.mark.parametrize("rel", CONFIGS)
def test_no_config_names_the_retired_replay_store(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    assert "replay.sqlite3" not in text.replace("alerts_replay.sqlite3", "")


def test_t1862_the_dev_replay_script_links_no_retired_store():
    """T-1862: scripts/dev-replay-day.ps1 still pointed the dev TEST store (replay.sqlite3) at each run with a symlink."""
    text = (REPO / "scripts/dev-replay-day.ps1").read_text(encoding="utf-8")
    assert "replay.sqlite3" not in text and "ln -sfn" not in text


def test_selection_build_without_an_idea_database_is_refused(tmp_path):
    from replay_lab.selection import load_config
    from replay_lab.selection.dataset import build_dataset

    class Market:
        root = tmp_path

    with pytest.raises(SystemExit, match="--ideas-db"):
        build_dataset(load_config(), None, market=Market())


def test_scoreboard_replay_mode_needs_an_explicit_database(monkeypatch, capsys):
    from replay_lab.tools import scoreboard

    monkeypatch.setattr(sys, "argv", ["scoreboard", "--sessions", "2026-10-23", "--mode", "replay"])
    with pytest.raises(SystemExit):
        scoreboard.main()
    assert "--ideas-db" in capsys.readouterr().err
