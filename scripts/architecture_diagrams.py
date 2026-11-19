"""Generate the CURRENT architecture diagrams (T-1611) from the files that define the system, so they cannot go stale.

    python scripts/architecture_diagrams.py            write the SVGs + architecture.json (both output folders)
    python scripts/architecture_diagrams.py --check    exit 1 when a committed file differs from a fresh generation

Owner, 24 Oct 2026: "generate current architecture diagrams and relevant details and attach it on board like it is
right now". Every box, port, store, retention value, job time and limit below is READ from its source file; the only
hand-written text is the plain-words role of each service and job (ROLES / JOB_WORDS), and the generator refuses to run
when a service or job exists without one (or one is left over), so a new part cannot be drawn silently.

Sources: deploy/docker/compose.yaml, services.json, environments.json, data-volumes.json; core/config/storage_stores.json,
batches.yaml, kite_limits.yaml, signal_engine.yaml, ideas.yaml, tracker.yaml, session_schedule.yaml, backtest.yaml (+
the retention settings storage_stores.json names); core/web/lib/front-door-routes.json; docs/architecture/owners.yaml
(kite_gateway); core/web/lib/desk-logic/desk-poll.js (the event-stream path).
Outputs (identical copies): core/web/public/architecture/current/ (served to the board's architecture view) and
docs/architecture/diagrams/. The SVGs use CSS classes (mm-*) plus currentColor fallbacks, so the web page's light and
dark tokens apply and a file opened on its own still reads. Guard: tests/ops/test_t1611_architecture_diagrams.py.
Runs with Windows `python` and the WSL venv (PyYAML only).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from html import escape
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import mm_policy  # noqa: E402  (scripts/mm_policy.py loads the one session owner, core/shared/session.py)
OUT_DIRS = (ROOT / "core" / "web" / "public" / "architecture" / "current", ROOT / "docs" / "architecture" / "diagrams")
SCHEMA = "mm.architecture_current.v1"

SOURCES = {
    "compose": "deploy/docker/compose.yaml",
    "compose_feed": "deploy/docker/compose.feed.yaml",   # T-2123: the collector's own project
    "services":"deploy/docker/services.json",
    "environments": "deploy/docker/environments.json",
    "volumes": "deploy/docker/data-volumes.json",
    "stores": "core/config/storage_stores.json",
    "batches": "core/config/batches.yaml",
    "kite_limits": "core/config/kite_limits.yaml",
    "signal_engine": "core/config/signal_engine.yaml",
    "ideas": "core/config/ideas.yaml",
    "tracker": "core/config/tracker.yaml",
    "session_schedule": "core/config/session_schedule.yaml",
    "backtest": "core/config/backtest.yaml",
    "routes": "core/web/lib/front-door-routes.json",
    "owners": "docs/architecture/owners.yaml",
    "desk_poll": "core/web/lib/desk-logic/desk-poll.js",
    "api_client": "core/web/lib/api-client.js",
}

# Plain words per compose service (the only hand-written description; checked against services.json both ways).
ROLES = {
    "web": "every page you open; the only door in, adds the service token to writes",
    "broker": "Kite login and your account reads (positions, orders, margins), news, charts",
    "ideas": "trade ideas, the risk and alert gates, the approval inbox, Ideas",
    "trades": "your real positions and fills, stop and target checks",
    "market-data": "the one Kite REST owner: quotes, option chains, OI, candle history",
    "collector": "the one Kite WebSocket: ticks, 1-minute bars, observe-only signals",
    "jobs": "the one after-close chain of batches, the ban-list download, the session recorder",
    "ai": "local AI (Qwen via Ollama): news, explanations; never approves or sizes a trade",
}

# Plain words per batches.yaml job (checked both ways like ROLES).
JOB_WORDS = {
    "replay_catalogue": "index members + the NFO option list",
    "market_events": "results, expiries, F&O ban list",
    "pullback_outcomes": "what happened after each AI pullback read",
    "pullback_prompt_eval": "score the AI pullback read's prompt versions on the fixed test set",
    "minute_history": "the day's 1-minute candles (F&O universe)",
    "live_reconcile": "live bars compared with Kite's candles; the day's capture check",
    "bar_parity": "per live stock family: fired on live tick bars vs fires on Kite's candles",
    "capture_recover": "what the capture check found missing, filled from Kite history",
    "settle_reconcile": "held minute bars compared with Kite's later candles (settle check)",
    "vix_history": "India VIX day + 5-minute bars",
    "gift_nifty_score": "GIFT NIFTY open estimate scored per session",
    "warm_option_history": "the next session's likely option contracts read into the held history",
    "session_options": "1-minute bars of the ideas' option contracts",
    "traded_contracts": "1-minute bars of contracts you traded",
    "signal_contracts": "1-minute bars of option contracts signals named, fetched after the close",
    "watch_band": "1-minute bars of the option contracts the alert lane could have picked, fetched after the close",
    "near_atm_band": "1-minute bars of near-the-money options of every F&O underlying, before they expire",
    "replay_universe": "day + 15-minute bars of the replay universe",
    "insight_archive": "archive of the day's market-data snapshots",
    "scoreboard": "the session's idea scoreboard",
    "paper_ledger": "paper results of every entered idea",
    "my_strategies_day": "My strategies against the system's paper trades and your trades",
    "paper_replay": "replay of the candidate rule versions",
    "alert_review": "flaw tags per entered idea",
    "outcome_records": "outcome record per idea + research summary",
    "tomorrow_watchlist": "next session's watchlist + last list's fired record",
    "holding_review": "holding review per Kite account (research) + After you exit ideas",
    "evening_stream_list": "tomorrow's stream list for the collector",
    "family_ladder": "demotes a family whose paper results fall",
    "forward_paper_trial": "records the session's forward paper trials (simulated) at night",
    "test_day_run": "runs the session as a whole recorded test day (Test a day)",
    "run_retention": "older Test a day / setup runs leave D: behind a verified E: copy",
    "knowledge_refresh": "AI knowledge index refresh (CPU)",
    "news_vectors": "meaning vectors of the day's news reports (local model)",
    "budget_report": "how fast each service answered vs its budget",
    "raw_retention": "raw capture days past the keep window reduced to kept ticks, bars and minute summaries",
    "kite_archive": "the day's Kite data as Parquet + checksums",
    "backtest_fetch": "more Kite history for the backtest",
    "session_backfill": "the session's minute bars never recorded, from Kite history (own read budget)",
    "data_coverage": "which sessions each Kite-history layer holds (System > Data collection)",
    "regime_live_check": "the options lane's live NIFTY regime compared with the replay's, per trigger",
    "lane_scorecard": "the options lane's session scorecard: alerts, T1 / stopped / time / open, base and stress results",
    "scenario_records": "one research record per option-lane scenario settings hash (new version when it changes)",
    "lane_challenger": "the options lane's best tuned rule against the live rule on held-out days; waits for approval",
    "backtest_run": "backtest of the idea families + gate cache",
    "backtest_certify": "holdout certification of family cells",
    "backtest_stale_rebuild": "after-close gate cache rebuild when the code changed it",
    "backtest_verdicts": "the next session's backtest verdict file the ideas service reads",
    "edge_table": "the measured edge of every family and setup, one file the ideas service reads",
    "user_strategies_replay": "your own strategies, research only",
    "lab_strategies_replay": "the research strategies S01-S03 on development sessions, research only",
    "fundamentals_refresh": "reads a small watchlist's new company filings politely, has the AI pull out order and results facts, and checks each order book adds up",
    "fundamentals_news": "has the AI pull facts out of the stored news of your watch names (holdings and today's ideas), with their links, and unknown where not said",
    "jump_risk": "measures each index's and F&O stock's jumps, overnight gaps and volatility from the stored day bars for Research > Jump risk (information only)",
    "time_profile": "stores, per index and F&O stock, what a normal volume and range is for each 5-minute slot of the day, so a bar that is big for the hour can be called out (information only)",
    "day_state": "labels NIFTY 50's past days (trend, reversal, range), keeps the call each opening pattern would make by the first hour and how often those calls were right (information only)",
    "coverage": "counts which idea kinds alerted under which market condition over the recorded sessions, for Research > Coverage (information only)",
    "mood_history":"rebuilds the market mood's option-positioning reads of past sessions from the stored option chains, with what followed, for the mood's measured record",
    "fo_bhavcopy_fetch": "fetches the session's NSE F&O end-of-day file into the inbox if NSE has published it, else the next night (never waits)",
    "fo_eod_load": "loads the NSE F&O end-of-day files from the inbox into the F&O store the option research rows read",
    "research_rules": "the research rule library: each pre-registered rule on development and forward sessions, its tier and where it fired today",
    "decay_monitor": "CUSUM decay warning per research rule (forward signal minus control vs development, VIX buckets, event days masked); never switches off",
    "alert_confidence": "the confidence label's figures from the forward record",
    "second_opinion_retrain": "the weekly retrain of the alerts' market-data second opinion",
    "research_loop": "bounded search, live-vs-backtest drift, morning research report, candidates for approval",
    "chain_summary": "checks every job, writes the summary, then the host rests",
}

SAFETY = [
    "MarketMind never places, modifies or cancels a broker order: no service calls place_order, modify_order or "
    "cancel_order, and the Kite MCP is limited to a read-only allowlist.",
    "Every Kite read is a read: market data through market-data, account reads (positions, orders, GTTs, margins) "
    "through the broker, order updates passed through read-only by collector.",
    "AI never approves, sizes or executes a trade; the owner approves every idea in the inbox.",
    "Secrets stay on the machine (mounted files); the browser never sees the service token or the Kite key.",
]

# ── reading the sources ────────────────────────────────────────────────────────────────────────────────────────────


def _read(key: str):
    path = ROOT / SOURCES[key]
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    if path.suffix in (".yaml", ".yml"):
        return yaml.safe_load(text)
    return text


def _dotted(data, key: str):
    for part in key.split("."):
        data = data[part]
    return data


URL = re.compile(r"^https?://([a-z][a-z0-9-]*):(\d+)")


def _port_of(name: str, svc: dict, compose: dict):
    cmd = svc.get("command") or []
    if "--port" in cmd:
        return int(cmd[cmd.index("--port") + 1])
    for other in compose["services"].values():
        for value in (other.get("environment") or {}).values():
            m = URL.match(str(value))
            if m and m.group(1) == name:
                return int(m.group(2))
    return None


def model() -> dict:
    compose, services_list = _read("compose"), _read("services")["services"]
    # T-2123: the collector's own project (compose.feed.yaml) is part of the one stack: same network and volumes
    compose = {**compose, "services": {**compose["services"], **(_read("compose_feed").get("services") or {})}}
    names = [s["name"] for s in services_list]
    if set(names) != set(compose["services"]):
        raise SystemExit(f"services.json and compose.yaml disagree: {sorted(set(names) ^ set(compose['services']))}")
    if set(ROLES) != set(names):
        raise SystemExit(f"ROLES must name exactly the compose services; differs by {sorted(set(ROLES) ^ set(names))}")
    networks = compose.get("networks") or {}
    internal = sorted(n for n, v in networks.items() if (v or {}).get("internal"))
    services = []
    for meta in services_list:
        name = meta["name"]
        svc = compose["services"][name]
        calls = []
        for value in (svc.get("environment") or {}).values():
            m = URL.match(str(value))
            if m and m.group(1) in compose["services"] and m.group(1) != name and m.group(1) not in calls:
                calls.append(m.group(1))
        mounts = []
        for vol in svc.get("volumes") or []:
            if isinstance(vol, dict) and vol.get("type") == "volume":
                mounts.append({"volume": vol["source"], "target": vol["target"], "read_only": bool(vol.get("read_only"))})
        nets = list(svc.get("networks") or [])
        published = []
        for spec in svc.get("ports") or []:
            m = re.match(r"^([\d.]+):\$\{[A-Z_]+:-(\d+)\}:(\d+)$", str(spec))
            if not m:
                raise SystemExit(f"{name}: port mapping {spec!r} is not host:${{VAR:-port}}:container")
            published.append({"host": m.group(1), "default_port": int(m.group(2)), "container_port": int(m.group(3))})
        services.append({
            "name": name, "port": _port_of(name, svc, compose), "does": ROLES[name], "tier": meta["tier"],
            "capture": meta["capture"], "on_demand": bool(svc.get("profiles")), "restart": meta["restart"],
            "networks": nets, "kite_egress": "kite-egress" in nets, "ollama_egress": "ollama-egress" in nets,
            "calls": calls, "volumes": mounts, "published": published,
        })
    envs = _read("environments")["environments"]
    environments = [{"id": k, **v} for k, v in envs.items()]

    # stores, grouped by volume, with the retention value read from its setting
    stores_doc, volumes_doc = _read("stores"), _read("volumes")
    config_dir = ROOT / "core" / "config"
    volumes = []
    for vol in volumes_doc["volumes"]:
        key = vol["key"]
        writers = [s["name"] for s in services for m in s["volumes"] if m["volume"] == key and not m["read_only"]]
        readers = [s["name"] for s in services for m in s["volumes"] if m["volume"] == key and m["read_only"]]
        stores = []
        for st in stores_doc["stores"]:
            vols = st["volume"] if isinstance(st["volume"], list) else [st["volume"]]
            if key not in vols:
                continue
            ret = st["retention"]
            if "kept" in ret:
                keep = "kept forever"
            elif "config" in ret:
                value = _dotted(yaml.safe_load((config_dir / ret["config"]).read_text(encoding="utf-8")), ret["key"])
                keep = f"{value} {ret['unit']} ({ret['config']})"
            else:
                default = ret["default"]
                keep = (f"{ret.get('zero', 'none')} (env {ret['env']}, default 0)" if default == 0
                        else f"{default} {ret['unit']} (env {ret['env']})")
            stores.append({"id": st["id"], "name": st["name"], "holds": st["holds"], "keep": keep,
                           "shared": len(vols) > 1})
        volumes.append({"key": key, "why": vol["why"], "writers": sorted(set(writers), key=writers.index),
                        "readers": sorted(set(readers), key=readers.index), "copied": vol.get("copy", True),
                        "stores": stores})
    backups = {"safety": volumes_doc["safety"], "after_close": volumes_doc["after_close"]}

    # batches
    batches = _read("batches")
    jobs = batches["jobs"]
    job_names = [j["name"] for j in jobs]
    if set(JOB_WORDS) != set(job_names):
        raise SystemExit(f"JOB_WORDS must name exactly the batches.yaml jobs; differs by {sorted(set(JOB_WORDS) ^ set(job_names))}")
    loop = batches["loop"]
    blackout_cfg = _read("backtest")["fetch"]["blackout_ist"]
    anchor = batches["settings"]["market_close_ist"]
    session = _owner_schedule()
    eras = [_era_times(era, session, batches, loop, blackout_cfg) for era in _shown_eras(session)]
    now_era, coming = eras[0], eras[1:]
    close = now_era["close_ist"]
    out_jobs = []
    for position, job in enumerate(jobs, 1):
        sched = job["schedule"]
        if "after_close_minutes" in sched:
            due = _hhmm(_minutes(close) + sched["after_close_minutes"])
            # T-2063: one chain; the heavy night-hold jobs run straight after the evening jobs
            when = "heavy" if sched.get("hold") == "night" else "evening"
        else:
            due, when = sched["at_ist"], "day"
        out_jobs.append({"order": position, "name": job["name"], "words": JOB_WORDS[job["name"]], "module": job["module"],
                         "due_ist": due, "when": when, "kite_heavy": bool(job.get("kite_heavy")),
                         "catch_up": job.get("catch_up"), "timeout_minutes": round(job["timeout_seconds"] / 60)})
    # T-2185: the drawing is the era in force on the schedule's reference day; every later era follows with its dates
    schedule = {**{k: v for k, v in now_era.items() if k not in ("era", "valid_from", "valid_to")},
                "close_anchor": anchor, "ban_list_slots_ist": loop["ban_list_slots_ist"],
                "schedule_era": now_era["era"], "era_valid_from": now_era["valid_from"],
                "era_valid_to": now_era["valid_to"], "reference_day": _reference_day(session).isoformat(),
                "coming_eras": coming, "recovery_sessions": batches["settings"]["recovery_sessions"]}
    schedule["recorder"] = {**schedule["recorder"], "max_starts": loop["recorder"]["max_starts"]}

    # market-data flow
    limits = _read("kite_limits")
    engine = _read("signal_engine")
    owners = _read("owners")
    routes = _read("routes")
    events = re.search(r"EVENTS_PATH\s*=\s*'([^']+)'", _read("desk_poll"))
    if not events:
        raise SystemExit("desk-poll.js: EVENTS_PATH not found (the browser's one ideas event stream)")
    exceptions = owners["kite_gateway"]["exceptions"]
    flow = {
        "limits": [{"family": fam, "limit_per_second": v["limit_per_second"], "target_per_second": v["target_per_second"]}
                   for fam, v in limits["families"].items()],
        "limits_source": limits["source"],
        "ws": {"connections": engine["ws"]["connections"], "mode": engine["ws"]["mode"], "watch_max": engine["ws"]["watch_max"],
               "lease_max_contracts": engine["leases"]["max_contracts"], "lease_ttl_s": engine["leases"]["ttl_s"]},
        "signal_mode": engine["gateway"]["mode"],
        "option_bars_source": _read("ideas")["option_bars_source"],
        "account_reads": _read("tracker")["tracker"]["account_reads"],
        "gateway_owner": owners["kite_gateway"]["owner"],
        "direct_callers": [{"path": e["path"], "reason": e["reason"], "ticket": e["ticket"]} for e in exceptions],
        "event_stream": events.group(1),
        # T-1209: the one live-price path, the EventSource URL on the server proxy prefix (no Next handler)
        "price_stream": next(p["prefix"] for p in routes["proxies"] if p["service"] == "broker") + re.search(
            r"new EventSource\(`\$\{serverBaseUrl\(\)\}(/[^$`?]+)", _read("api_client")).group(1),
        "proxies": [p["prefix"] for p in routes["proxies"]],
    }
    return {"schema": SCHEMA, "generated_by": "scripts/architecture_diagrams.py", "sources": list(SOURCES.values()),
            "internal_networks": internal, "services": services, "environments": environments, "volumes": volumes,
            "backups": backups, "jobs": out_jobs, "schedule": schedule, "flow": flow, "safety": SAFETY}


def _owner_schedule():
    """The one session owner (core/shared/session.py, loaded by scripts/mm_policy.py) over session_schedule.yaml."""
    sched = mm_policy.session_module(ROOT).load(ROOT / SOURCES["session_schedule"])
    if sched.errors or not sched.eras:
        raise SystemExit(f"session_schedule.yaml unreadable: {'; '.join(sched.errors) or 'no eras'}")
    return sched


def _reference_day(sched):
    """T-2185: the day the drawing is for = the newest verified_on of the schedule's eras (the day the schedule was
    last read from its sources). Never the wall clock, so --check gives the same answer on every day; it moves only
    when the schedule file changes, which regenerates the diagrams anyway."""
    return max(date.fromisoformat(str(e.verified_on)) for e in sched.eras if e.verified_on and not e.special)


def _shown_eras(sched) -> list:
    """The era in force on the reference day first, then every later era (each drawn with its own dates)."""
    day = _reference_day(sched)
    eras = sorted((e for e in sched.eras if not e.special), key=lambda e: e.valid_from)
    shown = [e for e in eras if e.valid_to is None or e.valid_to >= day]
    if not shown or not shown[0].covers(day):
        raise SystemExit(f"session_schedule.yaml: no era covers the reference day {day.isoformat()}")
    return shown


def _era_times(era, sched, batches: dict, loop: dict, blackout: dict) -> dict:
    """The session-bound times of the diagram in one era: shared.session.resolve_time on the era's first day."""
    day = era.valid_from
    if sched.era_of(day).id != era.id:   # a special session on the era's first day would hide its times
        raise SystemExit(f"era {era.id}: its first day {day.isoformat()} resolves to {sched.era_of(day).id}")

    def at(value) -> str:
        t = mm_policy.session_module(ROOT).resolve_time(value, day, sched)
        if t is None:
            raise SystemExit(f"schedule anchor {value!r} has no time in era {era.id}")
        return t.strftime("%H:%M")

    # G8: the live window is shared.session.quiet_since: earliest pre-open to the F&O close
    pre_open = min((seg.get("preopen") or seg["continuous"])[0] for seg in era.segments.values()).strftime("%H:%M")
    return {"era": era.id, "valid_from": era.valid_from.isoformat(),
            "valid_to": era.valid_to.isoformat() if era.valid_to else None,
            "close_ist": at(batches["settings"]["market_close_ist"]),
            "batch_slots_ist": [at(v) for v in loop["batch_slots_ist"]],
            "recorder": {"start_ist": at(loop["recorder"]["start_ist"]), "stop_ist": at(loop["recorder"]["stop_ist"])},
            "day_hold_start_ist": at(loop["day_hold_start_ist"]),
            "kite_history_blackout_ist": {k: at(v) for k, v in blackout.items()},
            "live_window_ist": [pre_open, at(batches["settings"]["live_window_end_ist"])]}


