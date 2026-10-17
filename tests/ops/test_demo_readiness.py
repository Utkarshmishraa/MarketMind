"""scripts/demo-readiness.sh (live client demo, 9 Oct 2026): read-only PASS/WARN/FAIL check run after the 06:00 deploy
and at 09:20. Driven with --dry-run: stub curl/git on PATH answer every GET from a fixture dir, nothing real is contacted."""
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "demo-readiness.sh"
STUBS = ROOT / "tests" / "ops" / "demo_readiness_stub"
SRC = SCRIPT.read_text(encoding="utf-8")
SHA = "a" * 40
O, A, T, I, S, W, L = (f"http://127.0.0.1:{p}" for p in (8001, 8000, 8002, 8004, 8005, 3000, 11434))
INDEX = ("<script>var on = true; on = q !== 'v1'; window.MIA_DESK_V2_ON = on;</script>"
         '<script src="/desk-live-prices.js"></script><script src="/desk-v2.js"></script>'
         '<script src="/desk-ai.js"></script><script src="/desk-watch.js"></script>')

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("jq") is None, reason="needs bash + jq")


def key(url: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", url)


def live_day(session="ACTIVE") -> dict:
    live = session not in ("CLOSED", "POST_MARKET", "HOLIDAY")
    f = {
        f"{O}/api/orchestrator/test-mode": (200, {"enabled": True, "active": not live, "available": not live,
                                                  "market_live": live, "reason": "MARKET_SESSION_LIVE" if live else "ENABLED",
                                                  "market_session": session}),
        **{f"{u}/version": (200, {"commit": SHA[:7]}) for u in (A, O, T, I)},
        f"{O}/": (200, INDEX), f"{W}/orchestrator-ui": (200, INDEX),
        f"{A}/ai/status": (200, {"available": True, "provider": "AIAD"}),
        f"{O}/api/orchestrator/ideas?mode=live&limit=1&events=none": (200, {"mode": "LIVE", "items": [{"idea_id": "abc123"}]}),
        f"{O}/api/orchestrator/desk/ai/explain?idea_id=abc123&mode=live": (200, {"available": True, "text": "x", "provider": "qwen"}),
        f"{L}/api/ps": (200, {"models": [{"name": "qwen3.5:9b-q8_0", "size": 100, "size_vram": 100}]}),
        f"{O}/api/orchestrator/monitor": (200, {"mode": "LIVE", "note": "never DEMO data here", "source": "ZERODHA"}),
        f"{O}/api/orchestrator/inbox?mode=live": (200, {"test": False, "items": []}),
        f"{O}/api/orchestrator/ideas?mode=live&limit=100&events=none": (200, {"mode": "LIVE", "items": []}),
        f"{T}/api/tracker/personal/positions": (200, {"items": [], "source": "KITE"}),
        f"{I}/api/market/indices": (200, {"source": "KITE", "indices": []}),
        f"{T}/api/tracker/personal/prices": (200, {"items": [{"tradingsymbol": "NIFTY26OCT22200PE", "age_seconds": 0.6,
                                                             "delayed": False}]}),
        f"{O}/api/orchestrator/personal/prices": (200, {"items": []}),
        f"{S}/health": (200, {"collector": {"watch": {"subscribed": 1, "cap": 50, "refused": 0}, "ws": {"state": "connected"}}}),
        f"{A}/broker/kite/status": (200, {"tokenValid": True}),
        f"{O}/api/orchestrator/ban-list/state": (200, {"today": "2026-10-09", "check": "PASS",
                                                       "list": {"count": 3, "source": "NSE"}}),
        f"{O}/api/orchestrator/nifty-context": (200, {"available": True, "age_seconds": 4, "stale": False}),
        f"{O}/api/orchestrator/desk/day-policy": (200, {"new_idea_sound": {"valid": True, "mode": "top_ranked",
                                                                           "until_ist": "14:45"}}),
        f"{A}/fno/analytics": (503, {"detail": "No live data"}),
    }
    for name in ("desk-v2.js", "desk-ai.js", "desk-live-prices.js", "desk-watch.js"):
        f[f"{O}/{name}"] = f[f"{W}/{name}"] = (200, "/* js */")
    for path in ("inbox?mode=replay", "ideas?mode=replay&limit=1&events=none", "replay/ideas/report", "demo",
                 "demo/option-chart"):
        f[f"{O}/api/orchestrator/{path}"] = (403, {"detail": "Test mode unavailable: MARKET_SESSION_LIVE"})
    return f


def run(tmp_path, fixtures: dict, *, main=SHA, args=()):
    fx = tmp_path / "fx"; fx.mkdir(exist_ok=True)
    for url, (code, body) in fixtures.items():
        text = body if isinstance(body, str) else json.dumps(body)
        (fx / key(url)).write_text(f"{code}\n{text}", encoding="utf-8", newline="\n")
    stub = tmp_path / "bin"; stub.mkdir(exist_ok=True)
    for name in ("curl", "git"):   # copied: exec bit and LF line endings regardless of how the checkout stores them
        dst = stub / name
        dst.write_text((STUBS / name).read_text(encoding="utf-8").replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        dst.chmod(dst.stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, "DEMO_CHECK_FIXTURES": str(fx), "DEMO_CHECK_STUB_DIR": str(stub),
           "DEMO_CHECK_DEPLOYED": SHA, "DEMO_CHECK_MAIN": main}
    script = tmp_path / "demo-readiness.sh"
    script.write_text(SRC.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    p = subprocess.run(["bash", str(script), "--dry-run", *args], capture_output=True, text=True, env=env, timeout=120)
    requests = (fx / ".requests").read_text().split() if (fx / ".requests").exists() else []
    return p.returncode, p.stdout + p.stderr, requests


def lines(out, level):
    return [l for l in out.splitlines() if l.startswith(level)]


def test_bash_syntax():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True).returncode == 0


def test_script_is_read_only():
    code = "\n".join(l for l in SRC.splitlines() if not l.lstrip().startswith("#"))
    for bad in ("-X ", "--request", "--data", "systemctl", "POST", "place_order", ".env",
                "git push", "git fetch", "git commit", "kite.zerodha", "api.kite.trade"):
        assert bad not in code, bad
    curls = re.findall(r"curl [^\n]*", code)
    assert curls and not any(" -d " in c or " -F " in c or " -T " in c for c in curls)
    assert "marketmind demo-check" in SRC
    assert 'demo-check) exec bash "$SUITE_DIR/scripts/demo-readiness.sh"' in (ROOT / "scripts" / "marketmind.sh").read_text(encoding="utf-8")


def test_in_session_all_pass(tmp_path):
    rc, out, reqs = run(tmp_path, live_day())
    assert rc == 0, out
    assert not lines(out, "FAIL") and not lines(out, "WARN"), out
    assert "PASS  desk serves v2 by default" in out and "desk-watch.js 200 direct and via :3000" in out
    assert "PASS  /api/orchestrator/demo 403 in session" in out and "PASS  Athena /fno/analytics 503 in session" in out
    assert "PASS  NIFTY26OCT22200PE live price age 0.6s" in out
    assert reqs and all(r.startswith("http://127.0.0.1:") for r in reqs)   # loopback GETs only; stub refuses non-GET


def test_old_build_in_session_fails(tmp_path):
    f = live_day()
    f[f"{O}/api/orchestrator/test-mode"] = (200, {"enabled": True, "active": True, "market_session": "ACTIVE"})
    f[f"{O}/api/orchestrator/inbox?mode=replay"] = (200, {"test": True})
    f[f"{A}/fno/analytics"] = (200, {"source": "mock-provider"})
    f[f"{O}/api/orchestrator/monitor"] = (200, {"snapshot": {"price_source": "SIMULATED NIFTY"}})
    del f[f"{T}/api/tracker/personal/prices"], f[f"{O}/desk-ai.js"]
    f[f"{S}/health"] = (200, {"ws": {"state": "connected"}})
    rc, out, _ = run(tmp_path, f, main="b" * 40)
    assert rc == 1
    fails = "\n".join(lines(out, "FAIL"))
    for want in ("!= GitHub main bbbbbbb", "no 'available' field", "inbox?mode=replay HTTP 200 in session",
                 "/fno/analytics HTTP 200 in session", "monitor test/demo markers in session: snapshot.price_source=SIMULATED",
                 "desk-ai.js direct HTTP 404", "prices: tracker HTTP 404", "no live price stream yet"):
        assert want in fails, (want, out)


def test_before_the_open_is_warn_not_fail(tmp_path):
    f = live_day("CLOSED")   # 06:00 run: market not open, TEST mode allowed, model not warmed, no NIFTY context yet
    f[f"{L}/api/ps"] = (200, {"models": []})
    f[f"{O}/api/orchestrator/nifty-context"] = (200, {"available": False, "reason": "NO_CONTEXT_YET"})
    f[f"{T}/api/tracker/personal/prices"] = (200, {"items": [{"tradingsymbol": "X", "age_seconds": 900, "delayed": True}]})
    for path in ("inbox?mode=replay", "demo"):
        f[f"{O}/api/orchestrator/{path}"] = (200, {"test": True})
    rc, out, _ = run(tmp_path, f, args=("--no-ai",))
    assert rc == 0, out
    warns = "\n".join(lines(out, "WARN"))
    assert "no Ollama model loaded" in warns and "NIFTY context not available: NO_CONTEXT_YET" in warns
    assert "X price age=900s delayed=true" in warns
    assert "INFO  /api/orchestrator/demo HTTP 200 (outside the session)" in out
    assert "desk AI explain skipped" in out


def test_ai_unavailable_with_reason_is_warn_and_401_is_fail(tmp_path):
    f = live_day()
    f[f"{O}/api/orchestrator/desk/ai/explain?idea_id=abc123&mode=live"] = (200, {"available": False, "reason": "AIAD offline"})
    f[f"{A}/ai/status"] = (401, {"detail": "unauthorised"})
    f[f"{L}/api/ps"] = (200, {"models": [{"name": "q", "size": 100, "size_vram": 60}]})
    rc, out, _ = run(tmp_path, f)
    assert rc == 1
    assert "WARN  desk AI explain unavailable: AIAD offline" in out
    assert "FAIL  MarketMind server /ai/status HTTP 401 (auth)" in out
    assert "FAIL  Ollama q only 60% GPU" in out


def test_live_shapes_of_9_oct_pass(tmp_path):
    # 9 Oct 2026 (live): /health reports the stream at the top level and the NIFTY card has no 'available' field
    f = live_day()
    f[f"{S}/health"] = (200, {"status": "READY", "ws": {"state": "connected"}, "last_tick_age_s": 0.2,
                              "symbols": {"subscribed": 215, "ticking": 217}})
    f[f"{O}/api/orchestrator/nifty-context"] = (200, {"age_seconds": 15.7, "stale": False, "information_only": True})
    rc, out, _ = run(tmp_path, f)
    assert rc == 0 and not lines(out, "FAIL"), out
    assert "PASS  signal engine live stream: ws connected" in out and "PASS  NIFTY context present (age 15.7s" in out
