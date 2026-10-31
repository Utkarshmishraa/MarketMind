"""T-1050 (owner 18 Oct: "Project is not following the color coding across. each page is using different text font color
... make it unified so no page looks out of box"). Root cause: three palettes and four font stacks. The v2 pages used
docs/designs/design-system/tokens.json; News / Backtest / Development read the olive-lime legacy names in
app/globals.css with Segoe UI; the Desk mixed the navy dashboard.css palette with desk-v2.css. The legacy names now carry
the tokens.json values, every font declaration names the one font token, and the count of hard-coded colours per
stylesheet may only go down (tests/ops/palette_ratchet.json; lower it when you remove some, never raise it).

T-2517 (31 Oct): the one font was IBM Plex, named in ~200 places but never loaded, so every browser fell back (Consolas
on Windows). The stacks now name the system fonts the app really gets, ONCE (core/config/ui/tokens.json font.sans /
font.mono -> --font-sans / --font-mono); a stylesheet or an inline style uses the token, never a family of its own."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "core" / "web"
TOKENS = json.loads((ROOT / "docs" / "designs" / "design-system" / "tokens.json").read_text(encoding="utf-8"))
CSS_ROOTS = (CLIENT / "app", CLIENT / "components")   # T-1745: the Desk has no stylesheet of its own any more

def stylesheets():
    for base in CSS_ROOTS:
        for path in sorted(base.rglob("*.css")):
            if "node_modules" not in path.parts:
                yield path

def var(css: str, name: str, block: str = ":root {") -> str:
    body = css.split(block, 1)[1].split("}", 1)[0]
    return re.search(rf"{re.escape(name)}:\s*([^;]+);", body).group(1).strip().lower()

FAMILY = r"'[^']+'|\"[^\"]+\"|\b(?:Consolas|Menlo|Arial|Helvetica|Roboto|system-ui|ui-monospace|monospace|sans-serif|serif)\b"

def test_every_font_declaration_uses_the_one_font_token():
    bad = []
    for path in stylesheets():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"(?<![\w-])font(?:-family)?\s*:\s*([^;}]+)", line):
                if re.search(FAMILY, m.group(1)):
                    bad.append(f"{path.relative_to(ROOT)}:{n}: {m.group(1).strip()[:80]}")
    assert not bad, "\n".join(bad[:30])

def test_inline_styles_use_the_font_token():
    """T-2517: a component's inline fontFamily is the token (a canvas chart takes chartPalette().font, tokens.json)."""
    bad = []
    for path in sorted((CLIENT / "components").rglob("*.js*")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"fontFamily:\s*(['\"`])(.*?)\1", line):
                if not re.fullmatch(r"var\(--font-(?:sans|mono)\)", m.group(2)):
                    bad.append(f"{path.relative_to(ROOT)}:{n}: {m.group(2)[:80]}")
    assert not bad, "\n".join(bad[:30])

def test_no_font_is_named_that_the_app_never_loads():
    """T-2517: the app ships no web font, so no source names IBM Plex (it never loaded: the browsers fell back)."""
    roots = (CLIENT / "app", CLIENT / "components", CLIENT / "lib", ROOT / "core" / "config" / "ui")
    named = sorted(str(p.relative_to(ROOT)) for base in roots for p in base.rglob("*")
                   if p.is_file() and p.suffix in {".css", ".js", ".jsx", ".ts", ".tsx", ".json"}
                   and "node_modules" not in p.parts and "IBM Plex" in p.read_text(encoding="utf-8"))
    assert named == []

def test_hard_coded_colours_only_go_down():
    allowed = json.loads((Path(__file__).parent / "palette_ratchet.json").read_text(encoding="utf-8"))
    grew = []
    for path in stylesheets():
        n = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.match(r"\s*--[\w-]+\s*:", line) or re.search(r"^\s*(:root|\.root)\b", line):
                continue   # token definitions are where colours belong
            n += len(re.findall(r"#[0-9a-fA-F]{3,8}\b(?![\w-])", re.sub(r"--[\w-]+\s*:[^;]*;", "", line)))
        key = path.relative_to(ROOT).as_posix()
        if n > allowed.get(key, 0):
            grew.append(f"{key}: {n} hard-coded colours (allowed {allowed.get(key, 0)}); use a token")
    assert not grew, "\n".join(grew)
