"""T-1208: the ONE read-only config/context payload the web client labels its pages with.

The web server used to read core/config itself (regex YAML readers in core/web/lib/server/mia-config.js and the shell /
Insight context builders), so the same rules were parsed by two engines and could disagree. Now the web asks this
endpoint (through the orchestrator proxy in the browser, the internal origin when a page renders on the server) and
parses nothing:

  schedule      config/session_schedule.yaml as written (shared.session's reader) + ``session_days`` (that reader's day
                answers, T-1641: the client applies no calendar rule of its own)
  calendar      config/market_calendar.json as written
  rules         risk.yaml entry.last_new_entry_time_ist (as written)
  staleSeconds  ideas.yaml monitoring.quote_stale_seconds (the quote stale limit of the shell and the pages)
  facts         the labelled facts: plan exit (early_exit.yaml time_stop), broker F&O MIS square-off and its charge
                (broker_rules.yaml; ``misToday``: the day's square-off per segment through shared/contracts/broker_mis.py, a special
                session only from its own cited row, T-2180), ban-exempt indices, min days to expiry, market open, last entry, chase limit
                (risk.yaml), ban-list slots (batches.yaml loop) and the NSE ban list's evening cutoff
                (market_events.yaml). Schedule anchors ('INDEX.close') are resolved for today's era here.
  indices       owner 16 Nov 2026: every index the app follows, in instruments.yaml order (segment INDEX rows: symbol,
                display name, exchange; ``recorded``: an option chain is built and recorded for it, i.e. the row names an
                F&O root, kite_names.chain_root: market-data chain.py's rule, T-3662). The Option chain page offers each one and says "not
                recorded" for the others; it names no index of its own.
  insight       the Market insight page's context (market_context.yaml through the Orchestrator card's own reader,
                risk.yaml option floors, the schedule reader's day answers (T-1652: a served special session such as
                Muhurat is OPEN, a holiday HOLIDAY; never the raw holiday list) and today's era times)

A file or key that cannot be read is null (the page shows UNAVAILABLE) and named in ``problems``; nothing here falls
back to a number written in code. Machine role and the Kite redirect come from the web server's environment, not from
core/config, so they stay in the web. Read-only; nothing secret is read. ``python -m ideas.config_context write``
regenerates the client test fixture (core/web/tests/fixtures/config-context.json; ``check`` compares).
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

import shared.session
from config_cache import load_yaml, memo_by_stat
from shared.contracts.kite_names import chain_root
from shared.contracts import broker_mis
from ideas import market_context
from ideas.clock import IST
from shared.contracts.ideas_params import quote_stale_seconds

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
PATH = "/api/ideas/config-context"
SCHEMA = "mm.config_context.v1"
FILES = {"risk": "risk.yaml", "ideas": "ideas.yaml", "earlyExit": "early_exit.yaml", "broker": "broker_rules.yaml",
         "batches": "batches.yaml", "marketEvents": "market_events.yaml", "instruments": "instruments.yaml"}
# The client test fixture: this payload for one fixed day (the e2e shell clock's day), generated, never edited by hand.
FIXTURE = Path(__file__).resolve().parents[1] / "web" / "tests" / "fixtures" / "config-context.json"
FIXTURE_DAY = date(2026, 10, 23)
FIXTURE_LOADED_AT = "2026-10-23T06:30:00+00:00"


def _num(value: Any) -> int | float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _get(doc: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(doc, dict):
            return None
        doc = doc.get(key)
    return doc


def _yaml(path: Path, problems: list[str]) -> dict | None:
    try:
        doc = load_yaml(path)
    except FileNotFoundError:
        problems.append(f"{path.name} not found")
        return None
    except Exception as exc:   # OSError, UnicodeDecodeError, yaml.YAMLError: the file is unreadable, its values null
        problems.append(f"{path.name} unreadable: {type(exc).__name__}")
        return None
    return doc if isinstance(doc, dict) else None


def _stale_seconds(ideas: dict | None, problems: list[str]) -> int | float | None:
    """T-2520: the quote stale limit through its one reader (shared.contracts.ideas_params); not set = null, named in problems
    (an unreadable ideas.yaml is already named by _yaml)."""
    if ideas is None:
        return None
    try:
        return quote_stale_seconds(ideas)
    except ValueError as exc:
        problems.append(str(exc))
        return None


def _json(path: Path, problems: list[str]) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.append(f"{path.name} not found")
        return None
    except (OSError, ValueError) as exc:
        problems.append(f"{path.name} unreadable: {type(exc).__name__}")
        return None
    return doc if isinstance(doc, dict) else None


def _raw_schedule(path: Path, sched: shared.session.Schedule, problems: list[str]) -> dict | None:
    """session_schedule.yaml as written (shared.session's YAML reader) with that reader's day answers attached."""
    try:
        raw = shared.session.parse_yaml_subset(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.append(f"{path.name} not found")
        return None
    except (OSError, ValueError) as exc:   # ScheduleError is a ValueError
        problems.append(f"{path.name} unreadable: {type(exc).__name__}")
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("eras"), list):
        problems.append(f"{path.name} has no eras")
        return None
    days = sched.session_days()
    raw["session_days"] = {"days": days["days"], "special": days["special"]} if days["days"] else None
    return raw


def _clock(value: Any, day: date, sched: shared.session.Schedule) -> str | None:
    """A config time ('HH:MM' or a schedule anchor such as 'INDEX.close') as HH:MM in ``day``'s era, else None."""
    if not _text(value):
        return None
    try:
        resolved = shared.session.resolve_time(value, day, sched)
    except (ValueError, TypeError):
        return None
    return resolved.strftime("%H:%M") if resolved else None


def _era_times(sched: shared.session.Schedule, day: date) -> dict:
    era = sched.era_of(day)
    body = shared.session.era_json(era) if era else {}
    segments = body.get("segments") or {}
    return {"era": body.get("id"), "index_frozen": (segments.get("INDEX") or {}).get("frozen"),
            "fo_continuous": (segments.get("FO") or {}).get("continuous"),
            "expiry_instant": body.get("index_option_expiry_instant"), "source": "core/config/session_schedule.yaml"}


def _mis_today(broker: dict | None, day: date, sched: shared.session.Schedule) -> dict:
    """T-2180: Zerodha's MIS square-off for ``day`` per segment from broker_mis (the one reader). A special session
    reads only its own cited row (evidence carried along); without one every time is None (the page says not known)."""
    zerodha = _get(broker, "zerodha") or {}
    special = sched.special_session(day) is not None
    times = {}
    for segment in broker_mis.SEGMENTS:
        value = broker_mis.mis_square_off(zerodha, day, segment, sched)
        times[segment] = value.strftime("%H:%M") if value else None
    row = broker_mis.special_row(zerodha, day) if special else None
    evidence = [{k: str(e[k]) for k in ("url", "title", "retrieved")} for e in (row or {}).get("evidence") or []
                if isinstance(e, dict) and all(e.get(k) for k in ("url", "title", "retrieved"))]
    return {"day": day.isoformat(), "special": special, **times, "evidence": evidence,
            "source": ("core/config/broker_rules.yaml zerodha.special_sessions" if special
                       else "core/config/broker_rules.yaml zerodha.mis_square_off_ist")}


def _insight(market: dict, risk: dict | None, session_days: dict | None, era: dict, problems: list[str]) -> dict:
    live = market.get("live_sources")
    quality = _get(risk, "option_quality") or {}
    body = {
        "stale_after_seconds": _num(market.get("stale_after_seconds")),
        "stale_source": "core/config/market_context.yaml stale_after_seconds (shared with the ideas service market-context card)",
        "live_sources": [str(s) for s in live if s] if isinstance(live, list) else None,
        "near_wall_pct": _num(_get(market, "walls", "near_wall_pct")),
        "atm_strikes_each_side": _num(_get(market, "buildup", "atm_strikes_each_side")),
        "option_quality": {key: _num(quality.get(key)) for key in
                           ("max_bid_ask_spread_percent", "min_option_volume", "min_option_oi")}
                          | {"source": "core/config/risk.yaml option_quality (UNVALIDATED)"},
        "session_days": session_days,
        # T-2508 R1: the old file name stays in this text until R2 regenerates the web fixture (config-context.json)
        "holiday_source": "core/market_schedule.py day answers (session_schedule.yaml + market_calendar.json)",
        "schedule": era,
    }
    own: list[str] = []
    if body["stale_after_seconds"] is None:
        own.append("stale_after_seconds not readable in market_context.yaml")
    if not session_days:
        own.append("session days not readable (session_schedule.yaml / market_calendar.json)")
    if not era["index_frozen"]:
        own.append("index frozen window not readable in session_schedule.yaml")
    if body["option_quality"]["max_bid_ask_spread_percent"] is None:
        own.append("option_quality not readable in risk.yaml")
    body["problems"] = [p for p in problems if p.split(" ")[0] in ("market_context.yaml", "risk.yaml", "market_calendar.json", "session_schedule.yaml")] + own
    return body


def _indices(instruments: dict | None) -> list[dict] | None:
    """Owner 16 Nov 2026: the shared index list (instruments.yaml segment INDEX rows, in file order); null when unread."""
    rows = _get(instruments, "instruments")
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows:
        if not isinstance(row, dict) or str(row.get("segment") or "").upper() != "INDEX" or not _text(row.get("instrument_id")):
            continue
        symbol = row["instrument_id"].strip().upper()
        out.append({"symbol": symbol, "label": _text(row.get("display_name")) or symbol,
                    "exchange": _text(row.get("exchange")), "recorded": chain_root(row) is not None})
    return out


def build_context(config_dir: Path | None = None, today: date | None = None, loaded_at: str | None = None) -> dict:
    """The payload (see the module doc). ``config_dir`` None = the services' own files (the schedule honours
    MIA_SESSION_SCHEDULE_FILE and market_context.yaml MARKET_CONTEXT_CONFIG, as everywhere else)."""
    day = today or datetime.now(IST).date()
    folder = Path(config_dir) if config_dir else CONFIG_DIR
    schedule_path = Path(config_dir) / "session_schedule.yaml" if config_dir else shared.session.default_path()
    calendar_path = schedule_path.parent / "market_calendar.json"
    sched = shared.session.load(schedule_path, calendar_path)
    problems: list[str] = []
    docs = {key: _yaml(folder / name, problems) for key, name in FILES.items()}
    calendar = _json(calendar_path, problems)
    schedule = _raw_schedule(schedule_path, sched, problems)
    market_path = folder / "market_context.yaml" if config_dir else _market_path()
    if not market_path.exists():
        problems.append("market_context.yaml not found")
    market = market_context.load_config(market_path)
    risk, ideas, early, broker = docs["risk"], docs["ideas"], docs["earlyExit"], docs["broker"]
    exempt = _get(risk, "idea_gate", "ban_exempt_underlyings")
    slots = _get(docs["batches"], "loop", "ban_list_slots_ist")
    last_entry = _text(_get(risk, "entry", "last_new_entry_time_ist"))
    facts = {
        "minDaysToExpiry": _num(_get(risk, "option_quality", "min_days_to_expiry")),
        "banExempt": [str(s) for s in exempt] if isinstance(exempt, list) else None,
        "planExit": _clock(_get(early, "time_stop", "last_exit_ist"), day, sched),
        "planExitReminderMin": _num(_get(early, "time_stop", "minutes_before")),
        "misFo": _text(_get(broker, "zerodha", "mis_square_off_ist", "fo")),
        "misToday": _mis_today(broker, day, sched),
        "squareOffCharge": _num(_get(broker, "zerodha", "auto_square_off_charge", "rupees_per_order")),
        "squareOffGstPct": _num(_get(broker, "zerodha", "auto_square_off_charge", "gst_pct")),
        "marketOpen": _clock(_get(risk, "idea_gate", "market_open_ist"), day, sched),
        "lastEntry": _clock(last_entry, day, sched),
        "chasePct": _num(_get(risk, "entry", "max_premium_chase_percent")),
        "banSlots": sorted(str(s) for s in slots) if isinstance(slots, list) else None,
        "banEveningCutoff": _text(_get(docs["marketEvents"], "sources", "nse_fo_ban", "evening_cutoff_ist")),
    }
    return {
        "schema": SCHEMA,
        "day": day.isoformat(),
        "schedule": schedule,
        "calendar": calendar if isinstance(calendar, dict) and isinstance(calendar.get("holidays"), list) else None,
        "rules": {"lastEntry": last_entry},
        "staleSeconds": _stale_seconds(ideas, problems),
        "facts": facts,
        "indices": _indices(docs["instruments"]),
        "insight": _insight(market, risk, sched.session_days()["days"] or None, _era_times(sched, day), problems),
        "problems": problems,
        "loadedAt": loaded_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _market_path() -> Path:
    return Path(os.environ.get(market_context.CONFIG_ENV) or market_context.CONFIG_PATH)


def _inputs() -> list[Path]:
    schedule_path = shared.session.default_path()
    return [schedule_path, schedule_path.parent / "market_calendar.json", _market_path(),
            *(CONFIG_DIR / n for n in FILES.values())]


def current() -> dict:
    """Today's payload, rebuilt only when an input file or the IST day changes (T-1515: no re-parse per request)."""
    day = datetime.now(IST).date()
    body = memo_by_stat(("config_context", day.isoformat()), _inputs(), lambda: json.dumps(build_context(today=day)))
    return json.loads(body)


def router() -> APIRouter:
    router = APIRouter()   # noqa: F811 (the route counter in tests/ops reads `@router.get`)

    @router.get(PATH)
    def config_context():   # sync def: threadpool (file reads)
        return JSONResponse(current(), headers={"Cache-Control": "no-store"})

    return router


def fixture_text() -> str:
    return json.dumps(build_context(today=FIXTURE_DAY, loaded_at=FIXTURE_LOADED_AT), indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="T-1208: the web client's config/context test fixture")
    parser.add_argument("mode", choices=("write", "check"))
    mode = parser.parse_args(argv).mode
    text = fixture_text()
    if mode == "write":
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(text, encoding="utf-8", newline="\n")
        return 0
    try:
        current_text = FIXTURE.read_text(encoding="utf-8")
    except OSError:
        current_text = None
    if current_text != text:
        print(f"{FIXTURE.name} is stale: run python -m ideas.config_context write (from core/)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
