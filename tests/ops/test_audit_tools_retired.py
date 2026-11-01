"""Owner 1 Nov 2026 ("don't keep anything which is not relevant and old"): the October 2026 one-time audit scripts
(docs/audit/2026-10/tools, about 290 files) are deleted; git history keeps them (543472879). The two files code still
reads moved next to their readers: the T-369 indicator oracle (core/tests/fixtures/indicator_oracle.py, read by three
indicator tests) and the T-375 mutant catalogue. T-2612 (1 Nov): that catalogue still named mia/orchestrator paths and
no gate or job ran the mutation floor (out of the gate since 24 Oct), so the floor and its catalogue are retired
(deleted; git history keeps them). Old code: the folder existed and three tests and the mutation floor read files in it.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
READERS = ("core/broker/tests/test_wilder_indicators.py", "core/broker/tests/test_chart_history_service.py",
           "core/ideas/tests/test_t958_one_indicator_implementation.py")


def test_the_audit_folder_is_gone_and_its_two_read_files_sit_with_their_readers():
    assert not (ROOT / "docs" / "audit").exists()
    assert (ROOT / "core" / "tests" / "fixtures" / "indicator_oracle.py").is_file()



def test_the_mutation_floor_is_retired_with_its_catalogue():
    """T-2612: no gate, job or command list runs it any more."""
    assert not (ROOT / "scripts" / "mutation_floor.py").exists() and not (ROOT / "scripts" / "mutation").exists()
    assert "mutation_floor" not in (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")


def test_no_code_reads_or_cites_the_deleted_folder():
    for rel in READERS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert '"audit"' not in text and "docs/audit" not in text, rel
