"""T-1194: the session outcomes read never holds the whole day's quote tape in memory and never re-parses it.

22 Oct live: every session_outcomes.build() on a day with a stop exit parsed the whole growing tape again (a cache keyed by
size + mtime), ~440 MiB a copy, up to three copies, and the decisions service ran pinned at its memory limit.
SIMULATED synthetic tapes only (no Kite, no orders)."""
from __future__ import annotations

import asyncio
import bisect
import gc
import json
import tracemalloc
from datetime import datetime, timedelta

import pytest

import quote_tape
from orchestrator import premarket_plan as pp
from orchestrator import session_outcomes as so
from orchestrator.tests.test_t236_session_outcomes import ACT, DAY, at, by_id, make, store
from quote_tape import DESK_TAPE_FILE, IST, TAPE_FILE, TapeReplay
from replay_lab.outcomes import load_costs

START = at("09:15")
STOP_TIMES = ("10:40", "11:15", "12:30", "13:45", "14:50")
STOP_SYMBOLS = [f"S{i}26OCT105CE" for i in range(len(STOP_TIMES))]
SYMBOLS = STOP_SYMBOLS + [f"N{i}26OCT100PE" for i in range(195)]


def line(moment: datetime, symbol: str, bid: float) -> str:
    body = {"tradingsymbol": symbol, "source": "KITE_WS_LIVE", "timestamp": moment.isoformat(), "lot_size": 100,
            "leg": {"bidprice": bid, "askPrice": round(bid + 0.1, 2), "lastPrice": bid}}
    return json.dumps({"r": moment.isoformat(), "q": body}, separators=(",", ":")) + "\n"


def write_tape(folder, lines_per_file: int, start: datetime = START, step_us: int = 112_500, first: int = 0) -> datetime:
    """Two tape files (Insight's and the Desk's) of ``lines_per_file`` lines each, 200 contracts in turn; the stop
    contracts also get a quote at the same moment in both files 10 s after each stop bar (the tie order is checked)."""
    folder.mkdir(parents=True, exist_ok=True)
    last = start
    for f, name in enumerate((TAPE_FILE, DESK_TAPE_FILE)):
        with (folder / name).open("a", encoding="utf-8") as handle:
            for j in range(first, first + lines_per_file):
                moment = start + timedelta(microseconds=(j - first) * step_us + f * 7)
                handle.write(line(moment, SYMBOLS[j % len(SYMBOLS)], round(3.5 + (j % 97) / 100, 2)))
                last = max(last, moment)
            for sym, hm in zip(STOP_SYMBOLS, STOP_TIMES):
                tie = at(hm) + timedelta(seconds=10)
                if start <= tie <= last:
                    handle.write(line(tie, sym, 4.0 + f / 10))
    return last


class FullParse:
    """The old full-parse reader (every line kept, insertion by bisect_right in file order), one contract at a time so
    the reference itself stays small: the parity reference for the stop quotes."""

    def __init__(self, paths):
        self.paths, self._cache = paths, {}

    def quote_at(self, symbol, moment, relabel=True):
        if symbol not in self._cache:
            times, bodies = [], []
            for path in self.paths:
                with path.open(encoding="utf-8") as handle:
                    for raw in handle:
                        if f'"tradingsymbol":"{symbol}"' in raw:
                            row = json.loads(raw)
                            t = datetime.fromisoformat(row["r"])
                            i = bisect.bisect_right(times, t)
                            times.insert(i, t)
                            bodies.insert(i, row["q"])
            self._cache[symbol] = (times, bodies)
        times, bodies = self._cache[symbol]
        i = bisect.bisect_right(times, moment.astimezone(IST)) - 1
        if i < 0:
            return None
        body = json.loads(json.dumps(bodies[i]))
        body["replay"] = {"session": DAY.isoformat(), "recorded_at": times[i].isoformat()}
        return body


def stop_ideas(count=len(STOP_TIMES)):
    ideas = []
    for sym, hm in list(zip(STOP_SYMBOLS, STOP_TIMES))[:count]:
        idea = make(sym, [ACT, ("STOP_HIT", hm, 4.2, dict(targets_hit=0, return_pct=-17.6))], "CLOSED")
        idea.contract["tradingsymbol"] = sym
        ideas.append(idea)
    return ideas


