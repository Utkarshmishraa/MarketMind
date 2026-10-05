"""Build the replay catalogue: index members (public NSE index CSVs) and Kite's NFO option catalogue.

    python -m replay_lab.tools.catalogue

T-201: replay data lives only on the machine that fetched it (gitignored), so a new machine builds it here
instead of copying files from another one.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path

import httpx

from orchestrator.config import load_settings
from orchestrator.ideas.options import Contract

CATALOGUE_DIR = Path(__file__).resolve().parents[1] / "data" / "catalogue"


async def download() -> Path:
    settings = load_settings()
    if not settings.zerodha_api_key or not settings.zerodha_access_token:
        raise SystemExit("Kite credentials are not configured.")
    headers = {"X-Kite-Version": "3",
               "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.get(f"{settings.zerodha_api_base_url}/instruments/NFO", headers=headers)
        response.raise_for_status()
    rows = [{"tradingsymbol": r["tradingsymbol"], "instrument_token": int(r["instrument_token"]), "name": r["name"],
             "expiry": r["expiry"], "strike": float(r["strike"]), "option_type": r["instrument_type"],
             "lot_size": int(r["lot_size"])}
            for r in csv.DictReader(io.StringIO(response.text)) if r["segment"] == "NFO-OPT"]
    CATALOGUE_DIR.mkdir(parents=True, exist_ok=True)
    path = CATALOGUE_DIR / "nfo_options.json"
    path.write_text(json.dumps({"fetched_at": datetime.now(timezone.utc).isoformat(), "rows": rows}), encoding="utf-8")
    print(f"Saved {len(rows)} option contracts across {len({r['name'] for r in rows})} underlyings to {path}")
    return path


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
    """Index member lists from replay_lab/settings.yaml `catalogue.index_members` (no Kite login needed)."""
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
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"source": url, "fetched_at": datetime.now(timezone.utc).isoformat(),
                               "rows": rows}), encoding="utf-8")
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


def load_contracts(underlying: str) -> list[Contract]:
    return _by_underlying().get(underlying, [])


def option_underlyings() -> set[str]:
    return set(_by_underlying())


if __name__ == "__main__":
    download_index_members()
    download_cap_bucket_members()
    asyncio.run(download())
