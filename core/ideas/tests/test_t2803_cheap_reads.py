"""T-2803 (5 Nov 2026, named by the T-2677 loop-stall replay of the 4 Nov after-close copy): three costs on the hot
paths of the ideas process.

1. ``config_cache`` handed every caller ``copy.deepcopy`` of the parse (4.9 ms per settings-registry read). Now each
   caller still gets its own plain copy from a copier that knows the YAML types (~5x cheaper), and a read-only reader
   gets the shared parse itself as a read-only tree (no copy); nobody can change another caller's config.
2. FastAPI looked up each endpoint's source (``inspect.getsourcelines``) on that route's first request, on the loop;
   now once at start-up in a worker thread.
3. ``BarCacheStore.load`` restored the bar cache row by row (one sqlite3 step, i.e. one GIL hand-off, per bar); now one
   step per series (``ideas.sqlite_rows.rows_at_once``), same values and types.

No Kite, no network, no orders; SIMULATED bars only."""
from __future__ import annotations

import copy
import json
import pickle
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

import config_cache
from ideas.ideas.barcache import BarCache, BarCacheStore
from shared.session import IST
from shared.contracts.bar import Bar

CONFIG_DIR = Path(config_cache.__file__).resolve().parent / "config"


def _same(a, b) -> bool:
    """Equal AND of exactly the same types all the way down (a dict subclass is not a dict here)."""
    if type(a) is not type(b):
        return False
    if type(a) is dict:
        return list(a) == list(b) and all(_same(a[k], b[k]) for k in a)
    if type(a) is list:
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


# ── 1. config_cache ────────────────────────────────────────────────────────────────────────────────────────────

def test_t2803_a_config_read_never_deep_copies_and_gives_the_same_answer(monkeypatch):
    """Old code: every load_yaml / parse_yaml call ran copy.deepcopy over the whole parse."""
    config_cache.clear()
    text = "a: {b: [1, 2.5, x, null, true]}\nwhen: 2026-11-05\n"
    config_cache.parse_yaml(text, "t2803-a")   # parsed (and frozen) once

    def no_deepcopy(*_a, **_k):
        raise AssertionError("copy.deepcopy on a config read")
    monkeypatch.setattr(copy, "deepcopy", no_deepcopy)
    for _ in range(3):
        assert _same(config_cache.parse_yaml(text, "t2803-a"), yaml.safe_load(text))


@pytest.mark.parametrize("path", sorted(CONFIG_DIR.glob("*.yaml")), ids=lambda p: p.name)
def test_t2803_every_config_file_reads_back_exactly_as_safe_load(path):
    """Same values, same key order and the same plain types as yaml.safe_load, from the copy and from the view."""
    config_cache.clear()
    ref = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert _same(config_cache.load_yaml(path), ref)
    assert _same(config_cache.load_yaml(path), ref)          # the cached parse too
    view = config_cache.load_yaml_view(path)
    assert view == ref and _same(config_cache.thaw(view), ref) and _same(copy.deepcopy(view), ref)
    assert json.dumps(view, default=str, sort_keys=False) == json.dumps(ref, default=str, sort_keys=False)


def test_t2803_a_callers_change_never_reaches_another_caller(tmp_path):
    source = tmp_path / "risk.yaml"
    source.write_text("gate: {underlyings: [NIFTY], limits: {max: 2}}\n", encoding="utf-8")
    mine = config_cache.load_yaml(source)
    mine["gate"]["underlyings"].append("X")
    mine["gate"]["limits"]["max"] = 99
    mine["new"] = 1
    expected = {"gate": {"underlyings": ["NIFTY"], "limits": {"max": 2}}}
    assert config_cache.load_yaml(source) == expected
    assert config_cache.load_yaml_view(source) == expected
    assert type(mine) is dict and type(mine["gate"]["underlyings"]) is list


def test_t2803_the_view_is_one_shared_read_only_tree(tmp_path):
    """Old code had no view: every reader paid a deep copy. A view is the same object every time and refuses any change
    at any depth, so a read-only caller can never corrupt the parse every other caller reads."""
    source = tmp_path / "ideas.yaml"
    source.write_text("monitoring: {link: {families: [a, b]}, every: 30}\n", encoding="utf-8")
    view = config_cache.load_yaml_view(source)
    assert config_cache.load_yaml_view(source) is view
    assert isinstance(view, dict) and isinstance(view["monitoring"]["link"]["families"], list)
    inner, items = view["monitoring"], view["monitoring"]["link"]["families"]
    changes = [lambda: view.__setitem__("x", 1), lambda: view.pop("monitoring"), lambda: view.update(x=1),
               lambda: view.setdefault("x", 1), lambda: view.clear(), lambda: view.popitem(),
               lambda: inner.__delitem__("every"), lambda: inner.__ior__({"x": 1}),
               lambda: items.append("c"), lambda: items.extend(["c"]), lambda: items.insert(0, "c"),
               lambda: items.__setitem__(0, "c"), lambda: items.__delitem__(0), lambda: items.pop(),
               lambda: items.remove("a"), lambda: items.sort(), lambda: items.reverse(), lambda: items.clear(),
               lambda: items.__iadd__(["c"]), lambda: items.__imul__(2)]
    for change in changes:
        with pytest.raises(TypeError, match="read-only config view"):
            change()
    assert config_cache.load_yaml(source) == {"monitoring": {"link": {"families": ["a", "b"]}, "every": 30}}
    thawed = config_cache.thaw(view)
    thawed["monitoring"]["link"]["families"].append("c")      # a thawed copy is the caller's own
    assert view["monitoring"]["link"]["families"] == ["a", "b"]
    assert _same(pickle.loads(pickle.dumps(view)), {"monitoring": {"link": {"families": ["a", "b"]}, "every": 30}})
    assert type(copy.copy(view)) is dict and type(copy.copy(items)) is list


