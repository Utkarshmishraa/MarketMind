"""Compare the remote Insight server with MIA's Kite-built Insight data (T-143).

    python -m insight_data.compare [--remote <INSIGHT_REMOTE_BASE_URL>] [--kite http://127.0.0.1:8004]
                                    [--symbol NIFTY] [--out ../evidence/insight-reference]

Writes <out>/compare-<timestamp>/{report.md, compare.json, remote/*.json, kite/*.json}. Read-only GETs.
The remote reports option OI in lots; Kite reports contracts (quantity), so remote OI is multiplied by Kite's
lot size before comparing. Differences are evidence, not errors to tune away: the report says which side
disagrees with the exchange-backed Kite quote and by how much.
The remote default comes from INSIGHT_REMOTE_BASE_URL / INSIGHT_API_BASE_URL (T-150, insight_data.providers),
the same remote the data-source selector uses as its INSIGHT_REMOTE provider.
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
ENDPOINTS = {
    "session": "/api/market/session", "indices": "/api/market/indices", "chain": "/api/market/option-chain/{s}",
    "oi": "/api/oi/analytics/{s}", "active": "/api/option-chart/active-strikes/{s}",
    "candles": "/api/option-chart/candles/{s}?option_type=CE", "status": "/api/fyers/status",
    "signals": "/api/signals/decision/{s}", "smart_money": "/api/signals/smart-money/{s}",
    "confluence": "/api/confluence/{s}?range=2", "buildup": "/api/buildup-lab/strikes/{s}?range=5",
}


def fetch(base: str, path: str) -> tuple[int | None, object, float]:
    started = time.time()
    try:
        with urllib.request.urlopen(base + path, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8")), round(time.time() - started, 2)
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode("utf-8", "replace")[:300]}, round(time.time() - started, 2)
    except Exception as e:  # noqa: BLE001 — any failure is part of the evidence
        return None, {"error": f"{type(e).__name__}: {e}"[:300]}, round(time.time() - started, 2)


def pct(a, b):
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or not b:
        return None
    return round((a - b) / abs(b) * 100, 3)


def compare_indices(remote: dict, kite: dict) -> list[dict]:
    r = {i["symbol"]: i for i in (remote or {}).get("indices", [])}
    out = []
    for k in (kite or {}).get("indices", []):
        o = r.get(k["symbol"], {})
        out.append({"symbol": k["symbol"], "kite_last": k.get("last"), "remote_last": o.get("last"),
                    "diff_pct": pct(o.get("last"), k.get("last")),
                    "kite_prev_close": k.get("previous_close"), "remote_prev_close": o.get("previous_close"),
                    "kite_time": k.get("timestamp"), "remote_time": o.get("timestamp")})
    return out


def compare_chain(remote: dict, kite: dict) -> dict:
    lot = (kite or {}).get("lot_size") or 1
    summary = {"lot_size_used_for_remote_oi": lot}
    for key in ("spot_price", "atm_strike", "expiry", "pcr", "pcr_atm_5", "max_pain", "source"):
        summary[key] = {"kite": (kite or {}).get(key), "remote": (remote or {}).get(key)}
    summary["spot_price"]["diff_pct"] = pct((remote or {}).get("spot_price"), (kite or {}).get("spot_price"))
    rrows = {float(r["strikePrice"]): r for r in (remote or {}).get("strikes", []) if "strikePrice" in r}
    strikes = []
    for row in (kite or {}).get("strikes", []):
        o = rrows.get(float(row["strikePrice"]))
        if not o:
            continue
        entry = {"strike": row["strikePrice"]}
        for side in ("CE", "PE"):
            k, r = row.get(side) or {}, o.get(side) or {}
            r_oi = r.get("openInterest") * lot if isinstance(r.get("openInterest"), (int, float)) else None
            entry[side] = {"kite_ltp": k.get("lastPrice"), "remote_ltp": r.get("lastPrice"),
                           "ltp_diff_pct": pct(r.get("lastPrice"), k.get("lastPrice")),
                           "kite_oi": k.get("openInterest"), "remote_oi_x_lot": r_oi,
                           "oi_diff_pct": pct(r_oi, k.get("openInterest")),
                           "kite_iv": k.get("impliedVolatility"), "remote_iv": r.get("impliedVolatility")}
        strikes.append(entry)
    summary["strikes_compared"] = len(strikes)
    ltp = [abs(s[side]["ltp_diff_pct"]) for s in strikes for side in ("CE", "PE") if s[side]["ltp_diff_pct"] is not None]
    oi = [abs(s[side]["oi_diff_pct"]) for s in strikes for side in ("CE", "PE") if s[side]["oi_diff_pct"] is not None]
    summary["median_abs_ltp_diff_pct"] = sorted(ltp)[len(ltp) // 2] if ltp else None
    summary["median_abs_oi_diff_pct"] = sorted(oi)[len(oi) // 2] if oi else None
    return {"summary": summary, "strikes": strikes}


def compare_oi(remote: dict, kite: dict) -> dict:
    keys = {"walls": ("support_strike", "resistance_strike"), "pressure": ("call_writer_pressure_pct", "put_writer_pressure_pct"),
            "straddle": ("combined_premium", "estimated_open", "decay_pct", "status")}
    return {group: {k: {"kite": ((kite or {}).get(group) or {}).get(k), "remote": ((remote or {}).get(group) or {}).get(k)}
                    for k in fields} for group, fields in keys.items()}


def run(remote: str, kite: str, symbol: str, out_dir: Path) -> Path:
    stamp = datetime.now(IST).strftime("%Y-%m-%dT%H%M%S")
    out = out_dir / f"compare-{stamp}"
    responses: dict[str, dict] = {}
    for side, base in (("remote", remote), ("kite", kite)):
        (out / side).mkdir(parents=True, exist_ok=True)
        for name, path in ENDPOINTS.items():
            status, body, secs = fetch(base, path.format(s=symbol))
            responses.setdefault(name, {})[side] = {"status": status, "seconds": secs, "body": body}
            if name not in ("status",):
                (out / side / f"{name}.json").write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
    body = lambda name, side: responses[name][side]["body"] if responses[name][side]["status"] == 200 else None  # noqa: E731
    result = {"captured_at": datetime.now(IST).isoformat(), "symbol": symbol, "remote": remote, "kite": kite,
              "http": {n: {s: (v[s]["status"], v[s]["seconds"]) for s in v} for n, v in responses.items()},
              "indices": compare_indices(body("indices", "remote"), body("indices", "kite")),
              "chain": compare_chain(body("chain", "remote"), body("chain", "kite")),
              "oi_analytics": compare_oi(body("oi", "remote"), body("oi", "kite"))}
    (out / "compare.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "report.md").write_text(report(result), encoding="utf-8")
    return out


def report(r: dict) -> str:
    lines = [f"# Insight comparison — remote vs Kite ({r['symbol']}, {r['captured_at']})", "",
             f"Remote: `{r['remote']}` · Kite-built: `{r['kite']}` (T-143). Kite quotes are exchange data via Zerodha;",
             "a difference means the remote disagrees with Kite at capture time (or one side is stale).", "",
             "## HTTP", "", "| Endpoint | Remote | Kite |", "|---|---|---|"]
    for name, sides in r["http"].items():
        lines.append(f"| {name} | {sides['remote'][0]} ({sides['remote'][1]} s) | {sides['kite'][0]} ({sides['kite'][1]} s) |")
    lines += ["", "## Indices", "", "| Symbol | Kite | Remote | Diff % | Kite time | Remote time |", "|---|---|---|---|---|---|"]
    for i in r["indices"]:
        lines.append(f"| {i['symbol']} | {i['kite_last']} | {i['remote_last']} | {i['diff_pct']} | {i['kite_time']} | {i['remote_time'] or '—'} |")
    s = r["chain"]["summary"]
    lines += ["", "## Option chain", "", "| Field | Kite | Remote |", "|---|---|---|"]
    for key in ("spot_price", "atm_strike", "expiry", "pcr", "pcr_atm_5", "max_pain", "source"):
        lines.append(f"| {key} | {s[key]['kite']} | {s[key]['remote']} |")
    lines += ["", f"Strikes compared: {s['strikes_compared']} · median |LTP diff| {s['median_abs_ltp_diff_pct']} % · "
              f"median |OI diff| {s['median_abs_oi_diff_pct']} % (remote OI × lot size {s['lot_size_used_for_remote_oi']})", "",
              "## OI analytics", "", "| Group | Field | Kite | Remote |", "|---|---|---|---|"]
    for group, fields in r["oi_analytics"].items():
        for k, v in fields.items():
            lines.append(f"| {group} | {k} | {v['kite']} | {v['remote']} |")
    lines += ["", "Signals, smart money, confluence and buildup are phase B on the Kite side (HTTP 501 until recorded "
              "intraday snapshots exist); their remote responses are saved under `remote/` for later comparison.", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    from insight_data.providers import remote_base_url
    ap.add_argument("--remote", default=remote_base_url(), help="default: INSIGHT_REMOTE_BASE_URL or INSIGHT_API_BASE_URL")
    ap.add_argument("--kite", default="http://127.0.0.1:8004")
    ap.add_argument("--symbol", default="NIFTY")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "evidence" / "insight-reference"))
    a = ap.parse_args()
    if not a.remote:
        ap.error("no remote Insight URL: pass --remote or set INSIGHT_REMOTE_BASE_URL")
    print(run(a.remote.rstrip("/"), a.kite.rstrip("/"), a.symbol.upper(), Path(a.out)))


if __name__ == "__main__":
    main()