def _day_words(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"


def _era_span(valid_from: str, valid_to: str | None) -> str:
    return (f"{_day_words(valid_from)} to {_day_words(valid_to)}" if valid_to
            else f"from {_day_words(valid_from)}")


def _coming_words(era: dict) -> str:
    bo, rec, live = era["kite_history_blackout_ist"], era["recorder"], era["live_window_ist"]
    return (f"From {_day_words(era['valid_from'])} (era {era['era']}): close {era['close_ist']}, chain from "
            f"{', '.join(era['batch_slots_ist'])}, recorder {rec['start_ist']}-{rec['stop_ist']}, no heavy jobs "
            f"{bo['start']}-{bo['end']}, live window {live[0]}-{live[1]}.")


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


# ── SVG drawing ────────────────────────────────────────────────────────────────────────────────────────────────────

W = 600          # every diagram is drawn 600 wide: about 1:1 in one board column at 1366 px
CH = 6.4         # average glyph width at 12 px (wrap estimate)


class Svg:
    def __init__(self, ident: str, claim: str):
        self.ident, self.claim, self.parts = ident, claim, []

    def rect(self, x, y, w, h, cls="mm-box", rx=6):
        dash = ' stroke-dasharray="5 4"' if "zone" in cls else ""
        self.parts.append(f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
                          f'fill="none" stroke="currentColor"{dash}/>')

    def text(self, x, y, s, cls="mm-t", anchor="start"):
        size = 12 if "small" in cls else 14 if "title" in cls else 13   # 12 px floor (T-593) at 1:1
        weight = ' font-weight="600"' if ("strong" in cls or "title" in cls) else ""
        self.parts.append(f'<text class="{cls}" x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}"{weight} '
                          f'fill="currentColor">{escape(str(s))}</text>')

    def lines(self, x, y, s, width, cls="mm-t", step=15, anchor="start"):
        rows = wrap(s, width, 12 if "small" in cls else 13)
        for i, row in enumerate(rows):
            self.text(x, y + i * step, row, cls, anchor)
        return len(rows)

    def edge(self, x1, y1, x2, y2, label=None, cls="mm-edge", lx=None, ly=None, anchor="start"):
        self.parts.append(f'<line class="{cls}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="currentColor" '
                          f'marker-end="url(#{self.ident}-arrow)"/>')
        if label:
            self.text(lx if lx is not None else (x1 + x2) / 2 + 4, ly if ly is not None else (y1 + y2) / 2,
                      label, "mm-t mm-small mm-muted", anchor)

    def render(self, height: int) -> str:
        defs = (f'<defs><marker id="{self.ident}-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>')
        body = "\n".join(self.parts)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" role="img" '
                f'aria-label="{escape(self.claim)}" font-family="system-ui, sans-serif" class="mm-diagram">\n'
                f'<title>{escape(self.claim)}</title>\n{defs}\n{body}\n</svg>\n')


