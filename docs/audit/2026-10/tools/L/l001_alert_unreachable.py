"""L-001 reproduction: the NIFTY pipeline can never reach an ALLOWED risk decision (and so ALERT_*).
Run: PYTHONPATH=<checkout of c2a4309>/mia python l001_alert_unreachable.py
Builds the most favourable RiskContext the pipeline can build and passes EXACTLY the option_stop/option_target_1 values
that orchestrator/pipeline.py:334-336 passes (None, None); then the same context with a coherent stop/target.
Also greps the committed source for any producer of analysis['trade_setup']."""
import re, sys, pathlib
from datetime import datetime, timezone
from orchestrator.risk import RiskContext, RiskEngine

class _Facts:                      # a fresh, valid Kite lot-size answer so contract-facts blocks do not mask the result
    def lot_size(self, underlying, now=None): return 75, None
    def fresh(self, *a, **k): return None, "n/a"

def ctx(**kw):
    base = dict(instrument="NIFTY", direction="CE_BIAS", regime="TRENDING_BULLISH", regime_confidence="HIGH",
                direction_strength="STRONG", data_confidence="HIGH", provider_agreement=True, bid_ask_spread_pct=0.5,
                option_volume=5000, option_oi=20000, premium=100.0, entry_trigger_level=24000.0, current_price=24001.0,
                vwap=23990.0, atr=40.0, is_opening_period=False, is_expiry_day=False, minutes_to_close=200.0,
                now=datetime.now(timezone.utc))
    base.update(kw); return RiskContext(**base)

eng = RiskEngine(contract_facts=_Facts())
eng.sync_daily_state(None)
for label, kw in (("pipeline as committed (stop=None,target=None)", {}),
                  ("with coherent plan (stop=80,target=130)", dict(option_stop=80.0, option_target_1=130.0))):
    r = eng.evaluate(ctx(**kw))
    print(label, "->", r.decision.value, "| all blocks:", list(r.blocks))

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
hits = []
for p in (root / "orchestrator").rglob("*.py"):
    if "tests" in p.parts: continue
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if re.search(r"""['"]trade_setup['"]\s*:""", line) or re.search(r"\btrade_setup\s*=", line):
            hits.append(f"{p.name}:{i}: {line.strip()[:90]}")
print("producers of trade_setup in orchestrator/ (non-test):", hits or "NONE")
