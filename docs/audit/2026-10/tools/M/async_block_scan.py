"""Static scan: sync-looking calls inside `async def` that are not awaited / not passed to to_thread (event-loop blocking candidates).
usage: python async_block_scan.py <root>   (heuristic; reports candidates, a human must confirm)"""
import ast, sys, pathlib
SYNC_ROOTS = {"repo","store","idea_store","inbox","operations","ban_list_store","conn","connection","self.store","self.repo"}
BAD_FULL = {"time.sleep","requests.get","requests.post","requests.request","subprocess.run","subprocess.check_output","sqlite3.connect","urllib.request.urlopen","shutil.copy","json.load"}
SYNC_ATTR_HINT = ("connect","execute","commit","fetchall","fetchone","save","list_","latest_","pending_","accept_","mark_","read_text","write_text","read_parquet","to_parquet")
def chain(n):
    parts=[]
    while isinstance(n, ast.Attribute): parts.append(n.attr); n=n.value
    if isinstance(n, ast.Name): parts.append(n.id)
    return ".".join(reversed(parts))
class V(ast.NodeVisitor):
    def __init__(s,f): s.f=f; s.out=[]; s.stack=[]
    def visit_AsyncFunctionDef(s,n):
        s.stack.append(n.name); 
        s.scan(n); s.stack.pop()
    def visit_FunctionDef(s,n):
        # nested sync def inside async: skip body (runs where called)
        pass
    def scan(s,fn):
        awaited=set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Await): awaited.add(id(n.value))
        # args of to_thread/run_in_executor are not calls themselves (callables), so only direct Call nodes matter
        def walk(n):
            for c in ast.iter_child_nodes(n):
                if isinstance(c,(ast.FunctionDef,ast.Lambda)): continue
                if isinstance(c,ast.AsyncFunctionDef): continue
                if isinstance(c, ast.Call) and id(c) not in awaited:
                    ch=chain(c.func)
                    if ch in BAD_FULL or (ch.split(".")[0] in SYNC_ROOTS) or any(ch.endswith("."+h.rstrip("_")) or ch.split(".")[-1].startswith(h) for h in SYNC_ATTR_HINT if ch.split(".")[0] in SYNC_ROOTS|{"self","path","Path"}):
                        s.out.append((c.lineno, fn.name, ch))
                walk(c)
        walk(fn)
root=pathlib.Path(sys.argv[1])
for p in sorted(root.rglob("*.py")):
    if "tests" in p.parts or ".venv" in p.parts: continue
    try: t=ast.parse(p.read_text(encoding="utf8"))
    except Exception: continue
    v=V(p)
    for n in ast.walk(t):
        if isinstance(n, ast.AsyncFunctionDef): v.visit_AsyncFunctionDef(n)
    for ln,fn,ch in sorted(set(v.out)):
        print(f"{p.relative_to(root)}:{ln} async {fn}: {ch}")
