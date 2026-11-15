"""T-3660 (owner 16 Nov 2026: "FINNIFTY, MIDCPNIFTY, SENSEX and the other recorded indices are nowhere visible"): the
Ideas Watch band and System > Data collection list every recorded index (shared.contracts.kite_names, the one home),
an index with no data in plain words ("Not recorded"), never a 0 and never left out. Old code: the Watch band listed only
the options lane's indices and Data collection had no per-index row. Mocked data, no clock, no network."""
from pathlib import Path

from shared.contracts.kite_names import INDEX_LABELS, INDEX_SPOT_NAMES

ROOTS = list(INDEX_SPOT_NAMES)


def test_every_index_has_a_plain_label_in_the_same_order():
    assert list(INDEX_LABELS) == ROOTS and all(INDEX_LABELS[r] for r in ROOTS)


def test_ideas_watch_band_lists_every_recorded_index():
    from ideas import desk_view
    rows = desk_view._watch({"levels": {"NIFTY": (25900.0, 25700.0)}, "levels_missing": ["BANKNIFTY"], "live": {}})
    levels = [r for r in rows if r.get("group") == "index_level"]
    assert [r["label"] for r in levels] == ["NIFTY", "BANKNIFTY"] + [r for r in ROOTS if r not in ("NIFTY", "BANKNIFTY")]
    by = {r["label"]: r for r in levels}
    assert by["NIFTY"]["status"] == "Watch" and by["BANKNIFTY"]["status"] == "Levels missing"
    for root in ("SENSEX", "SENSEX50", "NIFTYFPI"):
        assert by[root]["status"] == "Not recorded" and by[root]["numbers"] == []
        assert "0" not in by[root]["status"]


def _store(tmp_path: Path, spot: str, days: list[str]) -> None:
    for day in days:
        (tmp_path / "market_minds" / "ticks" / f"symbol={spot.replace(' ', '_')}" / f"date={day}").mkdir(parents=True)


def test_data_collection_has_one_row_per_recorded_index(tmp_path):
    from ideas import data_collection as dc
    _store(tmp_path, "NIFTY 50", ["2026-11-12", "2026-11-13"])
    _store(tmp_path, "SNSX50", ["2026-11-13"])
    rows = dc.index_rows(dc.index_sessions(tmp_path))
    assert [r["key"] for r in rows] == ROOTS
    by = {r["key"]: r for r in rows}
    assert by["NIFTY"]["value"] == "to Fri 13 Nov" and "2 sessions" in by["NIFTY"]["text"]
    assert by["SENSEX50"]["value"] == "to Fri 13 Nov" and by["SENSEX50"]["label"] == "SENSEX 50"
    assert by["BANKEX"] == {"key": "BANKEX", "label": "BANKEX", "value": "Not recorded", "level": "watch",
                            "text": "BANKEX: not recorded (no ticks of it are stored yet)."}
    # no data folder on this machine: every index says so, none is left out
    assert [r["value"] for r in dc.index_rows(dc.index_sessions(None))] == ["Not recorded"] * len(ROOTS)
