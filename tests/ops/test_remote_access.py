"""T-304 remote access over Tailscale: static guarantees (no public exposure) and the web-access.sh host validators."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SH = ROOT / "mia/scripts/web-access.sh"


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_launchers_exist_and_are_crlf():
    for name, flag in (("Enable-Remote-Access.cmd", ""), ("Disable-Remote-Access.cmd", "-Disable")):
        raw = (ROOT / name).read_bytes()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
        assert b"Set-RemoteAccess.ps1" in raw and (flag.encode() in raw)


def test_menu_entries_registered():
    tools = text("scripts/MarketMind-Tools.ps1")
    assert "'remote-on'" in tools and "Enable-Remote-Access.cmd" in tools
    assert "'remote-off'" in tools and "Disable-Remote-Access.cmd" in tools


def test_script_never_opens_beyond_tailscale():
    ps = text("scripts/Set-RemoteAccess.ps1")
    assert "$TailnetRange = '100.64.0.0/10'" in ps
    assert "RemoteAddress = $TailnetRange" in ps
    assert "InterfaceAlias = 'Tailscale'" in ps
    for forbidden in ("RemoteAddress Any", "0.0.0.0/0", "listenaddress=0.0.0.0", "-Profile Public", "place_order", "UPnP", "upnp"):
        assert forbidden not in ps
    assert "Funnel" not in ps and "funnel" not in ps   # tailscale funnel would publish to the internet
    assert "MarketMind-RemoteAccess" in ps and "MarketMind-PhoneAccess" not in ps


def test_disable_removes_only_own_things():
    ps = text("scripts/Set-RemoteAccess.ps1")
    assert "Select-OwnPortProxy" in ps and "Test-TailnetIPv4 $_.ListenAddress" in ps
    assert "Remove-NetFirewallRule -Name $RuleName" in ps and "Test-OwnServe" in ps
    assert "remove-hosts" in ps


def test_refuses_without_tailscale():
    ps = text("scripts/Set-RemoteAccess.ps1")
    assert "-not $ts -or -not $state" in ps and "Get-SetupSteps" in ps


def test_passcode_and_readonly_rules_kept():
    ps = text("scripts/Set-RemoteAccess.ps1")
    assert "set-passcode" in ps
    mjs = text("mia/athena/app/client/lib/web-access.mjs")
    assert "phoneReadOnly" in mjs and "x-forwarded-proto" in mjs


def test_docs_present():
    doc = text("docs/designs/T-304-remote-access.md")
    assert "public IP" in doc and "Tailscale" in doc
    assert "## Remote access over Tailscale" in text("docs/OPERATIONS.md")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("host,ok", [
    ("100.64.0.1", True), ("100.127.255.254", True), ("100.63.0.1", False), ("100.128.0.1", False),
    ("192.168.1.20", False), ("8.8.8.8", False), ("pc.tail1234.ts.net", True), ("evil.com", False),
    ("a.ts.net.evil.com", False), ("100.100.1.2;rm", False),
])
def test_web_access_tailnet_host_validator(host, ok):
    r = subprocess.run(["bash", str(SH), "is-tailnet-host", host], capture_output=True, text=True)
    assert (r.returncode == 0) is ok
