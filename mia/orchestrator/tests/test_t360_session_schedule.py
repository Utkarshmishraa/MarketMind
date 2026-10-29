"""T-360 (D-003, E-001/F-004, RV-001): one effective-dated exchange session schedule read by every service.

Expected values are written out from the primary sources (NSE/CMTR/74466, NSE/FAOP/74467, NSE/FAOP/71777), never
derived from market_schedule.py itself. A FAKE schedule (changed close times) must move every dependent behaviour.
"""
from __future__ import annotations

import importlib.util
import re
import shutil
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

import market_schedule as ms
from orchestrator.session import MarketSession, MarketSessionEngine

IST = ZoneInfo("Asia/Kolkata")
MIA = Path(__file__).resolve().parents[2]
REAL = MIA / "config" / "session_schedule.yaml"
CALENDAR = MIA / "config" / "market_calendar.json"
# T-1706: the one source-scanning helper of the text guards (comments dropped, ticket ids blanked)
_SCAN_SPEC = importlib.util.spec_from_file_location("source_scan_t360", MIA.parent / "tests/ops/architecture/source_scan.py")
source_scan = importlib.util.module_from_spec(_SCAN_SPEC)
_SCAN_SPEC.loader.exec_module(source_scan)
PRE, CAS = date(2026, 7, 30), date(2026, 10, 6)          # Thu before 3 Aug 2026 / Tue in the closing-auction era


def fake_schedule(tmp_path: Path, *, cas_close="14:50", fo_close="15:55", auction_end="15:30") -> Path:
    """The real file with the CAS-era closes moved (a hypothetical future NSE change)."""
    text = REAL.read_text(encoding="utf-8")
    text = text.replace('continuous: ["09:15", "15:15"]', f'continuous: ["09:15", "{cas_close}"]')
    text = text.replace('continuous: ["09:15", "15:40"]', f'continuous: ["09:15", "{fo_close}"]')
    text = text.replace('auction: ["15:15", "15:35"]', f'auction: ["{cas_close}", "{auction_end}"]')
    text = text.replace('frozen: ["15:15", "15:35"]', f'frozen: ["{cas_close}", "{auction_end}"]')
    text = text.replace('official_close_known_at: "15:35"', f'official_close_known_at: "{auction_end}"')
    folder = tmp_path / "cfg"
    folder.mkdir(exist_ok=True)
    (folder / "session_schedule.yaml").write_text(text, encoding="utf-8")
    shutil.copy(CALENDAR, folder / "market_calendar.json")
    return folder / "session_schedule.yaml"


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


# --- the file and its reader ----------------------------------------------------------------------------------
def test_reader_parses_the_file_exactly_like_pyyaml():
    text = REAL.read_text(encoding="utf-8")
    assert ms.parse_yaml_subset(text) == yaml.safe_load(text)


@pytest.mark.parametrize("snippet", [
    'a: "x # not a comment"  # comment\nb: [1, "2", null]\nc:\n  - k: v\n    n: 3\n  - "s"\nd:\n  e: true\n',
    "x:\n- 1\n- 2\ny: 'it''s'\nz: ~\n",
])
def test_reader_subset_matches_pyyaml(snippet):
    assert ms.parse_yaml_subset(snippet) == yaml.safe_load(snippet)


def test_every_era_names_its_primary_sources_and_dates_are_quoted():
    raw = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    for era in raw["eras"]:
        # T-1546: the regulator's own circular (SEBI) is a primary source too (era NSE-CAS-2026-12)
        assert era["verified_on"] and era["circulars"] and all(
            u.startswith(("https://nsearchives.nseindia.com/", "https://www.sebi.gov.in/")) for u in era["sources"])
        assert isinstance(era["valid_from"], str)
    assert any("FAOP71777" in u for u in raw["holiday_sources"])


def test_eras_before_and_after_3_aug_2026():
    s = ms.load()
    assert s.era_of(date(2026, 8, 2)).id == "NSE-PRE-CAS" and s.era_for(date(2026, 8, 3)).id == "NSE-CAS-2026-08"
    # pre-CAS: everything 09:15-15:30
    for seg in ("CM_CAS", "CM_NONCAS", "FO", "INDEX"):
        assert s.window(PRE, seg) == (time(9, 15), time(15, 30)) and s.session_minutes(PRE, seg) == 375
    # CAS era (NSE/CMTR/74466, NSE/FAOP/74467)
    assert s.window(CAS, "CM_CAS") == (time(9, 15), time(15, 15)) and s.session_minutes(CAS, "CM_CAS") == 360
    assert s.window(CAS, "CM_CAS", "auction") == (time(15, 15), time(15, 35))
    assert s.window(CAS, "CM_NONCAS") == (time(9, 15), time(15, 30))
    assert s.window(CAS, "FO") == (time(9, 15), time(15, 40)) and s.session_minutes(CAS, "FO") == 385
    assert s.window(CAS, "INDEX") == (time(9, 15), time(15, 15))
    assert s.window(CAS, "INDEX", "frozen") == (time(15, 15), time(15, 35))
    assert s.last_bar_open(CAS, "CM_CAS") == time(15, 14) and s.last_bar_open(PRE, "CM_CAS") == time(15, 29)
    assert s.official_close_known_at(CAS, "CM_CAS") == time(15, 35) and s.official_close_known_at(PRE, "CM_CAS") == time(15, 30)
    assert s.trading_window(CAS) == (time(9, 15), time(15, 40)) and s.trading_window(PRE) == (time(9, 15), time(15, 30))


