"""R-084 / T-244: the signal engine gateway on the Orchestrator (observe vs submit, idempotency, fail-closed refusals).
No Kite, no network: the instrument catalogue and the option premium are injected."""
import asyncio
import copy
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
import yaml
from fastapi import FastAPI

from shared.contracts import risk_rules
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from ideas.ideas.store import IdeaStore
from ideas.signal_router import FAMILY, UNPROVEN_LINE, build_router, engine_settings, root_for

NOW = datetime(2026, 10, 6, 10, 25, 30, tzinfo=IST)          # 5m bar opened 10:20 closed 10:25
CONTRACT = Contract("NIFTY26OCT24600CE", 111, "NIFTY", date(2026, 10, 13), 24600.0, "CE", 75)
PUT = Contract("NIFTY26OCT24500PE", 112, "NIFTY", date(2026, 10, 13), 24500.0, "PE", 75)


class FakeBan:
    def __init__(self, symbols=(), loaded=True):
        self.symbols = set(symbols)
        self.is_loaded = loaded

    def banned_symbols(self, day):
        return frozenset(self.symbols)

    def loaded(self, day):
        return self.is_loaded


class FakeService:
    def __init__(self, ban=(), ban_loaded=True):
        self.ban_list = FakeBan(ban, ban_loaded)

    def params(self):
        return load_params()


def payload(**over):
    body = {"schema_version": 1, "source": "SIGNAL_ENGINE", "mode": "LIVE", "signal_id": "9f3c1a77b2d04e11",
            "family": FAMILY, "family_status": "UNPROVEN", "calibrated": False, "symbol": "NIFTY",
            "underlying_label": "NIFTY 50", "token": 256265, "side": "CE", "session": "2026-10-06",
            "trigger_bar": {"tf": "5m", "ts_open": "2026-10-06T10:20:00+05:30", "o": 24512.4, "h": 24561.0,
                            "l": 24508.8, "c": 24557.3, "v": 1820400, "source": "TICKS"},
            "trigger_close": 24557.3, "invalidation": 24488.1, "pdc": 24471.0,
            "conditions": [{"id": "macro_ema200_15m", "ok": True, "value": 24557.3, "threshold": 24390.2,
                            "label": "5m close 24,557.30 > 15m EMA200 24,390.20"},
                           {"id": "macro_rsi_60m", "ok": True, "value": 57.4, "threshold": 50.0,
                            "label": "1H RSI 57.4 > 50"}],
            "config_hash": "c41d0000c41d0000", "engine_version": "T-240.1", "gateway_mode": "submit",
            "data_quality": {"gap_open": False, "warm": True}}
    body.update(over)
    return body


@pytest.fixture
def cfg_file(tmp_path):
    def make(mode="submit", **gateway):
        data = {"gateway": {"mode": mode, "max_ideas_per_session": 3, "max_signal_age_min": 5, **gateway},
                "rules": {"window": {"start": "09:30", "end": "14:30"}}}
        path = tmp_path / "signal_engine.yaml"
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        return path
    return make


class Harness:
    def __init__(self, tmp_path, cfg_path, *, ban=(), premium=(120.0, None), contracts=None, clock=NOW, loopback=True,
                 rate=60, ban_loaded=True, submit_allowed=lambda family: (True, "test: certified + approved"),
                 hold=None, premium_error=None, paper_only=lambda family: False):
        self.live = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
        self.live.initialize()
        self.premium_calls = 0
        self.entry_quotes, self.quote_error = [], None
        contracts = contracts if contracts is not None else {"NIFTY": [CONTRACT, PUT]}

        async def catalogue():
            return {}, contracts

        async def premium_fn(contract, at):
            self.premium_calls += 1
            if premium_error is not None:
                raise premium_error
            if hold is not None and contract is CONTRACT:   # T-3076: a slow history read on the call side only
                hold["reading"].set()
                await hold["release"].wait()
            if premium is None:
                return None
            price, when = premium
            return price, (when or at - timedelta(seconds=40))

        self.app = FastAPI()
        self.service = FakeService(ban, ban_loaded)
        self.app.include_router(build_router(None, self.service, self.live, now=lambda: clock, catalogue=catalogue,
                                             premium=premium_fn, entry_quote=self.quoted_entry, settings_path=cfg_path,
                                             engine_url="http://engine.invalid", loopback_only=loopback,
                                             rate_per_minute=rate, submit_allowed=submit_allowed,
                                             paper_only=paper_only))   # 19 Nov 2026: the shipped list makes 44 EMA paper only; None = it
        self.host = "127.0.0.1"

    async def quoted_entry(self, contract):
        if self.quote_error is not None:
            raise self.quote_error
        self.entry_quotes.append(contract["tradingsymbol"])

    def call(self, method, url, **kw):
        async def run():
            transport = httpx.ASGITransport(app=self.app, client=(self.host, 50000))
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as c:
                return await c.request(method, url, **kw)
        return asyncio.run(run())

    def post(self, body, **kw):
        return self.call("POST", "/api/ideas/signals", json=body, **kw)

    def inbox(self):
        return self.live.inbox.items(limit=50)

    def approvable(self):
        """The rows a person could approve: D-013 (owner 12 Nov 2026) a 44 EMA paper idea raises a labelled PAPER TRIAL
        alert, information only (ALERT_ONLY), so it is in the inbox but never here."""
        return [r for r in self.inbox() if r["status"] != "ALERT_ONLY"]

    def paper_alerts(self):
        from ideas.ideas import paper_trials
        return [r for r in self.inbox() if r["status"] == "ALERT_ONLY" and paper_trials.LABEL in r["title"]]


