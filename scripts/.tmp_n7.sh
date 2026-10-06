cd /tmp/N/w0/mia; python3 - <<PY
import re,glob
for mod,pat in {"risk_gate":"risk_gate|idea_gate","risk":"RiskEngine|orchestrator\.risk\b|from orchestrator import .*\brisk\b","picks":"ideas\.picks|ideas import .*picks|PicksStore","early_exit":"early_exit","outcomes":"signal_engine\.outcomes|signal_engine import outcomes|from \.\.outcomes|import outcomes","liquidity":"ideas\.liquidity|import liquidity|build_quote|option_quote","rules":"signal_engine\.rules|from \.\.rules|import rules|\brules\b.*evaluate"}.items():
    fs=[f for r in ("orchestrator/tests","signal_engine/tests") for f in sorted(glob.glob(r+"/test_*.py")) if re.search(pat,open(f,errors="ignore").read())]
    print(mod,len(fs),[f.split("/")[-1] for f in fs][:14])
PY
