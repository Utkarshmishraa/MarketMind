"""T-4180: every key of mood.yaml's breadth block is read by the breadth part, and the settings registry row that mirrors
the block holds the same keys. market_wide_weight was read by nothing since T-3748 / T-4010 (an index's breadth is its own
companies' or nothing) and lived on only to keep the mirror: both are gone."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from ideas.mood import config as mood_config
from ideas.mood import parts

REGISTRY = Path(__file__).resolve().parents[2] / "config" / "settings_registry.yaml"


def test_every_breadth_key_is_read_by_the_breadth_part():
    keys = set(mood_config.load()["breadth"])
    source = Path(parts.__file__).read_text(encoding="utf-8")
    unread = sorted(k for k in keys if not re.search(rf"c\[[\"']{k}[\"']\]", source))
    assert unread == []


def test_the_registry_row_mirrors_the_breadth_block_key_for_key():
    rows = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    rows = rows["settings"] if isinstance(rows, dict) and "settings" in rows else rows
    row = next(r for r in rows if r.get("id") == "data.mood_breadth")
    assert row["default"] == mood_config.load()["breadth"]