def test_index_option_expiry_instant_stays_1530_in_both_eras():
    # Derivatives cross-exam XD-007: the index close is fixed by the auction (~15:30); 15:40 would add fictitious variance.
    s = ms.load()
    assert s.index_option_expiry_instant(PRE) == time(15, 30) == s.index_option_expiry_instant(CAS)
    assert ms.option_expiry_at(date(2026, 10, 13)) == datetime(2026, 10, 13, 15, 30, tzinfo=IST)


# --- verification / fail closed --------------------------------------------------------------------------------
def test_day_states_holiday_weekend_and_unverified():
    s = ms.load()
    assert s.status(CAS).state == ms.OPEN and s.is_trading_day(CAS) is True
    assert s.status(date(2026, 10, 20)).state == ms.HOLIDAY                         # NSE/FAOP/71777
    assert s.status(date(2026, 1, 15)).state == ms.HOLIDAY                          # NSE holiday API addition
    assert s.status(date(2026, 10, 10)).state == ms.WEEKEND
    unverified = s.status(date(2027, 1, 4))                                         # no 2027 holiday list yet
    assert unverified.state == ms.UNVERIFIED and "2027" in unverified.reasons[0] and s.is_trading_day(date(2027, 1, 4)) is None
    assert s.status(date(2026, 11, 8)).state == ms.OPEN       # T-1613: Muhurat served (NSE/FAOP/76940, CMTR76941)
    health = s.health(at(date(2027, 1, 4), 10, 0))
    assert health["new_alerts_allowed"] is False and health["state"] == "UNVERIFIED"
    assert s.health(at(CAS, 10, 0))["new_alerts_allowed"] is True


def test_missing_or_broken_schedule_fails_closed(tmp_path):
    missing = ms.load(tmp_path / "nope.yaml")
    assert missing.status(CAS).state == ms.UNVERIFIED and missing.window(CAS, "FO") is None
    broken = fake_schedule(tmp_path)
    broken.write_text(broken.read_text(encoding="utf-8").replace('valid_from: "2026-08-03"', 'valid_from: "2026-08-01"'),
                      encoding="utf-8")                                             # overlapping eras
    bad = ms.load(broken)
    assert bad.status(CAS).state == ms.UNVERIFIED and "overlap" in bad.status(CAS).reasons[0]
    engine = MarketSessionEngine(schedule_path=tmp_path / "nope.yaml")
    assert engine.current_session(at(CAS, 10, 0)) is MarketSession.UNKNOWN          # no NEW decisions
    assert engine.calendar_verified(CAS) is False


# --- Orchestrator session engine ---------------------------------------------------------------------------------
@pytest.mark.parametrize("hhmm,expected", [
    ((8, 59), "CLOSED"), ((9, 0), "PRE_MARKET"), ((9, 15), "ACTIVE"), ((9, 30), "ACTIVE"), ((14, 59), "ACTIVE"),
    ((15, 0), "LATE_SESSION"), ((15, 20), "CLOSING"), ((15, 29), "CLOSING"), ((15, 30), "POST_MARKET")])
def test_pre_cas_phases_equal_the_old_fixed_table(hhmm, expected):
    assert MarketSessionEngine().current_session(at(PRE, *hhmm)).value == expected


@pytest.mark.parametrize("hhmm,expected", [
    ((9, 0), "PRE_MARKET"), ((9, 30), "ACTIVE"), ((14, 44), "ACTIVE"), ((14, 45), "LATE_SESSION"),
    ((15, 5), "CLOSING"), ((15, 14), "CLOSING"), ((15, 15), "CLOSING_AUCTION"), ((15, 39), "CLOSING_AUCTION"),
    ((15, 40), "POST_MARKET")])
def test_cas_era_phases(hhmm, expected):
    engine = MarketSessionEngine()
    assert engine.current_session(at(CAS, *hhmm)).value == expected


