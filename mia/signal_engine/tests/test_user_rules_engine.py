"""T-643: the user-rules feature beside the real Engine.

* OFF (the committed default): attach installs nothing (bar_hook stays None) and the engine's outputs on a fixture
  session are byte-identical to an engine that never heard of the feature; the endpoint says {"enabled": false}.
* ON: the engine's own outputs are STILL byte-identical, and the only new data are SHADOW rows in user_rule_shadow;
  nothing reaches the gateway (inbox) or the signals table.
"""
import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("polars")
pytest.importorskip("duckdb")
pytest.importorskip("numba")

import yaml  # noqa: E402

from signal_engine import config as C, service  # noqa: E402
from signal_engine.tests.fake_ticker import FakeTicker  # noqa: E402
from signal_engine.tests.ur_fixtures import DAY, committed_raw, history_1m, minutes, t  # noqa: E402
from signal_engine.user_rules import attach, build, register_routes  # noqa: E402
from signal_engine.user_rules.store import TABLE  # noqa: E402

CAL = {"year": 2026, "sources": ["x"], "holidays": ["2026-10-02"], "special_sessions_pending_times": []}


class FakeGateway:
    def __init__(self):
        self.sent = []
        self.stats = {"delivered": 0}

    async def deliver(self, sig):
        self.sent.append(sig)
        return {"delivery": "OBSERVED", "response": {}, "attempts": 1}

    async def aclose(self):
        return None


def write_history(path, symbol="AAA", token=11):
    candles = []
    for b in history_1m(sym=symbol):
        candles.append([b.ts_open.isoformat(), b.o, b.h, b.l, b.c, 1000])
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "kind": "STOCK", "instrument_token": token,
                                                      "candles": candles}), encoding="utf-8")


def rule_file(tmp_path, enabled: bool) -> Path:
    raw = committed_raw()
    raw["user_rules"]["enabled"] = enabled
    for r in raw["rules"]:
        r["instrument"], r["session_segment"] = "AAA", "CM_CAS"
    p = tmp_path / "user_rules.yaml"
    p.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return p


def today_minutes():
    """09:15-12:59: a steady rise, a big green 09:45-10:00 candle, then a rise that reaches the 1-ATR target."""
    start = history_1m(sym="AAA")[-1].c
    closes, px = [], start
    for i in range(225):
        hm = t(DAY, 9, 15) + timedelta(minutes=i)
        if t(DAY, 9, 45) <= hm < t(DAY, 10, 0):
            px += 0.25                                   # a 3.75-point green 15m candle (15m ATR about 0.2)
        elif hm >= t(DAY, 10, 30):
            px += 0.03
        else:
            px += 0.005
        closes.append(round(px, 4))
    return minutes(DAY, t(DAY, 9, 15), closes, sym="AAA", first_open=start)


