"""T-413: every MIA service that can call Kite shares one rate budget on the live machine. The units set
MIA_KITE_LIMITER_DIR to a /run directory (PrivateTmp= does not touch /run), the installer creates that directory with
the service user as owner, and Athena can import the shared limiter in every module."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNITS = ROOT / "mia" / "deploy" / "systemd"
SHARED = "/run/mia/kite-limiter"
# Python services that call Kite directly or through kite_limiter (Athena, Orchestrator, Tracker, Insight data, the
# signal engine, after-close batches, recorder) plus the Python jobs started from the same tree.
PYTHON_UNITS = ["mia-athena", "mia-orchestrator", "mia-tracker", "mia-insight-data", "mia-collector", "mia-batches",
                "mia-recorder", "mia-ban-list"]
RETIRED = ["mia-insight-compare", "mia-insight-reference"]   # T-594 (D-34): retired, must not be reinstalled


def _unit(name: str) -> str:
    return (UNITS / f"{name}.service.in").read_text(encoding="utf-8")


def test_every_python_unit_points_at_the_shared_dir():
    missing = [u for u in PYTHON_UNITS if f"Environment=MIA_KITE_LIMITER_DIR={SHARED}" not in _unit(u)]
    assert missing == []


def test_every_python_unit_in_the_tree_is_covered():
    found = sorted(p.name.removesuffix(".service.in") for p in UNITS.glob("*.service.in")
                   if "/.venv/bin/" in p.read_text(encoding="utf-8"))
    assert found == sorted(PYTHON_UNITS)
    assert not [u for u in RETIRED if (UNITS / f"{u}.service.in").exists()]


def test_no_unit_hides_run_from_the_limiter():
    for u in PYTHON_UNITS:
        text = _unit(u)
        assert not re.search(r"^ProtectSystem=strict", text, re.M) or SHARED in text.split("ReadWritePaths=")[-1], u
        assert "InaccessiblePaths=/run" not in text, u


def test_athena_can_import_the_shared_limiter_in_every_module():
    line = next(l for l in _unit("mia-athena").splitlines() if l.startswith("Environment=PYTHONPATH="))
    parts = line.split("=", 2)[2].split(":")
    assert "@APP_DIR@" in parts                                  # where mia/kite_limiter.py is deployed
    assert parts[-1] == "@APP_DIR@"                              # last: Athena's own packages still win


def test_tmpfiles_creates_the_dir_for_the_service_user():
    text = (UNITS / "mia-tmpfiles.conf.in").read_text(encoding="utf-8")
    rows = [l.split() for l in text.splitlines() if l and not l.startswith("#")]
    assert ["d", "/run/mia", "0750", "@USER@", "@USER@", "-"] in rows
    assert ["d", SHARED, "0770", "@USER@", "@USER@", "-"] in rows


def test_installer_renders_and_applies_tmpfiles_before_the_units_restart():
    text = (ROOT / "mia" / "scripts" / "bootstrap-wsl.sh").read_text(encoding="utf-8")
    render = text.index('render "$APP_DIR/deploy/systemd/mia-tmpfiles.conf.in" > /etc/tmpfiles.d/mia.conf.tmp')
    create = text.index("systemd-tmpfiles --create /etc/tmpfiles.d/mia.conf", render)
    assert create < text.index("systemctl daemon-reload", create)
    assert create < text.index('STEP="start services"')
