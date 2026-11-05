"""Research batch 6 Nov 2026 (T-2757 / T-2914 / T-2350 / T-1726 / T-2961): the pure parts of the study tool."""
from backtest.tools import research_batch_study as rb


def _row(session, at, until, symbol="A", net_r=0.0, part="selection", **kw):
    return {"session": session, "entry_at": f"{session}T{at}:00+05:30", "exit_at": f"{session}T{until}:00+05:30",
            "symbol": symbol, "family": "STAGED_BREAKOUT", "net_r": net_r, "part": part, **kw}


def test_cap_split_frees_a_slot_when_a_position_ends():
    rows = [_row("2020-01-02", "09:30", "10:00", "A"), _row("2020-01-02", "09:35", "15:15", "B"),
            _row("2020-01-02", "09:40", "15:15", "C"), _row("2020-01-02", "09:45", "15:15", "D"),
            _row("2020-01-02", "10:05", "15:15", "E")]
    taken, held = rb.cap_split(rows, 3)
    assert [x["symbol"] for x in taken] == ["A", "B", "C", "E"]     # A ended at 10:00, so E gets its slot
    assert [x["symbol"] for x in held] == ["D"]


def test_cap_split_counts_each_session_alone():
    rows = [_row("2020-01-02", "09:30", "15:15", s) for s in "ABC"] + [_row("2020-01-03", "09:30", "15:15", "D")]
    taken, held = rb.cap_split(rows, 2)
    assert len(taken) == 3 and [x["symbol"] for x in held] == ["C"]


def test_boot_diff_is_the_difference_of_means_with_a_seeded_interval():
    a = [_row(f"2020-01-{d:02d}", "09:30", "10:00", net_r=1.0) for d in range(1, 21)]
    b = [_row(f"2020-01-{d:02d}", "09:30", "10:00", net_r=-1.0) for d in range(1, 21)]
    got = rb.boot_diff(a, b, 7)
    assert got["diff"] == 2.0 and got["ci90"] == [2.0, 2.0]
    assert rb.boot_diff(a, b, 7) == got and rb.boot_diff([], b, 7)["diff"] is None


def test_engine_overrides_copy_the_configuration():
    config = {"engine": {"families": ["X"], "modelled": {"fo_membership": {"missing_history": "exclude"}}}}
    params = {"staged": {"targets_r": [1.5, 2.0, 2.5], "loss_filters": {"mode": "enforce"}}}
    cfg, prm = rb.engine_overrides("E10", config, params)
    assert prm["staged"]["targets_r"] == [1.0, 1.5, 2.0] and prm["staged"]["loss_filters"]["mode"] == "shadow"
    assert cfg["engine"]["families"] == list(rb.STAGED_FAMILIES)
    assert cfg["engine"]["modelled"]["fo_membership"]["missing_history"] == "current_list"
    assert params["staged"]["targets_r"] == [1.5, 2.0, 2.5] and config["engine"]["families"] == ["X"]
    _, live = rb.engine_overrides("E15", config, params)
    assert live["staged"]["targets_r"] == [1.5, 2.0, 2.5]


def test_part_b_names_parse_and_wide_scales_only_its_timeframe():
    kind, v, mods = rb.b_parse("NIFTY BANK|ORB(120)|15m|WITHSELF|WIDE")
    assert kind == "ORB" and v.arg == (120,) and v.tf == "15m" and mods == ("WITHSELF", "WIDE")
    assert rb.b_parse("NIFTY BANK|STAGED|5m")[0] == "STAGED"
    p = {"risk_clip_pct": {"15m": [0.25, 0.75], "5m": [0.25, 0.75]}}
    wide = rb.b_params(p, "15m", ("WIDE",))
    assert wide["risk_clip_pct"]["15m"] == [0.375, 1.125] and wide["risk_clip_pct"]["5m"] == [0.25, 0.75]
    assert rb.b_params(p, "15m", ("WITHSELF",)) is p
    assert rb.b_base("NIFTY BANK|ORB(90)|15m") == rb.B_REFS["ORB"]


def test_session_bootstrap_matches_the_shared_interval():
    import random
    from types import SimpleNamespace
    from strategy_lab.stats import bootstrap_ci
    rng = random.Random(3)
    trades = [SimpleNamespace(session=f"2020-{1 + i % 12:02d}-{1 + i % 27:02d}", r=round(rng.uniform(-1, 2), 3))
              for i in range(400)]
    assert rb.session_bootstrap_ci(trades, 300) == bootstrap_ci(trades, 300)


def test_early_window_comes_from_the_session_schedule():
    assert rb.early("2020-01-02T09:30:00+05:30") is True
    assert rb.early("2020-01-02T09:44:00+05:30") is True
    assert rb.early("2020-01-02T09:45:00+05:30") is False
    assert rb.early("2020-01-02T09:20:00+05:30") is None


def test_every_registered_trial_is_named_once():
    names = [n for v in rb.trial_names().values() for n in v]
    assert len(names) == len(set(names)) == 36
    assert rb.VARIANTS[1:] == names
