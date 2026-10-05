"""R-088 / T-312: replay pre-filter comparison (synthetic data only): variants share one pass, differ only in the pre-filter,
the replay's price-action facts equal the live tracker's, the report is deterministic and descriptive."""
from __future__ import annotations

import json
from datetime import date

import pytest

from signal_engine import replay_report as rr
from signal_engine import scanner as S
from signal_engine.config import load_config, parse_config
from signal_engine.warmup import load_minute_history

from .test_replay_report import _sessions, _synthetic_candles

N_SESSIONS = 34


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("minute_pf")
    for sym, seed in (("SYN", 7), ("SYB", 11)):
        (d / f"{sym}.json").write_text(json.dumps({"symbol": sym, "candles": _synthetic_candles(seed, N_SESSIONS)}), encoding="utf-8")
    return d


@pytest.fixture(scope="module")
def bars(data_dir):
    return load_minute_history(data_dir / "SYN.json", date(2100, 1, 1))


def test_variant_configs_differ_only_in_the_prefilter(cfg):
    v = rr.variant_configs(cfg)
    assert list(v) == ["off", "on", "on_tag"]
    flags = {n: (c.scanner.prefilter.enabled, c.scanner.prefilter.require_tag) for n, c in v.items()}
    assert flags == {"off": (False, False), "on": (True, False), "on_tag": (True, True)}
    base = cfg.as_dict()
    for c in v.values():
        d = c.as_dict()
        d["scanner"]["prefilter"] = base["scanner"]["prefilter"]
        assert d == base
    assert v["off"].hash == v["on"].hash == cfg.hash


def test_variants_that_differ_elsewhere_are_refused(cfg, bars):
    raw = cfg.as_dict()
    raw["scanner"]["min_move_pct"] = 0.7
    with pytest.raises(ValueError, match="only in scanner.prefilter"):
        rr.run_symbol_variants("SYN", bars, {"a": cfg, "b": parse_config(raw)})
    raw = cfg.as_dict()
    raw["rules"]["volume"]["ratio_min"] = 2.0
    with pytest.raises(ValueError):
        rr.run_symbol_variants("SYN", bars, {"a": cfg, "b": parse_config(raw)})


def test_single_variant_equals_run_symbol_and_is_deterministic(cfg, bars):
    one = rr.run_symbol("SYN", bars, cfg)
    again = rr.run_symbol_variants("SYN", bars, {"x": cfg})["x"]
    assert rr._digest(one) == rr._digest(again)
    assert rr._digest(one) == rr._digest(rr.run_symbol("SYN", bars, cfg))


def test_off_variant_equals_the_replay_without_a_prefilter_condition(cfg, bars):
    res = rr.run_symbol_variants("SYN", bars, rr.variant_configs(cfg))
    assert set(res) == {"off", "on", "on_tag"}
    off = res["off"]
    for s in off.signals:                                       # off: no prefilter condition, but the evidence still says what it would do
        assert "prefilter" not in s["conditions"] and s["prefilter"]["enabled"] is False
    assert sum(off.armed.values()) >= sum(res["on"].armed.values()) >= sum(res["on_tag"].armed.values())     # a filter can only remove arming
    for name in ("on", "on_tag"):
        for s in res[name].signals:
            assert s["conditions"]["prefilter"]["ok"] is True and s["prefilter"]["passed"] is True


def test_pre_filter_changes_something_on_this_series(cfg, bars):
    res = rr.run_symbol_variants("SYN", bars, rr.variant_configs(cfg))
    # non-vacuous: the filter removes arming bars (change vs PDC below the move threshold) on a random-walk day
    assert res["on"].marginal_fail["WATCH"]["prefilter"] > 0          # the condition was evaluated and failed on some bars
    assert res["off"].scan and all(set(v) <= set(rr.SCAN_SNAPSHOTS) for v in res["off"].scan.values())


