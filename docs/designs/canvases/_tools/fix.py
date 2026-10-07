import re
base = r'C:\DONOTDELETE\MarketMind\mia\athena\app\client'
CR, LF = '\r', '\n'

p = base + r'\components\market-insight\lib\context-config.js'
t = open(p, encoding='utf-8', newline='').read()
start = t.index("export const lf = text =>")
end = t.index(");", start) + 2
t = t[:start] + r"export const lf = text => String(text ?? '').replace(/\r\n?/g, '\n');" + t[end:]
open(p, 'w', encoding='utf-8', newline='').write(t)

p = base + r'\tests\market-insight-v2.test.jsx'
t = open(p, encoding='utf-8', newline='').read()
start = t.index("    const val = key =>")
end = t.index("    const sch = parseSchedule(sched);")
new = (
    r"    const val = key => Number(new RegExp(`^option_quality:[\s\S]*?^ {2}${key}:\s*([\d.]+)`, 'm').exec(risk.replace(/\r/g, ''))[1]);" + LF +
    r"    expect(parseOptionQuality(risk)).toEqual({ max_bid_ask_spread_percent: val('max_bid_ask_spread_percent'), min_option_volume: val('min_option_volume'), min_option_oi: val('min_option_oi') });" + LF +
    r"    const crlf = x => x.replace(/\r?\n/g, '\r\n');" + LF +
    r"    expect(parseOptionQuality(crlf(risk))).toEqual(parseOptionQuality(risk));" + LF +
    r"    expect(parseSchedule(crlf(sched))).toEqual(parseSchedule(sched));" + LF +
    r"    expect(parseMarketContext(crlf('stale_after_seconds: 99\n')).stale_after_seconds).toBe(99);" + LF
)
t = t[:start] + new + t[end:]
assert CR not in t, 'stray CR in test'
open(p, 'w', encoding='utf-8', newline='').write(t)
print('ok')
