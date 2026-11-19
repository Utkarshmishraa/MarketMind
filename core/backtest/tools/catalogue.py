"""Build the replay catalogue: index members (public NSE index CSVs), Kite's NFO option catalogue and (T-3553) the
day's BFO option master from market-data's cached BFO list.

    python -m backtest.tools.catalogue

T-201: replay data lives only on the machine that fetched it (gitignored), so a new machine builds it here
instead of copying files from another one.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

import httpx

from shared.contracts.instrument_dump import INSIGHT_STATE_DIR, day_dump, open_dump
from shared.contracts.option_contract import Contract
from shared.contracts.market_data_client import instruments
from shared.contracts.minute_universe import fno_underlyings, fno_underlyings_of
from shared.contracts.session_date import ist_today

CATALOGUE_DIR = BACKTEST_DATA_DIR / "catalogue"
SNAPSHOT_DIR = CATALOGUE_DIR / "snapshots"


def _snapshot_path(fetched_at: datetime, name: str = "nfo_options") -> Path:
    stamp = fetched_at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    return SNAPSHOT_DIR / f"{name}_{stamp}.json"


def _snapshots_of(snapshot_dir: Path, name: str) -> list[Path]:
    """The snapshot files of the list ``name`` (``<name>_<UTC stamp>.json``, ``_snapshot_path``) and of no other list.
    T-4154 (19 Nov 2026): the glob ``<name>_*.json`` alone also matches a list whose name only begins with this one
    (``nfo_options_weekly_...`` for ``nfo_options``), so a replay could be handed another list's rows."""
    named = re.compile(re.escape(name) + r"_\d{8}T\d{6}\.\d{6}Z\.json")
    return [p for p in snapshot_dir.glob(f"{name}_*.json") if named.fullmatch(p.name)]


def _content(payload: dict) -> str:
    """What a snapshot holds apart from when it was fetched, in one canonical spelling."""
    return json.dumps({k: v for k, v in payload.items() if k != "fetched_at"}, sort_keys=True, separators=(",", ":"))


def _same_day_copy(payload: dict, fetched_at: datetime, name: str) -> Path | None:
    """T-4103 (Kite request audit 18 Nov 2026: up to 12 full copies of one index list on one day, 17 Oct): the snapshot a
    replay would read just before ``fetched_at`` (the newest earlier one of ``name``) when it was fetched on the same
    IST day and holds exactly this content; else None. Only that newest one is compared, so a list that changed and
    changed back the same day still gets its own snapshot, and each day's first snapshot is always written."""
    mine = _snapshot_path(fetched_at, name).name
    earlier = sorted(p.name for p in _snapshots_of(SNAPSHOT_DIR, name) if p.name < mine)
    if not earlier:
        return None
    path = SNAPSHOT_DIR / earlier[-1]
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        old_at = datetime.fromisoformat(str(old["fetched_at"]).replace("Z", "+00:00"))
    except (OSError, ValueError, KeyError, TypeError):
        return None   # unreadable: the new snapshot is written
    if old_at.tzinfo is None or ist_today(old_at) != ist_today(fetched_at):
        return None
    return path if _content(old) == _content(payload) else None


def _archive_snapshot(payload: dict, name: str = "nfo_options") -> Path:
    """Persist one immutable market catalogue so replay selects only data known at its cutoff. T-4103: a fetch whose
    content equals the day's newest snapshot writes nothing and answers that snapshot (a replay reads the same rows)."""
    fetched_at = datetime.fromisoformat(str(payload["fetched_at"]).replace("Z", "+00:00"))
    if fetched_at.tzinfo is None:
        raise ValueError("NFO catalogue fetched_at must include a timezone")
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = _snapshot_path(fetched_at, name)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    if path.exists():
        if path.read_text(encoding="utf-8") != encoded:
            raise FileExistsError(f"Refusing to replace immutable NFO snapshot {path.name}")
        return path
    same = _same_day_copy(payload, fetched_at, name)
    if same is not None:
        return same
    path.write_text(encoded, encoding="utf-8", newline="\n")
    return path


