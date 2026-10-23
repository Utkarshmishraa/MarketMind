"""One parsed copy per config file content (T-1515 / T-1509, owner 23 Oct 2026: "response time of each page is too
slow").

The config readers parsed their YAML again on every call: ~50 YAML parses per Desk refresh and its reads, and an ideas
fast pass spent ~75 % of its time in YAML (profiled on the run_day sandbox fixture). Here a file's text is still read on
every call, so an edit applies on the very next call with no restart, but it is parsed only when that text changed.
Each caller gets its own deep copy, so a caller that changes its config dict never changes another caller's.

Same errors as ``yaml.safe_load(Path(path).read_text(encoding="utf-8"))``: OSError, UnicodeDecodeError, yaml.YAMLError.
PyYAML is imported on first use (some report paths run without it and never call this). Shared: no service imports."""
from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any

_PARSED: dict[tuple[str, bool], tuple[str | bytes, Any]] = {}   # (key, content is bytes) -> (content, parsed)
_LOCK = threading.Lock()


def parse_yaml(content: str | bytes, key: str) -> Any:
    """``yaml.safe_load(content)``, parsed once per (key, content); returns a deep copy."""
    slot = (key, isinstance(content, bytes))   # a bytes and a text reader of one file never evict each other
    with _LOCK:
        hit = _PARSED.get(slot)
    if hit is None or hit[0] != content:
        import yaml
        hit = (content, yaml.safe_load(content))
        with _LOCK:
            _PARSED[slot] = hit
    return copy.deepcopy(hit[1])


def load_yaml(path: Path | str) -> Any:
    """The YAML file at ``path`` (UTF-8), parsed once per content; returns a deep copy."""
    source = Path(path)
    return parse_yaml(source.read_text(encoding="utf-8"), str(source))


def clear() -> None:
    with _LOCK:
        _PARSED.clear()
