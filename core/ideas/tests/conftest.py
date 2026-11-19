import pytest

from shared.observability.tests.data_root_stand_in_check import fail_on_stand_in


@pytest.fixture(autouse=True)
def no_kept_contract_checks():
    """8 Oct 2026: a LIVE IdeaStore registers its kept-contract memory process-wide; it never leaks between tests."""
    from ideas import contract_validity
    contract_validity.set_memory(None)
    yield
    contract_validity.set_memory(None)


@pytest.fixture(autouse=True)
def no_kept_alert_record():
    """T-3768: the record of past alerts by kind is kept process-wide (a monitor build refreshes it); one test's never
    reaches the next."""
    from ideas import alert_record
    alert_record._cache.clear()
    yield
    alert_record._cache.clear()


@pytest.fixture(autouse=True)
def no_kept_upstream_states():
    """T-4077: the GET build's last good positions and the quote feed's last known state are kept process-wide; one
    test's never reaches the next."""
    from ideas.ideas import liquidity, monitor
    monitor._TRACKER_KEPT.clear()
    liquidity.QUOTE_FEED.reset()
    yield
    monitor._TRACKER_KEPT.clear()
    liquidity.QUOTE_FEED.reset()


@pytest.fixture(autouse=True)
def ai_not_known_off():
    """T-3040: "the model runtime is down" is remembered process-wide; one test's answer never reaches the next test."""
    from ideas import ai_text
    ai_text._off_checked_at = None
    yield
    ai_text._off_checked_at = None


@pytest.fixture(autouse=True)
def no_machine_signal_mode_override(monkeypatch, tmp_path):
    """A real /etc/mia/collector.override.yaml on the machine must never change test outcomes (signal_mode.py)."""
    monkeypatch.setenv("MIA_SIGNAL_ENGINE_OVERRIDE", str(tmp_path / "no-override.yaml"))


@pytest.fixture(autouse=True)
def option_paper_only_off(monkeypatch):
    """Owner 26 Oct 2026: OPTION_PAPER_ONLY is ON by default in the service; the older suites test option approvals and
    alerts with it off. test_option_paper_only.py runs the default (ON)."""
    monkeypatch.setenv("OPTION_PAPER_ONLY", "false")


@pytest.fixture(autouse=True)
def idea_types_proven_unless_testing_it(request, monkeypatch):
    """T-2688 (owner 2 Nov 2026 night): an idea type is watch only until it is proven (T-2878: card_readiness.type_proof,
    the one verdict). Test stores have no paper ledger nor backtest, so the older suites, which test approvals and the
    other readiness steps, read every type as proven; test_t2688_idea_type_proof.py, test_t2878_one_proof_verdict.py
    and test_t2766_proof_rule_upgrade.py (T-2766: trading days + the clustered bootstrap bound) run the real rule."""
    if request.module.__name__.endswith(("test_t2688_idea_type_proof", "test_t2642_provenance_lifecycle", "test_t3144_my_strategies",
                                         "test_owner_5nov_desk_simplify", "test_t2878_one_proof_verdict",
                                         "test_t2901_intraday_backtest_rows", "test_t3009_modelled_haircut",
                                         "test_t2766_proof_rule_upgrade", "test_t3075_paper_owner_review",
                                         "test_t3128_recent_read_bounded")):
        return
    from ideas.ideas import card_readiness
    real = card_readiness.type_proof
    monkeypatch.setattr(card_readiness, "type_proof",
                        lambda *a, **k: {**real(*a, **k), "proven": True, "why": None, "failing": None})


