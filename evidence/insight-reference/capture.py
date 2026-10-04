"""Capture every Insight API response from a base URL into a dated folder (reference copy for comparison).
Read-only GETs only; values of secret-looking keys are redacted before saving.
Usage: python capture.py http://137.23.42.11:8000 out_dir [SYMBOL]"""
import hashlib, json, re, sys, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ENDPOINTS = [
    "/api/market/session", "/api/market/indices", "/api/oi/analytics/{s}", "/api/signals/decision/{s}",
    "/api/signals/atm-signals", "/api/confluence/{s}?range=2", "/api/option-chart/active-strikes/{s}",
    "/api/option-chart/candles/{s}?option_type=CE", "/api/signals/smart-money/{s}", "/api/market/option-chain/{s}",
    "/api/smart-oi/trend/{s}?interval=5&range_mode=ALL", "/api/smart-oi/dates/{s}", "/api/buildup-lab/strikes/{s}?range=5",
    "/api/buildup-lab/timeline/{s}?range=5", "/api/buildup-lab/dates/{s}", "/api/price-vs-oi/data/{s}?interval=1&mode=AUTO",
    "/api/price-vs-oi/dates/{s}", "/api/fyers/status",
]
SECRET = re.compile(r"(token|secret|password|api_key|apikey|client_id|access|refresh|pin|totp)", re.I)


def redact(value):
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if SECRET.search(k) and not isinstance(v, (bool, dict, list)) and v not in (None, "") else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def main(base, out, symbol="NIFTY"):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    index = {"base": base, "symbol": symbol, "captured_at": datetime.now(timezone.utc).isoformat(), "endpoints": {}}
    for ep in ENDPOINTS:
        path = ep.format(s=symbol)
        name = re.sub(r"[^A-Za-z0-9]+", "_", path.split("?")[0]).strip("_") + ".json"
        started = time.time()
        try:
            with urllib.request.urlopen(base + path, timeout=30) as r:
                status, body = r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            status, body = e.code, {"error": e.read().decode("utf-8", "replace")[:500]}
        except Exception as e:  # noqa: BLE001 — record any failure as evidence
            status, body = None, {"error": type(e).__name__ + ": " + str(e)[:300]}
        body = redact(body)
        text = json.dumps(body, indent=1, ensure_ascii=False)
        (out / name).write_text(text, encoding="utf-8")
        index["endpoints"][path] = {"file": name, "status": status, "seconds": round(time.time() - started, 2),
                                    "sha256": hashlib.sha256(text.encode()).hexdigest()[:16], "bytes": len(text)}
        print(status, path, len(text))
    (out / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
