import json
p = r'C:\DONOTDELETE\MarketMind\docs\designs\design-system\tokens.json'
t = json.load(open(p, encoding='utf-8'))
t['version'] = '1.1.0'
t['$schema_note'] = ("MarketMind design tokens v1.1 (T-393, revised after review 8 Oct 2026). Dark is the default theme; light is complete. "
                     "Every text pair meets WCAG 4.5:1 and every UI state cue (selected, pressed, disabled, input border) 3:1 in both themes. "
                     "Semantic colours are separated by HUE and always carry a word, sign or shape; several pairs have similar lightness "
                     "(e.g. critical/down/action in dark), so colour never carries meaning alone.")
d, l = t['color']['dark'], t['color']['light']
d.update({'lineStrong': '#6e7887', 'decide': '#c9b3ff', 'decideBg': '#241a3a', 'decideLine': '#8a74c9', 'selected': '#e7eaef', 'disabled': '#8f99a8',
          'series': None})
l.update({'lineStrong': '#7d8795', 'down': '#944308', 'decide': '#5b34a3', 'decideBg': '#ece6fa', 'decideLine': '#8a74c9', 'focus': '#161b22', 'selected': '#161b22', 'disabled': '#5f6977'})
del d['series']
t['color']['chart'] = {'dark': {'candleUp': '#79b8ff', 'candleDown': '#f0883e', 'ema1': '#e7eaef', 'ema2': '#b5bdc9', 'entry': '#e7eaef', 'stop': '#ff8a80', 'target': '#7fd8b4', 'grid': '#2b3340', 'volume': '#6e7887', 'frozenZone': 'repeating stripes of #f2b544 at 12% alpha'},
                       'light': {'candleUp': '#1f5f99', 'candleDown': '#944308', 'ema1': '#161b22', 'ema2': '#4a5462', 'entry': '#161b22', 'stop': '#b3261e', 'target': '#1d6b4f', 'grid': '#d5dae1', 'volume': '#7d8795', 'frozenZone': 'repeating stripes of #8a5a00 at 12% alpha'},
                       'rule': 'Series never reuse decide/action/stale colours; entry/stop/target lines differ by dash style as well as colour; volume bars at least 3:1 on the plot.'}
for k in ('comfort', 'compact'):
    t['type'][k]['caption']['size'] = 11
t['type']['comfort']['body'] = {'size': 15, 'line': 21, 'weight': 400}
t['density']['comfort'].update({'control': 36})
t['targets'] = {'absoluteMin': 24, 'desktopControl': 32, 'coarsePointer': 44, 'rule': 'WCAG 2.2 2.5.8: nothing interactive below 24x24 px; desktop controls 32 px; (pointer:coarse) and phones 44 px.'}
t['stateCues'] = {'selected': '2 px inset ring in color.selected + aria-current', 'pressed': 'check glyph + aria-pressed (not fill alone)', 'disabled': 'dashed lineStrong border (3:1) + visible reason text (4.5:1) + aria-disabled', 'focus': '2 px outline in color.focus with 2 px offset; never an inset ring on a primary button'}
s = t['status']
s['FROZEN']['rule'] = 'Cash LTP of closing-auction (CAS) stocks and the published index, 15:15-15:35; official close after 15:35; options trade to 15:40.'
s['UNAVAILABLE']['tone'] = 'red outline only when a fail-closed gate depends on the value; neutral outline otherwise'
s.update({
    'ADVISORY': {'word': 'ADVISORY', 'tone': 'neutral outline', 'rule': 'Shown, never blocks (D-006); never red.'},
    'ENFORCED_OVERRIDE': {'word': 'ENFORCED · override with written reason', 'tone': 'ok', 'rule': 'risk.yaml min_override_chars 10.'},
    'ENFORCED_NEVER': {'word': 'ENFORCED · never overridable', 'tone': 'critical outline', 'rule': 'risk.yaml non_overridable_checks.'},
    'NOT_ENFORCED': {'word': 'NOT ENFORCED', 'tone': 'action', 'rule': 'Not a protection.'},
    'PROVIDER': {'word': '<model> · LOCAL | CLOUD', 'tone': 'ok for LOCAL, action for CLOUD', 'rule': 'Every AI answer; words, never colour alone.'},
    'PHASE': {'words': ['EARLY', 'PRE-OPEN', 'OPENING', 'CONTINUOUS', 'AUCTION', 'CLOSED', 'HOLIDAY', 'UNVERIFIED'], 'rule': 'From session_schedule.yaml and the exchange calendar; never the browser clock alone.'},
    'PAUSED': {'word': 'PAUSED', 'tone': 'action', 'rule': 'Alerts that depend on stale data say they are paused.'},
    'EXPIRED': {'word': 'EXPIRED', 'tone': 'action', 'rule': 'Kite access token expired (06:00 next day); neutral on the development PC.'},
    'REPLAY': {'word': 'REPLAY', 'tone': 'hatched', 'rule': 'Recorded session replay; distinct from TEST.'},
    'ZERO': {'rule': 'Zero or flat values: no sign, muted colour.'},
})
t['tiers']['decide']['shape'] = 'diamond (rotated square outline 2px), violet'
t['tour'] = {'neverAutoStart': '09:00-15:40 on a trading day (pre-open to F&O close)'}
json.dump(t, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
print('tokens 1.1')