@pytest.fixture(autouse=True)
def option_cards_with_the_day_unless_testing_it(request, monkeypatch):
    """T-2952 (owner decision 5 Nov 2026 16:10): an option card not checked with the NIFTY day is never Ready -
    verified (card_readiness.nifty_day fails closed). Test stores stamp no NIFTY day (no NIFTY bars), so the older
    suites, which test approvals and the other readiness steps, read an UNSTAMPED card as with the day; a stamped one
    keeps its own answer. test_t2952_nifty_day_verified.py runs the real rule."""
    if request.module.__name__.endswith("test_t2952_nifty_day_verified"):
        return
    from ideas.ideas import card_readiness, market_now
    real = card_readiness.nifty_day

    def stamped_or_with(detail):
        market = (detail or {}).get(market_now.KEY) if isinstance(detail, dict) else None
        if isinstance(market, dict) and isinstance(market.get(market_now.WITH_DAY_KEY), dict):
            return real(detail)
        fact = market_now.day_fact(True, "TEST: no NIFTY bars in a test store")
        return {k: fact[k] for k in card_readiness.DAY_KEYS}
    monkeypatch.setattr(card_readiness, "nifty_day", stamped_or_with)


@pytest.fixture(autouse=True)
def no_background_idea_scans(monkeypatch):
    """Test apps use fake credentials; the live idea worker must never reach real data sources."""
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.setenv("NIFTY_CONTEXT_ENABLED", "false")   # T-2144: the NIFTY context source must not run in unit tests
    monkeypatch.setenv("CAPITAL_SNAPSHOT_WORKER_ENABLED", "false")   # T-948: no Kite margins read in unit tests
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "0")
    monkeypatch.setenv("MARKET_CONTEXT_WARM_ENABLED", "false")   # T-968: no warm-up Insight reads in unit tests
    monkeypatch.setenv("MOOD_RECORDER_ENABLED", "false")   # T-3747: no mood recorder reads in unit tests
    monkeypatch.setenv("CHAIN_SYMBOLS_READ_ENABLED", "false")    # T-1566: no background served-list read in unit tests
    monkeypatch.setenv("ORCHESTRATOR_ENGINE_BARS", "false")   # T-1176: no read of a live engine's bars in unit tests
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "false")   # T-2198: no start-up self-reads (test_t2198_startup_warm.py runs it)


@pytest.fixture(autouse=True)
def liquid_quote_unless_testing_liquidity(request, monkeypatch):
    """T-278/T-318: live option ideas need a live quote to be approved. Other tests exercise approvals, not the quote,
    so the quote is stubbed OK; test_liquidity_quote.py runs the real code (its own tests stub the chain read)."""
    # T-827: the tape runs the real prefetch; T-1389: the replay quotes port runs through the real prefetch
    if request.module.__name__.endswith(("test_liquidity_quote", "test_t827_desk_tape", "test_t1389_data_ports",
                                    "test_g6_quiet_quotes")):
        return
    from ideas.ideas import liquidity

    async def liquid(symbol, contract, limits, client_factory=None):
        return {"verdict": "OK", "reasons": [], "source": "TEST", "spread_pct": 1.0, "volume_lots": 1000, "oi_lots": 5000}
    monkeypatch.setattr(liquidity, "option_quote", liquid)

    async def stock_prices(symbols, client_factory=None):   # T-501: the stock cards' quotes, stubbed like the option one
        return {liquidity.equity_symbol(s): ({"ltp": None, "as_of": None, "source": "TEST"}, None) for s in symbols}
    if not request.module.__name__.endswith(("test_t501_equity_live_price", "test_equity_quotes_batch")):
        monkeypatch.setattr(liquidity, "equity_quotes", stock_prices)   # equity_quote reads it too

    async def no_prefetch(tradingsymbols, client_factory=None, **_kw):   # T-526: no real Insight read from other tests
        return None
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", no_prefetch)


@pytest.fixture(autouse=True)
def quote_market_not_quiet_unless_testing_it(request, monkeypatch):
    """G6 #8: liquidity's quote reads follow the quiet-market rule (shared.session.quiet_since of the wall clock). The
    quote tests build quotes relative to the real now, so on a weekend or night they would take the closed-market path;
    they test the in-session rules, so the market reads as moving. test_g6_quiet_quotes runs the real rule."""
    if request.module.__name__.endswith("test_g6_quiet_quotes"):
        return
    from ideas.ideas import liquidity
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: None)


