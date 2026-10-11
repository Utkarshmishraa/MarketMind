from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]


def test_release_smoke_optional_503_policy():
    result = subprocess.run(
        ["node", "--test", "tests/e2e/smoke-policy.test.cjs"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
