"""Code/configuration reproducibility; no market data or strategy certification."""
from pathlib import Path
import pytest

from backtest.core import gate_store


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
    staged = source / 'ideas/ideas/staged.py'
    staged.write_bytes(staged.read_bytes() + b'\nSYNTHETIC_IMPLEMENTATION_REVISION = 1\n')
    assert gate_store.gate_config_version(source_root=source) != before


def test_relocated_identical_implementation_has_identical_version(tmp_path):
    first = source_copy(tmp_path / 'first')
    second = source_copy(tmp_path / 'second')
    assert gate_store.gate_config_version(source_root=first) == gate_store.gate_config_version(source_root=second)


def test_missing_implementation_cannot_validate_old_evidence(tmp_path):
    source = source_copy(tmp_path / 'source')
    (source / 'ideas/ideas/staged.py').unlink()
    with pytest.raises(OSError):
        gate_store.gate_config_version(source_root=source)


def test_t1063_a_store_only_change_keeps_the_version_but_a_verdict_change_does_not(tmp_path):
    """T-1063: adding the sample_trades table to gate_store.py (19 Oct) made every stored result stale. Store and
    bookkeeping edits keep the version; an edit to how strategies are read or which settings feed it changes it."""
    source = source_copy(tmp_path / 'source')
    before = gate_store.gate_config_version(source_root=source)
    store = source / 'backtest/core/gate_store.py'
    text = store.read_text(encoding='utf-8')
    store.write_text(text.replace('    def latest_run(self', '    def synthetic_store_helper(self):\n        return None\n\n    def latest_run(self', 1)
                     + '\n# SYNTHETIC comment after the store\n', encoding='utf-8')
    assert gate_store.gate_config_version(source_root=source) == before
    store.write_text(text.replace('def _verdict_inputs(block):', 'def _verdict_inputs(block):\n    block = block', 1), encoding='utf-8')
    assert gate_store.gate_config_version(source_root=source) != before


IMPL = gate_store.implementation_version


def _edit(path, old, new):
    text = path.read_text(encoding='utf-8')
    assert text.count(old) >= 1, old
    path.write_text(text.replace(old, new, 1), encoding='utf-8')


def _write_py(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


PY = '''"""Module doc."""
LIMIT = 3   # a comment


def ratio(a, b):
    """Function doc."""
    return a / b + LIMIT


class Rule:
    """Class doc."""
    def check(self, x):
        return x > LIMIT
'''


@pytest.mark.parametrize('old,new', [
    ('"""Module doc."""', '"""Module doc, reworded (1 Nov: the indicators.py edit)."""'),
    ('"""Function doc."""', '"""Function doc.\n\n    A longer explanation.\n    """'),
    ('"""Class doc."""', "'''Class doc.'''"),
    ('   # a comment', '   # another comment\n# and a new comment line'),
    ('def ratio(a, b):', '\n\ndef ratio(a, b):'),
    ('return a / b + LIMIT', 'return (a / b\n            + LIMIT)'),
])
def test_t2641_docstring_comment_and_layout_edits_keep_the_version(tmp_path, old, new):
    """T-2641 (1 Nov: a docstring edit in shared/contracts/indicators.py threw away every backtest result for a ~70 min
    rebuild): an edit that changes no behaviour keeps implementation_version."""
    source = source_copy(tmp_path / 'source')
    target = source / 'shared/contracts/indicators.py'
    _write_py(target, PY)
    before = IMPL(source)
    _edit(target, old, new)
    assert IMPL(source) == before


@pytest.mark.parametrize('old,new', [
    ('LIMIT = 3', 'LIMIT = 4'),
    ('a / b', 'a // b'),
    ('x > LIMIT', 'x >= LIMIT'),
    ('return x > LIMIT', 'return x > LIMIT\n\n    def extra(self):\n        return None'),
    ('"""Function doc."""', '"Function doc."\n    "a second string is code, not the docstring"'),
])
def test_t2641_logic_edits_change_the_version(tmp_path, old, new):
    source = source_copy(tmp_path / 'source')
    target = source / 'shared/contracts/indicators.py'
    _write_py(target, PY)
    before = IMPL(source)
    _edit(target, old, new)
    assert IMPL(source) != before


def test_t2641_crlf_and_lf_checkouts_have_one_version(tmp_path):
    first, second = source_copy(tmp_path / 'first'), source_copy(tmp_path / 'second')
    (first / 'shared/contracts/indicators.py').write_bytes(PY.encode())
    (second / 'shared/contracts/indicators.py').write_bytes(PY.replace('\n', '\r\n').encode())
    assert IMPL(first) == IMPL(second)


YAML = '''# Selection rules
regimes:
  trend: {adx_min: 20, ema: 21}   # trend filter
  labels: [up, down]
'''


def test_t2641_yaml_comment_and_layout_edits_keep_the_version_a_value_edit_does_not(tmp_path):
    source = source_copy(tmp_path / 'source')
    target = source / 'config/selection.yaml'
    target.write_text(YAML, encoding='utf-8')
    before = IMPL(source)
    target.write_text('# reworded header\n\nregimes:\n  labels:\n    - up\n    - down\n  trend:\n    ema: 21\n'
                      '    adx_min: 20   # moved\n', encoding='utf-8')
    assert IMPL(source) == before
    target.write_text(YAML.replace('adx_min: 20', 'adx_min: 25'), encoding='utf-8')
    assert IMPL(source) != before
    target.write_text(YAML.replace('adx_min: 20', "adx_min: '20'"), encoding='utf-8')   # a type change counts
    assert IMPL(source) != before


def test_t2641_versioned_config_comment_keeps_the_gate_version_a_value_does_not(tmp_path):
    folder = tmp_path / 'config'
    folder.mkdir()
    for name in gate_store.VERSIONED_CONFIG:
        if (gate_store.CONFIG_DIR / name).is_file():
            (folder / name).write_bytes((gate_store.CONFIG_DIR / name).read_bytes())
    before = gate_store.gate_config_version(folder)
    costs = folder / 'costs.yaml'
    original = costs.read_text(encoding='utf-8')
    costs.write_text('# SYNTHETIC comment\n\n' + original + '\n# trailing comment\n', encoding='utf-8')
    assert gate_store.gate_config_version(folder) == before
    costs.write_text(original + '\nsynthetic_cost_revision: 1\n', encoding='utf-8')
    assert gate_store.gate_config_version(folder) != before


def test_t2641_gate_store_docstring_edit_keeps_the_version(tmp_path):
    """T-1063's reduction stays: of gate_store.py only VERSIONED_HERE counts, and now by meaning."""
    source = source_copy(tmp_path / 'source')
    before = IMPL(source)
    store = source / 'backtest/core/gate_store.py'
    _edit(store, '"""Hash of every input that changes a cell or a gate verdict (see the module docstring)."""',
          '"""SYNTHETIC reworded docstring."""')
    assert IMPL(source) == before
    _edit(store, 'STATUSES = ("PUBLISHED_PRIOR", "UNPROVEN", "DISABLED")', 'STATUSES = ("PUBLISHED_PRIOR", "UNPROVEN")')
    assert IMPL(source) != before
