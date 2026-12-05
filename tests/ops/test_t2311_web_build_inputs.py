"""T-2311 (T-2308 review): the web image no longer rebuilds for a board-only commit.

Root cause: the web build stage did `COPY docs/ /opt/core/docs/` before `npm run build`, and docs/ in the mia build
context carries docs/BOARD.md, which nearly every commit changes (the board is committed with each ticket step). Every
commit therefore missed the build cache at that layer, rebuilt Next and restarted the web container. The web app reads
no file under docs/ (the Development page reads the board through the server API), so the stage copies no docs.

The build-input hash below is what BuildKit keys the web stage's COPY layers on: the bytes of every context file a
COPY of the web recipe takes. No Docker is called here."""
from __future__ import annotations

import hashlib
import re
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
WEB_RECIPE = COMPOSE["services"]["web"]["build"]["dockerfile_inline"]
SOURCE_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
SKIP = {"node_modules", ".next", "tests", "test-results"}


def copy_sources(recipe: str) -> list[str]:
    """The context paths the recipe's COPY lines take (COPY --from=<stage> takes none)."""
    out = []
    for line in recipe.splitlines():
        words = shlex.split(line.strip(), comments=True) if line.strip().startswith("COPY ") else []
        if not words or any(w.startswith("--from=") for w in words):
            continue
        out += [w for w in words[1:-1] if not w.startswith("--")]
    return out


def build_input_hash(context: Path, recipe: str) -> str:
    h = hashlib.sha256()
    for src in copy_sources(recipe):
        base = context / src
        files = sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else [base]
        for f in files:
            h.update(f.relative_to(context).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def _context(tmp_path: Path) -> Path:
    """A mia build context as the deploy unpacks it: the app, config and the runtime docs next to the code."""
    ctx = tmp_path / "core"
    for rel, text in {"web/package.json": "{}", "web/package-lock.json": "{}", "web/app/page.jsx": "export default 1\n",
                      "config/ui/tokens.json": "{}", "docs/BOARD.md": "| T-1 | TODO |\n",
                      "docs/designs/ux-register.json": "{}", "docs/reviews/2026-10/x-prereg.md": "# p\n"}.items():
        (ctx / rel).parent.mkdir(parents=True, exist_ok=True)
        (ctx / rel).write_text(text, encoding="utf-8")
    return ctx


def test_a_board_only_change_keeps_the_web_build_inputs(tmp_path):
    ctx = _context(tmp_path)
    before = build_input_hash(ctx, WEB_RECIPE)
    (ctx / "docs" / "BOARD.md").write_text("| T-1 | DONE |\n", encoding="utf-8")
    (ctx / "docs" / "designs" / "ux-register.json").write_text('{"x": 1}', encoding="utf-8")
    assert build_input_hash(ctx, WEB_RECIPE) == before
    (ctx / "web" / "app" / "page.jsx").write_text("export default 2\n", encoding="utf-8")
    assert build_input_hash(ctx, WEB_RECIPE) != before            # a web change still rebuilds
    after_web = build_input_hash(ctx, WEB_RECIPE)
    (ctx / "config" / "ui" / "tokens.json").write_text('{"a": 1}', encoding="utf-8")
    assert build_input_hash(ctx, WEB_RECIPE) != after_web         # so does the config the web reads


def test_the_old_recipe_did_rebuild_on_a_board_change(tmp_path):
    ctx = _context(tmp_path)
    old = WEB_RECIPE.replace("COPY config/ /opt/core/config/\n", "COPY config/ /opt/core/config/\nCOPY docs/ /opt/core/docs/\n")
    before = build_input_hash(ctx, old)
    (ctx / "docs" / "BOARD.md").write_text("| T-1 | DONE |\n", encoding="utf-8")
    assert build_input_hash(ctx, old) != before


def test_the_web_app_reads_no_docs_file():
    """What made dropping docs/ safe: no web source outside its tests names a docs/ file in code (comments and plain
    labels aside), so nothing at build or run time misses it."""
    path_use = re.compile(r"""(?:readFile\w*|import|require|path\.(?:join|resolve))\s*\(?[^\n;]*['"][^'"\n]*\bdocs/""")
    bad = []
    for path in (ROOT / "core" / "web").rglob("*"):
        rel = path.relative_to(ROOT / "core" / "web")
        if path.suffix not in SOURCE_EXT or SKIP.intersection(rel.parts) or ".test." in path.name or ".spec." in path.name:
            continue
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.lstrip().startswith(("//", "*", "/*")) and path_use.search(line):
                bad.append(f"{rel.as_posix()}: {line.strip()[:120]}")
    assert bad == []
    assert "/opt/core/docs" not in WEB_RECIPE
