"""T-281: engine bars versus Kite candles. The comparison is pure; the CLI takes two files and never touches the network."""
import json
from datetime import datetime, timedelta, timezone

from signal_engine import reconcile_sample as R
from signal_engine.types import Bar

IST = timezone(timedelta(hours=5, minutes=30))


def bar(sym, minute, c=100.0, v=1000, source="TICKS"):
    ts = datetime(2026, 10, 6, 10, minute, tzinfo=IST)
    return Bar(sym, "1m", ts, c, c + 0.1, c - 0.1, c, v, source, 3)


def test_identical_sets_are_ok():
    eng = {"A": [bar("A", m) for m in range(5)]}
    r = R.compare_bar_sets(eng, eng)
    assert r["status"] == "OK" and r["compared"] == 5 and r["matched"] == 5 and r["difference_rate"] == 0.0 and r["worst"] == []


def test_tolerances_and_missing_minutes_are_counted():
    # minute 1: 0.04% (inside 0.05%); minute 2: 0.2% (outside); minute 3: 3% volume and minute 4: 10% volume (outside 2%); minute 5 absent
    eng = {"A": [bar("A", 0), bar("A", 1, c=100.04), bar("A", 2, c=100.2), bar("A", 3, v=1030), bar("A", 4, v=1100)]}
    kite = {"A": [bar("A", m, source="HIST") for m in range(6)]}
    r = R.compare_bar_sets(eng, kite, tolerance_pct=0.05, volume_tolerance_pct=2.0)
    assert r["compared"] == 6 and r["matched"] == 2
    assert r["mismatched"] == 3 and r["missing_in_engine"] == 1 and r["status"] == "MISMATCH"
    reasons = {m["ts"]: m["reason"] for m in r["per_symbol"][0]["mismatches"]}
    assert "c" in reasons["10:02"] and reasons["10:03"] == "v" and reasons["10:04"] == "v"
    assert r["difference_rate"] == round(4 / 6, 6) and r["mismatch_fields"]["v"] == 2
    assert r["worst"][0]["symbol"] == "A" and r["worst"][0]["ts"] == "10:04"


def test_upto_excludes_the_forming_minute_and_unknown_symbols_are_reported():
    eng = {"A": [bar("A", 0)]}
    kite = {"A": [bar("A", 0), bar("A", 1)], "B": [bar("B", 0)]}
    r = R.compare_bar_sets(eng, kite, upto=datetime(2026, 10, 6, 10, 1, tzinfo=IST))
    assert r["per_symbol"][0]["compared"] == 1 and r["engine_missing_symbols"] == ["B"] and r["status"] == "MISMATCH"
    assert R.compare_bar_sets({}, {})["status"] == "NO_DATA"
    assert set(R.summary(r)) == {"status", "symbols", "compared", "matched", "mismatched", "missing_in_engine", "difference_rate"}


def test_pick_sample_is_deterministic_rotates_and_is_bounded():
    syms = [f"S{i:03d}" for i in range(100)]
    a = R.pick_sample(syms, 20, "2026-10-06", 1)
    assert a == R.pick_sample(list(reversed(syms)), 20, "2026-10-06", 1) and len(set(a)) == 20
    assert a != R.pick_sample(syms, 20, "2026-10-06", 2)
    assert R.pick_sample(syms, 0, "d", 1) == [] and len(R.pick_sample(syms[:3], 20, "d", 1)) == 3
    seen = set()
    for slot in range(1, 30):
        seen.update(R.pick_sample(syms, 20, "2026-10-06", slot))
    assert len(seen) > 80                                             # the whole universe is covered over a day


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def candles(close_at_3=100.0, n=5):
    return [[f"2026-10-06T10:{m:02d}:00+05:30", 100.0, 100.1, 99.9, close_at_3 if m == 3 else 100.0, 1000] for m in range(n)]


def test_cli_compares_two_files_without_network(tmp_path, capsys, monkeypatch):
    import socket

    def no_network(*a, **k):
        raise AssertionError("the reconcile CLI must not open a socket")
    monkeypatch.setattr(socket, "socket", no_network)
    e, k, out = tmp_path / "e.json", tmp_path / "k.json", tmp_path / "r.json"
    _write(e, {"A": candles(close_at_3=101.0)})
    _write(k, {"A": candles()})
    assert R.main(["--engine", str(e), "--kite", str(k), "--out", str(out)]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["status"] == "MISMATCH" and shown["mismatched"] == 1 and shown["worst"][0]["ts"] == "10:03"
    full = json.loads(out.read_text(encoding="utf-8"))
    assert "c" in full["per_symbol"][0]["mismatches"][0]["reason"]
    assert R.main(["--engine", str(e), "--kite", str(k), "--fail-on-mismatch"]) == 1
    capsys.readouterr()
    assert R.main(["--engine", str(k), "--kite", str(k), "--fail-on-mismatch"]) == 0
    assert R.main(["--engine", str(e), "--kite", str(tmp_path / "missing.json")]) == 2
    assert b"\r\n" not in out.read_bytes()


def test_cli_accepts_a_minute_history_file_and_overrides_tolerance(tmp_path, capsys):
    e, k = tmp_path / "e.json", tmp_path / "k.json"
    _write(e, {"symbol": "A", "candles": candles(close_at_3=100.2)})
    _write(k, {"symbol": "A", "candles": candles()})
    R.main(["--engine", str(e), "--kite", str(k), "--tolerance-pct", "0.5"])
    assert json.loads(capsys.readouterr().out)["status"] == "OK"
    R.main(["--engine", str(e), "--kite", str(k), "--tolerance-pct", "0.05"])
    assert json.loads(capsys.readouterr().out)["status"] == "MISMATCH"
