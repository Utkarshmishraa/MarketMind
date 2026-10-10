# T-370 (D-007), 9 Oct 2026: code REMOVED from mia/orchestrator/config.py because nothing calls it (call-graph check:
# no reference in mia/, aiad/, scripts/, deploy/, tests/). Kept here per the user rule; restore by pasting the
# block back at the original line. See archive/removed-code/2026-10-09/README.md.
# This file is an archive fragment, not an importable module.


# --- _read_env_value (was mia/orchestrator/config.py:8) ---
def _read_env_value(path: Path, name: str) -> str:
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip().removeprefix("export ").strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value
    return ""
