"""T-2823 (5 Nov live-check review: idea-type stages and research-loop reasons read 'Rs 351'): server texts wrote 'Rs'
from a dozen local formatters with different signs and digit grouping. There is now one server money formatter,
shared.contracts.money (rupee sign, Indian grouping, the web client's minus sign), and no ideas module writes 'Rs'.
T-2976: nor do trades, market-data or the backtest report lines; the collector's lines wait for its own deploy lane."""
from __future__ import annotations

import re
from pathlib import Path

from shared.contracts.money import group, rupee_crore, rupee_price, rupees

IDEAS = Path(__file__).resolve().parents[1]
CORE = IDEAS.parent
SCOPE = (IDEAS, CORE / "trades", CORE / "market_data", CORE / "backtest/core/cli.py",
         CORE / "backtest/tools/forward_paper_trial.py", CORE / "collector")
# The collector deploys only off-market on its own lane: its texts move on the collector ticket. Only shrinks.
PENDING = {"collector/validation.py:454", "collector/validation.py:456", "collector/validation.py:460",
           "collector/variants.py:425", "collector/variants.py:426", "collector/variants.py:427"}
PATTERN = re.compile(r"""f?["'][^"'\n]*\bRs [0{]""")


def test_amounts_and_prices_read_like_the_web_client():
    assert rupees(351) == "₹351" and rupees(-634.4) == "−₹634" and rupees(147, signed=True) == "+₹147"
    assert rupees(132900) == "₹1,32,900" and rupees(5.5) == "₹5.5" and rupees(0, signed=True) == "₹0"
    assert rupees(None) == "unknown" and rupees(float("nan"), unknown="?") == "?"
    assert rupee_price(125.35) == "₹125.35" and rupee_price(24350.5) == "₹24,350.50" and rupee_price(9.0) == "₹9"
    assert group(12345678) == "1,23,45,678" and group(999) == "999"


def test_crore_amounts_read_with_the_rupee_sign():
    assert rupee_crore(12_000_000) == "₹1.20 Cr" and rupee_crore(-2.1e7) == "−₹2.10 Cr"
    assert rupee_crore(1234.5e7) == "₹1,234.50 Cr" and rupee_crore(None) == "unknown"


def _rs_lines() -> list[str]:
    """Comments and docstrings may name 'Rs' (an NSE circular's own words); an f-string or string literal may not."""
    offenders = []
    for root in SCOPE:
        for path in ([root] if root.is_file() else root.rglob("*.py")):
            if "tests" in path.relative_to(CORE).parts:
                continue
            for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#", 1)[0]
                if PATTERN.search(code) and not code.lstrip().startswith(('"""', "'''")):
                    offenders.append(f"{path.relative_to(CORE).as_posix()}:{no}")
    return offenders


def test_no_service_text_writes_rs():
    found = set(_rs_lines())
    assert sorted(found - PENDING) == []
    assert sorted(PENDING - found) == [], "a pending collector line moved or was fixed: update PENDING"