def _snapshot_as_of(as_of: datetime, catalogue_dir: Path | None = None, name: str = "nfo_options") -> dict | None:
    """Return the newest catalogue fetched by an aware decision timestamp; never fall forward to today's dump."""
    if as_of.tzinfo is None:
        raise ValueError("NFO catalogue replay cutoff must include a timezone")
    catalogue_dir = catalogue_dir or CATALOGUE_DIR
    snapshot_dir = catalogue_dir / "snapshots"
    candidates = [*_snapshots_of(snapshot_dir, name), catalogue_dir / f"{name}.json"]
    eligible = []
    for path in candidates:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            fetched_at = datetime.fromisoformat(str(payload["fetched_at"]).replace("Z", "+00:00"))
            if fetched_at.tzinfo is not None and fetched_at <= as_of:
                eligible.append((fetched_at, path.name, payload))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return max(eligible, default=(None, None, None), key=lambda item: (item[0], item[1]))[2]


async def download() -> Path:
    async with httpx.AsyncClient(timeout=60) as client:
        source_rows = await instruments(client, "NFO")
    rows = [{"tradingsymbol": r["tradingsymbol"], "instrument_token": int(r["instrument_token"]), "name": r["name"],
             "expiry": r["expiry"], "strike": float(r["strike"]), "option_type": r["instrument_type"],
             "lot_size": int(r["lot_size"]),
             # T-4125: the instrument master's price tick, so a replay prices on the contract's own tick
             "tick_size": float(r["tick_size"]) if r.get("tick_size") else None}
            for r in source_rows if r["segment"] == "NFO-OPT"]
    CATALOGUE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"fetched_at": datetime.now(timezone.utc).isoformat(), "rows": rows}
    _archive_snapshot(payload)
    path = CATALOGUE_DIR / "nfo_options.json"
    path.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
    print(f"Saved {len(rows)} option contracts across {len({r['name'] for r in rows})} underlyings to {path}")
    bfo = archive_bfo()
    print(f"Saved the BFO option master to {bfo}" if bfo else
          f"No BFO option master cached by market-data for {ist_today()}: BSE option legs of today replay as "
          "NO_POINT_IN_TIME_MASTER")
    return path


def bfo_rows(cache_dir: Path, day: date) -> list[dict] | None:
    """T-3553: the BSE option contracts (segment BFO-OPT: SENSEX, BANKEX, SENSEX50) of market-data's cached Kite BFO
    list of ``day`` (shared.contracts.instrument_dump; the list the collector already read, so no Kite call); None
    when no list of that day is cached."""
    path = day_dump(cache_dir, "BFO", day)
    if path is None:
        return None
    with open_dump(path) as fh:
        return [{"tradingsymbol": r["tradingsymbol"], "instrument_token": int(r["instrument_token"]), "name": r["name"],
                 "expiry": r["expiry"], "strike": float(r["strike"]), "option_type": r["instrument_type"],
                 "lot_size": int(r["lot_size"]), "tick_size": float(r["tick_size"]) if r.get("tick_size") else None}
                for r in csv.DictReader(fh) if r.get("segment") == "BFO-OPT"]


def archive_bfo(cache_dir: Path | None = None, now: datetime | None = None) -> Path | None:
    """T-3553: today's BFO option master as an immutable snapshot beside the NFO one (snapshots/bfo_options_<stamp>),
    so a replayed day checks its BSE legs point in time. Only that IST day's list is used, never an older one."""
    now = now or datetime.now(timezone.utc)
    rows = bfo_rows(cache_dir or INSIGHT_STATE_DIR, ist_today(now))
    if not rows:
        return None
    return _archive_snapshot({"fetched_at": now.isoformat(), "rows": rows}, "bfo_options")


@lru_cache(maxsize=1)
def _by_underlying() -> dict[str, list[Contract]]:
    payload = json.loads((CATALOGUE_DIR / "nfo_options.json").read_text(encoding="utf-8"))
    grouped: dict[str, list[Contract]] = {}
    for r in payload["rows"]:
        grouped.setdefault(r["name"], []).append(Contract(r["tradingsymbol"], r["instrument_token"], r["name"],
                                                          date.fromisoformat(r["expiry"]), r["strike"],
                                                          r["option_type"], r["lot_size"]))
    return grouped


