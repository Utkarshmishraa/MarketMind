from __future__ import annotations

from datetime import time
from hashlib import sha256
from pathlib import Path
from typing import Any

from config_cache import parse_yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"
# Top-level blocks the option lifecycle reads; copied into `staged` because the staged engine (and its callers)
# receive only that section.
SHARED_WITH_STAGED = ("ambiguous_bar_rule", "exits", "entry_timing", "relative_volume",   # T-876: relative_volume
                      "plan_exit")   # T-2348: flat by the plan exit (lifecycle.step_option, every option family)
# T-2348: the ONE plan exit time (early_exit.yaml time_stop.last_exit_ist, a shared.session anchor). The idea lifecycle
# reads it through params["plan_exit"]["spec"], so the card, the Tracker reminder and the engine's exit are one time.
EARLY_EXIT_PATH = DEFAULT_PATH.parent / "early_exit.yaml"
# Top-level blocks that change no idea, lifecycle, backtest cell or gate verdict (T-229 `monitoring:` holds approval
# lapse / link / UI timings). They are left out of the version hash, so tuning them keeps every idea's
# config_version and the T-225 backtest gate cache version (backtest.core.gate_store) unchanged.
UNVERSIONED_BLOCKS = ("monitoring",)
# T-1353 / T-1354: blocks that change only how an entry is routed (shown / held as information / an older idea
# withdrawn), never a backtest cell or gate verdict. They stay in each idea's config_version (provenance) but are left
# out of the T-225 gate cache version, so setting them does not invalidate the nightly backtest cache.
# T-1552: the option bar source switch and the stream leases choose where live bars come from, never a backtest cell
# (the nightly backtest reads recorded history), so they stay out of the gate cache version too.
ROUTING_ONLY_BLOCKS = ("direction_arbiter", "intraday_regime", "option_bars_source", "option_bars_lease",
                       "option_bars_lease_picks", "option_bars_pick_lease_max",   # T-2430
                       "ai_hidden",   # T-1082: a page switch, read only by the web app
                       "market_now", "card_readiness")   # T-2689 / T-2690: entry-card readiness (information only)


def versioned_bytes(raw: bytes, exclude: tuple[str, ...] = UNVERSIONED_BLOCKS) -> bytes:
    """``raw`` without the top-level ``exclude`` blocks and the comment / blank lines directly above each of them."""
    out: list[str] = []
    lines = raw.decode("utf-8").splitlines(keepends=True)
    i = 0
    while i < len(lines):
        line = lines[i]
        top = line[:1] not in (" ", "\t", "#", "\r", "\n") and ":" in line
        if top and line.split(":", 1)[0].strip() in exclude:
            while out and (not out[-1].strip() or out[-1].startswith("#")):
                out.pop()
            i += 1
            while i < len(lines) and (lines[i][:1] in (" ", "\t") or not lines[i].strip()):
                i += 1
            continue
        out.append(line)
        i += 1
    return "".join(out).encode("utf-8")


def config_version(raw: bytes) -> str:
    """The idea config version of ideas.yaml's bytes (every idea's provenance); no YAML parse (T-1669)."""
    return sha256(versioned_bytes(raw)).hexdigest()[:12]


def load_params(path: Path | None = None) -> dict[str, Any]:
    source = Path(path or DEFAULT_PATH)
    raw = source.read_bytes()
    params = parse_yaml(raw, str(source)) or {}   # T-1669: parsed once per content (config_cache), a copy per call
    params["config_version"] = config_version(raw)
    if isinstance(params.get("plan_exit"), dict):
        params["plan_exit"] = {**params["plan_exit"], "spec": plan_exit_spec()}
    if isinstance(params.get("staged"), dict):
        for key in SHARED_WITH_STAGED:
            if key in params:
                params["staged"].setdefault(key, params[key])
    return params


def quote_stale_seconds(params: dict | None = None) -> float:
    """T-2520: THE reader of the quote stale limit, ideas.yaml ``monitoring.quote_stale_seconds`` (settings registry
    alerts.quote_stale): the Desk's quote check, the monitor, the board's data chip and the config facts the pages read.
    ``params`` = an already loaded ideas.yaml (load_params() or the parsed file); None reads it. Missing, not a number
    or not > 0 raises ValueError with the reason: no code default, the caller fails closed and says why. The number is
    returned as written (120 stays 120 in a JSON answer)."""
    source = load_params() if params is None else params
    block = source.get("monitoring") if isinstance(source, dict) else None
    value = block.get("quote_stale_seconds") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"config/ideas.yaml monitoring.quote_stale_seconds must be a number > 0, got {value!r}")
    return value


def plan_exit_spec(path: Path | None = None) -> str:
    """T-2348: the plan exit time spec (early_exit.yaml ``time_stop.last_exit_ist``; 'INDEX.close'). A missing key fails
    (no code default: the plan exit has one owner)."""
    from config_cache import load_yaml
    return str((load_yaml(path or EARLY_EXIT_PATH) or {})["time_stop"]["last_exit_ist"])

STAGED_TIME_KEYS = ("earliest", "latest_watch", "idea_expiry")


def staged_time(staged: dict, key: str, day) -> time:
    """T-2500: a staged option time (``earliest`` / ``latest_watch`` / ``idea_expiry``) for session ``day``. The value is
    a shared.session anchor (e.g. 'CM_CAS.open+30m', 'CM_CAS.close-15m') resolved in that day's era, so a special or
    shortened session moves the window with it; a plain 'HH:MM' stays a labelled policy literal. No value or no
    schedule row for the day raises ValueError (callers fail closed; no code default)."""
    import shared.session
    value = (staged or {}).get(key)
    if value is None:
        raise ValueError(f"config/ideas.yaml staged.{key} is not set")
    resolved = shared.session.resolve_time(value, day)
    if resolved is None:
        raise ValueError(f"the session schedule has no time for staged.{key} {value!r} on {day}")
    return resolved


class QuoteAgeNotConfigured(ValueError):
    """ideas.yaml approval_quote.max_quote_age_seconds is missing or not a positive number: callers fail CLOSED."""


def quote_max_age_seconds(block: dict | None = None) -> float:
    """T-2500: THE live-quote age limit (seconds) of the option gate, the approval quote check, the stop watch and the
    reliability numbers: ideas.yaml ``approval_quote.max_quote_age_seconds`` and nothing else (the
    IDEAS_QUOTE_MAX_AGE_SECONDS variable is retired). ``block`` = an already loaded ``approval_quote`` mapping (the
    risk gate's context); otherwise the file, re-read when it changes. A missing, non-numeric or non-positive value
    raises QuoteAgeNotConfigured: no code default, so a bad config can never silently relax or hide the rule."""
    if block is None:
        from config_cache import load_yaml, memo_by_stat
        block = memo_by_stat(("ideas.approval_quote",), [DEFAULT_PATH],
                             lambda: dict((load_yaml(DEFAULT_PATH) or {}).get("approval_quote") or {}))
    value = block.get("max_quote_age_seconds") if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < float("inf"):
        raise QuoteAgeNotConfigured("config/ideas.yaml approval_quote.max_quote_age_seconds is missing or not a "
                                    "positive number")
    return float(value)
