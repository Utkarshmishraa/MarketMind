"""Agent B MODELLED: flat-spot premium change of the index chooser's contract held Fri 14:00 -> Mon 09:15 (Tuesday expiry)."""
from bs_oracle import oracle
for iv in (0.11, 0.13, 0.16):
    a = oracle(22500, 22400, (4 + 1.5 / 24) / 365, iv, 0.065, 'CE')['price']
    b = oracle(22500, 22400, (1 + 6.25 / 24) / 365, iv, 0.065, 'CE')['price']
    print(f"IV {iv:.2f}: Fri {a:.2f} -> Mon open {b:.2f}  change {100 * (b - a) / a:.1f} % (calendar-time BS, spot unchanged)")
