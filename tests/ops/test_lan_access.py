"""T-380 LAN access: web-access.sh enable/disable/add/remove in a temp dir (test hook), never-0.0.0.0 rules, menu and launchers."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SH = ROOT / "mia/scripts/web-access.sh"
# On Windows `bash` on PATH is often WSL's launcher, which cannot open D:/ paths: prefer Git Bash there.
_GIT_BASH = Path(r"C:/Program Files/Git/bin/bash.exe")
BASH = os.environ.get("MIA_TEST_BASH") or (str(_GIT_BASH) if os.name == "nt" and _GIT_BASH.exists() else shutil.which("bash"))
needs_bash = pytest.mark.skipif(BASH is None, reason="needs bash")


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def run(tmp_path, *args):
    etc = tmp_path / "etc"
    sysd = tmp_path / "systemd"
    etc.mkdir(exist_ok=True)
    sysd.mkdir(exist_ok=True)
    (etc / "web-access.json").write_text('{"hash":"x"}')
    env = dict(os.environ, MIA_WEB_ACCESS_TEST="1", MIA_ETC=etc.as_posix(), MIA_SYSTEMD_DIR=sysd.as_posix(),
               MIA_CONF=(tmp_path / "none.conf").as_posix())
    return subprocess.run([BASH, SH.as_posix(), *args], capture_output=True, text=True, env=env)


def env_of(tmp_path, name):
    out = {}
    for line in (tmp_path / "etc" / name).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v
    return out


@needs_bash
def test_enable_disable_cycle(tmp_path):
    r = run(tmp_path, "enable", "192.168.1.14")
    assert r.returncode == 0, r.stderr
    e = env_of(tmp_path, "web-access.env")
    assert e["MIA_WEB_ACCESS"] == "on" and e["MIA_WEB_ALLOWED_HOSTS"] == "192.168.1.14"
    g = env_of(tmp_path, "lan-gateway.env")
    assert g["MIA_LAN_GATEWAY_BIND"] == "" and g["MIA_WEB_RATE_ALERT_PER_MIN"] == "300" and g["MIA_WEB_MAX_SESSIONS"] == "5"
    assert "SESSION_SECRET" not in (tmp_path / "etc" / "lan-gateway.env").read_text()
    assert (tmp_path / "systemd" / "mia-lan-gateway.service.d" / "lan.conf").exists()
    assert run(tmp_path, "lan-host").stdout.strip() == "192.168.1.14"
    r = run(tmp_path, "disable")
    assert r.returncode == 0, r.stderr
    assert env_of(tmp_path, "web-access.env")["MIA_WEB_ACCESS"] == "off"


@needs_bash
def test_enable_with_wsl_bind_fallback(tmp_path):
    r = run(tmp_path, "enable", "192.168.1.14", "--bind", "172.24.80.5")
    assert r.returncode == 0, r.stderr
    assert env_of(tmp_path, "lan-gateway.env")["MIA_LAN_GATEWAY_BIND"] == "172.24.80.5"
    run(tmp_path, "disable")
    assert env_of(tmp_path, "lan-gateway.env")["MIA_LAN_GATEWAY_BIND"] == ""


@needs_bash
@pytest.mark.parametrize("bind", ["0.0.0.0", "8.8.8.8", "100.64.0.1", "127.0.0.1", "172.24.80.5;rm -rf /"])
def test_never_binds_any_or_public(tmp_path, bind):
    r = run(tmp_path, "enable", "192.168.1.14", "--bind", bind)
    assert r.returncode != 0
    assert not (tmp_path / "etc" / "web-access.env").exists()


@needs_bash
@pytest.mark.parametrize("host", ["0.0.0.0", "203.0.113.5", "8.8.8.8"])
def test_never_enables_public_host(tmp_path, host):
    assert run(tmp_path, "enable", host).returncode != 0


@needs_bash
def test_add_remove_tailnet_hosts_keep_lan(tmp_path):
    assert run(tmp_path, "enable", "192.168.1.14").returncode == 0
    r = run(tmp_path, "add-hosts", "100.101.1.2")
    assert r.returncode == 0, r.stderr
    assert env_of(tmp_path, "web-access.env")["MIA_WEB_ALLOWED_HOSTS"] == "192.168.1.14,100.101.1.2"
    assert run(tmp_path, "remove-hosts", "100.101.1.2").returncode == 0
    assert env_of(tmp_path, "web-access.env")["MIA_WEB_ALLOWED_HOSTS"] == "192.168.1.14"
    assert run(tmp_path, "remove-hosts", "192.168.1.14").returncode == 0
    assert env_of(tmp_path, "web-access.env")["MIA_WEB_ACCESS"] == "off"


def test_powershell_never_binds_any_or_public():
    for rel in ("scripts/Set-PhoneAccess.ps1", "scripts/Diagnose-LanAccess.ps1"):
        ps = text(rel)
        for forbidden in ("listenaddress=0.0.0.0", "RemoteAddress Any", "-Profile Public", "-Profile Any", "0.0.0.0/0", "place_order"):
            assert forbidden not in ps, (rel, forbidden)
    ps = text("scripts/Set-PhoneAccess.ps1")
    assert "Assert-SafeBindAddress" in ps and "Test-PrivateIPv4" in ps
    assert "-Profile Private" in ps


def test_tailscale_proxies_untouched():
    ps = text("scripts/Set-PhoneAccess.ps1")
    assert "Test-TailnetListen" in ps


def test_menu_and_launchers():
    tools = text("scripts/MarketMind-Tools.ps1")
    for key in ("'lan-on'", "'lan-off'", "'lan-diagnose'", "'lan-devices'", "'phone-on'", "'phone-off'"):
        assert key in tools
    for name, needle in (("Enable-LAN-Access.cmd", b"Set-PhoneAccess.ps1"), ("Disable-LAN-Access.cmd", b"-Disable"),
                         ("Diagnose-LAN-Access.cmd", b"Diagnose-LanAccess.ps1")):
        raw = (ROOT / name).read_bytes()
        assert needle in raw and b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")


def test_gateway_logs_through_journal_only():
    mjs = text("mia/athena/app/client/scripts/lan-gateway.mjs")
    assert "createWriteStream" not in mjs and "appendFile" not in mjs
    assert "x-mia-access" in mjs and "MIA_WEB_RATE_ALERT_PER_MIN" in mjs and "MIA_WEB_MAX_SESSIONS" in mjs
    assert not re.search(r"listen\([^)]*'0\.0\.0\.0'", mjs)


def test_docs():
    ops = text("docs/OPERATIONS.md")
    assert "## 11. LAN access" in ops and "READ-ONLY" in ops
    assert "Diagnose LAN Access" in ops
    assert "firewall" in text("docs/designs/T-380-lan-access.md")


@needs_bash
def test_mirrored_bind_port_3010(tmp_path):
    """T-380 mirrored networking: the gateway listens on the LAN address itself on :3010 (never the shared :3000)."""
    r = run(tmp_path, "enable", "192.168.1.14", "--bind", "192.168.1.14", "--bind-port", "3010")
    assert r.returncode == 0, r.stderr
    g = env_of(tmp_path, "lan-gateway.env")
    assert g["MIA_LAN_GATEWAY_BIND"] == "192.168.1.14" and g["MIA_LAN_GATEWAY_BIND_PORT"] == "3010"
    assert "http://192.168.1.14:3010" in r.stdout
    run(tmp_path, "disable")
    g = env_of(tmp_path, "lan-gateway.env")
    assert g["MIA_LAN_GATEWAY_BIND"] == "" and g["MIA_LAN_GATEWAY_BIND_PORT"] == ""


@needs_bash
@pytest.mark.parametrize("args", [("--bind", "192.168.1.14", "--bind-port", "3000"), ("--bind", "192.168.1.14", "--bind-port", "80"),
                                  ("--bind", "172.24.80.5", "--bind-port", "3010"), ("--bind", "0.0.0.0", "--bind-port", "3010")])
def test_mirrored_bind_port_refusals(tmp_path, args):
    assert run(tmp_path, "enable", "192.168.1.14", *args).returncode != 0


def test_mirrored_topology_in_scripts():
    ps = text("scripts/Set-PhoneAccess.ps1")
    assert "New-NetFirewallHyperVRule" in ps and "{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}" in ps and "Remove-OwnHyperVRule" in ps
    assert "Set-NetFirewallHyperVVMSetting" not in ps   # never opens every port of the WSL VM
    assert "-DefaultInboundAction Allow" not in ps
    assert "Get-NetTCPConnection" in text("scripts/Diagnose-LanAccess.ps1")
    assert "Hyper-V" in text("docs/designs/T-380-mirrored-mode.md")
