"""T-400.3: the per-trade and daily rupee test values are removed completely (user, 8 Oct 2026), with review M5 and
should-fix 8 (key-name grep plus a hand-reviewed numeric grep)."""
from __future__ import annotations

import importlib
import re
import subprocess
from pathlib import Path

import pytest

from orchestrator import guardrails, option_guide, risk_budget as rb

REPO = Path(__file__).resolve().parents[3]
KEY_NAMES = re.compile(r"per_trade_loss|daily_loss_rupees:\s*\d|max_risk_per_trade_rupees|max_daily_loss_rupees|"
                       r"daily_loss_limit_rupees|effective_per_trade|ceilings|max_drawdown_rupees:\s*\d")
# code, config and UI (review should-fix 8); history (docs/audit, board archive, dated reviews) is not scanned
SCAN = ["mia/config", "mia/orchestrator", "mia/trade_tracker", "mia/web/components",
        "mia/web/lib", "mia/web/app", "aiad/src", "scripts"]
SKIP_PARTS = ("node_modules", "__pycache__", "/tests/", "/dashboard/")   # dashboard: another agent's files (listed)


def _listing():
    # The release gate runs on a `git archive` export (no .git): walk the folders there instead of asking git.
    res = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", *SCAN], cwd=REPO, capture_output=True, text=True)
    if res.returncode == 0:
        return res.stdout.split("\n")
    return [p.relative_to(REPO).as_posix() for top in SCAN for p in (REPO / top).rglob("*")
            if p.is_file() and ".next" not in p.parts]


def _files():
    for rel in _listing():
        if rel and not any(part in f"/{rel}" for part in SKIP_PARTS) and (REPO / rel).is_file():
            if rel.endswith((".py", ".yaml", ".yml", ".js", ".jsx", ".mjs", ".cjs", ".json", ".sh", ".ts", ".tsx")):
                yield rel


def test_guardrails_file_has_no_rupee_keys():
    cfg = guardrails.load()
    assert "per_trade_loss_rupees" not in cfg and "daily_loss_rupees" not in cfg
    # T-882: the trade-count warning stays removed; T-1320 (owner 22 Oct 2026): the cool-down is an advisory preference
    assert cfg["enabled"] is True and cfg["trades_per_day"] is None and cfg["cooldown_after_loss_minutes"] == 30


def test_build_budget_has_no_ceilings_and_option_guide_budget_is_one_r_available():
    b = rb.build_budget(rb.load_config(), {"base": 300000.0, "source": "KITE_MARGINS", "live_cash": 1.0,
                                           "unavailable": {}, "notes": []})
    assert "ceilings" not in b and "effective_per_trade" not in b and "per_trade_binding" not in b
    assert option_guide.budget({"one_r": 3000.0, "one_r_available": 3000.0, "unavailable": {}})["effective"] == 3000.0


def test_risk_gate_imports_and_the_removed_helpers_are_gone_but_stay_unrevivable():
    """Review M5: deleting the helpers without editing CHECKS raised a NameError at import (gate and inbox down)."""
    gate = importlib.reload(importlib.import_module("orchestrator.ideas.risk_gate"))
    for name in ("per_trade_risk", "daily_loss_remaining"):
        assert name not in gate.CHECKS and name not in gate.LABELS and name in gate.REMOVED_CHECKS
    assert not hasattr(gate, "_per_trade_risk") and not hasattr(gate, "_daily_loss_remaining")
    assert not hasattr(gate, "_personal_limit")
    levels = importlib.reload(importlib.import_module("orchestrator.ideas.levels"))
    out = levels.risk_block(50.0, 46.0, [60.0], 350, 350, {"entry": {"min_risk_reward": 1.5}}, "v", one_r=3000.0)
    # T-887: an old caller's 1R yields no budget (facts only)
    assert [c["name"] for c in out["checks"]] == ["risk_reward"] and "budget" not in out