def wrap(text: str, width: float, size: int = 12) -> list[str]:
    limit = max(8, int(width / (CH * size / 12)))
    rows, row = [], ""
    for word in str(text).split():
        if row and len(row) + 1 + len(word) > limit:
            rows.append(row)
            row = word
        else:
            row = f"{row} {word}".strip()
    if row:
        rows.append(row)
    return rows or [""]


def _fmt_rate(v) -> str:
    return f"{v:g}/s"


def draw_containers(m: dict) -> tuple[str, str, list[str]]:
    claim = "Containers: only the web app publishes a port; every other service sits on the internal network."
    s = Svg("arch-containers", claim)
    web = next(x for x in m["services"] if x["published"])
    others = [x for x in m["services"] if x is not web]
    pub = web["published"][0]
    ports = " / ".join(f"{e['id']} :{e['port']}" for e in m["environments"])
    # browser and web (left column)
    s.rect(10, 20, 150, 56, "mm-box mm-box-soft")
    s.text(85, 43, "Browser", "mm-t mm-strong", "middle")
    s.text(85, 61, "PC, phone (Tailscale)", "mm-t mm-small mm-muted", "middle")
    s.edge(85, 76, 85, 132, f"{pub['host']}", lx=92, ly=94)
    for i, e in enumerate(m["environments"]):
        s.text(92, 108 + i * 13, f"{e['id']} :{e['port']}", "mm-t mm-small mm-muted")
    s.rect(10, 136, 150, 100, "mm-box mm-box-accent")
    s.text(85, 158, f"{web['name']} :{web['port'] or pub['container_port']}", "mm-t mm-strong", "middle")
    s.lines(85, 178, web["does"], 136, "mm-t mm-small mm-muted", step=15, anchor="middle")
    # internal network zone with the services (middle column)
    row_h, top = 80, 20
    zone_h = len(others) * row_h + 34
    s.rect(196, top, 262, zone_h, "mm-zone")
    s.text(206, top + 16, "internal network: no published port", "mm-t mm-small mm-muted")
    y_of = {}
    for i, svc in enumerate(others):
        y = top + 28 + i * row_h
        y_of[svc["name"]] = y
        cls = "mm-box mm-box-soft" if svc["on_demand"] else "mm-box"
        s.rect(206, y, 242, row_h - 8, cls)
        tag = "on demand" if svc["on_demand"] else ("capture" if svc["capture"] else "")
        title = f"{svc['name']}" + (f" :{svc['port']}" if svc["port"] else " (no port)")
        s.text(214, y + 17, title, "mm-t mm-strong")
        if tag:
            s.text(440, y + 17, tag, "mm-t mm-small mm-muted", "end")
        s.lines(214, y + 34, svc["does"], 226, "mm-t mm-small mm-muted", step=15)
    # web -> the services it calls
    for name in web["calls"]:
        if name in y_of:
            s.edge(160, 182, 204, y_of[name] + 24)
    # Kite and Ollama (right column)
    kite_y = top + 28
    kite_h = max(120, (max(y_of[x["name"]] for x in others if x["kite_egress"]) - kite_y) + 48)
    s.rect(496, kite_y, 94, kite_h, "mm-box mm-box-crit")
    s.text(543, kite_y + 22, "Kite", "mm-t mm-title", "middle")
    s.text(543, kite_y + 40, "(Zerodha)", "mm-t mm-small mm-muted", "middle")
    s.text(543, kite_y + 64, "reads only,", "mm-t mm-small mm-crit-text", "middle")
    s.text(543, kite_y + 80, "no orders", "mm-t mm-small mm-crit-text", "middle")
    for svc in others:
        if svc["kite_egress"]:
            s.edge(448, y_of[svc["name"]] + 24, 494, y_of[svc["name"]] + 24, cls="mm-edge mm-edge-crit")
    ai = next((x for x in others if x["ollama_egress"]), None)
    if ai:
        y = y_of[ai["name"]]
        s.rect(496, y, 94, row_h - 8, "mm-box mm-box-soft")
        s.text(543, y + 17, "Ollama", "mm-t mm-strong", "middle")
        s.text(543, y + 34, "on the PC :11434", "mm-t mm-small mm-muted", "middle")
        s.edge(448, y + 24, 494, y + 24)
    s.text(470, top + zone_h + 16, "red = Kite egress network (kite-egress)", "mm-t mm-small mm-muted", "end")
    height = top + zone_h + 28
    legend = [
        f"Only {web['name']} publishes a port: {pub['host']}:{' / '.join(str(e['port']) for e in m['environments'])} "
        f"on the PC -> {pub['container_port']} in the container ({ports}).",
        f"Services on the internal network: " + ", ".join(
            f"{x['name']}" + (f" :{x['port']}" if x["port"] else "") for x in others) + ".",
        "Kite egress: " + ", ".join(x["name"] for x in others if x["kite_egress"]) + "; AI egress (Ollama): "
        + (", ".join(x["name"] for x in others if x["ollama_egress"]) or "none") + ".",
        "Browser routes: " + ", ".join(m["flow"]["proxies"]) + " (reads), /api/service-write/* (writes, token added "
        "by the web server).",
    ]
    return s.render(height), claim, legend


