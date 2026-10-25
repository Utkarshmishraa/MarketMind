"""T-1591: dated red-flag FACTS for positional stock ideas (results, F&O ban), never a score; what the app cannot know
is said (unknown / not collected), never "no flag". Fails on the old code: no card carried red flags.
Synthetic event checks and ban lists only (SIMULATED); nothing downloads anything."""
from orchestrator.ideas import positional_flags as pf

OK_RESULTS = {"state": "EVENT_IN_WINDOW", "window": {"from": "2026-10-26", "to": "2026-11-09"},
              "events": [{"kind": "RESULTS", "date": "2026-10-29", "label": "Financial results",
                          "sources": ["nse_event_calendar"], "source_url": "https://www.nseindia.com/"},
                         {"kind": "RBI_POLICY", "date": "2026-11-05", "label": "RBI MPC policy decision", "sources": ["rbi_mpc"]}],
              "coverage": [{"kind": "RESULTS", "state": "OK"}]}
NONE_FOUND = {"state": "NO_EVENT_FOUND", "events": [], "coverage": [{"kind": "RESULTS", "state": "OK"}]}
STALE = {"state": "UNAVAILABLE", "events": [],
         "coverage": [{"kind": "RESULTS", "state": "UNAVAILABLE", "reason": "nse_event_calendar is stale"}]}
BAN_TODAY = {"basis": "TODAY", "basis_date": "2026-10-26", "symbols": frozenset({"ABC"}), "loaded": True}


def test_only_positional_stock_ideas_get_the_block():
    assert pf.applies("EQUITY", "FLASH") and pf.applies("EQUITY", "short_term")
    assert not pf.applies("OPTION", "FLASH") and not pf.applies("EQUITY", "INTRADAY")
    assert pf.facts(symbol="ABC", kind="OPTION", horizon="OPTION", event_check=OK_RESULTS, ban=BAN_TODAY) is None


def test_dated_flags_with_their_source_and_never_a_number():
    block = pf.facts(symbol="ABC", kind="EQUITY", horizon="SHORT_TERM", event_check=OK_RESULTS, ban=BAN_TODAY)
    assert [(f["kind"], f["date"]) for f in block["flags"]] == [("RESULTS", "2026-10-29"), ("FO_BAN", "2026-10-26")]
    assert block["flags"][0]["source"] == "nse_event_calendar"
    assert block["flags"][1]["text"] == "in the NSE F&O ban list of 2026-10-26"
    assert block["unknown"] == [] and block["not_collected"] == ["PLEDGE", "SURVEILLANCE", "LOSS_MAKING"]
    assert not any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in block.values())   # never a score
    keys = [line["k"] for line in block["lines"]]
    assert len(keys) == len(set(keys))   # one row per fact on the Desk


def test_unknown_is_said_never_no_flag():
    stale = pf.facts(symbol="ABC", kind="EQUITY", horizon="FLASH", event_check=STALE, ban=None)
    assert stale["flags"] == []
    assert stale["unknown"] == ["results date unknown: nse_event_calendar is stale",
                                "F&O ban unknown: no ban list of the last trading days"]
    assert "some unknown" in stale["lines"][0]["v"]
    missing = pf.facts(symbol="ABC", kind="EQUITY", horizon="FLASH", event_check=None, ban=BAN_TODAY | {"symbols": frozenset()})
    assert missing["unknown"] == ["results date unknown: the event check did not run for this card"]
    old = pf.ban_facts("XYZ", {"basis": "PREVIOUS_DAY", "basis_date": "2026-10-23", "symbols": frozenset({"XYZ"}),
                               "label": "previous trading day's list"})
    assert old[0][0]["text"] == "in the NSE F&O ban list of 2026-10-23 (previous trading day's list)"
    assert pf.ban_facts("ABC", {"basis": "PREVIOUS_DAY", "basis_date": "2026-10-23", "symbols": frozenset()})[1].startswith(
        "F&O ban: not in the list of 2026-10-23")


def test_nothing_known_says_so():
    clean = pf.facts(symbol="DEF", kind="EQUITY", horizon="FLASH", event_check=NONE_FOUND, ban=BAN_TODAY)
    assert clean["flags"] == [] and clean["unknown"] == []
    assert clean["lines"][0]["v"] == "none known from the results calendar and the F&O ban list"
    assert [line["label"] for line in clean["lines"][1:]] == ["Promoter pledge", "NSE ASM / GSM list", "Loss-making company"]
