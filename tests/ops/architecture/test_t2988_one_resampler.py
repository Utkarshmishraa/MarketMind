"""T-2988: one 1m -> N-minute resampler (shared.contracts.engine_bars.resample / bucket_open, an explicit grid anchor).

The 6 Nov service audit (F4) found the bucket maths in about 15 places with four different anchors; every one is now a
call of the owner except the PENDING list. Two checks, both shrink-only (an entry whose code is gone fails):
  * no module of core outside the owner defines a function named like a resampler (NAMES);
  * no module of core floors a clock minute to a bucket by hand (``<t>.minute // N``, ``<t>.minute % N`` or ``(<t>.hour * 60 + <t>.minute) // N``) outside
    ALLOWED, the places that read a clock minute for something other than building bars.
PENDING: the adapters that keep a caller's row shape over the owner (the collector's since T-3248); the sandbox is
another lane's file and calls ideas.bar_source.bucket_open (a thin adapter that raises on an unknown day)."""
from __future__ import annotations

import ast

from .index import ROOT

OWNER = "core/shared/contracts/engine_bars.py"
NAMES = {"resample", "resample15", "bucket_open", "bucket_bars", "bucket_start", "bucket_end", "five_minute",
         "five_minute_bars", "_five_minute_highs", "_five_minute_ohlc", "_buckets", "roll_up", "aggregate",
         "group_by_bucket", "make_bars"}
PENDING = {
    ("core/collector/bars.py", "aggregate"): "adapter (T-3248): collector Bar shape over engine_bars.resample (BUCKET_GRID); dedupe, the clip at the close, source and tick counts stay the caller's; imported by backtest/core/ema44.py",
    ("core/collector/replay_walk.py", "roll_up"): "adapter (T-3248): 5m -> 15m/60m over engine_bars.resample (BUCKET_GRID); imported by backtest/core/ema44.py",
    ("core/ideas/bar_source.py", "bucket_open"): "adapter: raises UnknownSessionGrid and returns UTC; called by backtest/sandbox/ports.py (another lane)",
    ("core/ideas/bar_source.py", "resample"): "adapter: Candle shape + the unknown-day log over engine_bars.resample",
    ("core/backtest/core/data.py", "resample"): "adapter: backtest Bar shape over engine_bars.resample (FETCH_START)",
    ("core/backtest/tools/user_conditions_study.py", "resample15"): "adapter: study Bar shape, INDEX open anchor",
    ("core/ideas/ideas/paper_trials.py", "five_minute"): "adapter: ideas Bar shape over engine_bars.resample (CLOCK)",
    ("core/ideas/ideas/paper_trials.py", "resample"): "adapter: position indices over engine_bars.resample (first bar)",
    ("core/ideas/ideas/staged.py", "_five_minute_highs"): "adapter: (end, high, low) tuples over engine_bars.resample",
    ("core/ideas/ideas/staged.py", "_five_minute_ohlc"): "adapter: (end, high, low, close) tuples over engine_bars.resample",
    ("core/ideas/ideas/market_now.py", "_buckets"): "adapter: {start, end, high, low} over engine_bars.resample",
    ("core/ideas/ideas/confirmation.py", "bucket_bars"): "adapter: ideas Bar shape over engine_bars.resample (KNOWN_SESSION)",
    ("core/backtest/staged_replay.py", "five_minute_bars"): "adapter: ideas Bar shape over engine_bars.resample (CLOCK)",
    ("core/ideas/alert_review.py", "five_minute_bars"): "adapter: calls ideas.bar_source.resample",
    ("core/market_data/signals.py", "make_bars"): "per-minute option-chain SAMPLES (values, not bars), run-length on the stamp's clock: T-2988 follow-up",
}
# a clock minute read for something other than building bars (a label, a budget window, a slot key of a profile)
ALLOWED = {
    "core/ideas/desk_watch.py": "the 5-minute reading slot of a desk watch (one reading per slot), not a bar",
    "core/ideas/ideas/policy.py": "a notification budget window (15-minute key), not a bar",
    "core/trades/pullback_replay.py": "counts reads per 15-minute window for a report, not a bar",
    "core/backtest/tools/calibration_fits.py": "picks 5-minute snapshot samples, not a bar",
    "core/market_data/history_api.py": "per-minute option-chain SAMPLES bucketed for a chart label: T-2988 follow-up",
    "core/market_data/signals.py": "per-minute option-chain SAMPLES (make_bars): T-2988 follow-up",
}


def _core_files():
    for path in sorted((ROOT / "core").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if "/tests/" in f"/{rel}" or rel == OWNER or "node_modules" in path.parts or "/fixtures/" in rel:
            continue
        yield rel, ast.parse(path.read_text(encoding="utf-8"))


def _is_minute(node) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "minute"


def _reads_minute(left) -> bool:
    """``t.minute`` or a minute-of-day sum such as ``t.hour * 60 + t.minute``."""
    if _is_minute(left):
        return True
    return isinstance(left, ast.BinOp) and isinstance(left.op, ast.Add) and (_is_minute(left.left) or _is_minute(left.right))


def _scan() -> tuple[set[tuple[str, str]], set[str]]:
    named, floors = set(), set()
    for rel, tree in _core_files():
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in NAMES:
                named.add((rel, node.name))
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.FloorDiv, ast.Mod)) and _reads_minute(node.left):
                floors.add(rel)
    return named, floors


def test_no_private_resampler_outside_the_owner():
    named, _ = _scan()
    assert sorted(named - set(PENDING)) == [], "a new resampler: call shared.contracts.engine_bars.resample instead"
    assert sorted(set(PENDING) - named) == [], "a pending copy is gone: delete its PENDING entry"


def test_no_hand_floored_clock_minute_outside_the_allowed_places():
    _, floors = _scan()
    assert sorted(floors - set(ALLOWED)) == [], "floor a minute with shared.contracts.engine_bars.bucket_open"
    assert sorted(set(ALLOWED) - floors) == [], "an allowed clock-minute read is gone: delete its ALLOWED entry"


def test_the_owner_defines_the_one_resampler():
    tree = ast.parse((ROOT / OWNER).read_text(encoding="utf-8"))
    defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert {"resample", "bucket_open"} <= defined
