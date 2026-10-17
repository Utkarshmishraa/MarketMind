from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
TIMER_SCRIPTS = {
    "watchdog.sh", "watchdog-lib.sh", "ai-diagnose.sh", "launch_tasks.py", "go_no_go.py",
    "disk_guard.py", "mm_policy.py", "session_bundle.py", "session_transfer.py",
}
TIMER_MODULES = {"__init__.py", "settings.py", "archive.py"}
ROOT_UNITS = {
    "marketmind-watchdog.service": "scripts/watchdog.sh",
    "marketmind-preopen-check.service": "scripts/launch_tasks.py",
    "marketmind-session-bundle.service": "scripts/session_bundle.py",
    "marketmind-disk-guard.service": "scripts/disk_guard.py",
}


def test_root_timer_entrypoints_and_helpers_are_installed_as_root_owned_copies():
    installer = (ROOT / "scripts" / "install-suite.sh").read_text(encoding="utf-8")
    assert "ROOT_TIMER_DIR=/usr/local/lib/marketmind" in installer
    assert "install -o root -g root -m 0755 \"$SUITE_DIR/scripts/$script\" \"$ROOT_TIMER_DIR/scripts/$script\"" in installer
    block = installer.split("ROOT_TIMER_SCRIPTS=(", 1)[1].split(")", 1)[0]
    copied = set(block.split())
    assert copied == TIMER_SCRIPTS
    module_block = installer.split("ROOT_TIMER_MODULES=(", 1)[1].split(")", 1)[0]
    assert set(module_block.split()) == TIMER_MODULES
    assert 'install -o root -g root -m 0644 "$SUITE_DIR/mia/market_observability/$module"' in installer
    # T-906: the watchdog session hold reads the F&O session from the schedule inside the snapshot
    assert 'install -o root -g root -m 0644 "$SUITE_DIR/mia/market_schedule.py" "$ROOT_TIMER_DIR/mia/market_schedule.py"' in installer
    assert "for cfg in session_schedule.yaml market_calendar.json; do" in installer


def test_root_timer_units_run_only_the_protected_snapshot():
    for name, script in ROOT_UNITS.items():
        unit = (ROOT / "deploy" / "systemd" / name).read_text(encoding="utf-8")
        assert f"ExecStart=/usr/bin/python3 @SUITE_DIR@/{script}" in unit or f"ExecStart=@SUITE_DIR@/{script}" in unit
        assert "User=root" in unit
        assert "ProtectSystem=strict" in unit
        assert "ReadWritePaths=" in unit
        assert "NoNewPrivileges=true" in unit
    assert "render_root_timer" in (ROOT / "scripts" / "install-suite.sh").read_text(encoding="utf-8")


def test_operator_command_path_is_a_root_owned_regular_file_not_a_symlink():
    installer = (ROOT / "scripts" / "install-suite.sh").read_text(encoding="utf-8")
    assert "cat > /usr/local/bin/marketmind" in installer
    assert "chown root:root /usr/local/bin/marketmind" in installer
    assert "chmod 0755 /usr/local/bin/marketmind" in installer
    assert 'ln -sfn "$RUN_DIR/scripts/marketmind.sh" /usr/local/bin/marketmind' not in installer
