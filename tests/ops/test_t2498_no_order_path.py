"""T-2498 (security audit 31 Oct): no order path anywhere in MarketMind's source.

CLAUDE.md "No order execution": place_order, modify_order and cancel_order are never called, and the Kite MCP is limited
to a read-only allow-list. The MCP refusal and the GET-only order book have their own tests (tests/impact-always.txt
"safety"); this guard covers EVERY service and the web app, including code added later (outside calls, watchlist, Ask
MarketMind, AIAD /v1/ask): no source names an order mutation (Kite's pykiteconnect methods), and no file that talks to
Kite sends a POST / PUT / PATCH / DELETE to an order, GTT, position-conversion or alert path.

T-2509 (owner decision 31 Oct 2026: "ALLOW Kite's margin calculation in the read-only allowlist"): the ONE Kite call with
a write method is the margin CALCULATION ``POST /margins/orders`` (Kite Connect v3 "Margin calculation",
https://kite.trade/docs/connect/v3/margins/, retrieved 2026-10-31: it calculates, it places nothing). It lives in
CALCULATION_FILE only; no other source names a Kite margins calculation path, and that file's only write call is
to that one path (test_the_one_kite_calculation_is_the_margin_calculation). T-2518 (31 Oct 2026): the calculation moved
from the broker service to market-data (the one Kite caller); it is the only caller that replaces the GET of
market-data's Kite client (``KiteClient._send(..., send=...)``)."""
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
CALCULATION_FILE = "core/market_data/order_margin.py"
KITE_CLIENT_SEND = re.compile(r"\._send\([^)]*\bsend\s*=")   # a call that replaces market-data's Kite GET
CALCULATION_PATHS = re.compile(r"/margins/(?:orders|basket)\b")
KITE_HOST = re.compile(r"api\.kite\.trade|KITE_(?:API_)?BASE|kite_base|ZERODHA_API_BASE", re.IGNORECASE)


def _sources():
    for top in ("core", "ai"):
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
    for must in ("core/broker/src/services/trade_journal.py", "core/market_data/kite.py", "core/collector/collector.py",
                 "core/ideas/ask_evidence_router.py", "core/ideas/desk_ai_router.py",
                 "ai/src/aiad/api/app.py", CALCULATION_FILE, "ai/src/aiad/intelligence/ask.py", "core/web/middleware.js"):
        assert must in scanned, must


def test_the_patterns_catch_an_order_call_and_pass_a_read():
    assert MUTATION_NAMES.search("kite.place_order(variety='regular')")
    assert MUTATION_NAMES.search("await callTool('cancel_order', args)")
    assert KITE_WRITE.search("client.post(f'{KITE_BASE}/orders/regular', data=body)")
    assert KITE_WRITE.search("fetch(`${base}/gtt/triggers/1`, {method: 'DELETE'})")
    assert not KITE_WRITE.search("client.get('https://api.kite.trade/orders', headers=headers)")


def test_the_one_kite_calculation_is_the_margin_calculation():
    """T-2509: the approved calculation is named in one file, with its source, and that file writes nowhere else."""
    elsewhere = [o for o in _offenders(CALCULATION_PATHS) if not o.startswith(CALCULATION_FILE + ":")]
    assert not elsewhere, "a Kite margin calculation outside the one approved file:\n" + "\n".join(elsewhere)
    text = (ROOT / CALCULATION_FILE).read_text(encoding="utf-8")
    assert re.search(r'"method": "POST", "path": "/margins/orders"', text)
    assert "https://kite.trade/docs/connect/v3/margins/" in text and '"retrieved": "2026-10-31"' in text
    writes = [line.strip() for line in text.splitlines() if re.search(_WRITE, line)]
    assert writes == ["return await client.post(url, json=[order], headers=headers)"], writes
    assert re.search(r'path = KITE_CALCULATION\["path"\]', text)
    assert not MUTATION_NAMES.search(text) and "/orders/" not in text.replace("/margins/orders", "")
    senders = _offenders(KITE_CLIENT_SEND)
    assert senders and all(o.startswith(CALCULATION_FILE + ":") for o in senders), (
        "only the margin calculation may replace the Kite client's GET:\n" + "\n".join(senders))
