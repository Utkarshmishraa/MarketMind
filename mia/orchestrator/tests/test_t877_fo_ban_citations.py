"""T-877: the F&O ban rule cites the CURRENT primary sources (D-004), not only the December 2024 master circular.

SEBI circular SEBI/HO/MRD/TPD-1/P/CIR/2025/79 (29 May 2025, effective 1 Oct 2025) changed the MWPL definition
(lower of 15% of free float and 65x ADDV, floor 10%) and moved the 95% test to delta-adjusted FutEq OI; NSE circular
NSE/SURV/71090 (31 Oct 2025) added intraday MWPL snapshots from 3 Nov 2025. Sources and access dates:
docs/reviews/2026-10/t877-citations-2026-10-17.md. A simple string check: it fails on the old citations (registry
fo_ban rows with no circular, ban_gate.py citing only the Dec 2024 master circular and its 20%-of-free-float MWPL).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

MIA = Path(__file__).resolve().parents[2]
CURRENT_SEBI = "SEBI/HO/MRD/TPD-1/P/CIR/2025/79"
CURRENT_NSE = "NSE/SURV/71090"
SEBI_ID = re.compile(r"SEBI/HO/[A-Za-z0-9/\-]+?/\d{4}/\d+")
TEXT_FIELDS = ("meaning", "note", "enforcement_evidence")


def _fo_ban_entries() -> list[dict]:
    registry = yaml.safe_load((MIA / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    return [e for e in registry["settings"] if "fo_ban" in str(e.get("id", ""))]


def test_registry_fo_ban_evidence_names_the_current_circular():
    entries = _fo_ban_entries()
    assert entries, "no fo_ban entry in settings_registry.yaml"
    cited = []
    for entry in entries:
        text = " ".join(str(entry.get(k) or "") for k in TEXT_FIELDS)
        ids = SEBI_ID.findall(text)
        cited += ids
        assert all(i == CURRENT_SEBI for i in ids), f"{entry['id']} cites a SEBI circular other than {CURRENT_SEBI}: {ids}"
        if ids or "circular" in text.lower():
            assert CURRENT_SEBI in text and CURRENT_NSE in text, f"{entry['id']} cites an old circular only"
        assert "20% of free float" not in text and "20 percent of free float" not in text, entry["id"]
    assert CURRENT_SEBI in cited, "no fo_ban registry entry cites the current SEBI circular"


def test_ban_gate_docstring_cites_the_current_circular():
    from orchestrator.ideas import ban_gate
    doc = ban_gate.__doc__ or ""
    assert CURRENT_SEBI in doc and CURRENT_NSE in doc
    assert "65x" in doc and "FutEq" in doc and "80%" in doc