def run_session(tmp_path, feature: str):
    """feature: 'never' (old code path), 'off' (attach with the switch off), 'on'."""
    root = tmp_path / feature
    hist = root / "hist"
    write_history(hist)
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(root / "data")
    cfg = C.parse_config(raw)
    clock = [t(DAY, 9, 14)]
    gw = FakeGateway()
    eng = service.Engine(cfg, mia_root=root, port=FakeTicker(), credentials=lambda: ("k", "t"),
                         now=lambda: clock[0], gateway=gw, history_dir=hist, calendar=CAL, auto_backfill=False,
                         collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01,
                                           "in_session": lambda e: True})

    async def go():
        await eng.start()
        assert not eng.disabled, eng.universe_error
        feat = None
        if feature != "never":
            feat = build(eng, path=rule_file(root, feature == "on"), override_path=root / "no-override.yaml",
                         sync_writes=True)
        await eng.start_session(DAY)
        rt = eng.runtimes["AAA"]
        for b in today_minutes():
            clock[0] = b.ts_open + timedelta(minutes=1, seconds=1)
            eng._release_1m(rt, b)
            await asyncio.sleep(0)
            if feat is not None and feat.enabled and feat.runtime.seeding:
                for _ in range(500):
                    await asyncio.sleep(0.01)
                    if not feat.runtime.seeding:
                        break
        await asyncio.sleep(0.05)
        clock[0] = t(DAY, 15, 20)
        if feat is not None and feat.enabled:
            feat.runtime.finalize_due()
        out = {
            "transitions": [{k: v for k, v in r.items() if k not in ("id", "created_at")}
                            for r in eng.state_store.transitions(DAY.isoformat())],
            "signals": [{k: v for k, v in r.items() if k != "created_at"} for r in eng.state_store.signals(DAY.isoformat())],
            "gateway": [repr(s) for s in gw.sent],
            "state": {k: {kk: vv for kk, vv in v.items()} for k, v in eng.state_view()["symbols"].items()},
        }
        tables = [r[0] for r in eng.state_store._conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        shadow = feat.runtime.store.rows(DAY.isoformat()) if feat is not None and feat.enabled else []
        await eng.shutdown()
        return json.dumps(out, sort_keys=True, default=str), tables, shadow, feat, eng

    return asyncio.run(go())


def test_off_installs_nothing_and_engine_output_is_byte_identical(tmp_path):
    never, tables_never, _, _, _ = run_session(tmp_path, "never")
    off, tables_off, shadow, feat, eng = run_session(tmp_path, "off")
    assert feat.enabled is False and feat.payload(None) == {"enabled": False}
    assert eng.bar_hook is None and service.Engine.bar_hook is None
    assert off == never
    assert TABLE not in tables_off and tables_off == tables_never and shadow == []


def test_on_writes_only_shadow_rows_and_engine_output_is_still_identical(tmp_path):
    never, _, _, _, _ = run_session(tmp_path, "never")
    on, tables_on, shadow, feat, eng = run_session(tmp_path, "on")
    assert feat.enabled is True and eng.bar_hook is not None
    assert on == never                                     # state machine, signals table, gateway: untouched
    assert feat.runtime.stats["errors"] == 0, feat.runtime.last_error
    assert TABLE in tables_on
    ids = {r["rule_id"] for r in shadow}
    assert ids == {"v1_big_green_rising_ema44_15m", "v2_v1_above_opening_range_high", "v3_v1_wide_exits"}, \
        feat.runtime.diagnostics()
    for r in shadow:
        assert r["mode"] == "SHADOW" and r["owner"] == "user" and r["advisory"] is True and r["data_label"] == "LIVE"
        assert "SHADOW" in r["label"] and "advisory" in r["label"] and "not a trade instruction" in r["label"]
        assert r["bar_close"] == t(DAY, 10, 0).isoformat() and r["late"] is False
        assert r["outcome"]["entry_at"] == t(DAY, 10, 0).isoformat()
        assert r["values"]["ema44"] is not None and r["values"]["atr14"] is not None and r["values"]["body_atr"] >= 1.5
        assert r["status"] == "CLOSED"
    v1 = next(r for r in shadow if r["rule_id"] == "v1_big_green_rising_ema44_15m")
    assert v1["outcome"]["results"][0]["reason"] == "target"
    assert next(r for r in shadow if r["rule_id"] == "v2_v1_above_opening_range_high")["values"]["orh"] is not None


def test_endpoint_off_and_on(tmp_path):
    from fastapi import FastAPI

    async def call(feat, url):
        app = FastAPI()
        register_routes(app, feat)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return (await c.get(url)).json()

    off = build(None, path=rule_file(tmp_path, False), override_path=tmp_path / "none.yaml")
    assert asyncio.run(call(off, "/user-rules/shadow")) == {"enabled": False}
    assert asyncio.run(call(off, "/api/signal-engine/user-rules/shadow?date=2026-10-06")) == {"enabled": False}
    bad = tmp_path / "bad.yaml"
    bad.write_text("schema_version: 1\nuser_rules: {enabled: true}\nrules: 3\n", encoding="utf-8")
    refused = build(None, path=bad, override_path=tmp_path / "none.yaml")
    body = asyncio.run(call(refused, "/user-rules/shadow"))
    assert body["enabled"] is False and "rules must be a list" in body["error"]
    _, _, shadow, feat, _ = run_session(tmp_path, "on")
    feat.runtime.store = type(feat.runtime.store)(feat.runtime.store.path)        # reopen after shutdown
    body = asyncio.run(call(feat, "/user-rules/shadow?date=2026-10-06"))
    assert body["enabled"] is True and body["mode"] == "SHADOW" and body["count"] == len(shadow) == 3
    assert body["switch"]["key"] == "user_rules.enabled" and len(body["rules"]) == 3
    assert asyncio.run(call(feat, "/user-rules/shadow?date=bad"))["error"] == "INVALID_DATE"


def test_attach_never_breaks_the_service(tmp_path, monkeypatch):
    from fastapi import FastAPI
    import signal_engine.user_rules as ur
    monkeypatch.setattr(ur, "build", lambda engine: (_ for _ in ()).throw(RuntimeError("boom")))

    class E:
        bar_hook = None
    e = E()
    feat = attach(e, FastAPI())
    assert feat.enabled is False and feat.error.startswith("ATTACH_FAILED") and e.bar_hook is None


def test_user_rules_package_has_no_path_to_alerts_inbox_or_orders():
    import io
    import tokenize
    pkg = Path(__file__).resolve().parents[1] / "user_rules"
    parts = []
    for p in sorted(pkg.glob("*.py")):                   # code tokens only: docstrings and comments may name them
        toks = tokenize.generate_tokens(io.StringIO(p.read_text(encoding="utf-8")).readline)
        parts.append(" ".join(tok.string for tok in toks if tok.type not in (tokenize.STRING, tokenize.COMMENT)))
    code = "\n".join(parts)
    assert "ShadowStore" in code and len(parts) >= 6
    for forbidden in (r"\bgateway\b", r"\bdeliver\b", r"save_signal", r"\bhttpx\b", r"\brequests\b", r"\burllib\b",
                      r"\borchestrator\s*\.(?!\s*ideas\s*\.\s*series\b)", r"place_order", r"modify_order",
                      r"cancel_order", r"notifier", r"telegram", r"\binbox\b", r"\balerts?\b"):
        assert not re.search(forbidden, code, flags=re.I), forbidden
