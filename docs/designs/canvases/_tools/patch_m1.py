import os
R = os.path.dirname(os.path.abspath(__file__))
D = r'C:\DONOTDELETE\MarketMind\docs\designs\\'


def edit(p, pairs):
    s = open(p, encoding='utf-8').read()
    for a, b in pairs:
        assert a in s, (p, a[:90])
        s = s.replace(a, b)
    open(p, 'w', encoding='utf-8').write(s)
    print('ok', os.path.basename(p))


edit(os.path.join(R, 'desk-design', 'project', 'Main.dc.html'), [
    ('<span class="pill">Open risk UNAVAILABLE: no stop on 25100 PE <span class="c-dim">(known legs ₹1,794 = 0.30 R)</span></span><span class="pill">Daily budget 3 R = ₹18,000 · used UNAVAILABLE</span>',
     '<span class="pill">Daily budget used (3 R = ₹18,000): UNAVAILABLE · at least ₹2,026.96 · NIFTY 25100 PE has no stop</span>'),
])
edit(os.path.join(R, 'pt-design', 'project', 'Main.dc.html'), [
    ('<div class="k"><span>Open risk to stops</span><b class="c-act">₹1,794 + UNKNOWN</b><small>0.30 R (acct) known · 1 no stop · from LTP</small></div>',
     '<div class="k"><span>Loss if every stop fills</span><b class="c-act">UNAVAILABLE</b><small>at least ₹1,695 from entry · 25100 PE has no stop</small></div>'),
])
edit(D + 'T-389-orchestrator-desk-redesign.md', [
    ("- The strip shows: realised net · open (gross) · open risk to stops (or UNAVAILABLE with the leg named) · daily budget used.",
     "- The strip shows: realised net · open (gross) · **daily budget used** = realised net loss + loss if every stop fills, **measured from entry, charges included** (T-400 review M1). If any open position has no stop, the total is UNAVAILABLE and shown as a floor naming the position (\"at least ₹2,026.96 · NIFTY 25100 PE has no stop\"), never a number with \"+ UNKNOWN\" (M3 fail-closed)."),
    ("open risk: P2 (131.60 − 104.00) × 65 = 1,794 = 0.30 R known, P1 already past its stop, P3 has no stop → open risk and daily budget used UNAVAILABLE (T-400 5.6); daily budget 3 × 6,000 = 18,000",
     "daily budget used (from entry, M1): realised loss 331.96 + P1 all-in 710 + P2 at its current stop (118.20 − 104.00) × 65 = 923 + charges 55 + slippage 7 = 985 → floor 2,026.96; P3 has no stop → UNAVAILABLE; budget 3 × 6,000 = 18,000"),
])
edit(D + 'T-391-personal-trades-redesign.md', [
    ('- Open risk to stops: "₹1,794 = 0.30 R (acct) + UNKNOWN (1 trade without a stop) · from LTP".',
     '- Loss if every stop fills, measured from entry with charges (T-400 review M1): UNAVAILABLE while any position has no stop, shown as a floor ("at least ₹1,695 · NIFTY 25100 PE has no stop"); never "+ UNKNOWN".'),
])
