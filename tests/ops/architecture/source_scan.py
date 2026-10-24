"""The one source-scanning helper for text guards (T-1706) and for the gate's test-file facts (T-1704, T-1709).

``code_lines(path)`` is what a line-regex guard should search: the file's lines with comments removed for its language
and every ticket id (``T-<n>``) blanked, so "T-1530" in a comment, a log line or a ticket reference never looks like the
literal 1530, and prose in comments never looks like code. Line numbers are the file's own. The rules a guard enforces
stay the same; only the two false-positive sources go (24 Oct 2026: a "1530" in a comment failed test_t360).

Comment rules per language (suffix):
  * Python: the tokenizer's COMMENT tokens (strings, docstrings and f-strings stay code).
  * shell, PowerShell, YAML, TOML, conf, Dockerfile: ``#`` at the line start or after whitespace, outside quotes;
    PowerShell ``<# ... #>`` blocks too.
  * JavaScript / TypeScript / CSS: ``//`` and ``/* ... */`` outside string and template literals.
  * anything else (Markdown, JSON, HTML): no comment syntax is assumed; ids are still blanked.

Test-file facts (AST, never imports the file):
  * ``has_timing_marker(text)``: the module sets ``pytestmark`` to (a list holding) ``pytest.mark.timing``; the release
    gate runs such files in its serial low-contention phase (T-1709, replaces the hand-kept TIMING list).
  * ``wall_clock_upper_bounds(text)``: lines that assert an elapsed wall-clock time (time.monotonic / perf_counter /
    time.time differences) stays BELOW a bound: the asserts that fail under parallel load.
  * ``repo_walks(text)``: lines where a test walks the repository tree (rglob / os.walk / recursive glob / a glob with a
    computed pattern, on a path derived from ``__file__``): the repo-wide guards of tests/guards.txt (T-1704).

CLI (used by scripts/release-gate.sh, scripts/dev-gate.sh and scripts/guards.sh on the commit's own copy):
  python3 tests/ops/architecture/source_scan.py timing <repo dir>     the marked test files, repo-relative, sorted
  python3 tests/ops/architecture/source_scan.py guards <repo dir>     tests/guards.txt resolved (exit 1 on a bad entry)
"""
from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
import warnings
from pathlib import Path

TICKET_ID = re.compile(r"\bT-\d+\b")
HASH_SUFFIXES = {".sh", ".bash", ".ps1", ".psm1", ".psd1", ".yaml", ".yml", ".toml", ".conf", ".cfg", ".ini", ".env",
                 ".txt"}
SLASH_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".css", ".scss"}
TEST_ROOTS = ("mia", "aiad", "tests")
SKIP_PARTS = {"node_modules", ".venv", "venv", "__pycache__", ".next", "site-packages", ".git"}


def language(path: Path | str) -> str:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".py":
        return "python"
    if suffix in {".ps1", ".psm1", ".psd1"}:
        return "powershell"
    if suffix in HASH_SUFFIXES or p.name.startswith("Dockerfile") or p.name in {".env", "ops.conf"}:
        return "hash"
    if suffix in SLASH_SUFFIXES:
        return "slash"
    return "text"


def blank_ids(line: str) -> str:
    """Every T-<n> becomes spaces of the same length (columns are kept)."""
    return TICKET_ID.sub(lambda m: " " * len(m.group()), line)


def _python(lines: list[str], text: str) -> list[str] | None:
    out = list(lines)
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                row, col = tok.start
                out[row - 1] = out[row - 1][:col]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None   # not valid Python: fall back to the hash rule
    return out


def _hash_line(line: str, block: list[bool], powershell: bool) -> str:
    """One line under the '#' rule; block[0] carries a PowerShell <# #> block across lines."""
    out = []
    i, quote = 0, ""
    while i < len(line):
        if block[0]:
            end = line.find("#>", i)
            if end < 0:
                return "".join(out)
            block[0] = False
            out.append(" " * (end + 2 - i))
            i = end + 2
            continue
        ch = line[i]
        if quote:
            if ch == quote:
                quote = ""
            elif ch == "\\" and quote == '"' and not powershell:
                out.append(line[i:i + 2]); i += 2
                continue
            out.append(ch); i += 1
            continue
        if powershell and line.startswith("<#", i):
            block[0] = True
            i += 2
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return "".join(out)
        out.append(ch); i += 1
    return "".join(out)


def _slash_line(line: str, state: list[str]) -> str:
    """One line under the // and /* */ rule; state[0] is '' / 'block' / '`' (a template literal) across lines."""
    out = []
    i, quote = 0, ""
    while i < len(line):
        if state[0] == "block":
            end = line.find("*/", i)
            if end < 0:
                return "".join(out)
            state[0] = ""
            out.append(" " * (end + 2 - i))
            i = end + 2
            continue
        ch = line[i]
        active = quote or state[0]
        if active:
            if ch == "\\":
                out.append(line[i:i + 2]); i += 2
                continue
            if ch == active:
                if quote:
                    quote = ""
                else:
                    state[0] = ""
            out.append(ch); i += 1
            continue
        if line.startswith("//", i):
            return "".join(out)
        if line.startswith("/*", i):
            state[0] = "block"
            i += 2
            continue
        if ch == "`":
            state[0] = "`"
        elif ch in "'\"":
            quote = ch
        out.append(ch); i += 1
    return "".join(out)


