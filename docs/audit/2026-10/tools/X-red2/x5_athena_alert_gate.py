"""Red team 2, attack X5 (C4 challenge, a path the audit did not review: Athena's own alert gate).
Run: cd D:/Projects/MarketMind/mia/athena/app/ai && python ../../../../docs/audit/2026-10/tools/X-red2/x5_athena_alert_gate.py
Same BUY at confidence 90 on a liquid stock, with the history / volume / trend inputs MISSING vs present-and-bad.
Missing inputs default to the permissive value: dataPoints 0 -> no 'insufficient_history' (explicit comment
ticker_intelligence_service.py:1076-1077), volumeRatio missing -> 1.0, trend missing -> 'aligned'."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from src.services.ticker_intelligence_service import _evaluate_alert_gate  # noqa: E402

price = {"current": 1000.0, "dayHigh": 1012.0, "dayLow": 990.0, "pctChange": 0.4}
missing = {"price": price, "avgVolume20d": 2_000_000}                      # no dataPoints, no trend, no indicators
bad = {"price": price, "avgVolume20d": 2_000_000, "dataPoints": 5, "trend": "BEARISH", "indicators": {"volumeRatio": 0.3}}
for label, tech in (("inputs-missing", missing), ("inputs-present-and-bad", bad)):
    g = _evaluate_alert_gate("BUY", 90.0, tech, "HOLD")
    print(json.dumps({"case": label, "gateStatus": g["gateStatus"], "reasons": g["reasons"]}))
