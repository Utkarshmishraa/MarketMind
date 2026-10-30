"""T-2306: the shared .vscode files call only commands that exist (docs/COMMANDS.md, scripts/), start the local copy
through the one `mm.ps1 dev up|down`, and carry no secret or machine path."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VSCODE = ROOT / ".vscode"


def load(name):
    text = (VSCODE / name).read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))


def test_vscode_files_are_valid_json_and_tracked_by_gitignore_rules():
    for name in ("tasks.json", "launch.json", "extensions.json", "settings.json"):
        load(name)
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for name in ("launch", "tasks", "extensions", "settings"):
        assert f"!/.vscode/{name}.json" in ignore


def test_tasks_use_existing_scripts_and_the_one_dev_command():
    tasks = load("tasks.json")["tasks"]
    labels = " | ".join(t["label"] for t in tasks)
    assert "local copy UP" in labels and "local copy DOWN" in labels
    commands_doc = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    mm_verbs = set()
    for task in tasks:
        args = task.get("args", [])
        for a in args:
            m = re.search(r"\$\{workspaceFolder\}\\+([\w\\.]+)$", a)
            if m and "$" not in m.group(1):
                assert (ROOT / m.group(1).replace("\\", "/")).is_file(), a
        if any(a.endswith("mm.ps1") for a in args):
            mm_verbs.add(args[args.index(next(a for a in args if a.endswith("mm.ps1"))) + 1])
    assert {"dev", "guards", "test-js"} <= mm_verbs
    for verb in mm_verbs:
        assert re.search(rf"^\| `{verb}[ `]", commands_doc, flags=re.M), verb


def test_vscode_files_hold_no_secret_or_machine_path():
    for name in ("tasks.json", "launch.json", "extensions.json", "settings.json"):
        text = (VSCODE / name).read_text(encoding="utf-8")
        assert not re.search(r"(?i)\.env\.local|api[_-]?key|secret|token|[A-Z]:\\\\Users", text), name
        assert "D:\\\\MarketMind" not in text, name
