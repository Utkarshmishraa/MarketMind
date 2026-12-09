"""T-3273 (owner 8 Nov 2026, Backtest rebuild): the Backtest page's ONE prepared read per tab.

    GET /api/ideas/backtest/view/families        the families table, each family's detail and the details drawer
    GET /api/ideas/backtest/view/my-strategies   the owner's live setups and the day against his trades (owner only)
    GET /api/ideas/backtest/view/research-rules  the nightly research rule library
    GET /api/ideas/backtest/view/notebook        T-3774: the research notebook, one register of every rule tested or waiting
    GET /api/ideas/backtest/view/works           T-4333: "What works so far", every stored strategy result in one ranked list
    GET /api/ideas/backtest/view/run             tonight's run only (the header line of the Test a day / Test a setup tabs)

Root cause it fixes (page analysis 8 Nov: Backtest 61 files, three page reads plus one per tab, strategy-register 2.0 s):
every tab assembled its first view from several reads, and the register was rebuilt on every read. Each tab is now
assembled from PARTS kept in memory. A part is rebuilt only when what it is built from changes: the night run's kept
backtest answer and the paper ledger file (the register and the idea type stages), the night run's trades file (the
equity curves), the paper ledger and the setups file (My strategies). While a part is rebuilt the read is answered at
once from the last good build (``rebuilding`` names the parts); only the very first build of a process is waited for
(the start-up warm makes it, ideas/startup_warm.py), and the equity curves never hold a read. Every body carries
``run`` (tonight's run in one block) and ``parts`` (each part's state: OK, BUILDING, STALE, RETRYING or UNAVAILABLE
with its reason, so a part that cannot be read says so and never reads as empty; T-3545: a failed part is tried again
after a bounded backoff, see ``Part``).

Read only: no write in a GET; never an order, an approval, a gate or a size.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from config_cache import _stats
from ideas import ask_contract, backtest_view_parts as parts, backtest_works
from ideas.http_perf import KeptJson, off_loop_json

_log = logging.getLogger(__name__)
VIEW_PATH = "/api/ideas/backtest/view"
TABS = ("families", "my-strategies", "research-rules", "notebook", "works", "run")   # run: the header line only (Test a day / Test a setup)
OWNER_ONLY = "Only the owner's own browser can read My strategies."
REGISTER_MAX_AGE_S = 300.0   # the register's watched-signal counts move in session: rebuilt behind the read at most this often
RETRY_KEY = "backtest_view_retry"   # T-3545: config/ideas.yaml, a failed part's retry pacing
DEFAULT_RETRY = (60.0, 900.0)   # the fallback copy of that block, used only when the file is unreadable
FROM_DISK = ("kept on disk",)   # DB audit 17 Nov 2026: the stamp of a value read back from disk (never a current stamp)


class Part:
    """One kept piece of a tab: ``compute()`` once per ``stamp()``. A changed stamp is rebuilt in ONE background thread
    while reads get the last good value; the first build waits unless ``wait_first`` is False (then BUILDING).

    T-3545: a failed build is tried again on the SAME stamp after a bounded backoff (``retry`` = (first, max) seconds,
    config/ideas.yaml ``backtest_view_retry``: first, then doubled per failure, never longer than max), so a part whose
    source came back recovers without a changed input or a restart. States: OK; STALE (the last good value with its
    ``age_s``, the failure's ``reason`` and ``retry_in_s``); RETRYING (a retry is running now, with the last good value
    if any); UNAVAILABLE (no value: the reason and ``retry_in_s``); BUILDING (a first build that does not hold the read)."""

    def __init__(self, name: str, stamp: Callable[[], Any], compute: Callable[[], Any], wait_first: bool = True, *,
                 clock: Callable[[], float] = time.monotonic, retry: tuple[float, float] = DEFAULT_RETRY,
                 disk=None) -> None:
        self.name, self.stamp, self.compute, self.wait_first = name, stamp, compute, wait_first
        self.clock, self.retry, self.disk = clock, retry, disk
        self.lock = threading.Lock()
        self.kept: tuple[Any, Any, float] | None = None   # (stamp, value, built at)
        # DB audit 17 Nov 2026: a new process starts from the last build kept on disk (ideas.kept_on_disk, same code
        # build only), served at once as the last good value with its age while the first build of this process runs
        # behind it; it never counts as current (its stamp is FROM_DISK).
        got = disk.load(name) if disk is not None else None
        if got is not None:
            self.kept = (FROM_DISK, got[0], self.clock() - max(0.0, time.time() - got[1]))
        self.error: dict | None = None   # the last failed build: stamp, reason, attempts on that stamp, retry_at
        self.building: threading.Thread | None = None

    def _wait(self, attempts: int) -> float:
        first, most = self.retry
        return min(first * 2 ** (attempts - 1), most)

    def _run(self, stamp: Any) -> None:
        try:
            value = self.compute()
            with self.lock:
                self.kept, self.error = (stamp, value, self.clock()), None
            if self.disk is not None:
                self.disk.save(self.name, value)
        except Exception as exc:  # noqa: BLE001 - stated on the part, never an empty value
            now = self.clock()
            with self.lock:
                prev = self.error
                attempts = prev["attempts"] + 1 if prev is not None and prev["stamp"] == stamp else 1
                self.error = {"stamp": stamp, "reason": f"{type(exc).__name__}: {exc}", "attempts": attempts,
                              "retry_at": now + self._wait(attempts)}
            _log.warning("backtest_view_part_failed part=%s error=%s attempts=%d retry_in_s=%.0f", self.name,
                         type(exc).__name__, attempts, self._wait(attempts))
        finally:
            with self.lock:
                self.building = None

    def _due(self, stamp: Any, now: float) -> bool:
        """A build may start: never tried on this stamp, or its retry time has come (the caller holds the lock)."""
        return self.error is None or self.error["stamp"] != stamp or now >= self.error["retry_at"]

    def get(self) -> dict:
        stamp, now = self.stamp(), self.clock()
        with self.lock:
            kept, building = self.kept, self.building
            if kept is not None and kept[0] == stamp:
                return {"state": "OK", "value": kept[1]}
            first = kept is None and self.error is None and self.wait_first and building is None
            if not first and building is None and self._due(stamp, now):
                self.building = threading.Thread(target=self._run, args=(stamp,), daemon=True, name=f"backtest-view-{self.name}")
                self.building.start()
        if first:
            self._run(stamp)
            with self.lock:
                kept = self.kept
            if kept is not None:
                return {"state": "OK", "value": kept[1]}
        with self.lock:
            kept, error, building = self.kept, self.error, self.building
        return self._said(kept, error, building is not None, self.clock())

    @staticmethod
    def _said(kept, error, building: bool, now: float) -> dict:
        held = {"value": kept[1], "age_s": max(0, round(now - kept[2]))} if kept is not None else {}
        if error is not None and building:
            return {"state": "RETRYING", **held, "reason": error["reason"]}
        if error is not None:
            return {"state": "STALE" if held else "UNAVAILABLE", **held, "reason": error["reason"],
                    "retry_in_s": max(0, round(error["retry_at"] - now))}
        if held and kept[0] == FROM_DISK:   # honest: the last build of an earlier process, with its age
            return {"state": "OK", **held, "rebuilding": True, "kept_from": "disk"}
        if held:
            return {"state": "OK", "value": kept[1], "rebuilding": True}
        return {"state": "BUILDING", "reason": "being built now"}


def retry_settings(params: dict | None = None) -> tuple[float, float]:
    """T-3545: (first, max) seconds of a failed part's retry, config/ideas.yaml ``backtest_view_retry`` (settings registry
    ops.backtest_view_retry); DEFAULT_RETRY, said in the log, when the block is missing or out of range."""
    try:
        if params is None:
            from shared.contracts.ideas_params import load_params
            params = load_params()
        block = params[RETRY_KEY]
        first, most = float(block["first_seconds"]), float(block["max_seconds"])
        if not 5 <= first <= most <= 3600:
            raise ValueError(f"{RETRY_KEY} out of range: {block!r}")
        return first, most
    except Exception:  # noqa: BLE001 - plumbing: the fallback copy, said in the log
        _log.warning("backtest_view_retry_settings_unreadable", exc_info=True)
        return DEFAULT_RETRY


def _value(got: dict) -> Any:
    return got.get("value")   # OK, or STALE / RETRYING with the last good value


def _said(got: dict) -> dict:
    return {k: v for k, v in got.items() if k != "value"}


def my_view(ledger, today_counts: dict[str, int] | None = None) -> dict:
    """T-3144: the owner's live setups (config/my_strategies.yaml) and their forward results: the paper ledger's rows
    (written after the close) joined to each setup's grade (T-3233) and the library's nightly figure (T-3244)."""
    from ideas import my_strategies_day as day_store
    from ideas.ideas import my_strategies as my
    settings = my.load()
    forward = my.forward_results(day_store.ledger_rows(ledger))
    rows = []
    for s in settings.strategies:
        nightly = my.nightly_of(s.family)
        graded = my.library_grade(nightly, forward.get(s.family))   # T-3588: the one grade, the research library's
        rows.append({"id": s.id, "name": s.name, "family": s.family, "enabled": s.enabled and settings.enabled,
                     "grade": graded["grade"], "grade_word": graded["word"], "grade_label": graded["label"], "grade_forward": graded["forward"],
                     "direction": "breakout" if s.direction > 0 else "breakdown", "universe": s.universe,
                     "live_note": s.live_note, "weight": s.weight, "watchlist": None if s.watchlist is None else sorted(s.watchlist),
                     "timeframe_minutes": s.minutes, "average": s.config["ema"]["average"], "fast": s.config["ema"]["fast"],
                     "slow": s.config["ema"]["slow"], "evidence": s.evidence, "backtest": s.backtest,
                     "nightly": nightly, "market_tilt": my.market_tilt(forward.get(s.family), nightly),   # T-3205: a label, never a gate
                     "forward": forward.get(s.family), "today": (today_counts or {}).get(s.family, 0)})
    return {"line": settings.line, "enabled": settings.enabled, "strategies": rows, "problems": list(settings.problems),
            "basis": "Forward results: paper ideas with a recorded quote, after costs, from the paper ledger after each close. "
                     "Against the backtest figure: that figure is research; each setup's grade says what it found, joined to its forward record."}


def switched(rows: list[dict], file_on: bool, marks: dict | None = None) -> list[dict]:
    """T-3426: each setup row with its owner switch as it stands now (ideas.runtime_switches strategy.<FAMILY>: value, who,
    when, the value it replaced) laid over ``enabled``, and ``priority``: the one priority rule's backtest-edge entry
    (ideas.ideas.priority_list.backtest_listed: the research library's grade of the row, ``nightly``, joined to its ``forward``
    record; one per bet), or None. ``paper_only``: why the live lane holds the setup to paper, in plain words
    (family_standing.paper_reason; ``marks``: the paper only families), else None: a screen never says "Alerts on" for it."""
    from ideas import family_standing, runtime_switches
    from ideas.ideas import my_strategies as my, priority_list
    switches = runtime_switches.view()
    on = {}
    for s in rows:
        sw = switches.get(runtime_switches.STRATEGY_PREFIX + s["family"])
        on[s["family"]] = bool((sw["value"] if sw else s.get("enabled")) and file_on)
    grades = {s["family"]: my.library_grade(s.get("nightly"), s.get("forward")) for s in rows}
    listed = priority_list.backtest_listed(my.parse_file(), grades, on)
    cfg = family_standing.load()
    out = []
    for s in rows:
        word = grades[s["family"]]["word"] or my.NOT_GRADED   # the same word the lane's trigger carries
        sw = switches.get(runtime_switches.STRATEGY_PREFIX + s["family"])
        out.append({**s, "enabled": on[s["family"]], "priority": listed.get(s["family"]),
                    "paper_only": family_standing.paper_reason(cfg, marks or {}, s["family"], word),
                    "switch": {"name": runtime_switches.STRATEGY_PREFIX + s["family"], **{k: (sw or {}).get(k) for k in (
                        "value", "default", "source", "set_at", "set_by", "previous")}}})
    return out


class BacktestView:
    """The tabs' parts over one ideas process (``trading_db``: the paper ledger beside it; ``live``: the live idea
    store, for My strategies' ideas today and the register's watched signals)."""

    def __init__(self, trading_db: "str | Path", live=None, *, summary: Callable[[], Any] | None = None,
                 research: Callable[[], dict] | None = None, clock: Callable[[], float] = time.monotonic,
                 live_vs_kite: Callable[[], dict] | None = None) -> None:
        from ideas.paper_ledger import PaperLedger, ledger_path
        self.trading_db, self.live, self.clock = trading_db, live, clock
        self.ledger = PaperLedger(ledger_path(trading_db))
        self.ledger_file = ledger_path(trading_db)
        self.summary_now: dict | None = None
        self._summary = summary
        self._research = research
        self._live_vs_kite = live_vs_kite
        from ideas.kept_on_disk import DiskKept
        trading = Path(trading_db)
        self.disk = DiskKept(trading.with_name(f"{trading.stem}-kept-views"))
        paced = {"clock": clock, "retry": retry_settings(), "disk": self.disk}
        self.register = Part("register", self._register_stamp, self._register_build, **paced)
        self.curves = Part("curves", self._curves_stamp, self._curves_build, wait_first=False, **paced)
        self.mine = Part("my-strategies", self._mine_stamp, self._mine_build, **paced)
        self.works = Part("works", self._works_stamp, self._works_build, wait_first=False, **paced)   # T-4333
        self.library_json = KeptJson("research_rules")   # T-4244: the 13 MB library's JSON text, kept per library state

    # ---- inputs
    async def summary(self) -> dict:
        if self._summary is not None:
            return self._summary()
        from ideas.backtest_summary import kept_page_summary
        return await kept_page_summary(self.disk)

    def research(self) -> dict:
        if self._research is not None:
            return self._research()
        try:
            from backtest import research_rules
            return research_rules.view()
        except Exception as exc:  # noqa: BLE001 - stated, never an empty library
            return {"state": "UNAVAILABLE", "reason": f"the research rules could not be read ({type(exc).__name__})"}

    def live_vs_kite(self) -> dict:
        """T-3593: the nightly live-vs-Kite bar check per live stock family (backtest.tools.bar_parity night)."""
        if self._live_vs_kite is not None:
            return self._live_vs_kite()
        try:
            from backtest.tools import bar_parity
            return bar_parity.view()
        except Exception as exc:  # noqa: BLE001 - stated, never an empty block
            return {"state": "UNAVAILABLE", "reason": f"the live-vs-Kite bar check could not be read ({type(exc).__name__})"}

    # ---- the register and the idea type stages: the kept backtest answer, the paper ledger, at most every 5 minutes
    def _register_stamp(self) -> tuple:
        s = self.summary_now or {}
        return ((s.get("run") or {}).get("run_id"), s.get("shown_version"), s.get("state"), len(s.get("recent_only_families") or []),
                _stats([self.ledger_file]), int(self.clock() // REGISTER_MAX_AGE_S))

    def _register_build(self) -> dict:
        from ideas import strategy_register
        from ideas.ideas import type_lifecycle
        summary = self.summary_now
        register = strategy_register.compute(self.trading_db, self.live, summary)
        stages = type_lifecycle.view(self.trading_db, lambda: summary)
        return {"register": register, "stages": stages}

    # ---- equity curves: the night run's trades file
    def _curves_inputs(self) -> tuple[Path, set[str]]:
        from ideas.backtest_summary import _recent_files
        from shared.contracts.risk_rules import load_config as risk_config
        trades, _rejected, _gate = _recent_files()
        layers = {str(v) for v in ((risk_config()[0].get("backtest_gate") or {}).get("layers") or {}).values()}
        return trades, layers

    def _curves_stamp(self) -> tuple:
        try:
            trades, layers = self._curves_inputs()
        except Exception as exc:  # noqa: BLE001 - the build states it
            return ("unreadable", type(exc).__name__)
        return (str(trades), tuple(sorted(layers)), _stats([trades]))

    def _curves_build(self) -> dict:
        from backtest.splits import load_validation
        trades, layers = self._curves_inputs()
        if not trades.is_file():
            raise FileNotFoundError(f"no trades file of the night run at {trades}")
        from ideas.day_review import in_own_process
        # the whole trades file is read: in a process of its own, so the read never holds this service's GIL (T-2891 rule)
        return in_own_process(parts.equity_curves, trades, layers, load_validation())

    # ---- T-4333 What works so far: the night's result files, ranked in a process of its own (backtest.research.works_list)
    def _works_files(self) -> tuple[Path, list[Path]]:
        from backtest.core import data_root, load_config
        root = data_root(load_config())
        if root is None:
            raise FileNotFoundError("no replay data root")
        base = Path(root) / "backtest"
        return Path(root), [base / "research_rules" / "latest.json", base / "trades.jsonl", base / "works" / "edge_search.json"]

    def _works_stamp(self) -> tuple:
        try:
            return _stats(self._works_files()[1])
        except Exception as exc:  # noqa: BLE001 - the build states it
            return ("unreadable", type(exc).__name__)

    def _works_build(self) -> dict:
        from backtest.research import works_list
        from ideas.day_review import in_own_process
        return in_own_process(works_list.build, self._works_files()[0])   # the 12 MB library and the trades file: never on this GIL

    # ---- My strategies: the paper ledger, the setups file, the research library's file
    def _mine_stamp(self) -> tuple:
        from backtest import research_rules
        from ideas.ideas import my_strategies as my
        config = Path(os.environ.get(my.CONFIG_ENV) or my.DEFAULT_CONFIG)
        return _stats([self.ledger_file, config, research_rules.out_dir() / "latest.json"])

    def _mine_build(self) -> dict:
        from ideas import my_strategies_day as day_store
        return {"mine": my_view(self.ledger), "day": day_store.read_day(self.ledger, None)}

    def today_counts(self) -> dict[str, int]:
        if self.live is None:
            return {}
        from ideas import clock as clk
        from ideas.ideas import my_strategies as my
        with self.live.connect() as conn:
            found = conn.execute("SELECT family, COUNT(*) AS n FROM ideas WHERE opened_session=? AND family LIKE ? GROUP BY family",
                                 (clk.today().isoformat(), f"{my.FAMILY_PREFIX}%")).fetchall()
        return {r["family"]: r["n"] for r in found}

    # ---- the tabs
    async def tab(self, name: str) -> dict:
        summary = await self.summary()
        return await asyncio.to_thread(self._tab, name, summary)

    def _tab(self, name: str, summary: dict) -> dict:
        self.summary_now = summary
        research = self.research()
        said: dict[str, dict] = {"backtest": {"state": "OK" if summary and summary.get("state") not in (None, "UNAVAILABLE") else "UNAVAILABLE",
                                              **({"reason": summary.get("reason")} if summary and summary.get("reason") else {})},
                                 "research": {"state": research.get("state", "UNAVAILABLE"), **({"reason": research["reason"]} if research.get("reason") else {})}}
        body: dict[str, Any] = {"tab": name, "run": parts.run_status(summary, research)}
        if name == "families":
            reg, curves = self.register.get(), self.curves.get()
            said.update({"register": _said(reg), "curves": _said(curves)})
            kept = _value(reg) or {}
            body["families"] = parts.families_tab(summary, kept.get("register"), kept.get("stages"), _value(curves), research)
        elif name == "my-strategies":
            mine = self.mine.get()
            said["my_strategies"] = _said(mine)
            kept = _value(mine) or {}
            counts = self.today_counts()
            rows = [{**s, "today": counts.get(s["family"], 0)} for s in kept["mine"]["strategies"]] if kept else []
            from ideas import family_standing
            rows = switched(rows, bool(kept and kept["mine"].get("enabled")),   # T-3426: read now, never from the kept build
                            family_standing.paper_families(self.ledger))
            body["my_strategies"] = {**kept["mine"], "strategies": rows} if kept else None
            body["my_day"] = kept.get("day")
            body["switch_list"] = parts.switch_list(rows, research) if kept else None
        elif name == "research-rules":
            body["research_rules"] = parts.research_tab(research)
            body["live_vs_kite"] = self.live_vs_kite()
        elif name == "works":   # T-4333: the ranked list of every stored result, joined to the families tab's own grade
            works = self.works.get()
            said["works"] = _said(works)
            fam = None
            if _value(works):
                reg, curves = self.register.get(), self.curves.get()
                kept = _value(reg) or {}
                fam = parts.families_tab(summary, kept.get("register"), kept.get("stages"), _value(curves), research)
            body["works"] = backtest_works.view(_value(works), fam)
        elif name == "notebook":   # T-3774: a slim register of the library's rules (the library itself is 5 MB)
            from ideas import research_notebook
            body["notebook"] = research_notebook.build(research)
        body["parts"] = said
        body["rebuilding"] = sorted(k for k, v in said.items() if v.get("rebuilding")) + (["backtest"] if summary and summary.get("rebuilding") else [])
        return body


def build_router(trading_db: "str | Path", live=None, view: BacktestView | None = None) -> APIRouter:
    router = APIRouter()
    prepared = view or BacktestView(trading_db, live)
    router.backtest_view = prepared   # tests and diagnosis: the kept parts

    @router.get("/api/ideas/backtest/event-studies")   # T-3611 step 8: an instrument's side card (RESEARCH, read only)
    async def backtest_event_studies():
        from backtest import event_studies
        try:
            return await asyncio.to_thread(event_studies.view)
        except Exception as exc:  # noqa: BLE001 - stated, never an empty card
            return {"state": "UNAVAILABLE", "reason": f"the event studies could not be read ({type(exc).__name__})"}

    @router.get("/api/ideas/backtest/view/{tab}")   # VIEW_PATH/<tab>; my-strategies is refused to a viewer at the front door
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def backtest_view(request: Request, tab: str):
        if tab not in TABS:
            raise HTTPException(404, f"no Backtest tab {tab!r}")
        if tab == "my-strategies" and request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
            raise HTTPException(403, OWNER_ONLY)
        body = await prepared.tab(tab)
        if tab == "research-rules":   # T-4244: the library is encoded once per file state, not on every read
            return await asyncio.to_thread(prepared.library_json.body, body)
        return body

    return router
