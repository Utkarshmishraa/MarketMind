"""Strategy specifications (master prompt 6.4 and 9): every strategy declares eligibility, horizon, data, features,
regime, setup, trigger, invalidation, exits, contract selection, risk, rejection and its version; a file that misses
any of them is refused as a whole (fail closed, no strategy runs)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "research_strategies.yaml"
STAGES = ("PROPOSED", "IMPLEMENTED", "TESTED", "RESEARCH", "SHADOW", "APPROVED")
PRODUCTS = ("STOCK", "OPTION_BUYING", "OPTION_SELLING")
INSTRUMENTS = ("INDEX", "STOCK")
DECLARED = ("version", "stage", "products", "instruments", "horizon", "required_data", "required_features",
            "regime_eligibility", "setup", "entry_trigger", "invalidation", "exit_policy", "contract_selection", "risk",
            "rejection", "params")


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class StrategySpec:
    id: str
    version: str
    stage: str
    enabled: bool
    products: tuple[str, ...]
    instruments: tuple[str, ...]
    horizon: str
    params: dict
    declared: dict = field(default_factory=dict)
    approval: str | None = None

    @property
    def actionable(self) -> bool:
        """Only an APPROVED strategy with a recorded owner approval may ever leave observe mode (none does today)."""
        return self.enabled and self.stage == "APPROVED" and bool(self.approval)

    @property
    def fingerprint(self) -> str:
        body = json.dumps({"id": self.id, "version": self.version, "params": self.params}, sort_keys=True, default=str)
        return hashlib.sha256(body.encode()).hexdigest()[:16]


def _spec(sid: str, raw: Any) -> StrategySpec:
    if not isinstance(raw, dict):
        raise SpecError(f"{sid}: not a mapping")
    missing = [k for k in DECLARED if raw.get(k) in (None, "", [], {})]
    if missing:
        raise SpecError(f"{sid}: missing declared fields {missing}")
    if raw["stage"] not in STAGES:
        raise SpecError(f"{sid}: stage {raw['stage']!r} not in {STAGES}")
    products, instruments = tuple(raw["products"]), tuple(raw["instruments"])
    if not set(products) <= set(PRODUCTS) or not set(instruments) <= set(INSTRUMENTS):
        raise SpecError(f"{sid}: unknown product or instrument class")
    if raw["stage"] == "APPROVED" and not raw.get("approval"):
        raise SpecError(f"{sid}: APPROVED needs an owner approval reference")
    return StrategySpec(id=sid, version=str(raw["version"]), stage=raw["stage"], enabled=bool(raw.get("enabled")),
                        products=products, instruments=instruments, horizon=str(raw["horizon"]),
                        params=dict(raw["params"]), declared={k: raw[k] for k in DECLARED if k != "params"},
                        approval=raw.get("approval"))


def load_specs(path: Path | str | None = None) -> tuple[dict[str, StrategySpec], dict]:
    """(specs by id, file-level settings). Raises SpecError for any invalid strategy (the file is refused whole)."""
    data = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    if data.get("schema_version") != 1:
        raise SpecError("schema_version must be 1")
    specs = {sid: _spec(sid, raw) for sid, raw in (data.get("strategies") or {}).items()}
    return specs, {"option_indices": tuple(data.get("option_indices") or ())}
