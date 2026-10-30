"""T-2498 (security audit 31 Oct): no order path anywhere in MarketMind's source.

CLAUDE.md "No order execution": place_order, modify_order and cancel_order are never called, and the Kite MCP is limited
to a read-only allow-list. The MCP refusal and the GET-only order book have their own tests (tests/impact-always.txt
"safety"); this guard covers EVERY service and the web app, including code added later (outside calls, watchlist, Ask
MarketMind, AIAD /v1/ask): no source names an order mutation (Kite's pykiteconnect methods), and no file that talks to
Kite sends a POST / PUT / PATCH / DELETE to an order, GTT, position-conversion or alert path."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {"tests", "node_modules", ".venv", "venv", "__pycache__", ".next", "e2e", "fixtures"}
SUFFIXES = {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
# pykiteconnect's order mutations (kiteconnect/connect.py) and the MCP tools of the same names
MUTATION_NAMES = re.compile(r"\b(?:place|modify|cancel|exit)_(?:order|gtt|mf_order|mf_sip)\b|\bdelete_gtt\b|"
                            r"\bconvert_position\b|\b(?:place|modify|cancel|exit)Order\b")
# a write method and a Kite order / GTT / conversion / alert path on the same line, in either order (Kite Connect v3)
_WRITE = r"""(?:\.(?:post|put|patch|delete)\s*\(|method\s*[:=]\s*['"](?:POST|PUT|PATCH|DELETE)['"])"""
_PATH = r"""['"`][^'"`]*/(?:orders|gtt|portfolio/positions|alerts)\b"""
KITE_WRITE = re.compile(f"{_WRITE}.*{_PATH}|{_PATH}.*{_WRITE}", re.IGNORECASE)
KITE_HOST = re.compile(r"api\.kite\.trade|KITE_(?:API_)?BASE|kite_base|ZERODHA_API_BASE", re.IGNORECASE)


def _sources():
    for top in ("mia", "aiad"):
        for path in sorted((ROOT / top).rglob("*")):
            rel = path.relative_to(ROOT)
            if (path.suffix in SUFFIXES and path.is_file() and SKIP_PARTS.isdisjoint(rel.parts)
                    and not path.name.startswith("test_") and ".test." not in path.name and ".spec." not in path.name):
                yield rel, path


def _offenders(pattern, only_if=None):
    found = []
    for rel, path in _sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        if only_if is not None and not only_if.search(text):
            continue
        found += [f"{rel.as_posix()}:{n}: {line.strip()[:120]}"
                  for n, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
    return found


def test_no_source_names_an_order_mutation():
    offenders = _offenders(MUTATION_NAMES)
    assert not offenders, "MarketMind never places, modifies or cancels an order (CLAUDE.md):\n" + "\n".join(offenders)


def test_no_kite_client_sends_a_write_to_an_order_path():
    offenders = _offenders(KITE_WRITE, only_if=KITE_HOST)
    assert not offenders, "a Kite order / GTT / position write (CLAUDE.md: no order execution):\n" + "\n".join(offenders)


def test_the_guard_sees_every_service_and_the_new_ask_code():
    scanned = {rel.as_posix() for rel, _ in _sources()}
    for must in ("mia/server/src/services/trade_journal.py", "mia/insight_data/kite.py", "mia/signal_engine/collector.py",
                 "mia/orchestrator/ask_evidence_router.py", "mia/orchestrator/desk_ai_router.py",
                 "aiad/src/aiad/api/app.py", "aiad/src/aiad/intelligence/ask.py", "mia/web/middleware.js"):
        assert must in scanned, must


def test_the_patterns_catch_an_order_call_and_pass_a_read():
    assert MUTATION_NAMES.search("kite.place_order(variety='regular')")
    assert MUTATION_NAMES.search("await callTool('cancel_order', args)")
    assert KITE_WRITE.search("client.post(f'{KITE_BASE}/orders/regular', data=body)")
    assert KITE_WRITE.search("fetch(`${base}/gtt/triggers/1`, {method: 'DELETE'})")
    assert not KITE_WRITE.search("client.get('https://api.kite.trade/orders', headers=headers)")