def draw_flow(m: dict) -> tuple[str, str, list[str]]:
    f = m["flow"]
    claim = "Market data: Kite REST through market-data's one queue, the one WebSocket in collector, into ideas, trades and the web."
    s = Svg("arch-flow", claim)
    # Kite (row 1)
    lim = "; ".join(f"{x['family']} {_fmt_rate(x['limit_per_second'])} (we use {_fmt_rate(x['target_per_second'])})"
                    for x in f["limits"])
    rows = wrap("REST limits: " + lim, 560, 12)
    h1 = 46 + 16 * len(rows) + 10
    s.rect(10, 10, 580, h1, "mm-box mm-box-crit")
    s.text(20, 30, "Kite (one API key, every service shares it)", "mm-t mm-title")
    for i, row in enumerate(rows):
        s.text(20, 50 + 16 * i, row, "mm-t mm-small")
    s.text(20, 50 + 16 * len(rows), f"WebSocket: {f['ws']['connections']} connection, {f['ws']['mode']} mode, up to "
                                    f"{f['ws']['watch_max']} instruments watched", "mm-t mm-small")
    # owners (row 2)
    y2, h2 = 10 + h1 + 46, 112
    s.rect(10, y2, 186, h2, "mm-box mm-box-accent")
    s.text(18, y2 + 18, "market-data", "mm-t mm-strong")
    s.lines(18, y2 + 37, "one queue per limit class, day-piece history cache, quotes from the stream first", 172,
            "mm-t mm-small mm-muted", step=15)
    s.rect(207, y2, 186, h2, "mm-box mm-box-accent")
    s.text(215, y2 + 18, "collector", "mm-t mm-strong")
    s.lines(215, y2 + 37, f"the one WebSocket: ticks -> 1-minute bars; leases up to {f['ws']['lease_max_contracts']} "
                          f"option contracts; signals {f['signal_mode']}-only", 172, "mm-t mm-small mm-muted", step=15)
    s.rect(404, y2, 186, h2, "mm-box")
    s.text(412, y2 + 18, "broker", "mm-t mm-strong")
    s.lines(412, y2 + 37, f"login + account reads (positions, orders, GTTs, margins); {len(f['direct_callers'])} named "
                          f"direct callers to move", 172, "mm-t mm-small mm-muted", step=15)
    mid = 10 + h1 + 27
    s.edge(103, 10 + h1, 103, y2 - 2, "quote, history", cls="mm-edge mm-edge-crit", lx=109, ly=mid)
    s.edge(300, 10 + h1, 300, y2 - 2, "ticks", cls="mm-edge mm-edge-crit", lx=306, ly=mid)
    s.edge(497, 10 + h1, 497, y2 - 2, "account reads", cls="mm-edge mm-edge-crit", lx=491, ly=mid, anchor="end")
    # ideas + trades (row 3)
    y3, h3 = y2 + h2 + 64, 92
    s.rect(10, y3, 383, h3, "mm-box mm-box-accent")
    s.text(18, y3 + 18, "ideas", "mm-t mm-strong")
    chips = ["ideas", "risk gate", "approval inbox"]
    for i, chip in enumerate(chips):
        cx = 18 + i * 124
        s.rect(cx, y3 + 30, 112, 26, "mm-box mm-box-soft", rx=4)
        s.text(cx + 56, y3 + 47, chip, "mm-t mm-small", "middle")
        if i:
            s.edge(cx - 12, y3 + 43, cx - 2, y3 + 43)
    s.text(18, y3 + 78, f"option bars: {f['option_bars_source']} (stream after a replay proof)", "mm-t mm-small mm-muted")
    s.rect(404, y3, 186, h3, "mm-box")
    s.text(412, y3 + 18, "trades", "mm-t mm-strong")
    s.lines(412, y3 + 37, f"your positions, stop and target checks; account reads: {f['account_reads']}", 172,
            "mm-t mm-small mm-muted", step=15)
    mid = y2 + h2 + 26
    s.edge(103, y2 + h2, 103, y3 - 2, "quotes, chains, bars", lx=109, ly=mid)
    s.edge(250, y2 + h2, 250, y3 - 2, "ticks, bars, leases", lx=256, ly=mid)
    s.edge(497, y2 + h2, 497, y3 - 2, "positions, fills", lx=503, ly=mid)
    s.edge(380, y2 + h2, 440, y3 - 2, "order updates", lx=410, ly=mid + 26, anchor="end")
    s.edge(404, y3 + 70, 395, y3 + 70)
    s.text(398, y3 + h3 + 16, "inbox events", "mm-t mm-small mm-muted", "middle")
    # web (row 4)
    web_rows = [f"one event stream per browser: {f['event_stream']} (push first, polls as the safety net)",
                f"live prices: {f['price_stream']} (broker, unbuffered)"]
    lines = [r for row in web_rows for r in wrap(row, 560, 12)]
    y4, h4 = y3 + h3 + 54, 30 + 16 * len(lines)
    s.rect(10, y4, 580, h4, "mm-box mm-box-accent")
    s.text(18, y4 + 18, "web (data hub)", "mm-t mm-strong")
    for i, row in enumerate(lines):
        s.text(18, y4 + 38 + 16 * i, row, "mm-t mm-small mm-muted")
    s.edge(200, y3 + h3, 200, y4 - 2, "events, cards", lx=206, ly=y3 + h3 + 30)
    s.edge(497, y3 + h3, 497, y4 - 2, "trades", lx=503, ly=y3 + h3 + 30)
    height = y4 + h4 + 10
    legend = [
        "One API key for every service; the limiter spaces calls below Kite's limits: " + "; ".join(
            f"{x['family']} {_fmt_rate(x['limit_per_second'])} (target {_fmt_rate(x['target_per_second'])})" for x in f["limits"])
        + f" (source: {f['limits_source']['url']}, retrieved {f['limits_source']['retrieved']}).",
        f"Market REST owner: {', '.join(f['gateway_owner'])}. The one WebSocket: collector ({f['ws']['connections']} "
        f"connection, watch cap {f['ws']['watch_max']}, bar leases {f['ws']['lease_max_contracts']}, lease {f['ws']['lease_ttl_s']} s).",
        f"Named direct Kite callers still to move to the owner ({len(f['direct_callers'])}): "
        + ", ".join(Path(x["path"]).name for x in f["direct_callers"]) + ".",
        f"Switches now: option bars from {f['option_bars_source']}; trades' account reads {f['account_reads']}; "
        f"collector signals {f['signal_mode']}.",
    ]
    return s.render(height), claim, legend


