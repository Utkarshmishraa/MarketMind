import os
R = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(R, 'mi-design', 'project', 'Phone.dc.html')
s = open(p, encoding='utf-8').read()
pairs = [
    ("var B = { NIFTY: [['Spot', '25,184.30', 'up', '▲ +0.42% · ATM 25,200'], ['PCR', '0.80 · 0.94', '', 'ATM ±2 · all quoted'], ['Walls', '25,000 / 25,300', '', '-184 / +116 pts'], ['Agreement', '64 / 100', '', 'not a probability']],",
     "var B = { NIFTY: [['Spot · 4 s', '25,184.30', 'up', '▲ +0.42% · ATM 25,200'], ['Expiry', 'Tue 13 Oct', '', '4 trading days · next Mon 19 Oct'], ['PCR · 4 s', '0.80 · 0.94', '', 'ATM ±2 · recorded ATM ±20'], ['Largest OI · 4 s', '25,000 / 25,300', '', '-184 / +116 pts · call WEAK'], ['Build-up ±2', 'C 3·1·1 · P 2·2·1', '', 'vs previous session'], ['Flow agreement', '64 / 100', '', 'not a probability']],"),
    ("BANKNIFTY: [['Spot', '56,412.10', 'down', '▼ -0.18% · ATM 56,400'], ['PCR', '1.24 · 1.06', '', 'ATM ±2 · all quoted'], ['Walls', '56,000 / 57,000', '', '-412 / +588 pts'], ['Agreement', '41 / 100', '', 'not a probability']] };",
     "BANKNIFTY: [['Spot · 4 s', '56,412.10', 'down', '▼ -0.18% · ATM 56,400'], ['Expiry', 'Tue 27 Oct', '', 'monthly · 13 trading days'], ['PCR · 4 s', '1.24 · 1.06', '', 'ATM ±2 · recorded ATM ±20'], ['Largest OI · 4 s', '56,000 / 57,000', '', '-412 / +588 pts'], ['Build-up ±2', 'C 1·2·2 · P 3·1·1', '', 'vs previous session'], ['Flow agreement', '41 / 100', '', 'not a probability']] };"),
    ("['q1', 'Where are support and resistance?', 'walls, strike OI, max pain', 'Put OI largest at 25,000, call OI at 25,300; spot 116 pts under the call wall.', [['Put wall', '25,000 · 95.0 L'], ['Call wall', '25,300 · 92.5 L'], ['Max pain', '25,150 (a reading)']]],",
     "['q1', 'Where is open interest concentrated?', 'largest OI per side', 'Largest put OI at 25,000; largest call OI at 25,300 (WEAK: only 4.4% over 25,200). Not support or resistance.', [['Largest put OI', '25,000 · 95.0 L · margin 15.6%'], ['Largest call OI', '25,300 · 92.5 L · WEAK'], ['Max pain', '25,150 (descriptive)']]],"),
    ("['q2', 'Who is building positions?', 'build-up near the money', 'Calls: long build-up at 25,150-25,250. Puts: short build-up at 25,100-25,150. Consistent with, not proof.', [['25200 CE', 'Long build-up · +4.6 L'], ['25150 PE', 'Short build-up · +5.2 L'], ['Flow agreement', '64 / 100']]],",
     "['q2', 'Who is building positions?', 'build-up near the money', 'Vs 06 Oct: calls 3 long build-up, 1 short covering, 1 unclassified; puts 2 short build-up, 2 long unwinding, 1 unclassified. Consistent with, not proof.', [['25200 CE', 'Long build-up · +4.6 L'], ['25150 PE', 'Short build-up · +5.2 L'], ['Flow agreement index', '64 / 100']]],"),
    ("['q3', 'Is this option liquid and fair?', 'lots, IV, straddle', '25200 CE: 9,84,000 lots traded, 1,36,000 lots open, IV 12.1%.', [['Premium', '79.60 · ₹5,174 per lot'], ['IV percentile', 'n/a (20 sessions)'], ['Straddle', '₹175.80']]],",
     "['q3', 'Is this option liquid, and what does it cost?', 'bid/ask, spread per lot, delta, theta', '25200 CE: bid 79.55 / ask 79.65, spread ₹6.50 per lot (0.13%); 9,84,000 lots traded; 1,36,000 lots open.', [['Delta (model)', '0.45 → ₹292.50/lot per 10 pts'], ['Theta (model, IV 12.1%)', '₹442/lot per day'], ['Cost of 1 lot', '₹5,174 · cap fits 2']]],"),
    ("['q4', 'What do the rules read?', 'rule matches (unvalidated)', 'At 25200 CE a rule condition is met (above its OTT). Readings mixed: agreement 38/100.', [['25200 CE', 'rule match · score 72 (uncalibrated)'], ['25250 CE', 'no rule met']]],",
     "['q4', 'What do the rules read?', 'rule matches (unvalidated)', 'At 25200 CE a rule condition is met (above its OTT). Rule agreement index 38/100: readings mixed.', [['25200 CE', 'rule match · score 72 (uncalibrated)'], ['25250 CE', 'no rule met']]],"),
    ("[['High / low', '25,201 / 25,061'], ['Breadth', '31 up / 18 down'], ['Index VWAP', 'UNAVAILABLE (D-002)']]]];",
     "[['Open / high / low', '25,078 / 25,201 / 25,061'], ['Previous session H/L/C', '25,236 / 25,051 / 25,079.60'], ['Breadth', '31 up / 18 down'], ['Index VWAP', 'UNAVAILABLE (D-002)']]]];"),
    ('<small>Charts open on the desk PC on request, except the index chart in "How is the index moving?". Rule readings are unvalidated.</small>',
     '<small>Numbers answer each question; charts open on the desk PC on request. Rule readings are unvalidated. Δ is vs the previous session (06 Oct).</small>'),
    ('<span class="pill">KITE_LIVE 4 s · Kite-derived</span>', '<span class="pill">KITE_LIVE 4 s · stale after 120 s · Kite-derived</span>'),
]
for a, b in pairs:
    assert a in s, a[:80]
    s = s.replace(a, b)
open(p, 'w', encoding='utf-8').write(s)
print('mi phone ok')
