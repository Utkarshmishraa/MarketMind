"""T-4238: the channel's measured record per setup bucket, from audit-shaped rows (synthetic): bands, the two outcomes, the Wilson 95 %
interval, the sample size and the 'small sample' label. The real audit store is never read by a test."""
import json

from tests import channel_synth as s
from tests.channel_synth import clock  # noqa: F401 (fixture)

from aiad.channel_watch import base_rates as br


def test_band_edges_are_labelled_and_unknown_when_the_input_is_missing():
    assert [br.time_band(m) for m in (None, 0, 29, 30, 119, 120, 239, 240)] == ["unknown", "first 30 min", "first 30 min", "morning", "morning",
                                                                               "midday", "midday", "late"]
    assert [br.dte_band(n) for n in (None, 0, 1, 2, 4, 5)] == ["unknown", "0-1 sessions", "0-1 sessions", "2-4 sessions", "2-4 sessions", "5+ sessions"]
    assert br.rr_band(100, 80, 130) == "1.5 to 2" and br.rr_band(100, 80, 110) == "under 1" and br.rr_band(100, 80, 140) == "2 or more"
    assert br.rr_band(100, 80, 125) == "1 to 1.5" and br.rr_band(100, 80, 135) == "1.5 to 2"
    assert br.rr_band(None, 80, 130) == "unknown" and br.rr_band(100, 110, 130) == "unknown" and br.rr_band(100, 80, 90) == "unknown"
    assert br.trend_flag(True, "CE") == "aligned" and br.trend_flag(True, "PE") == "against" and br.trend_flag(False, "PE") == "aligned"
    assert br.trend_flag(None, "CE") == "unknown"


def test_the_two_outcomes_of_an_audit_trade():
    base = {"entry_type": "at_price", "entry": 100.0, "action": "BUY", "partials": [], "target_hits": [], "outcome": "exit at price"}
    assert br.outcomes({**base, "close_price": 110.0}) == (True, True)
    assert br.outcomes({**base, "close_price": 90.0, "partials": [{"price": 120.0}]}) == (False, True)      # booked up, ended down
    assert br.outcomes({**base, "close_price": None, "outcome": "cost exit"}) == (False, None)
    assert br.outcomes({**base, "close_price": None, "outcome": "no closing post"}) == (None, None)
    assert br.outcomes({**base, "entry_type": "trigger_above", "close_price": 110.0}) == (None, None)       # a trigger has no premium
    assert br.outcomes({**base, "action": "SELL", "close_price": 110.0}) == (None, None)


def table(clock, n=120):
    trades, context = s.audit_trades(n)
    return br.build_table(trades, context, clock, "synthetic audit")


def test_the_table_counts_every_judged_trade_into_its_bucket(clock):
    t = table(clock)
    assert t["trades_counted"] == 120 and t["schema"] == br.SCHEMA
    (key, cell), = t["cells"].items()
    assert key == "index|CE|morning|5+ sessions|1.5 to 2|aligned"       # 09:45 is 30 min after the open; 6 sessions to expiry
    assert cell == {"n_ended": 120, "up_ended": 80, "n_booked": 120, "up_booked": 100}      # a third end down; booked up: ended up or booked 120
    assert "audit" in t["basis"] and "no post text" in t["basis"]


def test_the_record_shows_the_finest_level_with_enough_trades_with_wilson_and_sample_size(clock):
    t = table(clock)
    b = br.bucket(is_index=True, side="CE", minutes=21, sessions=3, entry=184, stop=160, first_target=205, trend="aligned")
    got = br.lookup(t, {**b, "time": "morning", "dte": "5+ sessions", "rr": "1.5 to 2"})
    shown = got["shown"]
    assert got["state"] == "OK" and got["label"] == "UNCALIBRATED" and not got["small_sample"] and got["min_sample"] == 30
    assert shown["level"] == "all setup parts" and shown["ended_up"]["n"] == 120 and shown["ended_up"]["rate"] == 0.6667
    assert shown["ended_up"]["ci95"] == [0.5783, 0.7447] and shown["ended_up"]["small_sample"] is False
    assert [l["level"] for l in got["levels"]][0] == "all setup parts" and got["levels"][-1]["dimensions"] == []


def test_a_bucket_nobody_has_traded_falls_back_to_a_coarser_level_and_a_thin_one_is_a_small_sample(clock, monkeypatch):
    t = table(clock)
    other = br.bucket(is_index=True, side="CE", minutes=300, sessions=0, entry=100, stop=90, first_target=125, trend="against")
    got = br.lookup(t, other)
    assert got["levels"][0]["ended_up"]["n"] == 0 and got["levels"][0]["ended_up"]["rate"] is None and got["levels"][0]["ended_up"]["ci95"] is None
    assert got["shown"]["level"] == "instrument and side" and got["shown"]["ended_up"]["n"] == 120
    monkeypatch.setenv("AIAD_CHANNEL_MIN_SAMPLE", "500")
    thin = br.lookup(t, other)
    assert thin["small_sample"] is True and thin["shown"]["ended_up"]["small_sample"] is True
    monkeypatch.delenv("AIAD_CHANNEL_MIN_SAMPLE")
    puts = br.lookup(t, br.bucket(is_index=False, side="PE", minutes=10, sessions=1, entry=None, stop=None, first_target=None, trend="unknown"))
    assert puts["levels"][4]["ended_up"]["n"] == 0                       # nobody traded a stock put
    assert puts["shown"]["level"] == "every idea" and puts["shown"]["ended_up"]["n"] == 120


def test_without_a_built_table_the_record_says_it_is_not_built():
    got = br.lookup(None, br.bucket(is_index=True, side="CE", minutes=1, sessions=1, entry=None, stop=None, first_target=None, trend="unknown"))
    assert got["state"] == "NOT_BUILT" and got["label"] == "UNCALIBRATED"


def test_the_build_reads_the_audit_files_and_writes_aggregates_only(clock, tmp_path):
    trades, context = s.audit_trades(40)
    (tmp_path / "trades.json").write_text(json.dumps(trades), encoding="utf-8")
    (tmp_path / "verified.json").write_text(json.dumps({"cost_basis": "x", "rows": [{"id": k, "underlying_context": v} for k, v in context.items()]}), encoding="utf-8")
    out = tmp_path / "rates.json"
    table_ = br.build_from_audit(tmp_path, clock, out)
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["trades_counted"] == table_["trades_counted"] == 40 and br.load_table(out)["schema"] == br.SCHEMA
    assert "S0000" not in out.read_text(encoding="utf-8")            # no trade id, no text: counts only
    assert br.load_table(tmp_path / "nothing.json") is None