@pytest.fixture
def no_gate_block(monkeypatch):
    monkeypatch.setattr(risk_rules, "load_config", lambda path=None: ({}, None))


def test_submit_creates_unproven_idea_in_the_inbox_and_is_idempotent(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"))
    reply = h.post(payload())
    body = reply.json()
    assert reply.status_code == 200 and body["status"] == "accepted", body
    items = h.inbox()
    assert len(items) == 1 and items[0]["status"] == "PENDING_APPROVAL"
    msg = items[0]["message"]
    assert "macro_ema200" not in msg and "5m close 24,557.30 > 15m EMA200 24,390.20" in msg and "UNPROVEN" in msg
    stored = h.live.ideas(limit=10)[0]
    assert stored["family"] == FAMILY and stored["kind"] == "OPTION" and stored["side"] == "BUY"
    assert stored["underlying_invalidation"] == 24488.1 and stored["contract"]["tradingsymbol"] == CONTRACT.tradingsymbol
    assert stored["reasons"][0] == UNPROVEN_LINE
    first = stored["events"][0]["detail"]
    assert [c["id"] for c in first["engine_signal"]["conditions"]] == ["macro_ema200_15m", "macro_rsi_60m"]
    again = h.post(payload()).json()
    assert again["status"] == "duplicate" and again["idea_id"] == body["idea_id"]
    assert len(h.inbox()) == 1


def test_observe_records_only_and_reports_what_would_happen(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"))
    body = h.post(payload()).json()
    # T-3021: nothing approvable; the accepted signal is a paper idea with a labelled alert (D-013, test_t3021_ema44_paper)
    assert body["status"] == "observed" and body["idea_id"] and body["would_be"]["status"] == "accepted"
    assert h.approvable() == [] and len(h.paper_alerts()) == 1
    assert [i["notify"] for i in h.live.ideas(limit=10)] == [False]
    listing = h.call("GET", "/api/ideas/signals").json()
    assert listing["mode"] == "observe" and listing["counts"]["observed"] == 1
    row = listing["signals"][0]
    assert row["status"] == "observed" and row["family_status"] == "UNPROVEN" and row["calibrated"] is False
    assert [c["id"] for c in row["conditions"]] == ["macro_ema200_15m", "macro_rsi_60m"]
    assert h.post(payload()).json()["status"] == "duplicate"


def test_either_side_saying_observe_wins(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"))
    assert h.post(payload(gateway_mode="observe")).json()["status"] == "observed"
    h2 = Harness(tmp_path / "b", cfg_file("observe"))
    assert h2.post(payload(gateway_mode="submit")).json()["status"] == "observed"
    assert h.approvable() == [] and h2.approvable() == []


def test_unreadable_config_fails_closed_to_observe(tmp_path, no_gate_block):
    h = Harness(tmp_path, tmp_path / "missing.yaml")
    assert h.post(payload()).json()["status"] == "observed"
    assert engine_settings(tmp_path / "missing.yaml")["error"]


@pytest.mark.parametrize("over,code", [
    ({"mode": "REPLAY"}, 422), ({"schema_version": 2}, 422), ({"source": "SERVER"}, 422), ({"side": "XX"}, 422),
    ({"family": "BREAKOUT"}, 422), ({"trigger_close": float("nan")}, 422), ({"conditions": []}, 422),
    ({"signal_id": "ZZZ"}, 422)])
def test_invalid_or_replay_payloads_are_refused(tmp_path, cfg_file, over, code):
    h = Harness(tmp_path, cfg_file("submit"))
    body = payload(**over)
    reply = h.call("POST", "/api/ideas/signals", content=json.dumps(body, allow_nan=True),
                   headers={"content-type": "application/json"})
    assert reply.status_code == code and reply.json()["status"] == "refused"
    assert h.inbox() == [] and h.live.ideas(limit=10) == []


def test_non_loopback_and_browser_requests_are_refused(tmp_path, cfg_file):
    h = Harness(tmp_path, cfg_file("submit"))
    assert h.post(payload(), headers={"Origin": "http://evil.example"}).status_code == 403
    assert h.post(payload(), headers={"Sec-Fetch-Site": "same-origin"}).status_code == 403
    h.host = "192.168.1.9"
    assert h.post(payload()).status_code == 403
    assert h.call("GET", "/api/ideas/signals").status_code == 200      # reading stays open like other GETs
    assert h.inbox() == []


def test_rate_limit(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("observe"), rate=2)
    codes = [h.post(payload(signal_id=f"{i:016x}")).status_code for i in range(1, 4)]
    assert codes == [200, 200, 429]


@pytest.mark.parametrize("kwargs,payload_over,reason", [
    ({"ban": ["RELIANCE"]}, {"symbol": "RELIANCE", "underlying_label": None}, "BAN_LIST"),
    ({"contracts": {}}, {}, "NO_CONTRACT"),
    ({"premium": None}, {}, "NO_PREMIUM"),
    ({"clock": NOW + timedelta(minutes=9)}, {}, "STALE"),
    ({"clock": datetime(2026, 10, 6, 15, 0, tzinfo=IST)}, {"trigger_bar": {
        "tf": "5m", "ts_open": "2026-10-06T14:50:00+05:30", "o": 1, "h": 2, "l": 1, "c": 2, "v": 1}}, "WINDOW"),
    ({"premium": (120.0, NOW - timedelta(minutes=30))}, {}, "STALE_PREMIUM"),
])
def test_blocked_signals_never_reach_the_inbox(tmp_path, cfg_file, no_gate_block, kwargs, payload_over, reason):
    contracts = kwargs.pop("contracts", None)
    if payload_over.get("symbol") == "RELIANCE":
        contracts = {"RELIANCE": [Contract("RELIANCE26OCT1300CE", 5, "RELIANCE", date(2026, 10, 27), 1300.0, "CE", 500)]}
    h = Harness(tmp_path, cfg_file("submit"), contracts=contracts, **kwargs)
    body = h.post(payload(**payload_over)).json()
    assert body["status"] == "blocked" and body["reason"].startswith(reason), body
    assert h.inbox() == [] and h.live.ideas(limit=10) == []
    row = h.call("GET", "/api/ideas/signals").json()["signals"][0]
    assert row["status"] == "blocked" and row["reason"].startswith(reason)


RELIANCE_CE = {"RELIANCE": [Contract("RELIANCE26OCT1300CE", 5, "RELIANCE", date(2026, 10, 27), 1300.0, "CE", 500)]}


def test_unloaded_ban_list_blocks_a_stock_option_signal_and_retries_once_loaded(tmp_path, cfg_file, no_gate_block):
    """Fail closed: today's ban list never loaded means the ban status is UNKNOWN, never "not banned" (the old code
    accepted this RELIANCE signal into the inbox). Same wording as the approval gate; re-evaluated once loaded."""
    h = Harness(tmp_path, cfg_file("submit"), contracts=RELIANCE_CE, ban_loaded=False)
    stock = payload(symbol="RELIANCE", underlying_label=None)
    body = h.post(stock).json()
    assert body["status"] == "blocked", body
    assert body["reason"] == ("BAN_LIST_UNKNOWN: F&O ban list for 2026-10-06 not loaded — ban status unknown "
                              "(RELIANCE stock option)")
    assert h.inbox() == [] and h.live.ideas(limit=10) == []
    h.service.ban_list.is_loaded = True             # the list arrives (Retry NSE fetch / manual load)
    again = h.post(stock).json()   # re-evaluated (transient block), now past the ban check to the contract lookup
    assert again["reason"].startswith("NO_CONTRACT"), again   # the fixture's 1300 strike does not fit 24,557


def test_unloaded_ban_list_never_blocks_an_index_signal(tmp_path, cfg_file, no_gate_block):
    """Index derivatives have no market wide position limit (SEBI master circular ch. 5, 1.3.2.1 / 2.3.2.1)."""
    h = Harness(tmp_path, cfg_file("submit"), ban_loaded=False)
    assert h.post(payload()).json()["status"] == "accepted"


def test_unloaded_ban_list_never_blocks_any_configured_index(tmp_path, cfg_file, no_gate_block):
    """The exemption is ban_gate's index list (risk.yaml ban_exempt_underlyings + defaults), not only NIFTY/BANKNIFTY:
    FINNIFTY has no MWPL either (SEBI master circular ch. 5). The old code blocked it as BAN_LIST_UNKNOWN."""
    h = Harness(tmp_path, cfg_file("submit"), ban_loaded=False)
    body = h.post(payload(symbol="FINNIFTY", underlying_label=None)).json()
    assert not body.get("reason", "").startswith("BAN_LIST"), body
    assert body["reason"].startswith("NO_CONTRACT"), body          # past the ban check (no FINNIFTY contract fixture)


def test_unreadable_ban_store_is_unknown_not_clear(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"), contracts=RELIANCE_CE)

    def broken(day):
        raise OSError("database is locked")
    h.service.ban_list.loaded = broken
    body = h.post(payload(symbol="RELIANCE", underlying_label=None)).json()
    assert body["status"] == "blocked" and body["reason"].startswith("BAN_LIST_UNKNOWN"), body


def test_budget_blocks_the_fourth_idea(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit", max_ideas_per_session=1))
    assert h.post(payload()).json()["status"] == "accepted"
    other = payload(signal_id="aaaaaaaaaaaaaaaa", side="PE", invalidation=24620.0)   # PE: invalidation above the close (Q-005)
    body = h.post(other).json()
    assert body["status"] == "blocked" and body["reason"].startswith("BUDGET")


def test_real_risk_gate_measures_reward_risk_on_t2_not_the_one_r_first_target(tmp_path, cfg_file):
    """Design D10 / T-349: targets_r[0] = 1.0 no longer fails the 1.5 gate on its own (entry.rr_basis = t2, advisor
    6 Oct 2026); the engine does not widen targets. T-362 / D-006: the rupee-risk check that used to block this
    card is no longer a gate, so the real gate accepts it (approval still faces the live-quote checks)."""
    h = Harness(tmp_path, cfg_file("submit"))
    body = h.post(payload()).json()
    assert body["status"] == "accepted", body
    assert len(h.inbox()) == 1


def test_forwarding_stays_off_and_no_order_api_in_module():
    import ideas.signal_router as mod
    source = open(mod.__file__, encoding="utf-8").read()
    for word in ("place_order", "modify_order", "cancel_order", "forwarding_enabled", "import collector",
                 "from collector import"):
        assert word not in source, word


def test_root_mapping():
    assert root_for("NIFTY_BANK", None) == "BANKNIFTY" and root_for("NIFTY 50", None) == "NIFTY"
    assert root_for("reliance", None) == "RELIANCE" and root_for("NIFTY", "NIFTY 50") == "NIFTY"


def test_engine_proxy_reports_unreachable(tmp_path, cfg_file):
    h = Harness(tmp_path, cfg_file("observe"))
    body = h.call("GET", "/api/ideas/signal-engine").json()
    assert body["health"] == {"status": "DISABLED", "reason": "ENGINE_UNREACHABLE"}
    assert body["signals"]["family_status"] == "UNPROVEN" and body["signals"]["signals"] == []


def test_app_registers_the_router_and_service_name(tmp_path):
    from fastapi.testclient import TestClient
    from ideas.api import create_app
    from ideas.operations import SERVICES
    from ideas.tests.test_runtime import make_settings
    assert "SIGNAL_ENGINE" in SERVICES
    with TestClient(create_app(make_settings(tmp_path / "orchestrator.sqlite3", insight=False))) as client:
        listing = client.get("/api/ideas/signals").json()
        assert listing["signals"] == [] and listing["family_status"] == "UNPROVEN"
        refused = client.post("/api/ideas/signals", json={"schema_version": 1})
        assert refused.status_code in (403, 422)        # TestClient's host is not loopback: refused either way
        assert client.get("/api/ideas/inbox").json()["items"] == []


@pytest.mark.parametrize("family", ["S01_ORB", "S02_TREND_PULLBACK", "S03_VOL_COMPRESSION"])
def test_research_family_is_observed_never_an_inbox_item_even_in_submit(tmp_path, cfg_file, no_gate_block, family):
    h = Harness(tmp_path, cfg_file("submit"))
    body = h.post(payload(family=family, family_status="RESEARCH", gateway_mode="submit")).json()
    assert body["status"] == "observed" and body["idea_id"] is None and "research" in body["reason"]
    assert h.inbox() == []


def test_t1110_the_live_signals_container_with_the_service_token_is_accepted(tmp_path, cfg_file):
    # live 22 Oct: under Docker the engine posts from the live-signals container (never loopback) and every signal was
    # refused (engine_signals 0 rows). The machine's service token (T-1190) identifies it; everything else stays refused.
    from shared.observability.service_token import HEADER, read_token
    h = Harness(tmp_path, cfg_file("submit"))
    h.host = "172.18.0.7"                                       # the live-signals container on the backend network
    token = read_token()
    assert token, "the test session provides a service token (core/conftest.py)"
    assert h.post(payload(), headers={HEADER: token}).status_code != 403
    assert h.post(payload(), headers={HEADER: "wrong"}).status_code == 403
    assert h.post(payload()).status_code == 403
    assert h.post(payload(), headers={HEADER: token, "Origin": "http://evil.example"}).status_code == 403   # a browser never


# --- T-1776: submit needs a certified, owner-approved family; an override to submit alone is refused -----------------
def test_submit_with_an_uncertified_family_is_observed_and_logged(tmp_path, cfg_file, no_gate_block, caplog):
    h = Harness(tmp_path, cfg_file("submit"), submit_allowed=lambda family: (False, f"{family} has no CERTIFIED backtest verdict"))
    with caplog.at_level("WARNING"):
        body = h.post(payload()).json()
    # T-3021: refused as a submit: nothing approvable; the accepted signal stays a paper idea (labelled alert, D-013)
    assert body["status"] == "observed" and body["idea_id"], body
    assert h.approvable() == [] and len(h.paper_alerts()) == 1
    assert body["reason"].startswith("SUBMIT_REFUSED: ") and "no CERTIFIED" in body["reason"]
    assert body["would_be"]["status"] == "accepted"
    assert any("signal_submit_refused" in r.getMessage() for r in caplog.records)


def test_machine_override_to_submit_alone_is_refused_by_the_real_check(tmp_path, cfg_file, no_gate_block, monkeypatch):
    # the default check reads the backtest summary; an uncertified (here: no cache) family never reaches the inbox
    from ideas import backtest_summary
    monkeypatch.setattr(backtest_summary, "build_summary", lambda: {"state": "UNAVAILABLE", "reason": "no backtest cache"})
    h = Harness(tmp_path, cfg_file("submit"), submit_allowed=None)
    body = h.post(payload()).json()
    assert body["status"] == "observed" and "SUBMIT_REFUSED" in body["reason"] and h.approvable() == []


@pytest.mark.parametrize("rows,state,ok,why", [
    ([], "OK", False, "no CERTIFIED"),
    ([{"family": FAMILY, "certification": "CERTIFIED", "approval": "CERTIFIED_NOT_APPROVED"}], "OK", False, "without an owner approval"),
    ([{"family": FAMILY, "certification": "CERTIFIED", "approval": "APPROVED"}], "OLDER_VERSION", False, "OLDER_VERSION"),
    ([{"family": "OTHER", "certification": "CERTIFIED", "approval": "APPROVED"}], "OK", False, "no CERTIFIED"),
    ([{"family": FAMILY, "certification": "CERTIFIED", "approval": "APPROVED"}], "OK", True, "owner-approved"),
])
def test_family_submit_allowed_needs_current_certified_and_approved(rows, state, ok, why):
    from ideas.backtest_summary import family_submit_allowed
    got, reason = family_submit_allowed(FAMILY, lambda: {"state": state, "families": rows})
    assert got is ok and why in reason


def test_family_submit_allowed_fails_closed_on_a_read_error():
    from ideas.backtest_summary import family_submit_allowed
    def boom():
        raise OSError("disk")
    assert family_submit_allowed(FAMILY, boom) == (False, "backtest summary unreadable (OSError)")


PUT_SIGNAL = {"signal_id": "aa3c1a77b2d04e22", "side": "PE", "invalidation": 24600.0}


def run_with_first_held(h, hold):
    """The first signal sits in a slow premium read while a second one is posted -> (first, second)."""
    async def run():
        transport = httpx.ASGITransport(app=h.app, client=(h.host, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as c:
            first = asyncio.create_task(c.post("/api/ideas/signals", json=payload()))
            await asyncio.wait_for(hold["reading"].wait(), 5)
            second = await asyncio.wait_for(c.post("/api/ideas/signals", json=payload(**PUT_SIGNAL)), 5)
            hold["release"].set()
            return (await first).json(), second.json()
    return asyncio.run(run())


def test_t3076_a_slow_premium_read_does_not_hold_the_next_signal(tmp_path, cfg_file, no_gate_block):
    hold = {"reading": asyncio.Event(), "release": asyncio.Event()}
    h = Harness(tmp_path, cfg_file("submit"), hold=hold)
    first, second = run_with_first_held(h, hold)
    assert second["status"] == "accepted", second
    assert first["status"] == "accepted", first


def test_t3076_the_budget_stays_exact_when_prices_are_read_outside_the_lock(tmp_path, cfg_file, no_gate_block):
    hold = {"reading": asyncio.Event(), "release": asyncio.Event()}
    h = Harness(tmp_path, cfg_file("submit", max_ideas_per_session=1), hold=hold)
    first, second = run_with_first_held(h, hold)
    assert second["status"] == "accepted", second
    assert first["status"] == "blocked" and first["reason"].startswith("BUDGET"), first   # it passed the first look


def test_t3076_a_duplicate_or_blocked_signal_reads_no_price(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"))
    assert h.post(payload()).json()["status"] == "accepted" and h.premium_calls == 1
    assert h.post(payload()).json()["status"] == "duplicate" and h.premium_calls == 1
    assert h.post(payload(**PUT_SIGNAL, data_quality={"gap_open": True, "warm": False})).json()["status"] == "blocked"
    assert h.premium_calls == 1


def test_t3076_a_failed_premium_read_is_still_a_retryable_block(tmp_path, cfg_file, no_gate_block):
    h = Harness(tmp_path, cfg_file("submit"), premium_error=RuntimeError("history down"))
    body = h.post(payload()).json()
    assert body["status"] == "blocked" and body["reason"] == "EVALUATION_ERROR: RuntimeError: history down", body
    assert h.inbox() == []
    assert h.post(payload()).json()["reason"] == "EVALUATION_ERROR: RuntimeError: history down"   # re-evaluated
    assert h.premium_calls == 2


def test_t3251_a_data_gap_block_says_which_read_had_no_data(tmp_path, cfg_file, no_gate_block):
    """T-3251: a replay's premium read with nothing recorded raised ports.DataGap; the block said only 'DataGap'."""
    from ideas.ideas.ports import DataGap
    h = Harness(tmp_path, cfg_file("submit"),
                premium_error=DataGap("no recorded 1-minute bars for SBIN26NOV990PE on 2026-11-06"))
    body = h.post(payload()).json()
    assert body["status"] == "blocked", body
    assert body["reason"] == ("EVALUATION_ERROR: DataGap: DATA_GAP: no recorded 1-minute bars for SBIN26NOV990PE "
                              "on 2026-11-06"), body
    assert h.post(payload()).json()["status"] == "blocked" and h.premium_calls == 2   # still a retryable block


def test_t3251_the_error_detail_is_one_short_line():
    from ideas.signal_router import evaluation_error
    assert evaluation_error(ValueError()) == "EVALUATION_ERROR: ValueError"
    long = evaluation_error(RuntimeError("line one\nline two " + "x" * 500))
    assert "\n" not in long and long.startswith("EVALUATION_ERROR: RuntimeError: line one line two ")
    assert len(long) == len("EVALUATION_ERROR: RuntimeError: ") + 200