def download_index_members() -> list[Path]:
    """Index member lists from backtest/settings.yaml `catalogue.index_members` (no Kite login needed)."""
    cfg = _catalogue_settings()
    written = []
    CATALOGUE_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, headers={"User-Agent": cfg.get("user_agent", "MarketMind")}) as client:
        for name, url in (cfg.get("index_members") or {}).items():
            written.append(_save_members(client, name, url))
    return written


def _catalogue_settings() -> dict:
    import yaml
    settings = yaml.safe_load((Path(__file__).resolve().parents[1] / "settings.yaml").read_text(encoding="utf-8"))
    return (settings or {}).get("catalogue") or {}


def _save_members(client: httpx.Client, name: str, url: str) -> Path:
    response = client.get(url)
    response.raise_for_status()
    rows = [{"symbol": r["Symbol"].strip(), "isin": r["ISIN Code"].strip(), "industry": r["Industry"].strip(),
             "company": r["Company Name"].strip()}
            for r in csv.DictReader(io.StringIO(response.text.lstrip(chr(0xFEFF)))) if r.get("Symbol")]
    if not rows:
        raise SystemExit(f"{url} returned no members; keeping the existing file")
    path = CATALOGUE_DIR / f"{name}.json"
    payload = {"source": url, "fetched_at": datetime.now(timezone.utc).isoformat(), "rows": rows}
    _archive_snapshot(payload, name)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
    tmp.replace(path)
    print(f"Saved {len(rows)} members to {path}")
    return path


def download_cap_bucket_members() -> list[Path]:
    """T-018 (display only): NIFTY 100 / Midcap 150 / Smallcap 250 lists from `catalogue.cap_buckets`.

    Best-effort: a failed list keeps its previous file and never stops the rest of the catalogue job (the stock
    cards then say "cap bucket unknown")."""
    cfg = _catalogue_settings()
    written = []
    CATALOGUE_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, headers={"User-Agent": cfg.get("user_agent", "MarketMind")}) as client:
        for entry in cfg.get("cap_buckets") or []:
            try:
                written.append(_save_members(client, entry["name"], entry["url"]))
            except (httpx.HTTPError, KeyError, SystemExit) as exc:
                print(f"cap bucket list {entry.get('name')}: {type(exc).__name__}; keeping the existing file")
    return written


def load_contracts(underlying: str, *, as_of: datetime | None = None) -> list[Contract]:
    if as_of is None:
        return _by_underlying().get(underlying, [])
    payload = _snapshot_as_of(as_of)
    if payload is None:
        return []
    return _contracts_for_underlying(payload, underlying)


def _contracts_for_underlying(payload: dict, underlying: str) -> list[Contract]:
    grouped: dict[str, list[Contract]] = {}
    for row in payload.get("rows") or []:
        try:
            contract = Contract(row["tradingsymbol"], int(row["instrument_token"]), row["name"],
                                date.fromisoformat(row["expiry"]), float(row["strike"]),
                                row["option_type"], int(row["lot_size"]))
        except (KeyError, TypeError, ValueError):
            continue
        grouped.setdefault(contract.underlying, []).append(contract)
    return grouped.get(underlying, [])


def option_underlyings(*, as_of: datetime | None = None) -> set[str]:
    """F&O stock underlyings by the one definition (shared.contracts.minute_universe, T-2262 / T-2280): today's
    catalogue, or the snapshot known at ``as_of`` (contracts expired by its IST date ignored)."""
    if as_of is None:
        return set(fno_underlyings(CATALOGUE_DIR / "nfo_options.json"))
    payload = _snapshot_as_of(as_of)
    return set(fno_underlyings_of(payload.get("rows") or [], ist_today(as_of))) if payload else set()


if __name__ == "__main__":
    download_index_members()
    download_cap_bucket_members()
    asyncio.run(download())
