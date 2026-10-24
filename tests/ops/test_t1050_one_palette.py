"""T-1050 (owner 18 Oct: "Project is not following the color coding across. each page is using different text font color
... make it unified so no page looks out of box"). Root cause: three palettes and four font stacks. The v2 pages used
docs/designs/design-system/tokens.json; News / Backtest / Development read the olive-lime legacy names in
app/globals.css with Segoe UI; the Desk mixed the navy dashboard.css palette with desk-v2.css. The legacy names now carry
the tokens.json values, every font declaration starts with IBM Plex, and the count of hard-coded colours per stylesheet
may only go down (tests/ops/palette_ratchet.json; lower it when you remove some, never raise it)."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "mia" / "web"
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

def test_every_font_declaration_starts_with_the_one_font():
    bad = []
    for path in stylesheets():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"font(?:-family)?\s*:\s*([^;}]+)", line):
                value = m.group(1)
                families = re.findall(r"'[^']+'|\"[^\"]+\"|\b(?:Consolas|Menlo|Arial|Helvetica|Roboto)\b", value)
                if families and not re.match(r"['\"]IBM Plex (Sans|Mono)['\"]", families[0]):
                    bad.append(f"{path.relative_to(ROOT)}:{n}: {value.strip()[:80]}")
    assert not bad, "\n".join(bad[:30])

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
