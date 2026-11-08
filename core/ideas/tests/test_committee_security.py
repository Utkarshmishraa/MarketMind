"""5 Oct test committee, area 10 (F-9): Kite OAuth parameters are redacted from telemetry fields."""
from shared.observability.client import sanitize


def test_oauth_callback_tokens_are_redacted_in_fields():
    for key in ("request_token", "refresh_token", "enctoken", "access_token"):
        out = sanitize({"url": f"/kite-callback?status=success&{key}=abc123XYZ&action=login"})["url"]
        assert "abc123XYZ" not in out and f"{key}=[REDACTED]" in out


# ── area 9 (replay and benchmark) ──────────────────────────────────────────────────────────────────────────────
import json
from datetime import datetime, timezone

from backtest.core import lookup, stats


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