class CountingJson:
    """quote_tape's json module with json.loads counted (one call = one tape line parsed)."""

    def __init__(self):
        self.loads_calls = 0

    def loads(self, *args, **kwargs):
        self.loads_calls += 1
        return json.loads(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(json, name)


def live_readers() -> int:
    gc.collect()
    return sum(1 for o in gc.get_objects() if isinstance(o, TapeReplay))


@pytest.fixture(autouse=True)
def _fresh_cache():
    so.clear_tape_cache()
    yield
    so.clear_tape_cache()


def test_t1194_build_on_a_120k_line_tape_stays_under_20_mib_with_the_full_parse_stop_quotes(tmp_path):
    # T-1732: 2 x 60,000 lines over the same 09:15-15:30 span (was 2 x 200,000, 11 s under tracemalloc). The old
    # full parse kept every line: 157 MiB peak on this tape (524 MiB on the old one; measured 24 Oct), 7x the bound.
    folder = tmp_path / "tapes" / DAY.isoformat()
    write_tape(folder, 60_000, step_us=375_000)
    s = store(tmp_path)
    s.save_ideas(stop_ideas())
    costs = load_costs()
    gc.collect()
    tracemalloc.start()
    try:
        report = so.build(s, DAY, costs, tape_roots=[str(tmp_path / "tapes")])
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 20 * 2**20, f"build() peak {peak / 2**20:.1f} MiB"
    assert report["stop_slippage_basis"]["status"] == "OK" and report["stop_slippage_basis"]["contracts"] == 200
    rows = by_id(report)
    reference = FullParse(sorted([folder / TAPE_FILE, folder / DESK_TAPE_FILE]))   # session_tape's file order
    for sym, hm in zip(STOP_SYMBOLS, STOP_TIMES):
        expected, why = so._tape_quote(reference, sym, at(hm), "BUY")
        got = rows[sym]["stop_slippage"]
        assert expected is not None, why
        assert got["basis"] == "TAPE" and got["quote"] == expected and got["fill"] == expected["price"]
    # every probe the stop lookup and the Tracker's book read make agrees with the full parse, ties included
    tape, _ = so.session_tape(DAY, [str(tmp_path / "tapes")])
    for sym, hm in zip(STOP_SYMBOLS, STOP_TIMES):
        tie = at(hm) + timedelta(seconds=10)
        got = tape.quote_at(sym, tie, relabel=False)
        assert got == reference.quote_at(sym, tie)
        assert got["leg"]["bidprice"] == 4.0   # Insight's line at the tied moment: the later file, as a full parse orders it
        for minutes in (0, 61, 200, 371):
            moment = START + timedelta(minutes=minutes, seconds=3)
            assert tape.quote_at(sym, moment, relabel=False) == reference.quote_at(sym, moment)


def test_t1194_a_growing_tape_is_parsed_once_and_one_reader_is_kept(tmp_path, monkeypatch):
    folder = tmp_path / "tapes" / DAY.isoformat()
    last = write_tape(folder, 10_000, start=at("10:30"), step_us=100_000)
    s = store(tmp_path)
    s.save_ideas(stop_ideas(2))
    counter = CountingJson()
    monkeypatch.setattr(quote_tape, "json", counter)
    lines = 2 * 10_000 + 4
    first = 10_000
    for _ in range(30):
        start = last + timedelta(seconds=1)
        last = write_tape(folder, 150, start=start, step_us=100_000, first=first)
        first += 150
        lines += 300
        report = so.build(s, DAY, load_costs(), tape_roots=[str(tmp_path / "tapes")])
        assert by_id(report)[STOP_SYMBOLS[0]]["stop_slippage"]["basis"] == "TAPE"
    # each tape line parsed once (plus the few quote bodies the stop lookups read back), never the whole day per call
    assert counter.loads_calls <= lines + 30 * 2 * 4, counter.loads_calls
    assert live_readers() <= 1


def test_t1194_rotated_truncated_and_torn_tapes(tmp_path):
    folder = tmp_path / "tapes" / DAY.isoformat()
    folder.mkdir(parents=True)
    path = folder / DESK_TAPE_FILE
    path.write_text(line(at("10:00"), "A26OCT1CE", 1.0) + line(at("10:01"), "A26OCT1CE", 2.0), encoding="utf-8")
    roots = [str(tmp_path / "tapes")]
    tape, _ = so.session_tape(DAY, roots)
    assert tape.quote_at("A26OCT1CE", at("10:05"))["leg"]["bidprice"] == 2.0
    read = tape.bytes_read
    # a torn last line: counted, not indexed, and read once the writer finishes it
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line(at("10:02"), "A26OCT1CE", 3.0)[:40])
    tape, basis = so.session_tape(DAY, roots)
    assert basis["bad_lines"] == 1 and tape.quote_at("A26OCT1CE", at("10:05"))["leg"]["bidprice"] == 2.0
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line(at("10:02"), "A26OCT1CE", 3.0)[40:])
    tape, basis = so.session_tape(DAY, roots)
    assert basis["bad_lines"] == 0 and tape.quote_at("A26OCT1CE", at("10:05"))["leg"]["bidprice"] == 3.0
    assert tape.bytes_read - read == len(line(at("10:02"), "A26OCT1CE", 3.0).encode())   # only the appended bytes
    # truncated and rewritten shorter: the index starts over
    path.write_text(line(at("09:30"), "B26OCT1CE", 9.0), encoding="utf-8")
    tape, basis = so.session_tape(DAY, roots)
    assert tape.resets == 1 and basis["contracts"] == 1 and tape.quote_at("A26OCT1CE", at("10:05")) is None
    assert tape.quote_at("B26OCT1CE", at("10:05"))["leg"]["bidprice"] == 9.0
    # replaced by a different, longer file (rotation): the index starts over too
    other = folder / "rotated.tmp"
    other.write_text("".join(line(at("09:40") + timedelta(seconds=i), "C26OCT1CE", 5.0 + i) for i in range(5)),
                     encoding="utf-8")
    other.replace(path)
    tape, basis = so.session_tape(DAY, roots)
    assert tape.resets == 2 and tape.symbols == ["C26OCT1CE"]
    assert tape.quote_at("C26OCT1CE", at("10:00"))["leg"]["bidprice"] == 9.0
    assert live_readers() <= 1