def strip_comments(text: str, lang: str) -> list[str]:
    """The text's lines with the comments of `lang` removed (same number of lines)."""
    lines = text.splitlines()
    if lang == "python":
        stripped = _python(lines, text)
        if stripped is not None:
            return stripped
        lang = "hash"
    if lang in {"hash", "powershell"}:
        block = [False]
        return [_hash_line(line, block, lang == "powershell") for line in lines]
    if lang == "slash":
        state = [""]
        return [_slash_line(line, state) for line in lines]
    return lines


def code_lines(path: Path | str, text: str | None = None, lang: str | None = None) -> list[tuple[int, str]]:
    """(line number, code) for every line that still holds code once comments are gone and ticket ids are blanked."""
    if text is None:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    out = []
    for number, line in enumerate(strip_comments(text, lang or language(path)), 1):
        code = blank_ids(line)
        if code.strip():
            out.append((number, code))
    return out


# ---------------------------------------------------------------- test-file facts (AST)
def _parse(text: str) -> ast.Module | None:
    try:
        with warnings.catch_warnings():   # a scanned file's own invalid escapes are its business, not this scan's
            warnings.simplefilter("ignore", SyntaxWarning)
            return ast.parse(text)
    except (SyntaxError, ValueError):
        return None


def _is_timing_mark(node: ast.AST) -> bool:
    # pytest.mark.timing, or pytest.mark.timing(...)
    if isinstance(node, ast.Call):
        node = node.func
    return (isinstance(node, ast.Attribute) and node.attr == "timing" and isinstance(node.value, ast.Attribute)
            and node.value.attr == "mark")


def has_timing_marker(text: str) -> bool:
    """The module-level ``pytestmark`` is, or lists, ``pytest.mark.timing``."""
    tree = _parse(text)
    if tree is None:
        return False
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets) and node.value is not None:
            values = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
            if any(_is_timing_mark(v) for v in values):
                return True
    return False


CLOCK_ATTRS = {"perf_counter", "perf_counter_ns", "monotonic", "monotonic_ns", "time", "time_ns"}
CLOCK_NAMES = {"perf_counter", "perf_counter_ns", "monotonic", "monotonic_ns"}


def _clock_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Attribute) and f.attr in CLOCK_ATTRS and isinstance(f.value, ast.Name) and f.value.id == "time":
        return True
    return isinstance(f, ast.Name) and f.id in CLOCK_NAMES


def _has(node: ast.AST, pred) -> bool:
    return any(pred(n) for n in ast.walk(node))


def _assigns(tree: ast.AST):
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            yield [t.id for t in n.targets if isinstance(t, ast.Name)], n.value
        elif isinstance(n, ast.AnnAssign) and n.value is not None and isinstance(n.target, ast.Name):
            yield [n.target.id], n.value
        elif isinstance(n, ast.NamedExpr):
            yield [n.target.id], n.value


def wall_clock_upper_bounds(text: str) -> list[int]:
    """Lines of asserts that bound an elapsed wall-clock time from above (`took < 1.0`, `limit > elapsed`).

    Elapsed = a difference with a clock read (time.monotonic() - t0, where t0 = time.monotonic()), or a name assigned
    from one (also through arithmetic, e.g. ms = elapsed * 1000). Lower bounds (`waited >= hold`) only get easier under
    load and are not flagged."""
    tree = _parse(text)
    if tree is None:
        return []
    starts: set[str] = set()
    elapsed: set[str] = set()

    def clockish(n: ast.AST) -> bool:
        return _clock_call(n) or (isinstance(n, ast.Name) and n.id in starts)

    def is_elapsed(n: ast.AST) -> bool:
        return (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Sub) and (_has(n.left, clockish) or _has(n.right, clockish))) \
            or (isinstance(n, ast.Name) and n.id in elapsed)

    changed = True
    while changed:
        changed = False
        for names, value in _assigns(tree):
            target = elapsed if _has(value, is_elapsed) else starts if _clock_call(value) else None
            for name in names if target is not None else ():
                if name not in target:
                    target.add(name)
                    changed = True
    hits = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Assert) and isinstance(n.test, ast.Compare)):
            continue
        sides = [n.test.left, *n.test.comparators]
        for k, op in enumerate(n.test.ops):
            left, right = sides[k], sides[k + 1]
            if (isinstance(op, (ast.Lt, ast.LtE)) and _has(left, is_elapsed)) or \
                    (isinstance(op, (ast.Gt, ast.GtE)) and _has(right, is_elapsed)):
                hits.append(n.lineno)
                break
    return sorted(set(hits))


