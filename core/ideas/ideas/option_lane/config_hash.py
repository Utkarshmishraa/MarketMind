"""The options lane's qualification config hash, as the running service computes it (T-3291 parity, owner 10 Nov 2026):
qualify.version of config/ideas.yaml ``option_lane.qualification`` read the way the ideas service reads it
(IdeasService.params: load_params, an edit applies without a restart). Every lane log row records the same hash
(``version``), so the deployed hash can be compared with the tested one after a deploy:

    docker exec marketmind-prod-ideas python -m ideas.ideas.option_lane.config_hash

prints ``option_lane.qualification version=<12 hex> regime_bars=<N> by_regime=<on|off>`` (``disabled`` when the block is
absent or switched off); exit 2 when the block is invalid (the lane fails closed). Reads one file, writes nothing.
"""
from __future__ import annotations

import sys


def line(params: dict) -> str:
    from ideas.ideas.option_lane import qualify
    cfg = qualify.settings(params)
    if cfg is None:
        return "option_lane.qualification disabled"
    return (f"option_lane.qualification version={cfg['version']} regime_bars={int(cfg['regime_bars'])} "
            f"by_regime={'on' if cfg.get('by_regime') is not None else 'off'}")


def main(argv=None) -> int:
    from ideas.ideas.option_lane.qualify import QualifyConfigError
    from ideas.ideas.params import load_params
    try:
        print(line(load_params()))
    except QualifyConfigError as exc:
        print(f"option_lane.qualification INVALID: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
