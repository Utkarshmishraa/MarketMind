"""T-1830 prep: the shadow comparison that proves the market-data gateway account reads before MIA_KITE_GATEWAY_READS
is switched on. It never flips that switch.

While the switch is OFF and ``MIA_KITE_GATEWAY_SHADOW`` is on (default on), the Server samples holdings, trades,
orders and margins both ways: the direct read it uses today (``broker_positions._get_json``: the shared Kite limiter)
and the gateway read the switch would use (``insight_data_client.account``). At most every SAMPLE_SECONDS in the
session (market_state_service.scan_phase == "session") plus once after the close; nothing off-market or on a day the
calendar cannot verify; nothing while logged out. Read-only GETs: nothing orders anything.

Report: <server data dir>/reports/kite_gateway_shadow/<session>.json (host:
local-data/docker/server-state/reports/kite_gateway_shadow/). Counts and FIELD NAMES only: no account value, symbol,
id or amount is written or logged. Fields that move with the price between two reads seconds apart (PRICE_MOVING) are
counted apart and do not make a read "different". A read that differs is read once more both ways and is DIFFERENT
only when the second pair still differs (a fill between the two reads is a race, not a difference); both compares are
kept in the sample and ``settled_on_reread`` counts the races."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from shared.contracts import gateway_reads
from src.services import market_state_service

SHADOW_SWITCH = "MIA_KITE_GATEWAY_SHADOW"
NAMES = ("holdings", "trades", "orders", "margins")
SAMPLE_SECONDS = 900          # owner/lead 25 Oct: at most every 15 min in session (it doubles the account reads)
LOOP_SECONDS = 60             # how often the worker checks the plan
# key fields that pair the rows of a list read (no value is written, only whether a pair was found)
ROW_KEYS = {"holdings": ("exchange", "tradingsymbol"), "trades": ("trade_id",), "orders": ("order_id",)}
PRICE_MOVING = ("last_price", "close_price", "pnl", "day_change", "m2m", "live_balance", "unrealised", "realised",
                "exposure", "option_premium", "net", "opening_balance", "collateral", "utilised", "span")

_stop = threading.Event()
_worker: threading.Thread | None = None


def shadow_on(env=None) -> bool:
    """On unless set to 0 / false / no / off; never on while the gateway switch itself is on (nothing to compare)."""
    env = env if env is not None else os.environ
    if gateway_reads.on(env):
        return False
    return str(env.get(SHADOW_SWITCH, "1")).strip().lower() not in {"0", "false", "no", "off"}


MISSING = " (missing on one side)"   # a field present on one side only is never a price move


def _moving(field: str) -> bool:
    leaf = field.rsplit(".", 1)[-1]
    return not field.endswith(MISSING) and any(word in leaf for word in PRICE_MOVING)


def _diff_fields(a: Any, b: Any, prefix: str = "") -> set[str]:
    """Names of the fields whose values differ (nested dicts as dotted names; a list counts as one value)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out: set[str] = set()
        for key in set(a) | set(b):
            name = f"{prefix}.{key}" if prefix else str(key)
            if key not in a or key not in b:
                out.add(name + MISSING)
            else:
                out |= _diff_fields(a[key], b[key], name)
        return out
    return set() if a == b else {prefix or "(value)"}


def compare(name: str, direct: Any, gateway: Any) -> dict:
    """One read compared: counts, unpaired rows and differing field names (stable vs price-moving). No values."""
    if isinstance(direct, list) and isinstance(gateway, list):
        keys = ROW_KEYS.get(name, ())
        key = (lambda row: tuple(row.get(k) for k in keys)) if keys else (lambda row: json.dumps(row, sort_keys=True))
        d = {key(r): r for r in direct if isinstance(r, dict)}
        g = {key(r): r for r in gateway if isinstance(r, dict)}
        fields: set[str] = set()
        for k in set(d) & set(g):
            fields |= _diff_fields(d[k], g[k])
        unpaired = len(set(d) ^ set(g))
        counts = {"direct_count": len(direct), "gateway_count": len(gateway), "unpaired_rows": unpaired}
    else:
        fields = _diff_fields(direct, gateway)
        unpaired = 0
        counts = {"direct_count": int(direct is not None), "gateway_count": int(gateway is not None), "unpaired_rows": 0}
    stable = sorted(f for f in fields if not _moving(f))
    moving = sorted(f for f in fields if _moving(f))
    equal = not stable and not unpaired and counts["direct_count"] == counts["gateway_count"]
    return {"result": "EQUAL" if equal else "DIFFERENT", **counts, "fields_differing": stable,
            "price_moving_fields": moving}