def test_replay_scan_snapshots_match_the_live_tracker(cfg, bars):
    """The replay's incremental tags at 14:30 equal a from-scratch rebuild of the same day (the live path after a restart)."""
    res = rr.run_symbol_variants("SYN", bars, {"off": cfg})["off"]
    by_day: dict = {}
    for b in bars:
        by_day.setdefault(b.ts_open.date(), []).append(b)
    days = sorted(by_day)
    checked = 0
    for i, d in enumerate(days[1:], 1):
        snap = res.scan.get(d.isoformat(), {}).get("14:30")
        if not snap:
            continue
        prev = by_day[days[i - 1]]
        pdh, pdl = max(b.h for b in prev), min(b.l for b in prev)
        upto = [b for b in by_day[d] if (b.ts_open.hour, b.ts_open.minute) < (14, 30)]
        tr = S.DayTracker(cfg.scanner, d, pdh, pdl)
        tr.rebuild(upto, d)
        # price = the closing price of the 14:25 5m bar (what the replay used), rebuilt from the 1m bars
        last5 = [b for b in upto if (b.ts_open.hour, b.ts_open.minute) >= (14, 25)]
        px = last5[-1].c
        assert S.tags_for(tr, price=px, pdh=pdh, pdl=pdl) == snap["tags"], d
        assert snap["chg"] == pytest.approx(S.pct(px, prev[-1].c))
        checked += 1
    assert checked > 20


def test_scan_activity_counts_rising_and_falling():
    r = rr.SymbolResult(symbol="A")
    r.scan = {"2026-09-01": {"10:15": {"chg": 1.0, "tags": ["BREAKOUT_PDH"]}, "14:30": {"chg": -0.7, "tags": ["BREAKDOWN_PDL", "ORB_DOWN"]}}}
    r2 = rr.SymbolResult(symbol="B")
    r2.scan = {"2026-09-01": {"10:15": {"chg": 0.2, "tags": []}, "14:30": {"chg": None, "tags": []}}}
    rows, tot = rr.scan_activity([r, r2], ["2026-09-01", "2026-09-02"], 0.5)
    assert rows == [["2026-09-01", 2, 1, 0, 0, 1, 0, 1, 0, 1]]                    # 2026-09-02 had no data: skipped
    assert tot["sessions"] == 1 and tot["days_rising@10:15"] == 1 and tot["days_falling@14:30"] == 1 and tot["days_rising@14:30"] == 0


def test_cli_compare_report_is_deterministic_and_descriptive(data_dir, tmp_path):
    out1, out2 = tmp_path / "a.md", tmp_path / "b.md"
    for out in (out1, out2):
        assert rr.main(["--prefilter-compare", "--out", str(out), "--data-dir", str(data_dir), "--sessions", "10"]) == 0
    t1 = out1.read_bytes()
    assert t1.replace(str(out1).encode(), b"OUT") == out2.read_bytes().replace(str(out2).encode(), b"OUT")
    text = t1.decode("utf-8")
    assert b"\r\n" not in t1
    for needle in ("REPLAY", "UNPROVEN", "UNCALIBRATED", "Wilson", "pre-filter OFF", "pre-filter ON + require_tag", "Hit rate to 1R",
                   "Hit rate to 1.5R", "Mean R at 1R", "Scanner list activity", "removed (only in off)", "Determinism was NOT re-checked"):
        assert needle in text, needle
    assert "improves" in text and "does not show that the pre-filter improves anything" in text
    assert "newest 10 sessions evaluated" in text


def test_cli_requires_out_unless_compare(data_dir):
    with pytest.raises(SystemExit):
        rr.main(["--data-dir", str(data_dir)])


def test_build_report_includes_prefilter_binding_row_when_present(cfg, bars):
    res = rr.run_symbol_variants("SYN", bars, {"on": rr.variant_configs(cfg)["on"]})["on"]
    text = rr.build_report(results=[res], cfg=cfg, args_line="x", data_dirs=["d"], data_fingerprint="f", yaml_sha="y",
                           rules_json="{}", eval_sessions=None, deterministic=None, skipped=[], elapsed_s=1.0)
    assert "prefilter" in text and "Binding constraints" in text