def test_t2803_an_edited_file_is_parsed_again_and_aliases_stay_shared(tmp_path):
    source = tmp_path / "a.yaml"
    source.write_text("base: &b {k: [1]}\nother: *b\n", encoding="utf-8")
    mine = config_cache.load_yaml(source)
    assert mine["base"] is mine["other"]                       # as deepcopy of the parse kept it
    view = config_cache.load_yaml_view(source)
    assert view["base"] is view["other"]
    source.write_text("base: {k: [2]}\n", encoding="utf-8")
    assert config_cache.load_yaml(source) == {"base": {"k": [2]}} and config_cache.load_yaml_view(source) is not view


def test_t2803_the_settings_overview_reads_the_registry_without_a_copy():
    """Old code: the overview deep-copied the 430 KB registry (~5 ms) on every read."""
    from ideas import settings_overview as so
    first = so.load_registry()
    assert so.load_registry() is first and isinstance(first["settings"], list)
    files = so.Files()
    assert files.load("core/config/ideas.yaml") is config_cache.load_yaml_view(files.resolve("core/config/ideas.yaml"))
    out = so.build_overview(registry=first, files=files)
    assert out["count"] == len(out["settings"]) > 0
    json.dumps(out, default=str)
    assert so.load_registry() is first


# ── 2. endpoint source lookup at start-up ─────────────────────────────────────────────────────────────────────

def _count_source_reads(monkeypatch) -> list:
    import fastapi.routing as fr
    # FastAPI keys its cache by id(function): a fresh one, so an id reused from another test's endpoint never hits
    monkeypatch.setattr(fr, "_endpoint_context_cache", {})
    calls: list = []
    real = fr.inspect.getsourcelines
    monkeypatch.setattr(fr.inspect, "getsourcelines", lambda obj: calls.append(obj) or real(obj))
    return calls


def test_t2803_warmed_routes_never_read_their_source_on_a_request(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas.http_perf import warm_endpoint_sources

    def build():
        app = FastAPI()

        def read_a():
            return {"a": 1}
        app.add_api_route("/a", read_a, methods=["GET"])   # a fixture route, not a service route (route counter)
        return app

    calls = _count_source_reads(monkeypatch)
    cold = build()
    with TestClient(cold) as c:
        assert c.get("/a").json() == {"a": 1}
    assert len(calls) == 1, "this FastAPI reads an endpoint's source on its first request (the step being warmed)"
    warm = build()
    assert warm_endpoint_sources(warm) >= 1 and len(calls) == 2
    with TestClient(warm) as c:
        assert c.get("/a").json() == {"a": 1}
    assert len(calls) == 2, "a warmed route read its source again on a request"


def test_t2803_the_ideas_app_has_every_route_looked_up_when_it_starts(tmp_path, monkeypatch):
    """Old code: only the routes the start-up warm happened to GET were looked up (on the loop); the rest waited for
    their first browser read."""
    import fastapi.routing as fr
    from fastapi.testclient import TestClient
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings

    monkeypatch.setenv("STARTUP_WARM_ENABLED", "false")
    app = create_app(replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url=None))
    with TestClient(app):
        calls = [getattr(getattr(r, "dependant", None), "call", None) for r in app.routes]
        calls = [c for c in calls if c is not None]
        missing = [getattr(c, "__name__", c) for c in calls if id(c) not in fr._endpoint_context_cache]
    assert len(calls) > 20 and missing == []


# ── 3. bar cache restore ───────────────────────────────────────────────────────────────────────────────────────

