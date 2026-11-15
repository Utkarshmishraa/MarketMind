"""T-3633 (owner 15 Nov 2026: rename pages everywhere): no service deep link, deploy check or perf probe names an old page
route. The pages are /home, /ideas, /trades (Holdings ?tab=holdings), /option-chain, /charts and /research (Paper
?tab=paper); the old routes are deleted, never redirected, so a link to one would be a 404. The web app's own links and
page labels: core/web/tests/t3633-page-names.test.js."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OLD = ("dashboard", "orchestrator", "personal-trades", "portfolio", "market-insight", "insight", "chart", "backtesting",
       "paper-ledger")
# a string (or an f-string's {host}) that starts with an old page route: "/orchestrator", f"{web}/dashboard", '/chart?x'
OLD_HREF = re.compile(r"""(?:['"`]|\})/(?:%s)(?=['"`?#$])""" % "|".join(re.escape(o) for o in OLD))
# the services' deep links to web pages, the deploy and morning checks, the perf probe and its budget
FILES = ("core/ideas/api.py", "core/ideas/desk_view.py", "core/ideas/desk_view_day.py", "core/ideas/operations.py",
         "core/broker/src/controllers/system_controller.py", "core/broker/src/services/development_workspace.py",
         "deploy/docker/services.json", "deploy/docker/perf_capture.py", "scripts/post-deploy-smoke.cjs",
         "scripts/page-timing.cjs", "scripts/go_no_go.py", "scripts/client-e2e.sh", "core/config/ui/perf-budget.json")


def test_no_deep_link_or_check_names_an_old_page_route():
    hits = []
    for rel in FILES:
        for n, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("#", "//", "*")) or re.search(r"@app\.(get|api_route)", line):
                continue   # a comment; the ideas service's own top-level visit redirect (to the Ideas page) is not a web page
            if OLD_HREF.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:120]}")
    assert hits == []


def test_the_post_deploy_check_and_perf_budget_read_the_new_pages():
    web = next(s for s in json.loads((ROOT / "deploy/docker/services.json").read_text(encoding="utf-8"))["services"]
               if s["name"] == "web")
    assert "/home" in web["health_reads"]
    routes = json.loads((ROOT / "core/config/ui/perf-budget.json").read_text(encoding="utf-8"))["routes"]
    assert set(routes) == {"/home", "/ideas", "/trades", "/option-chain", "/charts", "/news", "/research", "/system"}
