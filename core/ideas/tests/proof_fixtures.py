"""T-2766 (owner decision 6 Nov 2026): test type records as paper_scores.type_records gives them, with the trading days
the proof rule reads (``sessions``: {session: [net rupees of each idea]}). Every idea of a fixture record earns its
record's mean, spread round-robin over ``days`` sessions, so the session-clustered lower bound equals the mean and
the older tests keep judging what they were written for. SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

# the proof thresholds of core/config/ideas.yaml card_readiness (tests that build a rule without load_params)
RULE = {"type_proof_min_ideas": 30, "type_proof_min_mean_net_rupees": 0.0, "type_proof_min_sessions": 10,
        "type_proof_max_session_share": 0.2, "type_proof_ci_level": 0.9, "type_proof_bootstrap_samples": 2000,
        "type_proof_bootstrap_seed": 293}


def spread(n: int, rupees: float, days: int = 10) -> dict:
    """{session: [rupees, ...]}: n ideas of ``rupees`` each over ``days`` sessions (fewer when n < days)."""
    out: dict[str, list[float]] = {}
    for i in range(n):
        out.setdefault(f"2026-10-{1 + i % days:02d}", []).append(float(rupees))
    return dict(sorted(out.items()))


def with_days(record: dict | None, days: int = 10) -> dict | None:
    """The record with its ``sessions`` (kept when it has them)."""
    if not record or "sessions" in record:
        return record
    return {**record, "sessions": spread(int(record.get("n") or 0), float(record.get("mean_net_rupees") or 0.0), days)}


def figures(record: dict) -> dict:
    """The record without its days (n, mean_net_rupees, mean_net_r)."""
    return {k: v for k, v in record.items() if k != "sessions"}
