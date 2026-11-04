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
import os
import threading
from pathlib import Path
from typing import Any, Callable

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


_BY_STAT: dict[Any, tuple[tuple, Any]] = {}   # key -> (stat of every input file, value)
_BY_STAT_MAX = 32


def _stats(paths) -> tuple:
    out = []
    for p in paths:
        try:
            st = os.stat(p)
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def memo_by_stat(key, paths, compute: Callable[[], Any]) -> Any:
    """``compute()`` once per (size, mtime_ns) of every file in ``paths`` (a missing file counts as its own state), for an
    IMMUTABLE result derived only from those files (a hash, a version string). The stat is taken before computing, so an
    edit during a compute is seen on the next call; any edit to any input recomputes."""
    stamp = _stats(paths)
    with _LOCK:
        hit = _BY_STAT.get(key)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    value = compute()
    with _LOCK:
        if key not in _BY_STAT and len(_BY_STAT) >= _BY_STAT_MAX:
            _BY_STAT.pop(next(iter(_BY_STAT)))   # oldest key (tests that patch the compute make new keys)
        _BY_STAT[key] = (stamp, value)
    return value


def peek_by_stat(key) -> Any:
    """The last value ``memo_by_stat`` kept under ``key`` (whatever its files' state now), or None; never computes.
    For a hot read that must not wait on a build (T-2642 Part 8: the Desk's idea-type stages)."""
    with _LOCK:
        hit = _BY_STAT.get(key)
    return None if hit is None else hit[1]


def clear() -> None:
    with _LOCK:
        _PARSED.clear()
        _BY_STAT.clear()
