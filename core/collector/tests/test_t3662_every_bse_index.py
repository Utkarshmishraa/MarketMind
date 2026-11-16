"""T-3662 (owner 16 Nov 2026: "no restriction on any index"): the collector's BSE F&O is every BSE index of the one index
list (shared.contracts.kite_names), SENSEX50 included. Old code: capture.bfo_underlyings [SENSEX, BANKEX] in
signal_engine.yaml, so SENSEX50's BFO contracts were never intended or captured. SIMULATED instrument lists."""
import yaml

from collector.tests.test_t3531_capture_priority import DAY, _engine, _row, _write
from collector.capture_pool import RawCapture
from shared.contracts.kite_names import BSE_INDEX_ROOTS


def test_every_bse_index_is_a_bfo_underlying_from_the_one_index_list():
    assert BSE_INDEX_ROOTS == ("SENSEX", "BANKEX", "SENSEX50")
    from collector.config import CORE_ROOT
    capture = yaml.safe_load((CORE_ROOT / "config" / "signal_engine.yaml").read_text(encoding="utf-8"))["capture"]
    assert "bfo_underlyings" not in capture and capture["bfo"] is True      # no second list in the config


def test_the_morning_plan_intends_sensex50_bfo_contracts(tmp_path):
    engine = _engine(tmp_path)
    cache = engine.insight_cache
    _write(cache, "BFO", [_row(7000 + k, f"SENSEX{80000 + 100 * k}CE", "SENSEX", "2026-11-19", 80000 + 100 * k, "CE",
                               20, "BFO") for k in range(-2, 3)]
           + [_row(8000 + k, f"SENSEX50{25000 + 50 * k}PE", "SENSEX50", "2026-11-19", 25000 + 50 * k, "PE", 75, "BFO")
              for k in range(-2, 3)])
    raw = RawCapture(tmp_path / "data", extra_connections=1, per_connection=50)
    engine._plan_raw_capture(raw, DAY)
    bse = {i.underlying for i in raw.universe if i.exchange == "BFO"}
    assert bse == {"SENSEX", "SENSEX50"}
    planned = {t for c in raw.conns for t in c.tokens}
    assert any(8000 + k in planned for k in range(-2, 3))                 # near the money of SENSEX50 is captured