def test_cas_era_minutes_to_close_and_trading_activity():
    engine = MarketSessionEngine()
    assert engine.minutes_to_close(at(CAS, 15, 0)) == 15.0          # index continuous close 15:15
    assert engine.minutes_to_close(at(PRE, 15, 0)) == 30.0
    assert engine.minutes_to_close(at(CAS, 15, 20)) is None         # auction: no decision clock
    assert engine.is_trading_active(at(CAS, 15, 35)) is True        # F&O trades to 15:40
    assert engine.is_trading_active(at(CAS, 15, 40)) is False
    assert engine.session_close_time(CAS) == datetime(2026, 10, 6, 15, 15, tzinfo=IST)
    assert engine.derivatives_close_time(CAS) == datetime(2026, 10, 6, 15, 40, tzinfo=IST)
    status = engine.schedule_status(at(CAS, 10, 0))
    assert status["era"] == "NSE-CAS-2026-09" and status["new_alerts_allowed"] is True   # T-1543: era from 7 Sep 2026
    assert "NSE/FAOP/74467" in status["circulars"]


def test_unverified_year_gives_unknown_session_so_no_new_alerts():
    engine = MarketSessionEngine()
    assert engine.current_session(at(date(2027, 1, 4), 10, 0)) is MarketSession.UNKNOWN
    from orchestrator.ideas.service import LIVE_SESSIONS
    assert "UNKNOWN" not in LIVE_SESSIONS and "CLOSING_AUCTION" not in LIVE_SESSIONS


def test_a_changed_schedule_moves_every_dependent_behaviour(tmp_path, monkeypatch):
    path = fake_schedule(tmp_path, cas_close="14:50", fo_close="15:55", auction_end="15:30")
    engine = MarketSessionEngine(schedule_path=path)
    assert engine.current_session(at(CAS, 14, 19)).value == "ACTIVE"
    assert engine.current_session(at(CAS, 14, 20)).value == "LATE_SESSION"        # 14:50 - 30
    assert engine.current_session(at(CAS, 14, 50)).value == "CLOSING_AUCTION"
    assert engine.current_session(at(CAS, 15, 54)).value == "CLOSING_AUCTION"
    assert engine.current_session(at(CAS, 15, 55)).value == "POST_MARKET"
    assert engine.current_session(at(PRE, 15, 29)).value == "CLOSING"              # the old era is untouched
    monkeypatch.setenv(ms.SCHEDULE_ENV, str(path))
    from batch_scheduler.jobs import parse_config
    settings = parse_config({"settings": {"market_close_ist": "CM_CAS.close", "live_window_end_ist": "FO.close"},
                             "jobs": []})
    assert settings.close_on(CAS) == time(14, 50) and settings.live_end_on(CAS) == time(15, 55)
    assert settings.close_on(PRE) == time(15, 30)
    from orchestrator.ideas.simulate import session_close_at
    assert session_close_at(CAS) == datetime(2026, 10, 6, 15, 30, tzinfo=IST)      # official close known = auction end
    assert ms.resolve_time("CM_CAS.close-30m", CAS) == time(14, 20)


def test_anchor_resolution():
    assert ms.resolve_time("CM_CAS.close-30m", CAS) == time(14, 45)          # = risk.yaml last entry 14:45
    assert ms.resolve_time("CM_CAS.close", CAS) == time(15, 15)              # = early_exit.yaml last exit 15:15
    assert ms.resolve_time("CM_CAS.close-30m", PRE) == time(15, 0)
    assert ms.resolve_time("FO.close", CAS) == time(15, 40)
    assert ms.resolve_time("CM_CAS.official_close+5m", CAS) == time(15, 40)
    assert ms.resolve_time("10:05", CAS) == time(10, 5)
    assert ms.is_anchor("FO.close") and not ms.is_anchor("15:30")
    with pytest.raises(ms.ScheduleError):
        ms.resolve_time("FO.closing", CAS)


