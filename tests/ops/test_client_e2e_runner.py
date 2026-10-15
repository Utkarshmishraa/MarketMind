"""T-788: the client e2e server gets its machine role from a fixture, never from the host (/etc/mia/mia.conf)."""
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "scripts" / "client-e2e.sh"


def test_e2e_server_pins_the_machine_role_the_baselines_show():
    text = RUNNER.read_text(encoding="utf-8")
    start = text.index("./node_modules/.bin/next start -p \"$PORT\"")
    assert "MARKETMIND_ROLE=live" in text[text.rindex("(cd \"$C\"", 0, start):start]