class _CountingConn:
    """The store's connection with every row sqlite3 hands back to Python counted (one step per row)."""

    def __init__(self, conn, counter: list) -> None:
        self._conn, self._counter = conn, counter

    def execute(self, *args):
        cur, counter = self._conn.execute(*args), self._counter

        class Cursor:
            def __iter__(self):
                for row in cur:
                    counter.append(1)
                    yield row

            def fetchone(self):
                row = cur.fetchone()
                counter.extend([1] if row is not None else [])
                return row

            def fetchall(self):
                rows = cur.fetchall()
                counter.extend([1] * len(rows))
                return rows
        return Cursor()

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _stored(tmp_path) -> tuple[BarCacheStore, date, BarCache]:
    day = date(2026, 11, 4)
    t0 = datetime(2026, 11, 4, 9, 15, tzinfo=IST)
    cache = BarCache(record=True)
    for token in (11, 22, 33):
        bars = [Bar(t0 + timedelta(minutes=k), 100 + k * 0.1, 101 + k, 99.5, 0.1 + 0.2 + k, k if k % 2 else float(k))
                for k in range(60)]
        cache.merge(token, "1m", t0, bars, replace=True)
    cache.merge(22, "5m", t0, [Bar(t0 + timedelta(minutes=5 * k), 7, 8.25, 6.5, 7.75, None) for k in range(6)],
                replace=True)                                   # a second interval of one token
    cache.merge(44, "5m", t0, [], replace=True)                # an answered empty series
    store = BarCacheStore(tmp_path / "bars.sqlite3")
    store.write(day, cache.take_pending())
    with store._connect() as conn:                              # rows the restore must skip, as it always did
        rows = [(11, "1m", (t0 - timedelta(minutes=1)).isoformat(), 1.0, 1.0, 1.0, 1.0, 1),   # before the series start
                (15, "1m", t0.isoformat(), 1.0, 1.0, 1.0, 1.0, 1),                              # no series row
                (99, "1m", t0.isoformat(), 1.0, 1.0, 1.0, 1.0, 1)]                              # past the last series
        conn.executemany("INSERT INTO bar_cache_bars (token, interval, ts, o, h, l, c, v) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         rows)
    return store, day, cache


def test_t2803_the_bar_cache_restores_in_a_few_steps_not_one_per_bar(tmp_path, monkeypatch):
    """Old code: one sqlite3 step per bar (189 stored bars -> 190+ rows handed to Python)."""
    from contextlib import contextmanager
    store, day, _cache = _stored(tmp_path)
    counter: list = []
    real = store._connect

    @contextmanager
    def counting():
        with real() as conn:
            yield _CountingConn(conn, counter)
    monkeypatch.setattr(store, "_connect", counting)
    loaded = store.load(day)
    assert sum(len(v[2]) for v in loaded.values()) == 186
    assert len(counter) <= 3, f"{len(counter)} rows stepped for 5 series (the day, the series list, one bars read)"


@pytest.mark.parametrize("per_read", [64, 3, 1])
def test_t2803_the_restore_gives_exactly_the_bars_and_types_stored(tmp_path, monkeypatch, per_read):
    store, day, cache = _stored(tmp_path)
    # one read, a split read, a read per series (old code: no such setting, raising=False)
    monkeypatch.setattr(BarCacheStore, "LOAD_SERIES_PER_READ", per_read, raising=False)
    loaded = store.load(day)
    assert list(loaded) == [(11, "1m"), (22, "1m"), (22, "5m"), (33, "1m"), (44, "5m")]
    for key, (since, rows, keys) in loaded.items():
        assert keys == cache._keys[key] and since == cache._since[key]
        for ts in keys:
            got, want = rows[ts], cache._bars[key][ts]
            fields = ("open", "high", "low", "close", "volume")
            assert got == want and [type(getattr(got, f)) for f in fields] == [type(getattr(want, f)) for f in fields]
            assert got.close == want.close                       # 0.1 + 0.2 + k: all 17 digits back
            assert got.ts.tzinfo is IST
    fresh = BarCache()
    assert fresh.install(loaded) == (5, 186)


@pytest.mark.parametrize("as_number", [True, False])
def test_t2803_reads_in_one_step_keep_every_value_exactly_in_both_real_forms(tmp_path, monkeypatch, as_number):
    """A REAL travels as a JSON number when this SQLite keeps its 17 digits (probed once), else as ["<text>"]; both give
    back exactly what a row-by-row read gives, also for +-inf (never a JSON number), integers, text and NULL."""
    import sqlite3
    from ideas import sqlite_rows
    monkeypatch.setattr(sqlite_rows, "_REAL_AS_NUMBER", None if as_number else False)
    conn = sqlite3.connect(tmp_path / "v.sqlite3")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, a, b TEXT)")
    values = [0.1 + 0.2, 123456789.12345679, 5e-324, 1e22, 11.0, 7, None, float("inf"), float("-inf"), 2.5e-07,
              "x", '["not an array"]', -3, 1.7976931348623157e308 / 3]
    conn.executemany("INSERT INTO t (id, a, b) VALUES (?, ?, ?)", [(n, v, f'["{n}"') for n, v in enumerate(values)])
    expected = [tuple(r) for r in conn.execute("SELECT a, b FROM t ORDER BY id")]
    got = sqlite_rows.tuples_at_once(conn, "t", ("a", "b"), order="id")
    assert got == expected and [type(x) for r in got for x in r] == [type(x) for r in expected for x in r]
    assert sqlite_rows.rows_at_once(conn, "t", ("a", "b"), order="id") == [{"a": a, "b": b} for a, b in expected]
    if as_number:
        assert sqlite_rows._REAL_AS_NUMBER is not None   # probed on first use
