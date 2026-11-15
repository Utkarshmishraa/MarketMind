"""T-3205 step 2: the pre-registered market-type lowering rules and their conservative pooled development test."""
from backtest.tools import market_type_tilt_study as s


def _rule(name, side, market):
    return {"name": name, "sides": side, "tiers": {"signal": {}}, "lines": {"signal": {"market": market}}}


def _body(down_mean=-0.5):
    return {"session": "2026-11-13", "tries_counted": 1000, "rules": [
        _rule("MY_A_BREAKOUT", "long", {"up": {"n": 50, "mean": 0.2, "t": 2.0}, "down": {"n": 40, "mean": down_mean, "t": -4.0},
                                         "sideways": {"n": 30, "mean": 0.1, "t": 1.0}}),
        _rule("MY_B_TREND_PUTS", "short", {"up": {"n": 20, "mean": -0.6, "t": -5.0}, "down": {"n": 60, "mean": 0.3, "t": 3.0},
                                           "sideways": {"n": 25, "mean": -0.4, "t": -2.0}, "unknown": {"n": 3, "mean": 1.0, "t": 1.0}}),
        _rule("OTHER_RULE", "long", {"up": {"n": 99, "mean": -9.0, "t": -9.0}}),
    ]}


def test_rule_per_type():
    assert s.lowered("MY_X", "short", "up") and not s.lowered("MY_X", "long", "up")
    assert s.lowered("MY_X", "long", "down") and not s.lowered("MY_X", "short", "down")
    assert s.lowered("MY_NIFTY_TREND_CALLS", "long", "sideways") and not s.lowered("MY_BREAKOUT", "long", "sideways")


def test_only_my_rows_and_known_types():
    found, session = s.cells({"research_rules": _body()})
    assert session == "2026-11-13" and {c["row"] for c in found} == {"MY_A_BREAKOUT", "MY_B_TREND_PUTS"}
    assert {c["market"] for c in found} == {"up", "down", "sideways"}


def test_pool_se_is_the_conservative_sum():
    p = s.pool([{"row": "a", "n": 10, "mean": 0.2, "t": 2.0}, {"row": "b", "n": 30, "mean": -0.2, "t": -1.0}])
    assert p["mean_net_pct"] == -0.1 and p["se"] == round(0.25 * 0.1 + 0.75 * 0.2, 4)


def test_verdict_needs_a_loss_past_bonferroni_over_the_record():
    out = s.score(_body())
    assert out["bonferroni_k"] == 6
    assert out["types"]["up"]["verdict"] == "PASS"         # t -5 <= -z*(0.05/6) = -2.64, kept mean above
    assert out["types"]["sideways"]["verdict"] == "FAIL"   # t -2 does not clear z*
    assert out["types"]["down"]["verdict"] == "PASS"
    assert s.score(_body(down_mean=0.1))["types"]["down"]["verdict"] == "FAIL"   # a lowered pool that wins is never a pass


def test_search_row_counts_three_tries():
    row = s.search_row(s.score(_body()), "2026-11-15")
    assert row["combinations_tried"] == 3 and row["ticket"] == "T-3205" and not row["exploratory"]