def test_backtest_drawdown_threshold_is_in_r_and_needs_no_daily_budget():
    """Review M5: max_drawdown_rupees was 3 x the removed daily test value; T-400 made it 3 x the computed daily
    budget, which T-882 removed (every cell then held THRESHOLD_MISSING). T-878: the threshold is a fixed number of R
    (the trade's own risk), max_drawdown_r, with no rupee figure and no daily budget behind it."""
    import yaml
    from orchestrator.ideas import backtest_gate
    from replay_lab.backtest import gate_rules
    risk = yaml.safe_load((REPO / "mia/config/risk.yaml").read_text(encoding="utf-8"))
    gate = risk["backtest_gate"]
    assert "max_drawdown_rupees" not in gate and "max_drawdown_daily_budgets" not in gate
    assert gate["max_drawdown_r"] == 9 and not hasattr(backtest_gate, "resolve_drawdown_limit")
    stats = {"n": 100, "t1_rate": 0.9, "break_even_t1_rate": 0.5, "expectancy": 10, "ci_low": 1,
             "stressed_expectancy": 1, "max_dd": 1.0, "max_dd_r": 1.0, "wf_positive_share": 1.0}
    codes = {code for code, _ in gate_rules.threshold_reasons(stats, gate, 30)}
    assert "THRESHOLD_MISSING" not in codes and "DRAWDOWN_EXCEEDED" not in codes


def test_key_name_grep_finds_no_test_limit_key_in_code_config_or_ui():
    hits = []
    for rel in _files():
        for n, line in enumerate((REPO / rel).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if KEY_NAMES.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:120]}")
    assert not hits, "\n".join(hits)


# Hand-reviewed numeric grep (review section 6 "correctly left alone"): each remaining match is a delay, a size, a
# token count, a CSS width, a price or a byte count, never a rupee limit.
NUMERIC_ALLOWED = {
    "aiad/src/aiad/core/staging.py": "THINK_MAX_TOKENS",
    "aiad/src/aiad/intelligence/text.py": "max_tokens",
    "mia/orchestrator/candles.py": ("bars", "MAX_SIZE"),
    "mia/orchestrator/operations.py": "[:1500]",
    "mia/orchestrator/market_context.py": "analytics + confluence 400s a session",   # a count of failed requests (T-1573 comment)
    "mia/web/components/desk/DeskTools.jsx": "}, 1500);",   # display-marks post debounce in ms (T-1601), not a rupee limit
    "mia/web/components/personal/CopyKiteSymbol.jsx": "setTimeout",
    "mia/web/components/shell/Shell.jsx": "Date.now() - armed",   # g-shortcut chord window (ms)
    "scripts/client-e2e.sh": "1509-1892 ms against 1500",   # comment: measured page-load times vs the 1500 ms page budget (gate aaab946c), not a rupee limit
    "mia/web/components/desk/DeskKeys.jsx": "gPending = false; }, 1500);",   # React Desk g-key chord window in ms (T-1607), not a rupee limit
    "mia/web/components/ui/Drawer.tsx": "Date.now() - at < 1500",   # ms window: a drawer opened by a click inside the open drawer (T-1666), not a rupee limit
    "mia/web/components/alerts-global/useGlobalAlerts.js": "export const FIRST_READ_MS = 1500;",   # first-read delay in ms (T-394.3, T-1655), not a rupee limit
}
NUMERIC = re.compile(r"(?<![\d,.])(1,?500|2,?500)(?![\d,])")


def test_numeric_grep_matches_only_the_reviewed_non_limit_uses():
    hits = []
    for rel in _files():
        if rel.endswith(".css"):
            continue
        for n, line in enumerate((REPO / rel).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            needles = NUMERIC_ALLOWED.get(rel, ())
            needles = (needles,) if isinstance(needles, str) else needles
            if NUMERIC.search(line) and not any(n in line for n in needles):
                hits.append(f"{rel}:{n}: {line.strip()[:120]}")
    assert not hits, "\n".join(hits)


def test_no_order_verbs_and_no_raw_margins_body_in_the_new_code():
    for rel in ("mia/orchestrator/capital_snapshot.py", "mia/orchestrator/daily_budget.py", "mia/orchestrator/stop_check.py",
                "mia/orchestrator/exposure.py", "mia/orchestrator/risk_budget_router.py",
                "mia/orchestrator/ideas/card_risk.py"):
        text = (REPO / rel).read_text(encoding="utf-8")
        assert not re.search(r"place_order|modify_order|cancel_order", text), rel
        assert not re.search(r"log\.\w+\([^)]*(response\.text|\.json\(\)|body)", text), rel