WALK_ATTRS = {"rglob", "walk", "glob", "iglob"}


def repo_walks(text: str) -> list[int]:
    """Lines where the file walks the repository: ``X.rglob(..)``, ``os.walk(X)``, ``glob.glob(.., recursive=True)`` or
    ``X.glob(p)`` with a '**' or computed pattern, where X derives from ``__file__`` (a module constant such as ROOT,
    or a name assigned from one). Walks of tmp_path and other fixtures are not repo walks."""
    tree = _parse(text)
    if tree is None:
        return []
    roots: set[str] = set()

    def rooted(n: ast.AST) -> bool:
        return _has(n, lambda x: (isinstance(x, ast.Name) and (x.id == "__file__" or x.id in roots)))

    changed = True
    while changed:
        changed = False
        for names, value in _assigns(tree):
            if rooted(value):
                for name in names:
                    if name not in roots:
                        roots.add(name)
                        changed = True
    for n in ast.walk(tree):   # for p in ROOT.iterdir() / for base in (ROOT / "a", ROOT / "b") make p / base rooted
        if isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name) and rooted(n.iter):
            roots.add(n.target.id)
    hits = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in WALK_ATTRS):
            continue
        attr, recv, args = n.func.attr, n.func.value, n.args
        if attr == "walk":
            if isinstance(recv, ast.Name) and recv.id == "os" and args and rooted(args[0]):
                hits.append(n.lineno)
        elif isinstance(recv, ast.Name) and recv.id == "glob":   # glob.glob / glob.iglob
            recursive = any(k.arg == "recursive" for k in n.keywords)
            if args and rooted(args[0]) and (recursive or _has(args[0], lambda x: isinstance(x, ast.Constant)
                                                                   and isinstance(x.value, str) and "**" in x.value)):
                hits.append(n.lineno)
        elif rooted(recv):
            if attr == "rglob":
                hits.append(n.lineno)
            elif attr == "glob" and args:
                pattern = args[0]
                if not (isinstance(pattern, ast.Constant) and isinstance(pattern.value, str)) or "**" in pattern.value:
                    hits.append(n.lineno)
    return sorted(set(hits))


INDEX_MODULES = {"architecture.index", "tests.ops.architecture.index"}


def uses_code_index(text: str) -> bool:
    """The file imports the one code index (tests/ops/architecture/index.py), which walks the whole repository."""
    tree = _parse(text)
    if tree is None:
        return False
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            if n.module in INDEX_MODULES or (n.level == 1 and n.module == "index") \
                    or (n.level == 1 and n.module is None and any(a.name == "index" for a in n.names)):
                return True
    return False


def repo_wide(text: str) -> bool:
    """A repo-wide guard: it walks the repository itself or through the code index."""
    return bool(repo_walks(text)) or uses_code_index(text)


def list_test_files(root: Path) -> list[str]:
    """Every pytest file (test_*.py) under mia/, aiad/ and tests/, repo-relative and sorted."""
    out = []
    for base in TEST_ROOTS:
        for p in (root / base).rglob("test_*.py"):
            rel = p.relative_to(root)
            if not SKIP_PARTS.intersection(rel.parts):
                out.append(rel.as_posix())
    return sorted(out)


def timing_files(root: Path) -> list[str]:
    """The test files that carry the timing marker (the release gate's serial phase), repo-relative."""
    return [rel for rel in list_test_files(root)
            if has_timing_marker((root / rel).read_text(encoding="utf-8", errors="replace"))]


MANIFEST = "tests/guards.txt"


def manifest_lines(root: Path) -> list[str]:
    """The entries of tests/guards.txt as written (comments and blank lines dropped)."""
    out = []
    for raw in (root / MANIFEST).read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if line:
            out.append(line)
    return out


def manifest_entries(root: Path) -> tuple[list[str], list[str]]:
    """(resolved repo-relative paths in manifest order, errors). Each entry is a file, a directory or a glob pattern
    and must match something inside the repository."""
    entries: list[str] = []
    errors: list[str] = []
    for line in manifest_lines(root):
        if line.startswith("/") or ".." in Path(line).parts:
            errors.append(f"{line}: must be repo-relative")
            continue
        hits = sorted(p.relative_to(root).as_posix() for p in root.glob(line)) if any(c in line for c in "*?[") \
            else [line] if (root / line).exists() else []
        if not hits:
            errors.append(f"{line}: matches nothing")
        entries += [h for h in hits if h not in entries]
    return entries, errors


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "timing":
        print("\n".join(timing_files(Path(argv[2]))))
        return 0
    if len(argv) == 3 and argv[1] == "guards":
        entries, errors = manifest_entries(Path(argv[2]))
        for e in errors:
            print(f"[FAIL] guard manifest entry {e}", file=sys.stderr)
        if not entries:
            print(f"[FAIL] {MANIFEST} lists no guard", file=sys.stderr)
        if entries:
            print("\n".join(entries))
        return 1 if errors or not entries else 0
    print("usage: source_scan.py timing|guards <repo dir>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
