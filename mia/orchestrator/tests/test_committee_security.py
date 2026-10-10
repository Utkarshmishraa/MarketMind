"""5 Oct test committee, area 10 (F-9): Kite OAuth parameters are redacted from telemetry fields."""
from market_observability.client import sanitize


def test_oauth_callback_tokens_are_redacted_in_fields():
    for key in ("request_token", "refresh_token", "enctoken", "access_token"):
        out = sanitize({"url": f"/kite-callback?status=success&{key}=abc123XYZ&action=login"})["url"]
        assert "abc123XYZ" not in out and f"{key}=[REDACTED]" in out


# ── area 9 (replay and benchmark) ──────────────────────────────────────────────────────────────────────────────
import json
from datetime import datetime, timezone

from replay_lab.backtest import lookup, stats


def _stats(path, version):
    path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(), "config_version": version,
        "evidence_fingerprint": stats.current_fingerprint(),
        "layers": {"MODELLED|5minute": {}},
        "symbols": {"AAA": {"STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": {"n": 3}, "holdout": None}}}},
        "universe": {}}), encoding="utf-8")


def test_backtest_lookup_is_stale_when_config_version_differs(tmp_path):
    """F9-9: stats computed under another backtest.yaml are marked STALE even when they are young."""
    path = tmp_path / "stats.json"
    _stats(path, "aaaaaaaaaaaa")
    lookup.reset_cache()
    same = lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION",
                               config={"config_version": "aaaaaaaaaaaa"}, stats_path=path)
    assert same["status"] == "OK"
    lookup.reset_cache()
    other = lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION",
                                config={"config_version": "bbbbbbbbbbbb"}, stats_path=path)
    assert other["status"] == "STALE" and "different backtest.yaml" in other["reason"]
    lookup.reset_cache()


def test_replay_run_does_not_fetch_from_kite_inside_the_blackout(monkeypatch):
    """F9-8: cached data only between 08:45 and 15:45 IST on weekdays (backtest.yaml fetch.blackout_ist)."""
    from replay_lab import replay_ideas
    ist = timezone.utc  # in_blackout converts to IST itself; pick UTC instants
    assert replay_ideas._kite_blackout(datetime(2026, 10, 6, 5, 0, tzinfo=ist))        # 10:30 IST Tuesday
    assert replay_ideas._kite_blackout(datetime(2026, 10, 6, 3, 30, tzinfo=ist))       # 09:00 IST (inside 08:45-15:45)
    assert not replay_ideas._kite_blackout(datetime(2026, 10, 6, 11, 0, tzinfo=ist))   # 16:30 IST
    assert not replay_ideas._kite_blackout(datetime(2026, 10, 10, 5, 0, tzinfo=ist))   # Saturday


def test_staged_reference_timing_summary_reports_distribution():
    """F9-2: 'matched' is not 'to the minute': report median, spread, within-tolerance share and contract matches."""
    from replay_lab.staged_replay import timing_summary
    rows = [
        {"stage": "IDEA", "matched": True, "time_error_min": -4, "contract_match": True},
        {"stage": "IDEA", "matched": True, "time_error_min": 13, "contract_match": True},
        {"stage": "IDEA", "matched": True, "time_error_min": 137, "contract_match": False},
        {"stage": "WATCHLIST", "matched": True, "contract_match": True},       # untimed reference
        {"stage": "IDEA", "matched": False},
        {"stage": "INDEX_LEVELS", "matched": True},
    ]
    out = timing_summary(rows)
    assert out["reference_events"] == 5 and out["matched"] == 4 and out["untimed"] == 1 and out["timed"] == 3
    assert out["median_time_error_min"] == 13 and out["within_tolerance"] == 2
    assert (out["min_time_error_min"], out["max_time_error_min"]) == (-4, 137)
    assert (out["contract_matched"], out["contract_checked"]) == (3, 4)
    assert timing_summary([])["median_time_error_min"] is None
