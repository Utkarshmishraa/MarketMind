"""T-905 / SSOT-02: one index-name map. The Signal Engine names FINNIFTY "NIFTY FIN SERVICE" since T-896; the alias
copies in signal_router (INDEX_ROOTS / root_for), premarket_plan, ideas levels / card_risk / backtest_gate / staged /
ban_gate / event_check / messages, stop_check, desk_watch, watch_market, tracker_quotes, the signal engine collector and
the selection pipeline knew only NIFTY / BANKNIFTY (or missed the spot names). They are now projections of
market_contracts/kite_names.py, and a grep guard fails when a new hard-coded index alias dict / set appears elsewhere."""
import re
from pathlib import Path

import pytest

from market_contracts import kite_names as K

MIA = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name,root", [
    ("NIFTY", "NIFTY"), ("NIFTY 50", "NIFTY"), ("NIFTY_50", "NIFTY"), ("NSE:NIFTY 50", "NIFTY"), (" nifty 50 ", "NIFTY"),
    ("BANKNIFTY", "BANKNIFTY"), ("NIFTY BANK", "BANKNIFTY"), ("NIFTY_BANK", "BANKNIFTY"), ("NSE:NIFTY BANK", "BANKNIFTY"),
    ("FINNIFTY", "FINNIFTY"), ("NIFTY FIN SERVICE", "FINNIFTY"), ("NIFTY_FIN_SERVICE", "FINNIFTY"),
    ("MIDCPNIFTY", "MIDCPNIFTY"), ("NIFTY MID SELECT", "MIDCPNIFTY"), ("NIFTYNXT50", "NIFTYNXT50"),
    ("NIFTY NEXT 50", "NIFTYNXT50"), ("SENSEX", "SENSEX"), ("BSE:SENSEX", "SENSEX"), ("BANKEX", "BANKEX"),
])
def test_every_alias_form_resolves_to_the_root(name, root):
    assert K.index_root(name) == root
    assert K.is_index(name)


@pytest.mark.parametrize("name", ["RELIANCE", "NIFTYIT", "NIFTY 500", "", None, "NSE:RELIANCE"])
def test_stocks_and_unknown_names_are_not_indices(name):
    assert K.index_root(name) is None and not K.is_index(name) and K.index_daily_key(name) is None


def test_daily_keys_keep_the_historical_store_names():
    """T-591: NIFTY daily bars are stored as NIFTY_50; every other index under its option root."""
    assert K.index_daily_key("NIFTY") == K.index_daily_key("NIFTY 50") == "NIFTY_50"
    assert K.index_daily_key("NIFTY BANK") == K.index_daily_key("BANKNIFTY") == "BANKNIFTY"
    assert K.index_daily_key("NIFTY FIN SERVICE") == "FINNIFTY"


def test_signal_router_routes_the_engine_finnifty_name_to_its_root():
    """The audit's regression: root_for("NIFTY FIN SERVICE") returned "NIFTY FIN SERVICE", so the catalogue missed."""
    from orchestrator.signal_router import INDEX_ROOTS, root_for
    assert root_for("NIFTY FIN SERVICE", None) == "FINNIFTY"
    assert root_for("FINNIFTY", "NIFTY FIN SERVICE") == "FINNIFTY"
    assert root_for("NIFTY MID SELECT", None) == "MIDCPNIFTY"
    assert root_for("NIFTY_BANK", None) == "BANKNIFTY" and root_for("NIFTY 50", None) == "NIFTY"
    assert root_for("reliance", None) == "RELIANCE"
    assert INDEX_ROOTS is K.INDEX_ROOT_ALIASES


def test_the_python_readers_use_the_one_map():
    from orchestrator import desk_watch, premarket_plan
    from market_contracts import stop_check
    from orchestrator.ideas import ban_gate, event_check, messages, staged
    assert premarket_plan.SCANNER_INDEX_NAMES == {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}
    assert premarket_plan.DAILY_SYMBOLS == {"NIFTY": "NIFTY_50", "BANKNIFTY": "BANKNIFTY"}
    for aliases in (ban_gate.DEFAULT_INDEX_UNDERLYINGS, event_check.INDEX_UNDERLYINGS, messages.INDEX_UNDERLYINGS,
                    stop_check.INDEX_UNDERLYINGS, desk_watch.INDEX_SYMBOLS):
        assert aliases is K.INDEX_ALIASES
    # staged keeps its T-415 NSE fallback scope, in every alias form
    assert staged.INDEX_ROOTS == {a for a, r in K.INDEX_ROOT_ALIASES.items() if r in staged.FALLBACK_INDEX_ROOTS}
    assert "NIFTY FIN SERVICE" in ban_gate.index_underlyings()
    assert "NIFTY FIN SERVICE" in staged.INDEX_ROOTS and staged.is_index_symbol("NIFTY FIN SERVICE")
    assert desk_watch.INDEX_SYMBOLS and "NIFTY FIN SERVICE" in desk_watch.INDEX_SYMBOLS