# --- data-contradicts-schedule detector -----------------------------------------------------------------------
def test_contradiction_detector_with_a_synthetic_series():
    s = ms.load()
    obs = [
        {"symbol": "OK_CAS", "segment": "CM_CAS", "date": CAS, "last_bar_open": "15:14", "bars": 360},
        {"symbol": "OK_PRE", "segment": "CM_CAS", "date": PRE, "last_bar_open": "15:29", "bars": 375},
        {"symbol": "LATE", "segment": "CM_CAS", "date": CAS, "last_bar_open": "15:29", "bars": 375},   # unannounced change
        {"symbol": "EARLY", "segment": "CM_CAS", "date": PRE, "last_bar_open": "15:14", "bars": 360},  # CAS applied too early
        {"symbol": "EXTRA", "segment": "CM_CAS", "date": CAS, "last_bar_open": "15:14", "bars": 361},
    ]
    found = {c["symbol"]: c for c in s.check_observed(obs)}
    assert set(found) == {"LATE", "EARLY", "EXTRA"}
    assert found["LATE"]["severity"] == "HIGH" and found["LATE"]["code"] == "DATA_CONTRADICTS_SCHEDULE"
    assert found["LATE"]["expected_last_bar"] == "15:14" and "after" in found["LATE"]["reason"]
    assert found["EARLY"]["expected_last_bar"] == "15:29" and "before" in found["EARLY"]["reason"]


# --- no hard-coded close time outside the schedule (RV-001 guard) ----------------------------------------------
_LITERAL = re.compile(r"time\(15, ?30\)|time\(15,30\)|\"15:30\"|'15:30'|hour=15, minute=30|\(15, ?30\)|"
                      r"SESSION_MINUTES = 375|>= ?375\b|15\*60\+30")
# Remaining sites, each listed with its decision in docs/designs/T-360-session-schedule.md (files other agents own,
# or intentionally fixed with a comment). A NEW hard-coded close fails this test.
_ALLOWED = {
    "orchestrator/ideas/staged.py",              # expiry instant 15:30 (owned by another agent; value equals schedule)
    "replay_lab/replay_ideas.py",                # Kite fetch upper bound (listed)
    "replay_lab/staged_replay.py",               # Kite fetch upper bound (listed)
    "insight_data/options.py",                   # documented fallback when no era covers an expiry
    "server/src/services/live_prices_service.py",   # a price 1530.0 in a demo payload, not a time
}


def test_no_new_hard_coded_session_close_in_python():
    offenders = []
    for path in MIA.rglob("*.py"):
        rel = path.relative_to(MIA).as_posix()
        if "/tests/" in f"/{rel}" or rel.startswith(("web",)) \
                or ".venv" in rel or rel in _ALLOWED or rel == "market_schedule.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        raw = text.splitlines()
        # T-1706: code only (comments dropped, ticket ids blanked); a line marked T-360 is a listed, decided site
        for n, code in source_scan.code_lines(path, text=text):
            if _LITERAL.search(code) and "T-360" not in raw[n - 1]:
                offenders.append(f"{rel}:{n}: {raw[n - 1].strip()[:100]}")
    assert offenders == [], "hard-coded session close (use market_schedule):\n" + "\n".join(offenders)


# T-906 (SSOT-07/08): the ops scripts (watchdog, session bundle, go/no-go) read the session from the schedule too.
# Prose in comments is fine; a quoted / tuple / HHMM / 375-minute literal is not.
_OPS_LITERAL = re.compile(r"[\"']15:30[\"']|15:30:00|\b1530\b|\(15, ?30\)|SESSION_MINUTES = 375|>= ?375\b|15\*60\+30|"
                          r"AddHours\(15\)\.AddMinutes\(30\)")


def test_no_hard_coded_session_close_in_ops_scripts():
    root = MIA.parent
    offenders = []
    for pattern in ("scripts/*.py", "scripts/*.sh", "scripts/*.ps1", "deploy/docker/*.py", "deploy/docker/*.sh",
                    "deploy/docker/*.ps1"):
        for path in sorted(root.glob(pattern)):
            rel = path.relative_to(root).as_posix()
            # T-1706: code only, so "T-1530" or a prose "15:30" in a comment is not a literal (24 Oct false failure)
            for n, code in source_scan.code_lines(path):
                if _OPS_LITERAL.search(code):
                    offenders.append(f"{rel}:{n}: {code.strip()[:100]}")
    assert offenders == [], "hard-coded session close in ops scripts (use mm_policy.fo_window):\n" + "\n".join(offenders)


def test_server_and_scripts_load_the_same_reader_file():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("mm_policy_t360", MIA.parent / "scripts" / "mm_policy.py")
    policy = importlib.util.module_from_spec(spec)
    sys.modules["mm_policy_t360"] = policy
    spec.loader.exec_module(policy)
    assert Path(policy.market_schedule().__file__).resolve() == Path(ms.__file__).resolve()
    assert policy.fo_close(CAS) == time(15, 40) and policy.fo_close(PRE) == time(15, 30)
    assert policy.fo_window(CAS) == (time(9, 15), time(15, 40)) and policy.fo_window(PRE) == (time(9, 15), time(15, 30))
    server = (MIA / "server/src/services/market_state_service.py").read_text(encoding="utf-8")
    assert '"market_schedule.py"' in server and "spec_from_file_location" in server
