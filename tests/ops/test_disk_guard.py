"""T-285 disk guard and T-291 AIAD advisory/crash-loop checks (scripts/disk_guard.py, deploy units, verify.py)."""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import disk_guard  # noqa: E402
import mm_policy  # noqa: E402

CONF = {"DISK_WARN_GB": "20", "DISK_FAIL_GB": "10", "DISK_STORES": "a=/x/a b=/x/b"}
REG = (
    "\r\nHKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Lxss\\{aaa}\r\n"
    "    BasePath    REG_SZ    D:\\wsl\\other\r\n    DistributionName    REG_SZ    Debian\r\n\r\n"
    "HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Lxss\\{bbb}\r\n"
    "    BasePath    REG_SZ    C:\\Users\\u\\AppData\\Local\\wsl\\{bbb}\r\n    DistributionName    REG_SZ    Ubuntu-22.04\r\n\r\n"
)


def run(free, vhdx, stores=None, history=None, conf=None):
    return disk_guard.collect(conf or CONF, today=date(2026, 10, 6), vhdx=vhdx, free=lambda p: free.get(p),
                              sizer=lambda p: {"bytes": (stores or {}).get(p, 1000), "complete": True}, history=history or [])


def test_vhdx_drive_is_the_one_measured_not_the_lowest_other_drive():
    rep = run({"/mnt/c": 500.0, "/mnt/d": 5.0, "/": 200.0}, {"mount": "/mnt/c"})
    assert rep["level"] == "ok" and rep["basis"].startswith("VHDX drive C")
    rep = run({"/mnt/c": 500.0, "/mnt/d": 500.0, "/": 200.0}, {"mount": "/mnt/d"})
    assert rep["level"] == "ok"


@pytest.mark.parametrize("free,level", [(25.0, "ok"), (19.9, "warn"), (10.0, "warn"), (9.9, "fail")])
def test_thresholds_warn_under_20_fail_under_10(free, level):
    assert run({"/mnt/c": free, "/": 300.0}, {"mount": "/mnt/c"})["level"] == level


def test_unknown_vhdx_uses_lowest_windows_drive():
    rep = run({"/mnt/c": 500.0, "/mnt/d": 8.0, "/": 300.0}, {})
    assert rep["level"] == "fail" and "unknown" in rep["basis"]


def test_no_windows_drive_visible_is_never_a_false_ok():
    rep = run({"/": 300.0}, {})
    assert rep["level"] == "warn"
    assert run({"/": 3.0}, {})["level"] == "fail"
    assert run({}, {})["level"] == "fail"


def test_thresholds_come_from_conf():
    assert run({"/mnt/c": 40.0, "/": 300.0}, {"mount": "/mnt/c"}, conf=CONF | {"DISK_WARN_GB": "50"})["level"] == "warn"


