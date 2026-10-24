from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

from config_cache import parse_yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"
# Top-level blocks the option lifecycle reads; copied into `staged` because the staged engine (and its callers)
# receive only that section.
SHARED_WITH_STAGED = ("ambiguous_bar_rule", "exits", "entry_timing", "relative_volume")   # T-876: relative_volume
# Top-level blocks that change no idea, lifecycle, backtest cell or gate verdict (T-229 `monitoring:` holds approval
# lapse / link / UI timings). They are left out of the version hash, so tuning them keeps every idea's
# config_version and the T-225 backtest gate cache version (replay_lab.backtest.gate_store) unchanged.
UNVERSIONED_BLOCKS = ("monitoring",)
# T-1353 / T-1354: blocks that change only how an entry is routed (shown / held as information / an older idea
# withdrawn), never a backtest cell or gate verdict. They stay in each idea's config_version (provenance) but are left
# out of the T-225 gate cache version, so setting them does not invalidate the nightly backtest cache.
# T-1552: the option bar source switch and the stream leases choose where live bars come from, never a backtest cell
# (the nightly backtest reads recorded history), so they stay out of the gate cache version too.
ROUTING_ONLY_BLOCKS = ("direction_arbiter", "intraday_regime", "option_bars_source", "option_bars_lease")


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
    if isinstance(params.get("staged"), dict):
        for key in SHARED_WITH_STAGED:
            if key in params:
                params["staged"].setdefault(key, params[key])
    return params