@pytest.fixture(autouse=True)
def fresh_liquidity_state():
    """Regression (committee 6 Oct): the three approval tests test_advisory_hold_routes_exactly_as_with_the_gate_off,
    test_approve_enter_unlink_skip_over_http and test_enforce_mode_requires_an_override_reason_to_approve_a_blocked_idea
    passed alone but failed in the full run. Live option approval reads a quote through liquidity.option_quote, whose
    module-level CACHE (incl. cached 'Insight down' failures) and _INFLIGHT tasks (bound to a finished TestClient
    loop) outlive a test. Reset both around every test so no test sees another's quote state."""
    from ideas import chain_symbols
    from ideas.ideas import liquidity
    liquidity.CACHE.clear()
    liquidity._INFLIGHT.clear()
    liquidity.reset_quote_state()
    chain_symbols.reset()   # T-1566: the served chain list and refusals never leak between tests
    yield
    liquidity.CACHE.clear()
    liquidity._INFLIGHT.clear()
    liquidity.reset_quote_state()


@pytest.fixture(autouse=True)
def fresh_kept_upstream_answers():
    """Perf sweep 30 Oct: the risk budget's kept margins / Tracker positions answers are process-wide (one per source);
    no test sees another's (nor a background read bound to another test's event loop)."""
    from ideas import backtest_summary, risk_budget_router
    shared = (risk_budget_router.KEPT_MARGINS, risk_budget_router.KEPT_POSITIONS, backtest_summary.FAMILIES_KEPT)
    for kept in shared:
        kept.reset()
    yield
    for kept in shared:
        kept.reset()


@pytest.fixture(autouse=True)
def fresh_early_exit_bars_source():
    """build_router registers a process-wide early-exit bar source (T-331); keep one test's router from leaking it into the next
    (test_early_exit's monitor test expects 'no bar source wired' unless it registers one itself)."""
    from ideas.ideas import early_exit
    early_exit.set_bars_source(None)
    yield
    early_exit.set_bars_source(None)



_RISK_GATE_LOAD_CONFIG = []


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    if not _RISK_GATE_LOAD_CONFIG:
        from shared.contracts import risk_rules
        _RISK_GATE_LOAD_CONFIG.append(risk_rules.load_config)
    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """T-655: test_t374_reliability once replaced risk_gate.load_config (now shared.contracts.risk_rules, T-3023)
    with a bare assignment, so every later test in the process ran with an empty risk config (no checks, no quote
    reads) and test_t566_inbox_diet failed only when the files shared one process. This runs after every fixture finalizer (monkeypatch undo included): a test that leaves
    load_config replaced gets a teardown error here, at the source, and the next test starts from the real one."""
    yield
    from shared.contracts import risk_rules
    current = risk_rules.load_config                 # a reload (test_t400) gives a new but genuine function: not a leak
    genuine = (getattr(current, "__module__", None) == risk_rules.__name__
               and getattr(current, "__qualname__", None) == "load_config")
    if _RISK_GATE_LOAD_CONFIG and not genuine:
        risk_rules.load_config = _RISK_GATE_LOAD_CONFIG[0]
        raise AssertionError(f"{item.nodeid} replaced risk_rules.load_config without restoring it; use monkeypatch.setattr")
    # T-4138: the ideas tests point the backtest at temporary data roots too; no stand-in data_root outlives its test
    fail_on_stand_in()


@pytest.fixture(autouse=True)
def _no_annotation_config_cache(monkeypatch):
    """Owner 20 Oct: the Desk caches its annotation config for 30 s in service; tests change config between reads."""
    from ideas.ideas.router import card_annotation
    from ideas.ideas import read_views
    monkeypatch.setattr(card_annotation, "ANNOT_CONFIG_TTL", 0.0)
    read_views._ANNOT_CONFIG.update(value=None, at=0.0)
