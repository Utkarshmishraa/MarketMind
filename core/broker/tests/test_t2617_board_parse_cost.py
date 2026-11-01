"""T-2617: the Dev board summary's cold read (the first read after every board write) parsed the 3 MB board with a
per-character Python loop in split_row (0.8 of 0.9 s, cProfile 1 Nov 2026). split_row now visits only the special
characters (escaped pipe, backtick, pipe). Measured by counting the Python lines it executes, never by timing."""
import sys

from src.services import development_workspace as dw


def _lines_executed(func, *args) -> int:
    count = 0

    def tracer(frame, event, arg):
        nonlocal count
        if frame.f_code is dw.split_row.__code__:
            if event == 'line':
                count += 1
            return tracer
        return None

    sys.settrace(tracer)
    try:
        func(*args)
    finally:
        sys.settrace(None)
    return count


def test_long_row_costs_per_cell_not_per_character():
    scope = 'acceptance words ' * 1200          # a 20 000-character scope cell, like the board's longest rows
    row = f'| T-1 | P1 · title | Claude | Claude | IN REVIEW | {scope} |'
    assert len(row) > 20_000
    assert dw.split_row(row)[5] == scope.strip()
    # 6 cells: a few lines per separator plus the fixed lines. The old loop ran ~5 lines per character (> 100 000).
    assert _lines_executed(dw.split_row, row) < 100


def test_cells_unchanged_for_escapes_and_code_spans():
    assert dw.split_row('| a | `x|y` | b\\|c |') == ['a', '`x|y`', 'b|c']
    assert dw.split_row('|a\\\\|b|') == ['a\\|b']          # a backslash, then an escaped pipe
    assert dw.split_row('| `open | a | b') == ['`open | a | b']   # an unclosed code span keeps its pipes
    assert dw.split_row('|x\\|') == ['x|']                  # an escaped trailing pipe is text, not the row's end
    assert dw.split_row('| T-9 |  spaced  || last |') == ['T-9', 'spaced', '', 'last']
    assert dw.split_row('no pipes at all') == ['no pipes at all']
