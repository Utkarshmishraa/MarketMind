"""T-3440 (13 Nov 2026): Kite answered 429 at the 12 Nov open. Spacing calls at 80 % of a documented limit left no room
for a call sent late (the HTTP send happens after the grant), so one second could hold more than Kite's limit. Every
family's target stays at or under 70 % of its limit, and a 429 rests the key for at least 3 s. Fails on the old values
(quote 0.8, historical 2.5, other 8.0; cool 1 s)."""
from pathlib import Path

import yaml

import kite_limiter

LIMITS = Path(__file__).resolve().parents[2] / "config" / "kite_limits.yaml"


def test_every_family_target_leaves_thirty_percent_headroom():
    families = yaml.safe_load(LIMITS.read_text(encoding="utf-8"))["families"]
    assert set(families) == {"quote", "historical", "other"}
    for name, f in families.items():
        assert f["target_per_second"] <= 0.7 * f["limit_per_second"] + 1e-9, name


def test_a_429_rests_the_key_long_enough_to_clear_the_burst():
    assert kite_limiter.RATE_LIMIT_COOL_S >= 3.0          # T-3441: the one 429 rest, every process's
