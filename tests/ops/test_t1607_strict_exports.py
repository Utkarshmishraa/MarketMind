"""T-1607: a named import that its module does not export fails the web build.

Root cause of the 24 Oct client precheck failures (develop a75f00d9): T-586 moved getJson from hooks/query-core to
lib/get-json, four React Desk files kept importing it from hooks/query-core, and webpack only warned, so the import was
undefined at run time and the TEST switch, alert cap, chart, Market context and Review reads all threw silently.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "core" / "web"


def test_next_build_fails_on_a_missing_named_export():
    cfg = (WEB / "next.config.js").read_text(encoding="utf-8")
    assert re.search(r"strictExportPresence:\s*true", cfg), "next.config.js must keep webpack strictExportPresence on"


def test_no_file_imports_getjson_from_query_core():
    hits = []
    for path in list(WEB.glob("components/**/*.js*")) + list(WEB.glob("hooks/**/*.ts")) + list(WEB.glob("lib/**/*.js")) + list(WEB.glob("lib/**/*.ts")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"import\s*\{[^}]*\bgetJson\b[^}]*\}\s*from\s*'@/hooks/query-core'", text):
            hits.append(str(path.relative_to(ROOT)))
    assert hits == [], f"getJson lives in lib/get-json, not hooks/query-core: {hits}"
