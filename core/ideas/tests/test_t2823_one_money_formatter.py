"""T-2823 (5 Nov live-check review: idea-type stages and research-loop reasons read 'Rs 351'): server texts wrote 'Rs'
from a dozen local formatters with different signs and digit grouping. There is now one server money formatter,
shared.contracts.money (rupee sign, Indian grouping, the web client's minus sign), and no ideas module writes 'Rs'."""
from __future__ import annotations

import re
from pathlib import Path

from shared.contracts.money import group, rupee_price, rupees

IDEAS = Path(__file__).resolve().parents[1]


def test_amounts_and_prices_read_like_the_web_client():
    assert rupees(351) == "₹351" and rupees(-634.4) == "−₹634" and rupees(147, signed=True) == "+₹147"
    assert rupees(132900) == "₹1,32,900" and rupees(5.5) == "₹5.5" and rupees(0, signed=True) == "₹0"
    assert rupees(None) == "unknown" and rupees(float("nan"), unknown="?") == "?"
    assert rupee_price(125.35) == "₹125.35" and rupee_price(24350.5) == "₹24,350.50" and rupee_price(9.0) == "₹9"
    assert group(12345678) == "1,23,45,678" and group(999) == "999"


def test_no_ideas_module_writes_rs_in_a_text():
    """Comments and docstrings may name 'Rs' (an NSE circular's own words); an f-string or string literal may not."""
    pattern = re.compile(r"""f?["'][^"'\n]*\bRs [0{]""")
    offenders = []
    for path in IDEAS.rglob("*.py"):
        if "tests" in path.parts:
            continue
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if pattern.search(code) and not code.lstrip().startswith(('"""', "'''")):
                offenders.append(f"{path.relative_to(IDEAS)}:{no}")
    assert offenders == []