def draw_stores(m: dict) -> tuple[str, str, list[str]]:
    claim = "Stores: which service writes each Docker volume, what it holds and how long it is kept."
    s = Svg("arch-stores", claim)
    y = 10
    for vol in m["volumes"]:
        rows = vol["stores"] or [{"name": row, "keep": ("not copied (cache)" if not vol["copied"] else "") if not i else ""}
                                 for i, row in enumerate(wrap(vol["why"], 420, 12))]
        head, step = 42, 17
        h = head + len(rows) * step + 6
        s.rect(10, y, 580, h, "mm-box" + ("" if vol["stores"] else " mm-box-soft"))
        s.text(18, y + 17, vol["key"], "mm-t mm-strong")
        writes = "writes: " + (", ".join(vol["writers"]) or "-")
        reads = ("  ·  reads only: " + ", ".join(vol["readers"])) if vol["readers"] else ""
        s.text(582, y + 17, (writes + reads), "mm-t mm-small mm-muted", "end")
        s.parts.append(f'<line class="mm-rule" x1="18" y1="{y + 26}" x2="582" y2="{y + 26}" stroke="currentColor" '
                       f'stroke-opacity="0.25"/>')
        for i, st in enumerate(rows):
            ty = y + head + i * step
            name = st["name"] if not vol["stores"] else wrap(st["name"], 300, 12)[0]
            s.text(18, ty, name, "mm-t mm-small")
            s.text(582, ty, st["keep"], "mm-t mm-small mm-muted", "end")
        y += h + 8
    b = m["backups"]
    n = s.lines(10, y + 10, f"Copies: hourly safety copy {b['safety']['window_ist'][0]}-{b['safety']['window_ist'][1]} "
                            f"(keep {b['safety']['keep']}); after-close copy at {', '.join(b['after_close']['times_ist'])} "
                            f"(keep {b['after_close']['keep_days']} days).", 580, "mm-t mm-small mm-muted", step=16)
    height = y + 10 + 16 * n
    total = len({st["id"] for v in m["volumes"] for st in v["stores"]})
    legend = [
        f"{len(m['volumes'])} Docker volumes, {total} stores (storage_stores.json); the System > Storage page shows "
        "their sizes and first / last day.",
        "Retention values are read from their setting at generation time; 'kept forever' means no rule deletes it.",
        "Secrets (Kite env file, service token, AI client token) stay in host folders mounted read-only, never in a volume copy.",
    ]
    return s.render(height), claim, legend


