"""Code/configuration reproducibility; no market data or strategy certification."""
from pathlib import Path
import pytest

from replay_lab.backtest import gate_store


def source_copy(root):
    original = Path(gate_store.__file__).resolve().parents[2]
    for name in gate_store.IMPLEMENTATION_FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((original / name).read_bytes())
    return root


def test_strategy_code_change_invalidates_evidence_without_parameter_change(tmp_path):
    source = source_copy(tmp_path / 'source')
    before = gate_store.gate_config_version(source_root=source)
    staged = source / 'orchestrator/ideas/staged.py'
    staged.write_bytes(staged.read_bytes() + b'\n# SYNTHETIC implementation revision\n')
    assert gate_store.gate_config_version(source_root=source) != before


def test_relocated_identical_implementation_has_identical_version(tmp_path):
    first = source_copy(tmp_path / 'first')
    second = source_copy(tmp_path / 'second')
    assert gate_store.gate_config_version(source_root=first) == gate_store.gate_config_version(source_root=second)


def test_missing_implementation_cannot_validate_old_evidence(tmp_path):
    source = source_copy(tmp_path / 'source')
    (source / 'orchestrator/ideas/staged.py').unlink()
    with pytest.raises(OSError):
        gate_store.gate_config_version(source_root=source)


def test_t1063_a_store_only_change_keeps_the_version_but_a_verdict_change_does_not(tmp_path):
    """T-1063: adding the sample_trades table to gate_store.py (19 Oct) made every stored result stale. Store and
    bookkeeping edits keep the version; an edit to how strategies are read or which settings feed it changes it."""
    source = source_copy(tmp_path / 'source')
    before = gate_store.gate_config_version(source_root=source)
    store = source / 'replay_lab/backtest/gate_store.py'
    text = store.read_text(encoding='utf-8')
    store.write_text(text.replace('    def latest_run(self', '    def synthetic_store_helper(self):\n        return None\n\n    def latest_run(self', 1)
                     + '\n# SYNTHETIC comment after the store\n', encoding='utf-8')
    assert gate_store.gate_config_version(source_root=source) == before
    store.write_text(text.replace('def _verdict_inputs(block):', 'def _verdict_inputs(block):\n    # SYNTHETIC verdict input change', 1), encoding='utf-8')
    assert gate_store.gate_config_version(source_root=source) != before
