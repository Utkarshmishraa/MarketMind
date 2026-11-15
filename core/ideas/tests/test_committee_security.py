"""5 Oct test committee, area 10 (F-9): Kite OAuth parameters are redacted from telemetry fields."""
from shared.observability.client import sanitize


def test_oauth_callback_tokens_are_redacted_in_fields():
    for key in ("request_token", "refresh_token", "enctoken", "access_token"):
        out = sanitize({"url": f"/kite-callback?status=success&{key}=abc123XYZ&action=login"})["url"]
        assert "abc123XYZ" not in out and f"{key}=[REDACTED]" in out


# ── area 9 (replay and benchmark) ──────────────────────────────────────────────────────────────────────────────
from datetime import datetime, timezone

from shared.contracts import backtest_lookup


def _view(live_version, stats_version):
    return {"config_version": live_version, "expected_fingerprint": "fp", "lookup": {}, "stats": {
        "generated_at": datetime.now(timezone.utc).isoformat(), "config_version": stats_version,
        "evidence_fingerprint": "fp", "layers": {"MODELLED|5minute": {}},
        "symbols": {"AAA": {"STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": {"n": 3}, "holdout": None}}}},
        "universe": {}}}


def test_backtest_lookup_is_stale_when_config_version_differs():
    """F9-9: stats computed under another backtest.yaml are marked STALE even when they are young."""
    same = backtest_lookup.answer(_view("aaaaaaaaaaaa", "aaaaaaaaaaaa"), "AAA", "STAGED_BREAKOUT", "CE", "OPTION")
    assert same["status"] == "OK"
    other = backtest_lookup.answer(_view("bbbbbbbbbbbb", "aaaaaaaaaaaa"), "AAA", "STAGED_BREAKOUT", "CE", "OPTION")
    assert other["status"] == "STALE" and "different backtest.yaml" in other["reason"]