def draw_batches(m: dict) -> tuple[str, str, list[str]]:
    sch = m["schedule"]
    claim = "Batches: the jobs container's day, the evening chain after the close and the night chain, in run order."
    s = Svg("arch-batches", claim)
    x0, x1 = 20, 580
    px = (x1 - x0) / (24 * 60)

    def X(hhmm):
        return round(x0 + _minutes(hhmm) * px, 1)

    # day strip
    s.text(10, 18, f"One weekday (IST), {_era_span(sch['era_valid_from'], sch['era_valid_to'])}", "mm-t mm-strong")
    y = 30
    bo = sch["kite_history_blackout_ist"]
    s.rect(X(bo["start"]), y, X(bo["end"]) - X(bo["start"]), 26, "mm-box mm-box-crit", rx=3)
    s.text((X(bo["start"]) + X(bo["end"])) / 2, y + 17, "no heavy jobs", "mm-t mm-small",
           "middle")
    s.rect(x0, y, x1 - x0, 26, "mm-zone", rx=3)
    rec = sch["recorder"]
    s.rect(X(rec["start_ist"]), y + 31, X(rec["stop_ist"]) - X(rec["start_ist"]), 16, "mm-box mm-box-soft", rx=3)
    s.text((X(rec["start_ist"]) + X(rec["stop_ist"])) / 2, y + 43, "session recorder", "mm-t mm-small", "middle")
    for t in sch["ban_list_slots_ist"]:
        s.parts.append(f'<line class="mm-edge" x1="{X(t)}" y1="{y + 50}" x2="{X(t)}" y2="{y + 60}" stroke="currentColor"/>')
    s.text(X(sch["ban_list_slots_ist"][0]) - 4, y + 59, f"ban list x{len(sch['ban_list_slots_ist'])}", "mm-t mm-small mm-muted",
           "end")
    for t in sch["batch_slots_ist"]:
        s.parts.append(f'<line class="mm-edge-strong" x1="{X(t)}" y1="{y - 4}" x2="{X(t)}" y2="{y + 30}" '
                       f'stroke="currentColor" stroke-width="2"/>')
    for h in range(0, 25, 3):
        hx = round(x0 + h * 60 * px, 1)
        s.text(hx, y + 76, f"{h:02d}", "mm-t mm-small mm-muted", "middle")
    s.text(10, y + 94, "thick tick: the after-close chain starts " + ", ".join(sch["batch_slots_ist"])
           + " (one pass, each job when the one before it ends)", "mm-t mm-small mm-muted")
    # T-2185: every later era with the date it starts and the times that change with it
    y += 94
    for era in sch["coming_eras"]:
        y += 18 * s.lines(10, y + 18, _coming_words(era), 580, "mm-t mm-small mm-strong", step=18)
    # run order lists
    y += 34
    # T-2063: one chain, one list in run order; 'heavy' = a night-hold job (never inside the morning hold)
    s.text(10, y, f"The after-close chain (close {sch['close_ist']}), in run order", "mm-t mm-strong")
    y += 8
    for j in m["jobs"]:
        y += 18
        s.text(14, y, f"{j['order']:>2}", "mm-t mm-small mm-muted")
        s.text(34, y, j["due_ist"], "mm-t mm-small")
        s.text(76, y, j["name"], "mm-t mm-small mm-strong")
        s.text(252, y, j["words"], "mm-t mm-small mm-muted")
        if j["when"] == "heavy":
            s.text(548, y, "heavy", "mm-t mm-small mm-muted", "end")
        if j["kite_heavy"]:
            s.text(588, y, "Kite", "mm-t mm-small mm-crit-text", "end")
    y += 28
    height = y - 6
    legend = [
        "One pass runs the jobs in the order listed, each when the one before it ends; a missed job is caught up for up to "
        f"{sch['recovery_sessions']} past sessions.",
        "'Kite' = Kite-heavy: never started inside the live window "
        f"{sch['live_window_ist'][0]}-{sch['live_window_ist'][1]}; heavy jobs never start in the morning hold.",
        f"The F&O ban list is downloaded {len(sch['ban_list_slots_ist'])} times a weekday; the session recorder runs "
        f"{rec['start_ist']}-{rec['stop_ist']} (restarted at most {rec['max_starts']} times).",
        f"Times of session era {sch['schedule_era']}, {_era_span(sch['era_valid_from'], sch['era_valid_to'])}: the era "
        f"in force on {_day_words(sch['reference_day'])}, the day the session schedule was last verified."
        + "".join(f" {_coming_words(era)}" for era in sch["coming_eras"]),
    ]
    return s.render(height), claim, legend


