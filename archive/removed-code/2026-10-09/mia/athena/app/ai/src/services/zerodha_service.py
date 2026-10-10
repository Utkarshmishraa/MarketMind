# T-370 (D-007), 9 Oct 2026: code REMOVED from mia/athena/app/ai/src/services/zerodha_service.py because nothing calls it (call-graph check:
# no reference in mia/, aiad/, scripts/, deploy/, tests/). Kept here per the user rule; restore by pasting the
# block back at the original line. See archive/removed-code/2026-10-09/README.md.
# This file is an archive fragment, not an importable module.


# --- _analysis_snapshot_path (was mia/athena/app/ai/src/services/zerodha_service.py:55) ---
def _analysis_snapshot_path() -> Path:
    configured = _env("ZERODHA_ANALYSIS_SNAPSHOT_PATH")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[4] / "data" / "zerodha" / "portfolio_analysis_snapshot.json"


# --- _load_snapshot_analysis (was mia/athena/app/ai/src/services/zerodha_service.py:169) ---
def _load_snapshot_analysis() -> dict | None:
    path = _analysis_snapshot_path()
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return payload
