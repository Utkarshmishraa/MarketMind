"""16 Nov 2026: every data file shipped under src/aiad must be declared as package data, or the installed image
misses it (the news run failed with FileNotFoundError on exposure_relations.json)."""
import fnmatch
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "ai"


def test_every_aiad_data_file_is_package_data():
    patterns = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {}).get(
        "setuptools", {}).get("package-data", {}).get("aiad", [])
    pkg = ROOT / "src" / "aiad"
    data = [p.relative_to(pkg).as_posix() for p in pkg.rglob("*")
            if p.is_file() and p.suffix not in (".py", ".pyc") and "__pycache__" not in p.parts]
    assert data, "no data files found"
    missing = [d for d in data if not any(fnmatch.fnmatch(d, pat) or fnmatch.fnmatch(d, pat.replace("**/", "")) for pat in patterns)]
    assert missing == []