def draw_environments(m: dict) -> tuple[str, str, list[str]]:
    claim = "Two environments: the live app logs in to Kite; the local copy runs the same images on replay data and cannot."
    s = Svg("arch-envs", claim)
    envs = m["environments"]
    col = 580 // len(envs)
    for i, env in enumerate(envs):
        x = 10 + i * col
        live = env["kite_login"]
        s.rect(x, 10, col - 10, 150, "mm-box" + (" mm-box-accent" if live else ""))
        s.text(x + 10, 30, ("live app" if live else "local copy") + f" ({env['id']})", "mm-t mm-title")
        rows = [env["url"], f"project {env['name']}, images :{env['image_tag']}", f"market data: {env['market_source']}",
                f"host folder: {env['data_dir']}"]
        for r, row in enumerate(rows):
            s.text(x + 10, 52 + r * 18, row, "mm-t mm-small" if r else "mm-t mm-strong")
        cx = x + (col - 10) / 2
        if live:
            s.edge(cx, 160, cx, 196, "Kite login", cls="mm-edge mm-edge-crit", lx=cx + 6, ly=182)
        else:
            s.parts.append(f'<line class="mm-edge mm-edge-crit" x1="{cx}" y1="160" x2="{cx}" y2="190" '
                           f'stroke="currentColor" stroke-dasharray="3 3"/>')
            s.text(cx - 8, 182, "Kite login refused (role dev)", "mm-t mm-small mm-crit-text", "end")
    s.rect(10, 198, 580, 30, "mm-box mm-box-crit")
    s.text(300, 218, "Kite: one session per API key, so only the live app may log in", "mm-t mm-small", "middle")
    legend = [
        " · ".join(f"{e['id']}: {e['url']} ({e['name']}, Kite login {'yes' if e['kite_login'] else 'refused'})" for e in envs) + ".",
        "Both run the same compose file; a port changes only in deploy/docker/environments.json.",
        "Test builds (precheck, gate, targeted Playwright) use free ports and mocked data; they are not an environment.",
    ]
    return s.render(238), claim, legend


