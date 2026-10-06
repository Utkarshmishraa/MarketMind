"""M-006 reproduction (submit mode, latent: committed config is observe): signal_router.handle() commits engine_signals(status='accepted')
BEFORE live.save_ideas() (two transactions). A failure/crash in between leaves an 'accepted' row with no idea; a retry of the same signal_id
then returns 'duplicate' pointing at an idea that does not exist, and the row counts against max_ideas_per_session. Second case: a transient
evaluation failure (premium fetch error) is stored as a permanent 'blocked' for that signal_id (a retry can never succeed).
Uses the repository's own test Harness (orchestrator/tests/test_signal_router.py); argv[1] = extracted mia/ dir. Temp DB only."""
import sys, tempfile
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import yaml
from orchestrator.ideas import risk_gate
from orchestrator.tests.test_signal_router import Harness, payload
risk_gate.load_config = lambda path=None: ({}, None)
tmp = Path(tempfile.mkdtemp())
cfg = tmp / "signal_engine.yaml"
cfg.write_text(yaml.safe_dump({"gateway": {"mode": "submit", "max_ideas_per_session": 3, "max_signal_age_min": 5},
                               "rules": {"window": {"start": "09:30", "end": "14:30"}}}), encoding="utf-8")
h = Harness(tmp, cfg)
real = h.live.save_ideas
def boom(*a, **k): raise RuntimeError("process killed between the two transactions")
h.live.save_ideas = boom
try: print("POST 1:", h.post(payload()).status_code, "(server error: crash window)")
except Exception as e: print("POST 1 raised:", type(e).__name__, e)
h.live.save_ideas = real
r = h.post(payload()).json()
print("POST 2 (retry, same signal_id):", r["status"], "| idea_id:", r["idea_id"], "| ideas in store:", len(h.live.ideas(limit=10)), "| inbox:", len(h.inbox()))
print("accepted rows counted against the 3/day budget:", h.call("GET", "/api/orchestrator/signals").json()["counts"])
# case 2: transient premium failure becomes a permanent block for that signal_id
h2 = Harness(Path(tempfile.mkdtemp()), cfg, premium=None)
b1 = h2.post(payload(signal_id="aaaaaaaaaaaaaaaa")).json(); print("transient NO_PREMIUM:", b1["status"], b1["reason"][:60])
print("same signal_id retried later, recorded as:", h2.post(payload(signal_id="aaaaaaaaaaaaaaaa")).json()["status"], "(never re-evaluated)")
