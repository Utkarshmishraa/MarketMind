"""T-824 part 1: a daily end-of-day implied-volatility series per index from the NSE F&O bhavcopy.

The bhavcopy carries prices, not implied volatility (third-party column lists of the UDiFF F&O file, read 20 Oct 2026;
NO IV column; confirmation against one real NSE file is pending, see UNVERIFIED below). So the IV here is DERIVED:
Black-Scholes on the settlement prices (SttlmPric) of the nearest-expiry at-the-money call and put, with the file's
underlying price (UndrlygPric), the contract's expiry and insight_data.options' risk-free rate. One row per index and
trading day in replay-data/iv_series/<INDEX>.jsonl, labelled DERIVED with its inputs. Research and the decay monitor
only: never a gate and never shown as a live number.

    python -m replay_lab.tools.fo_bhavcopy_iv --file BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv[.zip]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

INDICES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
INDEX_OPTION = "IDO"   # UDiFF FinInstrmTp of an index option
UNVERIFIED = "UDiFF F&O column names from third-party lists (20 Oct 2026); check one real NSE file before trusting the series"
SOURCE = "NSE F&O bhavcopy, DERIVED IV (Black-Scholes on settlement prices; not an NSE-published IV)"


def read_rows(path: Path) -> list[dict]:
    """Rows of a UDiFF F&O bhavcopy (.csv or .csv.zip)."""
    path = Path(path)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as zf:
            name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
            text = zf.read(name).decode("utf-8-sig")
    else:
        text = path.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _num(value) -> float | None:
    try:
        out = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return out if out == out else None   # NaN -> None


def daily_iv(rows: list[dict], indices=INDICES) -> list[dict]:
    """One derived ATM IV per index: nearest expiry after the trade date, the strike nearest the underlying, CE and PE
    settlement prices -> Black-Scholes IV each; iv_atm = their mean when both solve, else the one that does."""
    from insight_data.options import RISK_FREE_RATE, implied_volatility

    out = []
    for index in indices:
        opts = [r for r in rows if r.get("TckrSymb") == index and r.get("FinInstrmTp") == INDEX_OPTION
                and r.get("OptnTp") in ("CE", "PE")]
        if not opts:
            continue
        trade = date.fromisoformat(opts[0]["TradDt"][:10])
        expiries = sorted({date.fromisoformat(r["XpryDt"][:10]) for r in opts if r.get("XpryDt") and r["XpryDt"][:10] > trade.isoformat()})
        if not expiries:
            continue
        expiry = expiries[0]
        near = [r for r in opts if r["XpryDt"][:10] == expiry.isoformat()]
        spot = next((_num(r.get("UndrlygPric")) for r in near if _num(r.get("UndrlygPric"))), None)
        if not spot:
            continue
        strike = min({_num(r["StrkPric"]) for r in near if _num(r.get("StrkPric"))}, key=lambda k: abs(k - spot))
        # settlement on the expiry day at 15:30 IST, valued from the trade day's close (15:30): calendar days / 365
        years = max((expiry - trade).days, 1) / 365.0
        legs = {r["OptnTp"]: _num(r.get("SttlmPric")) for r in near if _num(r.get("StrkPric")) == strike}
        iv_call = implied_volatility(legs.get("CE"), spot, strike, years, True) if legs.get("CE") else None
        iv_put = implied_volatility(legs.get("PE"), spot, strike, years, False) if legs.get("PE") else None
        solved = [v for v in (iv_call, iv_put) if v is not None]
        out.append({"date": trade.isoformat(), "index": index, "expiry": expiry.isoformat(), "spot": spot,
                    "atm_strike": strike, "settle_ce": legs.get("CE"), "settle_pe": legs.get("PE"),
                    "iv_call": iv_call, "iv_put": iv_put,
                    "iv_atm": round(sum(solved) / len(solved), 2) if solved else None,
                    "rate": RISK_FREE_RATE, "source": SOURCE, "unverified": UNVERIFIED})
    return out


def append_series(rows: list[dict], out_dir: Path) -> int:
    """Append each index's row to <out_dir>/<INDEX>.jsonl once per date (re-runs replace nothing, add nothing)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    added = 0
    for row in rows:
        path = out_dir / f"{row['index']}.jsonl"
        seen = {json.loads(l)["date"] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()} if path.exists() else set()
        if row["date"] in seen:
            continue
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        added += 1
    return added


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True, help="a UDiFF F&O bhavcopy (.csv or .csv.zip)")
    parser.add_argument("--out", default=None, help="series folder (default replay-data/iv_series)")
    args = parser.parse_args(argv)
    import os
    from replay_lab.paths import LAB   # the writable replay data dir (Docker mounts it; see replay_lab/paths.py)
    data = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    out = Path(args.out) if args.out else (Path(data) if data else LAB / "data") / "iv_series"
    rows = daily_iv(read_rows(Path(args.file)))
    print(json.dumps({"indices": [r["index"] for r in rows], "added": append_series(rows, out),
                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}))
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