def _reread(name: str, first: dict, direct_read: Callable[[str], Any], gateway_read: Callable[[str], Any]) -> dict:
    """T-1830: a DIFFERENT read is read once more both ways, so a fill landing between the direct and the gateway read
    (a race) is told apart from a real difference. Both compares are kept; the read is DIFFERENT only when the
    second pair still differs. A failed second read keeps the first answer and says so."""
    try:
        again = compare(name, direct_read(name), gateway_read(name))
    except Exception as exc:  # noqa: BLE001 - recorded (class name only); the first DIFFERENT stands
        return {**first, "first_read": dict(first), "reread": {"result": "REREAD_ERROR", "error_class": type(exc).__name__}}
    return {**again, "first_read": dict(first), "reread": dict(again), "settled_on_reread": again["result"] == "EQUAL"}


def sample(direct_read: Callable[[str], Any], gateway_read: Callable[[str], Any], now: datetime) -> dict:
    """One sample of every read. A logged-out / unconfigured direct read stops the sample (SKIPPED_LOGGED_OUT). A read
    that differs is re-read once (``_reread``)."""
    from src.services import broker_positions as bp
    reads: dict[str, dict] = {}
    for name in NAMES:
        try:
            direct = direct_read(name)
        except (bp.KiteUnconfigured, bp.KiteSessionInvalid):
            return {"at": now.isoformat(), "status": "SKIPPED_LOGGED_OUT", "reads": reads}
        except Exception as exc:  # noqa: BLE001 - recorded as the read's result (class name only), never hidden
            reads[name] = {"result": "DIRECT_ERROR", "error_class": type(exc).__name__}
            continue
        try:
            gateway = gateway_read(name)
        except Exception as exc:  # noqa: BLE001 - recorded as the read's result, never hidden
            reads[name] = {"result": "GATEWAY_ERROR", "error_class": type(exc).__name__,
                           "status": str(getattr(exc, "status", "") or "") or None}
            continue
        got = compare(name, direct, gateway)
        reads[name] = _reread(name, got, direct_read, gateway_read) if got["result"] == "DIFFERENT" else got
    return {"at": now.isoformat(), "status": "SAMPLED", "reads": reads}


def record(report_dir: Path, session: str, row: dict) -> dict:
    """Append one sample to the session report and refresh its per-read totals (equal / different / errors, and how
    often each field name differed)."""
    path = Path(report_dir) / f"{session}.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {"session": session, "ticket": "T-1830", "switch": gateway_reads.SWITCH, "samples": []}
    report["samples"].append(row)
    totals: dict[str, dict] = {}
    for s in report["samples"]:
        for name, got in (s.get("reads") or {}).items():
            t = totals.setdefault(name, {"equal": 0, "different": 0, "errors": 0, "settled_on_reread": 0,
                                         "fields_differing": {}})
            t["equal" if got["result"] == "EQUAL" else "different" if got["result"] == "DIFFERENT" else "errors"] += 1
            t["settled_on_reread"] += 1 if got.get("settled_on_reread") else 0
            for field in got.get("fields_differing") or []:
                t["fields_differing"][field] = t["fields_differing"].get(field, 0) + 1
    report["totals"] = totals
    report["skipped_logged_out"] = sum(1 for s in report["samples"] if s.get("status") == "SKIPPED_LOGGED_OUT")
    report["verdict"] = ("EQUAL" if totals and all(t["different"] == 0 and t["errors"] == 0 for t in totals.values())
                         else "DIFFERENT" if totals else "NO_SAMPLE")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=1), encoding="utf-8")
    tmp.replace(path)
    return report


