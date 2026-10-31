"""8 Oct 2026: /health built its outbound probe coroutines even when the cached probe results were used, so they were
never awaited (RuntimeWarning on every cached call). The Insight data probe also only ran when INSIGHT_OPTION_BASE_URL
was set; it now uses the same local data-service base as the option evidence (T-409)."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")


def test_probes_are_created_only_on_a_cache_miss():
    assert "def _probes():" in SRC
    assert "await _asyncio.gather(*_probes(), return_exceptions=True)" in SRC
    assert "probes = [" not in SRC


def test_insight_data_probe_uses_the_local_data_service_base():
    assert "insight_data_base = config.insight_data_url or INSIGHT_DATA_DEFAULT" in SRC   # owner 20 Oct: the one Insight setting
