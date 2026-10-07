import os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mi-design', 'project', 'Main.dc.html')
s = open(p, encoding='utf-8').read()
pairs = [
 ("<dd>₹151.80 · 0.60% of spot</dd>", "<dd>₹175.80 (79.60 + 96.20) · 0.70% of spot</dd>"),
 ("9,840 lots traded today, 13,600 lots open, IV 12.1%. Straddle ₹151.80.", "9,84,000 lots traded today, 1,36,000 lots open, IV 12.1%. ATM straddle ₹175.80."),
 ("'9,840 lots', '13,600 lots'", "'9,84,000 lots', '1,36,000 lots'"),
 ("'6,120 lots', '6,340 lots'", "'6,12,000 lots', '63,380 lots'"),
 ("'7,410 lots', '8,000 lots'", "'7,41,000 lots', '80,000 lots'"),
 ("'8,960 lots', '10,920 lots'", "'8,96,000 lots', '1,09,230 lots'"),
 ("'11,200 lots', '14,230 lots'", "'11,20,000 lots', '1,42,310 lots'"),
 ("'8,300 lots', '11,170 lots'", "'8,30,000 lots', '1,11,690 lots'"),
 ("'5,950 lots', '9,280 lots'", "'5,95,000 lots', '92,770 lots'"),
]
for a, b in pairs:
    assert a in s, a
    s = s.replace(a, b)
open(p, 'w', encoding='utf-8').write(s)
print('mi fixed')
