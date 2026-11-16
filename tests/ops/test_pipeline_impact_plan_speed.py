"""Pipeline 17 Nov 2026 (owner 16 Nov: "gate, release and deploy take too much time"): the change-impact plan
(scripts/hotfix_plan.py impact) took 16-22 s of every gate on fc2185c7: ast.walk over 4.4 M nodes, a regex per test per
changed file, and a parse of every module on every run. The same plan now comes from a statement-only import walk, a
substring check before the regex, and a content-keyed import cache kept in the gate cache (4 s warm). These tests pin
that the plan is the same: the walk finds exactly ast.walk's imports, a cached graph equals a parsed one, and the
precheck never drops a match. No git, no Docker."""
import ast
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan_speed", ROOT / "scripts" / "hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)

NESTED = '''
import a
from b import c
def f():
    import d
    if x:
        from e import g
    else:
        import h
    try:
        import i
    except ImportError:
        import j
    else:
        import k
    finally:
        import l
    with ctx():
        import m
    for _ in y:
        import n
    else:
        import o
    while z:
        import p
    async def q():
        import r
    class S:
        import t
        def u(self):
            from . import v
    match w:
        case 1:
            import aa
        case _:
            from ..bb import cc
lam = lambda: __import__("not_a_statement")
'''


def walk_imports(tree):
    return sorted(ast.dump(n) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)))


def test_statement_walk_finds_exactly_the_imports_ast_walk_finds():
    tree = ast.parse(NESTED)
    assert sorted(ast.dump(n) for n in hp._import_nodes(tree)) == walk_imports(tree)
    assert len(walk_imports(tree)) == 18


def test_statement_walk_matches_ast_walk_on_real_modules():
    files = [ROOT / "scripts" / "hotfix_plan.py", ROOT / "scripts" / "gate_shards.py",
             *sorted((ROOT / "core" / "shared").glob("*.py"))]   # one folder, not a repo walk
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        assert sorted(ast.dump(n) for n in hp._import_nodes(tree)) == walk_imports(tree), f


def test_a_cached_graph_equals_a_parsed_one_and_reuses_unchanged_files(monkeypatch):
    sources = {"core/pkg/__init__.py": "", "core/pkg/a.py": "import pkg.b\n", "core/pkg/b.py": "x = 1\n",
               "core/pkg/c.py": "def f():\n    from pkg import a\n"}
    plain = hp.python_graph(sources)
    cache: dict = {}
    assert hp.python_graph(sources, cache) == plain and set(cache) == set(sources)
    calls = []
    real = hp._imported
    monkeypatch.setattr(hp, "_imported", lambda text, path: calls.append(path) or real(text, path))
    changed = {**sources, "core/pkg/b.py": "import pkg.c\n"}
    again = hp.python_graph(changed, cache)
    assert calls == ["core/pkg/b.py"]                       # only the changed file is parsed again
    assert again == hp.python_graph(changed)               # and the graph is the parsed one


def test_cache_file_round_trip_and_a_bad_file_parses_everything(tmp_path):
    f = tmp_path / "imports.json"
    assert hp._load_cache(str(f)) == {} and hp._load_cache(None) is None
    hp._save_cache(str(f), {"core/a.py": ["d", ["x"]]})
    assert json.loads(f.read_text(encoding="utf-8")) == {"core/a.py": ["d", ["x"]]}
    f.write_text("{not json", encoding="utf-8")
    assert hp._load_cache(str(f)) == {}


def test_mentions_precheck_keeps_every_match():
    assert hp._mentions("reads kite_limits.yaml here", "core/config/kite_limits.yaml")
    assert not hp._mentions("reads other.yaml", "core/config/kite_limits.yaml")
    assert not hp._mentions("x_kite_limits.yaml-old", "core/config/kite_limits.yaml")   # the regex's own word bounds
    assert hp._mentions("see deploy/docker/Run-Docker.ps1", "deploy/docker/Run-Docker.ps1")