def test_t1194_premarket_plan_polled_ten_times_builds_and_reads_the_tape_once(tmp_path, monkeypatch):
    from orchestrator import premarket_plan_router

    tapes = tmp_path / "tapes"
    folder = tapes / DAY.isoformat()
    last = write_tape(folder, 5_000, start=at("10:30"), step_us=200_000)
    s = store(tmp_path)
    s.save_ideas(stop_ideas(2))
    monkeypatch.setenv("MIA_QUOTE_TAPE_DIR", str(tapes))

    from orchestrator import clock as clk
    # the router reads the engine's one clock seam (G7: orchestrator.clock), fixed at 15:00 IST of the session day
    monkeypatch.setattr(clk, "_current", clk.ManualClock(datetime.combine(DAY, datetime.strptime("15:00", "%H:%M").time(), IST)))
    captured = {}

    class Service:
        def __init__(self, sources, **_):
            captured.update(sources)

    monkeypatch.setattr(pp, "PremarketPlanService", Service)
    builds = []
    real_build = so.build

    def counted(store_, session, *args, **kwargs):
        builds.append(session)
        return real_build(store_, session, *args, **kwargs)

    monkeypatch.setattr(so, "build", counted)
    counter = CountingJson()
    monkeypatch.setattr(quote_tape, "json", counter)
    premarket_plan_router.build_router(None, s, None, None, None, None, market_context=object())

    async def poll():
        out = []
        for i in range(10):
            out.append(await captured["outcomes"]())
            write_tape(folder, 50, start=last + timedelta(seconds=1 + i * 20), step_us=200_000, first=5_000 + 50 * i)
        return out

    results = asyncio.run(poll())
    assert builds.count(DAY) == 1, builds
    assert counter.loads_calls <= 2 * 5_000 + 4 + 20, counter.loads_calls
    today = results[-1]["today_body"]
    assert today["session"] == DAY.isoformat()
    assert by_id(today)[STOP_SYMBOLS[0]]["stop_slippage"]["basis"] == "TAPE"
