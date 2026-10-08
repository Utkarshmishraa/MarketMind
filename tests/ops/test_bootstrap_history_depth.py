"""User 8 Oct 2026 (T-410): `marketmind data bootstrap` fetches ~30 sessions of 1-minute history once, so the signal
engine is not stuck in WARMUP for weeks on a new machine."""
from pathlib import Path

SH = (Path(__file__).resolve().parents[2] / "scripts" / "machine-data.sh").read_text(encoding="utf-8")


def test_bootstrap_fetches_about_30_sessions_after_the_batches():
    block = SH[SH.index("  bootstrap)"):SH.index("  export)")]
    assert block.index("systemctl start --wait mia-batches.service") < block.index("fetch_minute_history")
    assert 'BOOTSTRAP_HISTORY_DAYS:-45' in block and "--from $from --to $to" in block
