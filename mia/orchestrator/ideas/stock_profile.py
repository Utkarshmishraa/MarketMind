"""T-018: sector (industry) and market-cap bucket for stock cards — display only, read-only.

Nothing here selects, ranks, gates or approves an idea. It reads the official niftyindices.com member lists that
``python -m replay_lab.tools.catalogue`` (batch job ``replay_catalogue``) caches under ``<data root>/catalogue/``.

Market-cap bucket reference: SEBI circular SEBI/HO/IMD/DF3/CIR/P/2017/114 (6 Oct 2017, "Categorization and
Rationalization of Mutual Fund Schemes") defines large cap = 1st-100th company by full market capitalisation,
mid cap = 101st-250th, small cap = 251st onwards, using the half-yearly list AMFI publishes. NIFTY 100, NIFTY
Midcap 150 and NIFTY Smallcap 250 are selected on a similar full-market-cap ranking, so their membership closely
tracks (but is not identical to, between rebalances) the AMFI list. Index membership is the data source here:
NIFTY 100 -> Large, NIFTY Midcap 150 -> Mid, NIFTY Smallcap 250 -> Small, any other listed stock -> Micro
(AMFI still calls those small cap; "Micro" only separates them from the Smallcap 250). The buckets and the files
they come from are configured in replay_lab/settings.yaml ``catalogue.cap_buckets``. When any of those files is not
cached yet, every bucket is reported as unknown (None) instead of guessing.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import yaml

MIA_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = MIA_ROOT / "replay_lab" / "settings.yaml"
SECTOR_FILE = "nifty_total_market"   # sector/company source: the NIFTY Total Market list (same as the scan universe)

_lock = threading.Lock()
_cache: dict[str, Any] = {"key": None, "profiles": None}


def cap_bucket_config(settings_path: Path = SETTINGS_PATH) -> list[dict]:
    try:
        settings = yaml.safe_load(Path(settings_path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    rows = ((settings.get("catalogue") or {}).get("cap_buckets")) or []
    return [r for r in rows if isinstance(r, dict) and r.get("bucket") and r.get("name")]


def catalogue_dir() -> Path | None:
    """``<data root>/catalogue`` using the backtest data root rules (MIA_BACKTEST_DATA_DIR, then configured roots)."""
    try:
        from replay_lab.backtest import data_root, load_config
        root = data_root(load_config())
    except Exception:   # noqa: BLE001 — a missing/invalid config means "no data", never an error on a display path
        return None
    return root / "catalogue" if root is not None else None


def _rows(path: Path) -> list[dict] | None:
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("rows")
    except (OSError, ValueError, AttributeError):
        return None
    return rows if isinstance(rows, list) else None


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def build_profiles(directory: Path | None, buckets: list[dict]) -> dict[str, Any]:
    """{"profiles": {SYMBOL: {company, industry, cap_bucket}}, "cap_bucket_available": bool, "missing": [...]}"""
    if directory is None:
        return {"profiles": {}, "cap_bucket_available": False, "missing": [SECTOR_FILE, *[b["name"] for b in buckets]]}
    sector_rows = _rows(directory / f"{SECTOR_FILE}.json") or []
    profiles: dict[str, dict] = {}
    for r in sector_rows:
        symbol = str(r.get("symbol") or "").strip()
        if symbol:
            profiles[symbol] = {"company": (r.get("company") or "").strip() or None,
                                "industry": (r.get("industry") or "").strip() or None, "cap_bucket": None}
    missing = [] if sector_rows else [SECTOR_FILE]
    membership: list[tuple[str, set[str]]] = []
    for b in buckets:
        rows = _rows(directory / f"{b['name']}.json")
        if not rows:
            missing.append(b["name"])
            continue
        membership.append((str(b["bucket"]), {str(r.get("symbol") or "").strip() for r in rows if r.get("symbol")}))
    available = bool(buckets) and len(membership) == len(buckets)
    if available:
        fallback = "Micro"
        for symbol, profile in profiles.items():
            profile["cap_bucket"] = next((bucket for bucket, members in membership if symbol in members), fallback)
        for bucket, members in membership:   # an index member missing from the Total Market file still gets its bucket
            for symbol in members - profiles.keys():
                profiles[symbol] = {"company": None, "industry": None, "cap_bucket": bucket}
    return {"profiles": profiles, "cap_bucket_available": available, "missing": missing}


def stock_profiles(symbols: list[str], directory: Path | None = None, settings_path: Path = SETTINGS_PATH) -> dict:
    """Profiles for ``symbols`` (unknown symbols -> all fields None). Files are re-read only when they change."""
    directory = catalogue_dir() if directory is None else directory
    buckets = cap_bucket_config(settings_path)
    names = [SECTOR_FILE, *[b["name"] for b in buckets]]
    key = (str(directory), tuple((b["bucket"], b["name"]) for b in buckets),
           tuple(_mtime(directory / f"{n}.json") if directory else None for n in names))
    with _lock:
        if _cache["key"] != key:
            _cache.update(key=key, profiles=build_profiles(directory, buckets))
        built = _cache["profiles"]
    empty = {"company": None, "industry": None, "cap_bucket": None}
    wanted = [s.strip().upper() for s in symbols if s and s.strip()]
    return {"profiles": {s: built["profiles"].get(s, empty) for s in wanted},
            "cap_bucket_available": built["cap_bucket_available"], "missing": built["missing"],
            "buckets": [b["bucket"] for b in buckets] + (["Micro"] if buckets else []),
            "source": "niftyindices.com index member lists (replay_lab.tools.catalogue); display only"}
