"""T-1444: a renamed stock (same Kite instrument_token) keeps its history under the new name (SIMULATED candles)."""
import json

from replay_lab.tools.renames import fold_renamed_files


def _write(path, symbol, token, days):
    candles = [[f"2026-10-{d:02d}T09:15:00+0530", 1, 2, 1, 2, 10] for d in days]
    path.write_text(json.dumps({"symbol": symbol, "kind": "STOCK", "instrument_token": token, "interval": "minute",
                                "from": f"2026-10-{days[0]:02d}", "to": f"2026-10-{days[-1]:02d}",
                                "candles": candles}), encoding="utf-8")


def test_old_name_history_follows_token(tmp_path):
    _write(tmp_path / "ICICIPRULI.json", "ICICIPRULI", 4774913, [1, 2, 22])
    _write(tmp_path / "ICICILIFE.json", "ICICILIFE", 4774913, [23])
    _write(tmp_path / "TCS.json", "TCS", 5, [22])
    folded = fold_renamed_files(tmp_path, {4774913: "ICICILIFE", 5: "TCS"})
    assert folded == ["ICICIPRULI"]
    assert not (tmp_path / "ICICIPRULI.json").exists()
    doc = json.loads((tmp_path / "ICICILIFE.json").read_text(encoding="utf-8"))
    assert [c[0][:10] for c in doc["candles"]] == ["2026-10-01", "2026-10-02", "2026-10-22", "2026-10-23"]
    assert (doc["symbol"], doc["from"], doc["to"]) == ("ICICILIFE", "2026-10-01", "2026-10-23")
    assert (tmp_path / "TCS.json").exists()


def test_old_file_renamed_when_new_file_does_not_exist_yet(tmp_path):
    _write(tmp_path / "ICICIPRULI.json", "ICICIPRULI", 4774913, [1, 2])
    fold_renamed_files(tmp_path, {4774913: "ICICILIFE"})
    doc = json.loads((tmp_path / "ICICILIFE.json").read_text(encoding="utf-8"))
    assert doc["symbol"] == "ICICILIFE" and len(doc["candles"]) == 2
    assert not (tmp_path / "ICICIPRULI.json").exists()
