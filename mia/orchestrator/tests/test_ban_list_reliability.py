"""T-216: the F&O ban list must load reliably. NSE's static file answers this machine only intermittently, so the
fetch is gentle (one request per attempt, no handshake, spaced attempts), the trade date comes from the CSV header,
a timer retries, and a manual path on the Batch page posts to the guarded Orchestrator route. No network."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from market_events import ban_retry, cli, sources as src
from orchestrator import api, batch_health
from orchestrator.ban_list import BanListStore, normalise_symbols
from orchestrator.tests.test_batch_health import _snapshot
from orchestrator.tests.test_market_events import FETCHED, config
from orchestrator.tests.test_runtime import make_settings

CSV = "Securities in Ban For Trade Date 06-OCT-2026:\n1,AMBUJACEM\n2,BANDHANBNK\n3,SAIL\n"
BAN_URL = "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"


def http(handler, sleeps):
    return src.PoliteHttp({"user_agent": "test-agent", "min_interval_seconds": 0, "retries": 2}, None, 0,
                          transport=httpx.MockTransport(handler), now=lambda: FETCHED, sleep=sleeps.append)


def ban_config(tmp_path):
    cfg = config(tmp_path)
    cfg["sources"]["nse_fo_ban"].update({"timeout_seconds": 12, "attempts": 3, "retry_gap_seconds": 90})
    return cfg


# ---------------------------------------------------------------- parsing
def test_header_date_and_rows_and_malformed_content():
    day, symbols, events = src.parse_fo_ban(CSV, fetched_at=FETCHED, source_url="u")
    assert day == date(2026, 10, 6) and symbols == ["AMBUJACEM", "BANDHANBNK", "SAIL"]
    assert {e["date"] for e in events} == {"2026-10-06"}
    with pytest.raises(src.SourceUnavailable):
        src.parse_fo_ban("<html>Access Denied</html>", fetched_at=FETCHED, source_url="u")
    with pytest.raises(src.SourceUnavailable, match="row"):  # fail closed: never a silently shortened list
        src.parse_fo_ban("Securities in Ban For Trade Date 06-OCT-2026:\n1,SAIL\nnot a row\n", fetched_at=FETCHED, source_url="u")


# ---------------------------------------------------------------- gentle, patient fetch
def test_timeout_leads_to_next_spaced_attempt_without_handshake():
    calls, sleeps = [], []

    def handler(request):
        calls.append(request)
        if len(calls) < 3:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, text=CSV)

    body, _ = http(handler, sleeps).get_static(BAN_URL, attempts=3, retry_gap_seconds=90, timeout_seconds=12)
    assert body.decode() == CSV
    assert [str(c.url) for c in calls] == [BAN_URL] * 3            # one request per attempt, no home-page handshake
    assert sleeps == [90, 90]                                       # spread over time, not back-to-back
    assert all(c.extensions["timeout"]["read"] == 12 for c in calls)  # its own timeout from config


def test_static_fetch_sends_a_browser_user_agent_not_the_marketmind_tokens():
    """8 Oct 2026, live machine WSL: NSE's archive host never answers a User-Agent carrying "MarketMind-MIA/1.0
    (personal research tool ...)" (HTTP/1.1 ReadTimeout, HTTP/2 stream reset) and answers a browser UA in ~0.1 s.
    The handler mimics that host; the configured identifying UA must not reach the static file."""
    configured = "Mozilla/5.0 (X11; Linux x86_64) MarketMind-MIA/1.0 (personal research tool; low-volume scheduled fetch)"
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        if "MarketMind" in request.headers["user-agent"]:
            raise httpx.ReadTimeout("tarpit", request=request)
        return httpx.Response(200, text=CSV)

    client = src.PoliteHttp({"user_agent": configured, "min_interval_seconds": 0}, None, 0,
                            transport=httpx.MockTransport(handler), now=lambda: FETCHED, sleep=lambda s: None)
    body, _ = client.get_static(BAN_URL, attempts=1, timeout_seconds=10)
    assert body.decode() == CSV and seen == [src.STATIC_USER_AGENT]
    override = src.PoliteHttp({"user_agent": configured, "static_user_agent": "Mozilla/5.0 custom",
                                "min_interval_seconds": 0}, None, 0, transport=httpx.MockTransport(handler),
                               now=lambda: FETCHED, sleep=lambda s: None)
    override.get_static(BAN_URL, attempts=1, timeout_seconds=10)
    assert seen[-1] == "Mozilla/5.0 custom"


def test_all_attempts_fail_is_bounded_and_unavailable(tmp_path):
    calls, sleeps = [], []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("timed out", request=request)

    recorded = []   # T-396: the failed attempt is recorded in the Orchestrator (mocked here, never a real port)
    results = cli.download(ban_config(tmp_path), only=["nse_fo_ban"], http=http(handler, sleeps), now=lambda: FETCHED,
                           push_transport=httpx.MockTransport(lambda r: recorded.append(r) or httpx.Response(200, json={})))
    assert results["nse_fo_ban"]["status"] == "UNAVAILABLE" and "ReadTimeout" in results["nse_fo_ban"]["error"]
    assert [r.url.path for r in recorded] == ["/api/orchestrator/ban-list/attempts"]
    assert len(calls) == 3 and sleeps == [90, 90]                   # no storm of 6 requests in 2 minutes


# ---------------------------------------------------------------- pushed once with the header date
def test_success_pushes_once_with_header_date(tmp_path):
    pushed = []

    def orchestrator(request):
        if request.url.path.endswith("/attempts"):   # T-396: the attempt record is tested in test_ban_list_t396.py
            return httpx.Response(200, json={"recorded": {}})
        pushed.append(json.loads(request.content))
        return httpx.Response(200, json={"set": 3})

    results = cli.download(ban_config(tmp_path), only=["nse_fo_ban"],
                           http=http(lambda r: httpx.Response(200, text=CSV), []), now=lambda: FETCHED,
                           push_transport=httpx.MockTransport(orchestrator))
    assert results["nse_fo_ban"]["status"] == "OK" and results["nse_fo_ban"]["trade_date"] == "2026-10-06"
    assert pushed == [{"symbols": ["AMBUJACEM", "BANDHANBNK", "SAIL"], "as_of": "2026-10-06", "source": "NSE"}]


def test_empty_ban_list_is_a_loaded_list(tmp_path):
    pushed = []
    body = "Securities in Ban For Trade Date 06-OCT-2026:\n"

    def orchestrator(request):
        if request.url.path.endswith("/attempts"):
            return httpx.Response(200, json={"recorded": {}})
        pushed.append(json.loads(request.content))
        return httpx.Response(200, json={"set": 0})

    results = cli.download(ban_config(tmp_path), only=["nse_fo_ban"],
                           http=http(lambda r: httpx.Response(200, text=body), []), now=lambda: FETCHED,
                           push_transport=httpx.MockTransport(orchestrator))
    assert results["nse_fo_ban"]["status"] == "OK" and pushed == [{"symbols": [], "as_of": "2026-10-06", "source": "NSE"}]
    store = BanListStore(tmp_path / "ban.sqlite3")
    store.initialize()
    store.set_ban_list(pushed[0]["symbols"], as_of=date.fromisoformat(pushed[0]["as_of"]), source="NSE")
    assert store.loaded(date(2026, 10, 6)) and store.list_loads()[0]["symbols"] == 0


# ---------------------------------------------------------------- timer mode
MON_EVENING = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)   # 17:30 IST Monday
TUE_MORNING = datetime(2026, 10, 6, 2, 35, tzinfo=timezone.utc)   # 08:05 IST Tuesday
SAT_MORNING = datetime(2026, 10, 10, 2, 35, tzinfo=timezone.utc)  # 08:05 IST Saturday
weekday = lambda d: d.weekday() < 5  # noqa: E731


def test_target_date_is_next_trading_day_after_the_evening_cutoff():
    assert ban_retry.target_date(TUE_MORNING, weekday) == date(2026, 10, 6)
    assert ban_retry.target_date(MON_EVENING, weekday) == date(2026, 10, 6)
    friday_evening = datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    assert ban_retry.target_date(friday_evening, weekday) == date(2026, 10, 12)
    assert ban_retry.target_date(SAT_MORNING, weekday) is None


def test_timer_skips_closed_days_and_loaded_lists_but_runs_when_unknown(monkeypatch):
    monkeypatch.delenv("MARKET_EVENTS_BAN_PUSH_URL", raising=False)
    cfg = {"sources": {"nse_fo_ban": {"push_url": "http://127.0.0.1:8001/api/orchestrator/ban-list"}}}
    loaded = lambda body: httpx.MockTransport(lambda r: httpx.Response(200, json=body))  # noqa: E731

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    assert ban_retry.skip_reason(cfg, now=SAT_MORNING, is_trading_day=weekday) == "not a trading day"
    # an empty "no bans" list is in the ledger only
    assert "already loaded" in ban_retry.skip_reason(
        cfg, now=TUE_MORNING, is_trading_day=weekday,
        transport=loaded({"entries": [], "loads": [{"as_of_date": "2026-10-06", "symbols": 0}]}))
    assert ban_retry.skip_reason(cfg, now=MON_EVENING, is_trading_day=weekday,
                                 transport=loaded({"entries": [], "loads": [{"as_of_date": "2026-10-05"}]})) is None
    assert ban_retry.skip_reason(cfg, now=TUE_MORNING, is_trading_day=weekday,
                                 transport=httpx.MockTransport(down)) is None  # cannot ask: fetch rather than miss


def test_timer_mode_exits_zero_when_nse_is_unreachable(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_config", lambda: ban_config(tmp_path))
    monkeypatch.setattr(ban_retry, "skip_reason", lambda cfg: None)
    monkeypatch.setattr(cli, "download", lambda *a, **k: {"nse_fo_ban": {"status": "UNAVAILABLE", "error": "ReadTimeout"}})
    assert cli.main(["download", "--source", "nse_fo_ban", "--scheduled-retry"]) == 0
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    assert cli.main(["download", "--source", "nse_fo_ban"]) == 2           # non-advisory job: failure
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "market_events")
    assert cli.main(["download", "--source", "nse_fo_ban"]) == 0           # T-342: advisory job: warning, exit 0
    monkeypatch.setattr(ban_retry, "skip_reason", lambda cfg: "not a trading day")
    assert cli.main(["download", "--source", "nse_fo_ban", "--scheduled-retry"]) == 0


# ---------------------------------------------------------------- manual path through the guarded route
def test_symbol_validation():
    assert normalise_symbols(["sail", " M&M ", "BAJAJ-AUTO", "SAIL"]) == ["SAIL", "M&M", "BAJAJ-AUTO"]
    assert normalise_symbols([]) == []
    for bad in (["BAD SYMBOL"], ["X;DROP"], ["A" * 33], [""], "SAIL"):
        with pytest.raises(ValueError):
            normalise_symbols(bad)


def test_manual_load_clears_the_incident_and_stays_guarded(monkeypatch, tmp_path: Path):
    db = tmp_path / "o.sqlite3"
    monkeypatch.setattr(api, "load_settings", lambda: make_settings(db, insight=False))
    day = date(2026, 10, 6)
    with TestClient(api.create_app()) as client:
        store = BanListStore(db)
        assert not batch_health.ban_list_loaded(store, day)
        incident = _snapshot(tmp_path, today=day, loaded=batch_health.ban_list_loaded(store, day))
        assert "FO_BAN_LIST_NOT_LOADED" in {a["kind"] for a in incident["alerts"]}

        assert client.post("/api/orchestrator/ban-list", headers={"Origin": "https://evil.example"},
                           json={"symbols": ["SAIL"], "as_of": "2026-10-06", "source": "MANUAL"}).status_code == 403
        for bad in ({"symbols": ["BAD SYMBOL"], "as_of": "2026-10-06"}, {"symbols": ["SAIL"], "as_of": "6 Oct"},
                    {"symbols": ["SAIL"], "as_of": "2026-10-06", "source": "TELEGRAM"}):
            assert client.post("/api/orchestrator/ban-list", json=bad).status_code == 422
        assert not batch_health.ban_list_loaded(store, day)

        ok = client.post("/api/orchestrator/ban-list", json={"symbols": ["sail", "AMBUJACEM"], "as_of": "2026-10-06",
                                                             "source": "MANUAL"})
        assert ok.status_code == 200 and ok.json() == {"set": 2, "as_of": "2026-10-06", "source": "MANUAL"}
        assert batch_health.ban_list_loaded(BanListStore(db), day)
        health = _snapshot(tmp_path, today=day, loaded=batch_health.ban_list_loaded(BanListStore(db), day))
        assert "FO_BAN_LIST_NOT_LOADED" not in {a["kind"] for a in health["alerts"]}

        # "no stocks in ban" is a valid explicit load
        empty_day = date(2026, 10, 7)
        assert client.post("/api/orchestrator/ban-list", json={"symbols": [], "as_of": "2026-10-07", "source": "MANUAL"}).status_code == 200
        assert batch_health.ban_list_loaded(BanListStore(db), empty_day)
        listing = client.get("/api/orchestrator/ban-list").json()
        assert {row["as_of_date"] for row in listing["loads"]} == {"2026-10-06", "2026-10-07"}


# ---------------------------------------------------------------- systemd units
def test_ban_list_units_follow_the_conventions():
    unit_dir = Path(__file__).resolve().parents[2] / "deploy" / "systemd"
    service = (unit_dir / "mia-ban-list.service.in").read_text(encoding="utf-8")
    timer = (unit_dir / "mia-ban-list.timer").read_text(encoding="utf-8")
    assert "Type=oneshot" in service and "User=@USER@" in service and "UMask=0027" in service
    assert "market_events.cli download --source nse_fo_ban --scheduled-retry" in service
    assert "PYTHONPATH=@APP_DIR@" in service and "WorkingDirectory=@APP_DIR@" in service
    for slot in ("08:05", "08:40", "17:30"):
        assert f"OnCalendar=Mon..Fri {slot} Asia/Kolkata" in timer
    assert "Persistent=true" in timer and "RandomizedDelaySec=" in timer
    assert "mia-ban-list.timer" in (unit_dir.parents[1] / "scripts" / "bootstrap-wsl.sh").read_text(encoding="utf-8")
