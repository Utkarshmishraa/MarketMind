"""T-3980 (live 17 Nov 2026, BANKEX): 'Where readings agree' said STRONG BULLISH 100/100 from a read with 5 of 9 parts
unread (no option positions: only the price trend voted), on the 31 Dec series while the page's nearest expiry was
26 Nov. SIMULATED snapshots, fixed clock; no network, no Kite.

Fails on the old code: compute() took the newest recorded header, which is the NEXT expiry's (the recorder saves the
two nearest expiries every minute, the next one after the front one); confluence_payload printed bias_label(score)
whatever was missing.
"""
from market_data import signals as sg
from market_data import signals_api as api
from market_data.tests.test_signals import CFG, build_store, model


def test_recorded_read_uses_the_front_expiry_not_the_newest_row(tmp_path):
    build_store(tmp_path, 30, expiry="2026-10-06", name="two.db")
    store = build_store(tmp_path, 30, expiry="2026-10-27", name="two.db")    # same minutes, saved after the front
    m = model(store)
    assert m["expiry"] == "2026-10-06"
    assert api.confluence_payload(m, CFG, 2)["expiry"] == "2026-10-06"


def test_front_expiry_skips_an_expired_series_and_reads_the_latest_day():
    heads = [{"at": "2026-10-05T15:29:00+05:30", "expiry": "2026-10-05"},
             {"at": "2026-10-06T09:15:00+05:30", "expiry": "2026-10-13"}, {"at": "2026-10-06T09:15:00+05:30", "expiry": "2026-10-20"}]
    assert sg.front_expiry(heads) == "2026-10-13"
    assert sg.front_expiry([]) is None


def test_a_read_with_no_positioning_part_gives_no_score_and_no_word(tmp_path):
    m = model(build_store(tmp_path, 150))
    for c in m["components"]:
        if c["group"] == "positioning":
            c["vote"] = None
    m["score"] = 100.0                                                       # what combine() gives price action alone
    s = api.confluence_payload(m, CFG, 2)["summary"]
    assert s["confluence_score"] is None and s["overall_bias"] == "PARTIAL" and "STRONG" not in s["overall_bias"]
    assert s["components_read"] == 5 and s["components_total"] == 9
    assert "5 of 9 parts read" in s["partial_note"] and "positioning" in s["partial_note"]


def test_a_read_missing_one_directional_part_is_never_strong(tmp_path):
    m = model(build_store(tmp_path, 150))
    next(c for c in m["components"] if c["id"] == "pcr_volume")["vote"] = None
    m["score"] = 90.0
    s = api.confluence_payload(m, CFG, 2)["summary"]
    assert s["overall_bias"] == "BULLISH" and s["confluence_score"] == 90.0 and "never called strong" in s["partial_note"]


def test_a_full_read_keeps_its_word(tmp_path):
    m = model(build_store(tmp_path, 150))
    s = api.confluence_payload(m, CFG, 2)["summary"]
    assert m["status"] == "OK" and s["partial_note"] is None and s["confluence_score"] == m["score"]
    assert s["components_read"] == s["components_total"] == 9


def test_t4019_the_decision_read_with_no_positioning_part_gives_no_score_no_direction_and_no_one_sided_regime(tmp_path):
    """T-4019: /api/signals/decision scored on the price trend alone when no option position was read (the confluence
    read had the coverage rule since T-3980, the decision read did not)."""
    m = model(build_store(tmp_path, 150))
    full = api.decision_payload(m, CFG)
    assert full["confluence_score"] == m["score"] and full["direction"] == m["direction"]   # a full read is unchanged
    for c in m["components"]:
        if c["group"] == "positioning":
            c["vote"] = None
    m["score"], m["direction"], m["agreement_index"] = 100.0, "BULLISH", 100.0   # what combine() gives price action alone
    d = api.decision_payload(m, CFG)
    assert d["confluence_score"] is None and d["direction"] is None   # old: 100.0 and BULLISH
    assert d["active_regime"] == "UNDETERMINED" and d["operational_state"] != "ACTIVE"   # a closed market keeps its own state
    assert "5 of 9 parts read" in d["regime_description"] and "positioning" in d["regime_title"]
