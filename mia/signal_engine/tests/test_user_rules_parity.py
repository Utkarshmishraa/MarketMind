"""T-643 / P0: the parity command prints our 15m candles, EMA44 and ATR14, equal to the hand-checked T-634 reference."""
import json

from signal_engine.tests.ur_fixtures import DAY, history_1m, minutes, t
from signal_engine.user_rules import parity


def bars():
    hist = history_1m()
    today = minutes(DAY, t(DAY, 9, 15), [hist[-1].c + 0.02 * (i + 1) for i in range(120)], first_open=hist[-1].c)
    return hist + today


def test_parity_rows_match_the_t634_reference_and_show_the_v1_inputs():
    rows = parity.parity_rows(bars(), DAY)
    assert [r["start"] for r in rows] == ["09:15", "09:30", "09:45", "10:00", "10:15", "10:30", "10:45", "11:00"]
    assert rows[0]["end"] == "09:30"
    for r in rows:
        assert r["warm"] is True and r["ema44"] is not None and r["atr14"] is not None
        assert r["ref_max_abs_diff"] is not None and r["ref_max_abs_diff"] < 1e-9
        assert r["close_location_pct"] is not None and r["ema_change_3"] > 0
    # hand check of one candle: 09:15-09:30 = the first 15 one-minute bars of the day
    one = bars()[-120:][:15]
    assert rows[0]["open"] == one[0].o and rows[0]["close"] == one[-1].c
    assert rows[0]["high"] == max(b.h for b in one) and rows[0]["low"] == min(b.l for b in one)


def test_parity_command_reads_a_history_file(tmp_path, capsys):
    f = tmp_path / "NIFTY 50.json"
    f.write_text(json.dumps({"symbol": "NIFTY 50", "candles": [[b.ts_open.isoformat(), b.o, b.h, b.l, b.c, 0]
                                                                for b in bars()]}), encoding="utf-8")
    assert parity.main(["--date", DAY.isoformat(), "--history", str(f), "--times", "09:45,10:00"]) == 0
    out = capsys.readouterr().out
    assert "ema44" in out and "atr14" in out and "09:45" in out and "10:00" in out
    assert not [ln for ln in out.splitlines() if ln.startswith(("10:15", "09:30"))]
    assert parity.main(["--date", "2026-10-07", "--history", str(f)]) == 1
