"""X-quant cross-exam tool 4 (own arithmetic, no production imports).
Re-derives the 44-EMA engine's cost R (13-engine-validation: cost R 0.491, gross -0.077, net -0.567) from the tariff,
and asks whether ANY standard vehicle/notional/slippage spec makes net >= 0 given the measured gross.
R (stop distance) = 0.363 % of price is the stop width implied by the report (A-006); also swept.
Tariffs: costs.yaml at c2a4309 (equity_intraday; futures block: STT 0.05 % sell since 1 Apr 2026, exch 0.00183 %).
"""
def cash_intraday(notional, slip_pct=0.05):
    brk = 2 * min(0.0003 * notional, 20); stt = 0.00025 * notional; exch = 0.0000307 * 2 * notional
    sebi = 10e-7 * 2 * notional; gst = 0.18 * (brk + exch + sebi); stamp = 0.00003 * notional
    return brk + stt + exch + sebi + gst + stamp, slip_pct / 100 * 2 * notional
def futures(notional, slip_pct=0.01, stt=0.0005):
    brk = 2 * min(0.0003 * notional, 20); s = stt * notional; exch = 0.0000183 * 2 * notional
    sebi = 10e-7 * 2 * notional; gst = 0.18 * (brk + exch + sebi); stamp = 0.00002 * notional
    return brk + s + exch + sebi + gst + stamp, slip_pct / 100 * 2 * notional
GROSS = -0.077
print("cash intraday, Rs 1 lakh, R = 0.363 % of price (13/A-006 spec):")
st, sl = cash_intraday(1e5); R = 0.00363 * 1e5
print(f"  statutory Rs {st:.1f} + slippage Rs {sl:.1f} = Rs {st+sl:.1f}; cost R {(st+sl)/R:.3f} (statutory only {st/R:.3f}); net R {GROSS-(st+sl)/R:+.3f}")
print("sweep (net R = gross -0.077 - cost R):")
for name, fn, notional, slip in [("cash Rs1L slip0.05", cash_intraday, 1e5, 0.05), ("cash Rs1L slip0", cash_intraday, 1e5, 0.0),
                                  ("cash Rs10L slip0.02", cash_intraday, 1e6, 0.02), ("cash Rs10L slip0", cash_intraday, 1e6, 0.0),
                                  ("stock fut Rs8L slip0.01 STT0.05%", futures, 8e5, 0.01), ("stock fut Rs8L slip0 STT0.05%", futures, 8e5, 0.0),
                                  ("stock fut Rs8L slip0 STT0.02% (pre-Apr-2026)", lambda n, s: futures(n, s, 0.0002), 8e5, 0.0)]:
    st, sl = fn(notional, slip)
    for rp in (0.00363, 0.006, 0.01):
        c = (st + sl) / (rp * notional)
        print(f"  {name:44s} R={rp*100:.2f}%  cost R {c:.3f}  net R {GROSS - c:+.3f}")
print("=> with gross <= 0 no cost specification can make net > 0; the magnitude (-0.08 to -0.57 R) is spec-dependent.")