DIAGRAMS = (
    ("1-containers", "Containers and ports", draw_containers),
    ("2-market-data-flow", "Market-data flow", draw_flow),
    ("3-stores", "Stores and retention", draw_stores),
    ("4-batches", "The after-close chain of batches", draw_batches),
    ("5-environments", "The two environments", draw_environments),
)


def build() -> dict[str, str]:
    """{file name: content} for every generated file (identical in both output folders)."""
    m = model()
    files, diagrams = {}, []
    for ident, title, draw in DIAGRAMS:
        svg, claim, legend = draw(m)
        files[f"{ident}.svg"] = svg
        diagrams.append({"id": ident, "title": title, "claim": claim, "file": f"{ident}.svg", "legend": legend, "svg": svg})
    parts = [{"name": x["name"], "port": x["port"], "does": x["does"], "on_demand": x["on_demand"], "capture": x["capture"],
              "restart": x["restart"]} for x in m["services"]]
    summary = {**m, "diagrams": diagrams, "parts": parts}
    files["architecture.json"] = json.dumps(summary, indent=1, ensure_ascii=False) + "\n"
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed files, write nothing")
    args = parser.parse_args(argv)
    files = build()
    stale = []
    for out in OUT_DIRS:
        for name, content in files.items():
            path = out / name
            current = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else None
            if current != content:
                stale.append(path.relative_to(ROOT).as_posix())
                if not args.check:
                    out.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content.encode("utf-8"))
        extra = sorted(p.name for p in out.glob("*") if p.name not in files) if out.exists() else []
        for name in extra:
            stale.append((out / name).relative_to(ROOT).as_posix() + " (not generated)")
            if not args.check:
                (out / name).unlink()
    if args.check:
        if stale:
            print("STALE architecture diagrams (run python scripts/architecture_diagrams.py):\n  " + "\n  ".join(stale))
            return 1
        print(f"architecture diagrams up to date ({len(files)} files x {len(OUT_DIRS)} folders)")
        return 0
    print(f"wrote {len(stale)} file(s)" if stale else "architecture diagrams already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