def test_signal_engine_future_names_come_from_the_home():
    from signal_engine import collector
    assert collector._INDEX_FUT_NAME["NIFTY FIN SERVICE"] == "FINNIFTY"
    assert collector._INDEX_FUT_NAME == {spot: root for root, spot in K.INDEX_SPOT_NAMES.items()}


def test_selection_pipeline_names_indices_from_the_home():
    import yaml
    cfg = yaml.safe_load((MIA / "config" / "selection.yaml").read_text(encoding="utf-8"))
    assert "symbol_aliases" not in cfg["data"]          # the yaml copy (NIFTY / BANKNIFTY only) is gone
    src = (MIA / "replay_lab" / "selection" / "dataset.py").read_text(encoding="utf-8")
    assert '["symbol_aliases"]' not in src and "INDEX_SPOT_NAMES" in src


# ── guard: no new hard-coded index alias map outside the home ──────────────────────────────────────────────────────────
_ALIAS = "|".join(re.escape(spot) for spot in K.INDEX_SPOT_NAMES.values() if spot not in K.INDEX_SPOT_NAMES) + \
    "|NIFTY_50|NIFTY_BANK|NSE:NIFTY 50|NSE:NIFTY BANK"
# a dict key (at the line start, after '{' or ',') or a dict value (followed by ',' or '}' or the line end)
_DICT_ENTRY = re.compile(rf"""(?:^|[{{,])\s*["']({_ALIAS})["']\s*:|:\s*["']({_ALIAS})["']\s*(?:[,}}]|$)""")
_ROOT = re.compile(r"""["'](%s)["']""" % "|".join(sorted(K.INDEX_SPOT_NAMES, key=len, reverse=True)))
_BRACES = re.compile(r"\{[^{}]*\}")
# the home itself; the desk copy (checked against it by tests/test_t905_index_names.js); one non-alias payload field
_ALLOWED = {"market_contracts/kite_names.py": None,
            "index_constituents.py": '"index": "NIFTY 50"'}
_SKIP_DIRS = {"tests", "server", "node_modules", "__pycache__", "deploy", "data_backup", "evidence", ".venv", "data"}


def _sources():
    for path in MIA.rglob("*.py"):
        if not _SKIP_DIRS & set(path.relative_to(MIA).parts[:-1]):
            yield path
    yield from (MIA / "web" / "lib" / "desk-logic").glob("*.js")


def _offences(rel: str, text: str) -> list[str]:
    if rel == "web/lib/desk-logic/desk-rows.js":   # T-1655: moved from desk-model.js with the list row model
        text = re.sub(r"const INDEX_SPOT_NAMES = Object\.freeze\(\{[^}]*\}\);", "", text)
    allowed = _ALLOWED.get(rel, "")
    if allowed is None:
        return []
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if allowed and allowed in line:
            continue
        if _DICT_ENTRY.search(line) or any(len(set(_ROOT.findall(b))) >= 2 for b in _BRACES.findall(line)):
            out.append(f"{rel}:{n}: {line.strip()[:120]}")
    return out


def test_no_hard_coded_index_alias_map_outside_the_home():
    offences = []
    for path in _sources():
        rel = path.relative_to(MIA).as_posix()
        offences += _offences(rel, path.read_text(encoding="utf-8", errors="replace"))
    assert not offences, ("index alias maps must come from market_contracts/kite_names.py (T-905):\n"
                          + "\n".join(offences))


@pytest.mark.parametrize("snippet", [
    'INDEX_ROOTS = {"NIFTY": "NIFTY", "NIFTY 50": "NIFTY", "BANKNIFTY": "BANKNIFTY"}',
    "names = {'FINNIFTY': 'NIFTY FIN SERVICE'}",
    'IDX = frozenset({"NIFTY", "BANKNIFTY", "FINNIFTY"})',
    "const ALIAS = {'NIFTY_50': 'NIFTY'};",
])
def test_the_guard_catches_the_old_copies(snippet):
    assert _offences("orchestrator/new_module.py", snippet)


def test_the_guard_allows_scope_lists_and_single_index_checks():
    for line in ('INDICES = ("NIFTY", "BANKNIFTY")', 'if symbol == "NIFTY 50":', 'elif x in {"BANKNIFTY", "NIFTYBANK"}:'):
        assert not _offences("orchestrator/new_module.py", line), line
