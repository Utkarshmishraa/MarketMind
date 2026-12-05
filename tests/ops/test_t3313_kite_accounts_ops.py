"""T-3313 (owner 12 Nov 2026): a further Kite account (tracking only) is config plus its daily login.

* the compose override (scripts/kite_accounts_compose.py) is EMPTY with one account (Run-Docker adds no file, the stack
  is exactly as before) and, with a second account, gives the broker ONLY its session-file path (a folder it already
  mounts read-write; never market-data or the collector, which run on the primary key alone);
* the morning start says each further account's login on its own line, a check and never a blocker.
Pure functions and a fake host; no Docker, no Kite."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _load("kite_accounts_compose_t3313", ROOT / "scripts" / "kite_accounts_compose.py")
rc = _load("rest_cycle_t3313", ROOT / "deploy" / "docker" / "rest_cycle.py")


def test_t3313_one_account_adds_no_compose_file(tmp_path, monkeypatch):
    one = tmp_path / "one.yaml"
    one.write_text("accounts:\n  - id: primary\n    label: Account A\n", encoding="utf-8")
    assert gen.other_accounts(one) == []
    assert gen.other_accounts() == ["second"]             # T-3391: the registry as shipped (owner 12 Nov 2026)
    assert gen.render([]) == ""
    out = tmp_path / "compose-kite-accounts.yaml"
    out.write_text("stale", encoding="utf-8")
    monkeypatch.setattr(gen, "other_accounts", lambda path=None: [])   # a one-account machine
    assert gen.main(["--out", str(out)]) == 0 and not out.exists()   # an old override is removed, never left behind


def test_t3313_a_second_account_reaches_the_broker_only(tmp_path):
    accounts = tmp_path / "kite_limits.yaml"
    accounts.write_text("accounts:\n  - id: primary\n    label: Account A\n  - id: second\n    label: Account B\n",
                        encoding="utf-8")
    ids = gen.other_accounts(accounts)
    body = yaml.safe_load(gen.render(ids))
    assert ids == ["second"] and set(body["services"]) == {"broker"}
    env = body["services"]["broker"]["environment"]
    assert env == {"SERVER_KITE_ENV_FILE_SECOND": "/opt/core/server/data/.env.second.local"}
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    broker_mounts = {v["target"]: v for v in compose["services"]["broker"]["volumes"] if isinstance(v, dict)}
    state = broker_mounts["/opt/core/server/data"]
    assert state["type"] == "volume" and state["source"] == "server-state" and not state.get("read_only")


def test_t3313_run_docker_adds_the_override_to_the_app_project_only():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert text.count("Get-MmKiteAccountsOverride") == 2        # defined once, used once (the app project)
    feed_up = text[text.index("'feed-up' {"):text.index("'feed-up' {") + 600]
    assert "Kite" not in feed_up                                 # the collector's project never gets it


class Host:
    def __init__(self, body):
        self.body, self.asked = body, []

    def http(self, url, timeout=10):
        self.asked.append(url)
        return (200, self.body) if self.body is not None else (None, None)


def test_t3313_morning_start_says_each_further_account_login_on_its_own_line():
    host = Host({"accounts": [{"account": "primary", "label": "Account A", "primary": True, "connected": True},
                              {"account": "second", "label": "Account B", "primary": False, "connected": False}]})
    lines = rc.further_account_lines(host)
    assert host.asked == [rc.KITE_ACCOUNTS_URL] and len(lines) == 1
    assert lines[0].startswith("Kite Account B: NOT logged in yet (a check, not a blocker)")
    host.body["accounts"][1]["connected"] = True
    assert rc.further_account_lines(host) == ["Kite Account B: logged in (its trades and positions are tracked)"]


def test_t3313_morning_start_with_one_account_or_no_answer_adds_no_line():
    assert rc.further_account_lines(Host({"accounts": [{"account": "primary", "primary": True, "connected": True}]})) == []
    assert rc.further_account_lines(Host(None)) == []
