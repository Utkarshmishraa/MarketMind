"""One parsed copy per config file content (T-1515 / T-1509, owner 23 Oct 2026: "response time of each page is too
slow").

The config readers parsed their YAML again on every call: ~50 YAML parses per Desk refresh and its reads, and an ideas
fast pass spent ~75 % of its time in YAML (profiled on the run_day sandbox fixture). Here a file's text is still read on
every call, so an edit applies on the very next call with no restart, but it is parsed only when that text changed.

T-2803 (5 Nov 2026, named by the T-2677 loop-stall replay): every call used to hand back ``copy.deepcopy`` of the parse
(memo dict and type dispatch per node: 0.11 ms for ideas.yaml, 4.9 ms for the 430 KB settings registry per call). Now the
parse is kept once as a READ-ONLY tree (``ConfigDict`` / ``ConfigList``: dict / list subclasses whose every mutating
method raises ``TypeError``), and

* ``load_yaml`` / ``parse_yaml`` give each caller its own plain ``dict`` / ``list`` copy, built by a copier that knows
  the only types ``yaml.safe_load`` makes (scalars, dates and bytes are immutable and shared; ~5x cheaper than
  deepcopy). A caller may change its copy; nobody else sees it (unchanged contract, same values and types).
* ``load_yaml_view`` / ``parse_yaml_view`` give the shared tree itself, no copy at all, for readers that only read.
  A caller that tries to change it gets ``TypeError`` instead of corrupting every other caller's config;
  ``copy.deepcopy(view)`` / ``thaw(view)`` give a plain mutable copy.

A YAML anchor / alias makes one node appear twice; both trees keep that sharing exactly as ``deepcopy`` did.

Same errors as ``yaml.safe_load(Path(path).read_text(encoding="utf-8"))``: OSError, UnicodeDecodeError, yaml.YAMLError.
PyYAML is imported on first use (some report paths run without it and never call this). Shared by every Python service
that imports it (ideas, trades, jobs, market-data, backtest); no service imports."""
from __future__ import annotations

import copy
import os
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

_ATOMS = frozenset({str, int, float, bool, type(None), bytes, date, datetime})   # immutable: shared, never copied


def _read_only(self, *args, **kwargs):
    raise TypeError("read-only config view (config_cache, T-2803): take a copy first "
                    "(config_cache.load_yaml / thaw(view) / copy.deepcopy(view))")


class ConfigDict(dict):
    """A read-only mapping of a shared parse. ``isinstance(x, dict)``, ``json.dumps`` and every read work as on a dict."""
    __slots__ = ()
    __setitem__ = __delitem__ = __ior__ = clear = pop = popitem = setdefault = update = _read_only

    def __copy__(self):
        return dict(self)

    def __deepcopy__(self, memo):
        return thaw(self)

    def __reduce__(self):
        return (dict, (thaw(self),))


class ConfigList(list):
    """A read-only list of a shared parse."""
    __slots__ = ()
    __setitem__ = __delitem__ = __iadd__ = __imul__ = append = extend = insert = pop = remove = clear = sort = \
        reverse = _read_only

    def __copy__(self):
        return list(self)

    def __deepcopy__(self, memo):
        return thaw(self)

    def __reduce__(self):
        return (list, (thaw(self),))


def _freeze(value: Any, memo: dict, shared: list) -> Any:
    t = type(value)
    if t in _ATOMS:
        return value
    seen = memo.get(id(value))
    if seen is not None:
        shared.append(True)   # an alias: the copies must keep the sharing (memo in thaw)
        return seen[0]
    if t is dict:
        out = ConfigDict((k, _freeze(v, memo, shared)) for k, v in value.items())
    elif t is list:
        out = ConfigList(_freeze(v, memo, shared) for v in value)
    elif t is set:
        out = frozenset(value)   # !!set: members are hashable, so immutable already
    else:
        out = copy.deepcopy(value)   # no other type comes out of safe_load; kept private, copied on every read
    memo[id(value)] = (out, value)   # keep the source alive so its id is not reused during the walk
    return out


def _thaw(value: Any, memo: dict | None) -> Any:
    t = type(value)
    if t in _ATOMS:
        return value
    if memo is not None:
        seen = memo.get(id(value))
        if seen is not None:
            return seen
    if t is ConfigDict:
        if memo is None:
            return {k: v if type(v) in _ATOMS else _thaw(v, None) for k, v in value.items()}
        out = memo[id(value)] = {}
        for k, v in value.items():
            out[k] = _thaw(v, memo)
        return out
    if t is ConfigList:
        if memo is None:
            return [v if type(v) in _ATOMS else _thaw(v, None) for v in value]
        out = memo[id(value)] = []
        out.extend(_thaw(v, memo) for v in value)
        return out
    if t is frozenset:
        out = set(value)
    else:
        out = copy.deepcopy(value)
    if memo is not None:
        memo[id(value)] = out
    return out


def thaw(view: Any) -> Any:
    """A plain, mutable ``dict`` / ``list`` copy of a view (of any part of one)."""
    return _thaw(view, {})


class _Parsed:
    __slots__ = ("content", "tree", "aliased")

    def __init__(self, content: str | bytes, parsed: Any) -> None:
        shared: list = []
        self.content, self.tree = content, _freeze(parsed, {}, shared)
        self.aliased = bool(shared)

    def copy(self) -> Any:
        return _thaw(self.tree, {} if self.aliased else None)


_PARSED: dict[tuple[str, bool], _Parsed] = {}   # (key, content is bytes) -> the content and its read-only parse
_LOCK = threading.Lock()


def _parsed(content: str | bytes, key: str) -> _Parsed:
    slot = (key, isinstance(content, bytes))   # a bytes and a text reader of one file never evict each other
    with _LOCK:
        hit = _PARSED.get(slot)
    if hit is None or hit.content != content:
        import yaml
        hit = _Parsed(content, yaml.safe_load(content))
        with _LOCK:
            _PARSED[slot] = hit
    return hit


def parse_yaml(content: str | bytes, key: str) -> Any:
    """``yaml.safe_load(content)``, parsed once per (key, content); returns the caller's own plain copy."""
    return _parsed(content, key).copy()


def parse_yaml_view(content: str | bytes, key: str) -> Any:
    """``yaml.safe_load(content)``, parsed once per (key, content); returns the shared READ-ONLY tree (no copy)."""
    return _parsed(content, key).tree


def load_yaml(path: Path | str) -> Any:
    """The YAML file at ``path`` (UTF-8), parsed once per content; returns the caller's own plain copy."""
    source = Path(path)
    return parse_yaml(source.read_text(encoding="utf-8"), str(source))


def load_yaml_view(path: Path | str) -> Any:
    """The YAML file at ``path`` (UTF-8), parsed once per content; returns the shared READ-ONLY tree (no copy)."""
    source = Path(path)
    return parse_yaml_view(source.read_text(encoding="utf-8"), str(source))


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


def clear() -> None:
    with _LOCK:
        _PARSED.clear()
        _BY_STAT.clear()