def due(now: datetime, last_sample: float | None, after_close_done: str | None, mono: float) -> tuple[bool, bool]:
    """(sample now, this is the after-close sample) from the one session owner (market_state_service.scan_phase)."""
    phase = market_state_service.scan_phase(now)
    if phase == "session":
        return (last_sample is None or mono - last_sample >= SAMPLE_SECONDS), False
    if phase == "post_close":
        today = market_state_service.ist_today(now).isoformat()
        return after_close_done != today, True
    return False, False


def _direct(name: str) -> Any:
    import httpx

    from src.services import broker_positions as bp
    headers = bp._headers()
    with httpx.Client(timeout=15) as client:
        return bp._get_json(client, gateway_reads.ACCOUNT_PATHS[name], headers)


def _gateway(name: str) -> Any:
    from src.services import insight_data_client as gw
    return gw.account(name)


def report_dir() -> Path:
    from src.core.settings import get_settings
    return Path(get_settings().data_dir) / "reports" / "kite_gateway_shadow"


def run_once(state: dict, now: datetime | None = None, mono: float | None = None,
             direct_read: Callable = _direct, gateway_read: Callable = _gateway, out: Path | None = None) -> dict | None:
    """One worker step; returns the session report when it sampled."""
    now = now or datetime.now(timezone.utc)
    mono = time.monotonic() if mono is None else mono
    if not shadow_on():
        return None
    go, after_close = due(now, state.get("last"), state.get("after_close"), mono)
    if not go:
        return None
    session = market_state_service.ist_today(now).isoformat()
    if not market_state_service.kite_credentials_available():
        row = {"at": now.isoformat(), "status": "SKIPPED_LOGGED_OUT", "reads": {}}
    else:
        row = sample(direct_read, gateway_read, now)
    row["after_close"] = after_close
    state["last"] = mono
    if after_close and row["status"] == "SAMPLED":
        state["after_close"] = session
    return record(out or report_dir(), session, row)


def _single_worker(directory: Path):
    """One Server worker process samples (a lock file); others never do. None when another holds it."""
    try:
        import fcntl
    except ImportError:  # pragma: no cover - the Server runs on Linux
        return None
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(directory / ".sampler.lock", "w")   # noqa: SIM115 - held for the process lifetime
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def failure_detail(exc: BaseException) -> str:
    """T-3870: 'Type: message at file.py:line' (the innermost frame of the traceback), for the debug file. The message is
    the exception's own text; a sample holds no credentials, ids or amounts (the module header)."""
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    where = f" at {Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}" if tb is not None else ""
    return f"{type(exc).__name__}: {str(exc)[:300]}{where}"


def start() -> None:
    global _worker
    if (_worker and _worker.is_alive()) or not shadow_on():
        return
    lock = _single_worker(report_dir())
    if lock is None:
        return
    _stop.clear()

    def loop() -> None:
        state: dict = {"lock": lock}
        while not _stop.is_set():
            try:
                run_once(state)
            except Exception as exc:  # noqa: BLE001 - logged; a failed sample must not stop the Server
                state["last"] = time.monotonic()
                from src.core.logging_config import get_logger
                log = get_logger("server.gateway_shadow", component="KITE")
                log.event("kite_gateway_shadow_failed", error_class=type(exc).__name__)
                # T-3870 (17 Nov 08:02: 'error class AttributeError' and nothing else): the cause, with the file and line
                # it was raised at, goes to the debug file; the owner's line stays plain
                log.debug("kite_gateway_shadow_failed detail=%s", failure_detail(exc), exc_info=True)
            _stop.wait(LOOP_SECONDS)

    _worker = threading.Thread(target=loop, daemon=True, name="kite-gateway-shadow")
    _worker.start()


def stop() -> None:
    _stop.set()
