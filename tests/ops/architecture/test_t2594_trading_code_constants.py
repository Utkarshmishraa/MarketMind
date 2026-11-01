"""T-2594 (target architecture view 05: trading constants in code are in the settings registry).

T-1193 classifies every module-level UPPER_CASE numeric constant of the folders in core/config/settings_registry.yaml
code_constants.scope: a TRADING_VALUE / MARKET_FACT carries its value (a silent change in code fails), status and
meaning; anything else (OPERATIONS, PROTOCOL, MATH, DISPLAY) carries its reason. That scope left out the trades and
market-data services, so a hard-coded trading number there was never checked. This guard pins the scope to every
service that holds trading code and runs the one classifier (ideas/settings_overview.code_constant_problems) on it.
Old code: core/trades and core/market_data were outside the scope (54 constants unclassified).

Never narrow the scope to make this pass: classify the constant in the registry, with its meaning or its reason."""
from __future__ import annotations

import sys

import yaml

from .index import ROOT

REGISTRY = ROOT / "core" / "config" / "settings_registry.yaml"
# The services whose code makes or tracks trading decisions (core/AGENTS.md service table): ideas, trades, market-data
TRADING_CODE = ("core/ideas", "core/trades", "core/market_data")


def _registry() -> dict:
    return yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))


def _classifier():
    if str(ROOT / "core") not in sys.path:
        sys.path.insert(0, str(ROOT / "core"))
    from ideas import settings_overview
    return settings_overview


def _covered(folder: str, scope: list[str]) -> bool:
    return any(folder == s or folder.startswith(s.rstrip("/") + "/") for s in scope)


def test_the_scope_covers_every_service_with_trading_code():
    scope = (_registry().get("code_constants") or {}).get("scope") or []
    missing = [f for f in TRADING_CODE if not _covered(f, scope)]
    assert not missing, f"code_constants.scope must cover the trading code folders; missing {missing}"


def test_every_trading_code_constant_is_classified_with_its_value_or_reason():
    so = _classifier()
    problems = [p for p in so.code_constant_problems(_registry(), ROOT)
                if any(p.startswith(f) or f" {f}/" in p for f in TRADING_CODE)]
    assert not problems, "\n".join(problems)


def test_a_new_trading_number_in_the_trades_service_fails(tmp_path):
    """The classifier sees the trades folder: an unclassified constant there is reported, a classified one is not."""
    so = _classifier()
    pkg = tmp_path / "core" / "trades"
    pkg.mkdir(parents=True)
    (pkg / "rules.py").write_text("STOP_BUFFER_PCT = 0.5\nPAGE = 500\n", encoding="utf-8")
    registry = {"code_constants": {"scope": list(TRADING_CODE), "constants": [
        {"file": "core/trades/rules.py", "class": "OPERATIONS", "names": ["PAGE"], "reason": "page size"}]}}
    problems = so.code_constant_problems(registry, tmp_path)
    assert len(problems) == 1 and "STOP_BUFFER_PCT" in problems[0] and "unclassified" in problems[0]
