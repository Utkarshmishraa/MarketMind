


# ── T-345: Insight volume/OI are units; the limits are lots ──────────────────────────────────────────────────


def test_risk_yaml_lot_limits_unchanged_and_no_nifty_weekly_block():
    from orchestrator.ideas.risk_gate import load_config
    cfg, _ = load_config()
    oq = cfg["option_quality"]
    assert oq["min_option_volume"] == 100 and oq["min_option_oi"] == 250
    assert "nifty_weekly" not in oq   # T-2122 (owner 28 Oct 2026): the never-read disabled block is deleted
