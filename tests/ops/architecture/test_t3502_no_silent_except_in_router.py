"""T-3502 (review 13 Nov 2026): no new silent ``except ...: pass`` / ``continue`` in the ideas router.

A card part that failed inside ``except Exception: pass`` left the card short with no trace. Every handler in
core/ideas/ideas/router whose whole body is ``pass`` or ``continue`` must log (shared.observability.log_suppressed, or
ideas.ideas.display_errors.mark_display_error on a card) or be listed below with a dated reason. Keyed by file,
enclosing function, exception and body (not line numbers), so an unrelated edit does not move it.

Fails on the old code: card_annotation.py's _attach_rr / annotate_one / _attach_card_facts and router/__init__.py's
build_router (early exit bar source) swallowed their errors (four handlers not in the list)."""
from __future__ import annotations

import ast

from .index import ROOT

ROUTER = ROOT / "core" / "ideas" / "ideas" / "router"

# (file, function, exception, body) -> dated reason. Remove an entry when its handler logs; never add one to pass.
ALLOWED = {
    ("card_annotation.py", "_backtests_at_once", "Exception", "Continue"):
        "14 Nov 2026: the row's event time is unreadable; annotate_one meets the same error and records it on the row",
    ("card_annotation.py", "_annotate_rows", "Exception", "Continue"):
        "14 Nov 2026: equity symbol of a row unreadable; annotate_one records that row's failure (GATE_ERROR) itself",
    ("card_annotation.py", "_annotate_rows", "asyncio.TimeoutError", "Pass"):
        "14 Nov 2026: a GET's quote wait budget (GET_QUOTE_WAIT_S) ran out by design; the batch keeps filling the cache",
}


def silent_handlers(source: str, name: str) -> list[tuple[str, str, str, str, int]]:
    """(file, enclosing function, exception, body kind, line) of each handler whose whole body is pass / continue."""
    found = []

    def walk(node, function):
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
            if isinstance(child, ast.ExceptHandler) and len(child.body) == 1 \
                    and isinstance(child.body[0], (ast.Pass, ast.Continue)):
                caught = ast.unparse(child.type) if child.type is not None else "bare"
                found.append((name, function, caught, type(child.body[0]).__name__, child.lineno))
            walk(child, inner)

    walk(ast.parse(source), "<module>")
    return found


def test_the_scanner_finds_pass_and_continue_handlers_and_skips_logged_ones():
    source = (
        "def f():\n"
        "    try:\n        x()\n    except Exception:\n        pass\n"
        "    for i in y:\n        try:\n            x()\n        except (KeyError, ValueError):\n            continue\n"
        "    try:\n        x()\n    except Exception as exc:\n        log_suppressed('e', exc)\n"
        "    try:\n        x()\n    except:\n        pass\n")
    assert [h[1:4] for h in silent_handlers(source, "m.py")] == [
        ("f", "Exception", "Pass"), ("f", "(KeyError, ValueError)", "Continue"), ("f", "bare", "Pass")]


def test_no_new_silent_except_in_the_ideas_router():
    found = []
    for path in sorted(ROUTER.rglob("*.py")):
        rel = path.relative_to(ROUTER).as_posix()
        found += silent_handlers(path.read_text(encoding="utf-8"), rel)
    unlisted = [f"{h[0]}:{h[4]} in {h[1]} (except {h[2]}: {h[3].lower()})" for h in found if h[:4] not in ALLOWED]
    assert not unlisted, ("a silent except in the ideas router: log it (shared.observability.log_suppressed or "
                          f"display_errors.mark_display_error) instead of swallowing it: {unlisted}")
    stale = sorted(set(ALLOWED) - {h[:4] for h in found})
    assert not stale, f"allowlist entries whose handler is gone or now logs: delete them: {stale}"