def test_reg_exe_output_picks_this_distro(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-22.04")
    monkeypatch.delenv("MARKETMIND_VHDX_PATH", raising=False)
    loc = disk_guard.vhdx_location(run=lambda cmd: REG)
    assert loc["mount"] == "/mnt/c" and loc["base_path"].endswith("{bbb}")


def test_vhdx_unknown_when_reg_exe_missing(monkeypatch):
    monkeypatch.delenv("MARKETMIND_VHDX_PATH", raising=False)

    def boom(cmd):
        raise FileNotFoundError("reg.exe")
    assert disk_guard.vhdx_location(run=boom) == {}


def test_win_to_mount():
    assert disk_guard.win_to_mount("D:\\x\\y") == "/mnt/d" and disk_guard.win_to_mount("/home") is None


def test_growth_per_day_needs_two_days_and_is_per_store():
    names = ["a", "b"]
    assert disk_guard.growth_per_day([{"day": "2026-10-05", "stores": {"a": 1}}], names)["TOTAL"] is None
    hist = [{"day": "2026-10-04", "stores": {"a": 100, "b": 50}}, {"day": "2026-10-06", "stores": {"a": 300, "b": 50}}]
    g = disk_guard.growth_per_day(hist, names)
    assert g["a"] == 100 and g["b"] == 0 and g["TOTAL"] == 100


def test_days_left_and_summary_report_growth():
    hist = [{"day": "2026-10-04", "stores": {"a": 0}}, {"day": "2026-10-06", "stores": {"a": 2e9}}]
    rep = run({"/mnt/c": 100.0, "/": 300.0}, {"mount": "/mnt/c"}, history=hist, stores={"/x/a": 2e9})
    assert rep["days_left"] == 100 and "grow" in disk_guard.summary(rep)
    assert "needs 2 days" in disk_guard.summary(run({"/mnt/c": 100.0, "/": 3e2}, {"mount": "/mnt/c"}))


def test_record_one_sample_per_day_keeps_history_and_survives_unwritable(tmp_path):
    f = tmp_path / "sub" / "dg.json"
    rep = run({"/mnt/c": 100.0, "/": 300.0}, {"mount": "/mnt/c"}, stores={"/x/a": 5})
    assert disk_guard.record(rep, f) == "recorded" and disk_guard.record(rep, f) == "recorded"
    assert len(disk_guard.load_history(f)) == 1
    rep["day"] = "2026-10-07"
    disk_guard.record(rep, f)
    assert [s["day"] for s in disk_guard.load_history(f)] == ["2026-10-06", "2026-10-07"]
    blocked = tmp_path / "file"
    blocked.write_text("x")
    assert disk_guard.record(rep, blocked / "dg.json").startswith("not recorded")
    assert disk_guard.load_history(tmp_path / "missing.json") == []


def test_store_size_dir_file_glob_missing_and_unreadable(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "f.db").write_bytes(b"x" * 10)
    (tmp_path / "d" / "f.db-wal").write_bytes(b"y" * 5)
    assert disk_guard.store_size(str(tmp_path / "d")) == {"bytes": 15, "complete": True}
    assert disk_guard.store_size(str(tmp_path / "d" / "f.db"))["bytes"] == 10
    assert disk_guard.store_size(str(tmp_path / "**" / "*.db*"))["bytes"] == 15
    assert disk_guard.store_size(str(tmp_path / "nope"))["bytes"] is None


def test_ops_conf_declares_the_thresholds_and_stores():
    conf = mm_policy.load_conf()
    assert conf["DISK_WARN_GB"] == "20" and conf["DISK_FAIL_GB"] == "10"
    stores = disk_guard.parse_stores(conf["DISK_STORES"])
    assert {"replay_lab", "market_minds", "logs", "journald", "sqlite_dbs"} <= set(stores)


# --- T-291: AIAD is advisory and its units do not "fail" on a clean stop -------------------------------------------

def test_aiad_web_clean_sigterm_exit_is_not_a_failure():
    unit = (ROOT / "deploy/systemd/aiad-web.service.in").read_text(encoding="utf-8")
    assert re.search(r"^SuccessExitStatus=143$", unit, re.M)   # Next.js exits 143 on SIGTERM


def test_aiad_units_restart_is_bounded():
    for name in ("aiad-api", "aiad-web"):
        unit = (ROOT / f"deploy/systemd/{name}.service.in").read_text(encoding="utf-8")
        assert "Restart=on-failure" in unit and "StartLimitBurst=5" in unit and "StartLimitIntervalSec=120" in unit
        assert "PartOf=marketmind.target" in unit and "Requires=" not in unit   # nothing hard-depends on AIAD


def test_aiad_is_advisory_in_verify_and_marketmind_health():
    verify = (ROOT / "scripts/verify.py").read_text(encoding="utf-8")
    m = re.search(r"^ADVISORY = \{([^}]*)\}", verify, re.M)
    assert m and '"aiad-api"' in m.group(1) and '"aiad-web"' in m.group(1)
    assert "AIAD*" in (ROOT / "scripts/marketmind.sh").read_text(encoding="utf-8")
