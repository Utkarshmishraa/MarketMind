"""Research lab canvas (T-399). Revision 2 (8 Oct 2026) applies docs/reviews/2026-10/ux-T-399-review.md.

Every DEMO figure on the page is computed here from one generated trade list per run (must-fix 5): costs per trade
from the named costs.yaml block (read from mia/config/costs.yaml at generation time), the session-clustered bootstrap
at backtest.yaml gate_cache settings (90 %, 2000 samples), month walk-forward folds, profit factor, drawdown, the
cost-adjusted break-even rate and trade R. The split, embargo and minimum samples follow validation.yaml and
risk.yaml backtest_gate. Sessions are weekdays of 2026 less the NSE holidays in mia/config/market_calendar.json.
"""
import datetime as dt
import json
import math
import os
import random

import yaml

import ds_build
import gen_states
import gen_teaching
from ds_build import page, write, canvas, STD_BOARDS

HERE = os.path.dirname(os.path.abspath(__file__))
_CANVASES = os.path.dirname(HERE)
ds_build.ROOT = gen_states.ROOT = gen_teaching.ROOT = _CANVASES
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
CFG = os.path.join(REPO, 'mia', 'config')
COSTS = yaml.safe_load(open(os.path.join(CFG, 'costs.yaml'), encoding='utf-8'))
VAL = yaml.safe_load(open(os.path.join(CFG, 'validation.yaml'), encoding='utf-8'))
BT = yaml.safe_load(open(os.path.join(CFG, 'backtest.yaml'), encoding='utf-8'))
RISK = yaml.safe_load(open(os.path.join(CFG, 'risk.yaml'), encoding='utf-8'))
CAL = json.load(open(os.path.join(CFG, 'market_calendar.json'), encoding='utf-8'))
HOLIDAYS = {h if isinstance(h, str) else h.get('date') for h in CAL['holidays']}

GATE = RISK['backtest_gate']
BOOT = BT['gate_cache']['bootstrap']
STRESS = BT['gate_cache']['cost_stress_multiplier']
HOLDOUT_FRACTION = VAL['split']['holdout_fraction']
MIN_DEV = VAL['minimum_sample']['development_trades']
MIN_HOLD = VAL['minimum_sample']['holdout_trades']
HORIZON = VAL['labelling']['horizon_sessions']
EMBARGO = HORIZON  # proposed: as many sessions as a trade can stay open (today's code has none)
NOTIONAL = BT['engine']['equity']['notional_rupees']
NIFTY_LOT = 65  # mia/config/instruments.yaml (verified against the Kite NFO list 2026-10-04)


def sessions(start, end):
    d, out = start, []
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in HOLIDAYS:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


SESS = sessions(dt.date(2026, 1, 1), dt.date(2026, 9, 30))
N_DEV = int(round(len(SESS) * (1 - HOLDOUT_FRACTION)))
DEV, HOLD = SESS[:N_DEV], SESS[N_DEV + EMBARGO:]
EMB = SESS[N_DEV:N_DEV + EMBARGO]
fd = lambda d: d.strftime('%d %b %Y')


def rs(v, sign=True):
    s = f"{abs(v):,.0f}"
    # Indian grouping for >= 1 lakh
    n = int(round(abs(v)))
    if n >= 100000:
        t = str(n)
        head, tail = t[:-3], t[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        s = ','.join([head] + parts) + ',' + tail
    return ('-' if v < 0 else ('+' if sign else '')) + '₹' + s


# ---- costs per trade from the named costs.yaml block -----------------------------------------------------------
def cost_equity(block, q, entry, exitp, stress=1.0):
    b = COSTS[block]
    buy, sell = q * entry, q * exitp
    brk = 0.0
    if b['brokerage']['pct_per_order']:
        brk = sum(min(v * b['brokerage']['pct_per_order'] / 100, b['brokerage']['cap_rupees_per_order']) for v in (buy, sell))
    stt = buy * b['stt_buy_pct'] / 100 + sell * b['stt_sell_pct'] / 100
    txn = (buy + sell) * b['nse_txn_pct'] / 100
    sebi = (buy + sell) * b['sebi_rupees_per_crore'] / 1e7
    stamp = buy * (b.get('stamp_buy_pct') or 0) / 100
    dp = b.get('dp_rupees_per_sell') or 0
    gst = (brk + txn + sebi) * b['gst_pct'] / 100
    slip = (buy + sell) * b['slippage_pct_per_side'] / 100 * stress
    return {'brokerage': brk, 'stt': stt, 'exchange': txn, 'sebi': sebi, 'stamp': stamp, 'dp': dp, 'gst': gst, 'slippage': slip}


def cost_option(q, entry, exitp, stress=1.0):
    buy, sell = q * entry, q * exitp
    brk = COSTS['brokerage']['per_executed_order_rupees'] * COSTS['brokerage']['orders_per_round_trip']
    stt = sell * COSTS['stt']['sell_side_pct_of_premium'] / 100
    txn = (buy + sell) * COSTS['exchange']['nse_txn_pct_of_premium'] / 100
    ipft = (buy + sell) * COSTS['exchange']['ipft_rupees_per_crore'] / 1e7
    sebi = (buy + sell) * COSTS['sebi']['turnover_fee_rupees_per_crore'] / 1e7
    stamp = buy * COSTS['stamp_duty']['buy_side_pct'] / 100
    gst = (brk + txn + sebi + ipft) * COSTS['gst']['pct'] / 100
    per = COSTS['slippage']['fallback_pct_of_premium_per_side'] / 100
    floor = COSTS['slippage']['min_rupees_per_unit_per_side']
    slip = (max(entry * per, floor) + max(exitp * per, floor)) * q * stress
    return {'brokerage': brk, 'stt': stt, 'exchange': txn + ipft, 'sebi': sebi, 'stamp': stamp, 'dp': 0.0, 'gst': gst, 'slippage': slip}


# ---- one trade list per run -------------------------------------------------------------------------------------
def gen_trades(seed, kind, n_dev, n_hold, p_t1, p_stop, t1_r, base, risk_pct, overnight_share=0.6):
    rng = random.Random(seed)
    trades = []

    def place(pool, n, label):
        # one open position at a time: the next entry comes after the previous exit
        idx = rng.randrange(0, 4)
        out = []
        for _ in range(n):
            if idx >= len(pool):
                break
            hold = 1 if (kind == 'equity' and rng.random() < overnight_share) or (kind == 'option' and rng.random() < 0.35) else 0
            hold = min(hold, HORIZON - 1)
            if idx + hold >= len(pool):
                break
            out.append((idx, idx + hold))
            room = len(pool) - (idx + hold + 1) - (n - len(out))
            idx = idx + hold + 1 + (rng.randrange(0, max(1, min(room, 4))) if room > 0 else 0)
        return [(pool[a], pool[b], label) for a, b in out]

    slots = place(DEV, n_dev, 'dev') + place(HOLD, n_hold, 'hold')
    price = base
    for (d_in, d_out, part) in slots:
        price *= math.exp(rng.gauss(0, 0.012 if kind == 'equity' else 0.05))
        entry = round(price, 2 if kind == 'equity' else 1)
        risk = entry * risk_pct
        u = rng.random()
        if u < p_t1:
            out, exitp = 'T1', entry + t1_r * risk
        elif u < p_t1 + p_stop:
            out, exitp = 'STOP', entry - risk * (1 + rng.random() * 0.12)
        else:
            out, exitp = 'NEITHER', entry + risk * rng.uniform(-0.7, 0.9)
        exitp = round(exitp, 2 if kind == 'equity' else 1)
        if kind == 'equity':
            q = int(NOTIONAL // entry)
            block = 'equity_delivery' if d_out > d_in else 'equity_intraday'
            c, cs = cost_equity(block, q, entry, exitp), cost_equity(block, q, entry, exitp, STRESS)
        else:
            q, block = NIFTY_LOT, 'options'
            c, cs = cost_option(q, entry, exitp), cost_option(q, entry, exitp, STRESS)
        gross = q * (exitp - entry)
        net = gross - sum(c.values())
        trades.append({'in': d_in, 'out': d_out, 'part': part, 'q': q, 'entry': entry, 'exit': exitp, 'outcome': out, 'block': block,
                       'gross': gross, 'cost': c, 'net': net, 'net_stress': gross - sum(cs.values()), 'r': net / (q * risk)})
    return trades


def boot_ci(trades, level=BOOT['ci_level'], samples=BOOT['samples'], seed=BOOT['seed']):
    by = {}
    for t in trades:
        by.setdefault(t['in'], []).append(t['net'])
    keys = sorted(by)
    rng = random.Random(seed)
    means = []
    for _ in range(samples):
        pick = [by[keys[rng.randrange(len(keys))]] for _ in keys]
        flat = [x for g in pick for x in g]
        means.append(sum(flat) / len(flat))
    means.sort()
    a = (1 - level) / 2
    return means[int(a * samples)], means[int((1 - a) * samples) - 1]


def stats(trades):
    n = len(trades)
    if not n:
        return None
    net = [t['net'] for t in trades]
    wins, losses = [x for x in net if x > 0], [x for x in net if x <= 0]
    exp = sum(net) / n
    lo, hi = boot_ci(trades) if n >= BOOT['min_trades'] else (None, None)
    aw = sum(wins) / len(wins) if wins else 0
    al = -sum(losses) / len(losses) if losses else 0
    eq, peak, dd, streak, best = 0, 0, 0, 0, 0
    curve = []
    for x in net:
        eq += x
        curve.append(eq)
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
        streak = streak + 1 if x <= 0 else 0
        best = max(best, streak)
    months = {}
    for t in trades:
        months.setdefault(t['in'].strftime('%b %Y'), []).append(t['net'])
    mpos = sum(1 for v in months.values() if sum(v) > 0)
    t1 = [t for t in trades if t['outcome'] == 'T1']
    st = [t for t in trades if t['outcome'] == 'STOP']
    w1 = sum(t['net'] for t in t1) / len(t1) if t1 else 0
    l1 = -sum(t['net'] for t in st) / len(st) if st else 0
    blocks = {}
    for t in trades:
        blocks[t['block']] = blocks.get(t['block'], 0) + 1
    avgc = {k: sum(t['cost'][k] for t in trades) / n for k in trades[0]['cost']}
    sd = math.sqrt(sum((x - exp) ** 2 for x in net) / (n - 1)) if n > 1 else 0
    return {'n': n, 'sessions': len({t['in'] for t in trades}), 'exp': exp, 'lo': lo, 'hi': hi, 'sd': sd, 'stress': sum(t['net_stress'] for t in trades) / n,
            'pf': (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else None, 'dd': dd, 'streak': best,
            'win': len(wins) / n, 'be': al / (aw + al) if aw + al else None, 'aw': aw, 'al': al, 'r': sum(t['r'] for t in trades) / n,
            't1rate': len(t1) / n, 't1be': l1 / (w1 + l1) if w1 + l1 else None, 'wf': (mpos, len(months)), 'curve': curve, 'blocks': blocks, 'avgc': avgc,
            'gross': sum(t['gross'] for t in trades) / n}


def verdict(s):
    if s is None or s['n'] < MIN_DEV:
        return 'SAMPLE TOO SMALL', 'tag t-mute'
    if s['exp'] <= 0 or s['lo'] is None or s['lo'] <= 0:
        return 'NO EDGE SHOWN', 'tag t-act'
    return 'POSITIVE, UNVALIDATED', 'tag t-dec'


RUN_DEF = [
    # id, symbol, family, layer, kind, unit, n_dev, n_hold, p_t1, p_stop, t1_r, base, risk_pct, seed, holdout state
    ('R-118', 'RELIANCE', 'BREAKOUT · long', 'EQUITY|15minute', 'equity', 'per trade at ₹1,00,000 notional', 38, 11, 0.36, 0.48, 1.5, 1400.0, 0.012, 118, 'SEALED'),
    ('R-117', 'NIFTY', 'INTRADAY_BREAKOUT · long call', 'MODELLED|5minute', 'option', 'per lot (65, CURRENT_CATALOGUE)', 63, 18, 0.42, 0.45, 1.5, 120.0, 0.25, 117, 'SEALED'),
    ('R-115', 'NIFTY', 'STAGED_BREAKOUT · long call', 'MODELLED|5minute', 'option', 'per lot (65, CURRENT_CATALOGUE)', 44, 13, 0.52, 0.36, 2.0, 110.0, 0.25, 115, 'SEALED'),
    ('R-116', 'HDFCBANK', 'STAGED_BREAKDOWN · long put', 'MODELLED|5minute', 'option', 'per lot (CURRENT_CATALOGUE)', 9, 2, 0.4, 0.45, 1.5, 40.0, 0.25, 116, 'SEALED'),
]
RUNS, ORDER = {}, []
for (rid, sym, fam, layer, kind, unit, nd, nh, pt, ps, tr, base, rp, seed, hold) in RUN_DEF:
    tl = gen_trades(seed, kind, nd, nh, pt, ps, tr, base, rp)
    dev = [t for t in tl if t['part'] == 'dev']
    s = stats(dev)
    v, vc = verdict(s)
    ORDER.append(rid)
    curve = s['curve']
    mn, mx = min([0] + curve), max([0] + curve)
    pts = ' '.join(f"{8 + i * 624 / max(1, len(curve) - 1):.1f},{12 + (mx - y) / ((mx - mn) or 1) * 196:.1f}" for i, y in enumerate(curve))
    zero_y = 12 + (mx - 0) / ((mx - mn) or 1) * 196
    small = s['n'] < MIN_DEV
    first_in, last_in = dev[0]['in'], dev[-1]['in']
    blocks = ' · '.join(f"{k} ({v2} trade{'s' if v2 != 1 else ''})" for k, v2 in sorted(s['blocks'].items()))
    if kind == 'equity':
        b = COSTS['equity_delivery']
        bi = COSTS['equity_intraday']
        rates = [['Block used', blocks + ' · overnight holds are delivery, same-day exits intraday'],
                 ['Brokerage', f"delivery {b['brokerage']['pct_per_order']}% · intraday {bi['brokerage']['pct_per_order']}% capped ₹{bi['brokerage']['cap_rupees_per_order']} per order"],
                 ['STT', f"delivery {b['stt_buy_pct']}% buy + {b['stt_sell_pct']}% sell · intraday {bi['stt_sell_pct']}% sell"],
                 ['Exchange (NSE)', f"{b['nse_txn_pct']}% both sides"], ['SEBI', f"₹{b['sebi_rupees_per_crore']} per crore both sides"],
                 ['Stamp duty', f"delivery {b['stamp_buy_pct']}% buy · intraday {bi['stamp_buy_pct']}% buy"], ['DP charge', f"₹{b['dp_rupees_per_sell']} per delivery sell"],
                 ['GST', f"{b['gst_pct']}% on brokerage + exchange + SEBI"], ['Slippage', f"{b['slippage_pct_per_side']}% per side (UNCALIBRATED)"],
                 ['Rates status', 'equity blocks are flagged "verify" in costs.yaml (recalled 5 Oct 2026, not re-fetched)']]
    else:
        rates = [['Block used', 'options (NSE_FO_OPTIONS, long premium) · ' + str(s['n']) + ' trades'], ['Brokerage', f"₹{COSTS['brokerage']['per_executed_order_rupees']} per executed order x {COSTS['brokerage']['orders_per_round_trip']}"],
                 ['STT', f"{COSTS['stt']['sell_side_pct_of_premium']}% of premium, sell side · exercise STT {COSTS['stt']['exercised_pct_of_intrinsic']}% of intrinsic not applied: exits {2} sessions before expiry (ideas.yaml exit_days_before_expiry)"],
                 ['Exchange (NSE)', f"{COSTS['exchange']['nse_txn_pct_of_premium']}% of premium both sides + IPFT ₹{COSTS['exchange']['ipft_rupees_per_crore']} per crore"], ['SEBI', f"₹{COSTS['sebi']['turnover_fee_rupees_per_crore']} per crore both sides"],
                 ['Stamp duty', f"{COSTS['stamp_duty']['buy_side_pct']}% buy side"], ['GST', f"{COSTS['gst']['pct']}% on brokerage + exchange + SEBI + IPFT"],
                 ['Slippage', f"{COSTS['slippage']['fallback_pct_of_premium_per_side']}% of premium per side, at least ₹{COSTS['slippage']['min_rupees_per_unit_per_side']} per unit (UNCALIBRATED; modelled premiums have no quote)"]]
    avgc = s['avgc']
    cost_line = ' · '.join(f"{k} {rs(v2, False)}" for k, v2 in avgc.items() if v2 >= 0.5)
    hold_trades = [t for t in tl if t['part'] == 'hold']
    RUNS[rid] = {
        'engine': 'replay', 'list': f"{sym} · {fam.split(' · ')[0]}", 'n': str(s['n']), 'e': '—' if small else rs(s['exp']), 'v': v, 'vc': vc,
        'window': f"{fd(SESS[0])} - {fd(SESS[-1])}", 'saved': '07 Oct 2026 20:41', 'sym': sym,
        'title': f"{sym} · {fam} · {layer} · replay lab", 'verdict': v,
        'note': ('n ' + str(s['n']) + f' is below the {MIN_DEV}-trade development minimum; no figure is shown as a result.') if small else
                ('The after-cost expectancy is ' + ('negative' if s['exp'] <= 0 else 'positive') + (' and its interval spans zero' if s['lo'] <= 0 <= s['hi'] else '') + ': nothing here supports taking this setup.' if v == 'NO EDGE SHOWN' else
                 'Development interval above zero. Not validated: walk-forward and the sealed holdout decide, once.'),
        'sample': [['Development trades', f"{s['n']} (minimum {MIN_DEV})"], ['Sessions with a trade', f"{s['sessions']} (one open position at a time)"],
                   ['First / last entry', f"{fd(first_in)} / {fd(last_in)}"], ['Layer', layer + (' · Black-Scholes premiums, IV proxy UNCALIBRATED' if 'MODELLED' in layer else ' · cash P&L, no option model')],
                   ['Data', 'Kite candle cache (5-minute archive; the cache freezes around 4 Nov 2026, T-225)'], ['Unit', unit]],
        'oos': [['Development', f"{len(DEV)} sessions · {fd(DEV[0])} - {fd(DEV[-1])}", f"n {s['n']} · {'—' if small else rs(s['exp']) + ' ' + ('per trade' if kind == 'equity' else 'per lot')}"],
                ['Walk-forward', f"month folds over development (backtest.yaml fold_unit)", f"{s['wf'][0]} of {s['wf'][1]} months positive · needs {int(GATE['min_walk_forward_positive_share'] * 100)}%"],
                ['Holdout', f"{len(HOLD)} sessions · {fd(HOLD[0])} - {fd(HOLD[-1])}", f"SEALED · used once, at certification (ledger {VAL['backtest_gate']['certification_ledger']}) · {len(hold_trades)} trades waiting (minimum {MIN_HOLD})"]],
        'embargo': f"Embargo {EMBARGO} sessions ({fd(EMB[0])}, {fd(EMB[-1])}) between development and holdout, so a trade entered on the last development session (horizon {HORIZON} sessions) cannot resolve inside the holdout. Today's code has no embargo: ticket proposed.",
        'net': [] if small else [['Net expectancy ' + ('per trade' if kind == 'equity' else 'per lot'), rs(s['exp']), 'down' if s['exp'] < 0 else 'up'],
                                 [f"Interval ({int(BOOT['ci_level'] * 100)}%, session-clustered bootstrap, {BOOT['samples']} samples)", f"{rs(s['lo'])} to {rs(s['hi'])}", ''],
                                 ['In trade R (net)', f"{s['r']:+.2f} R", 'down' if s['r'] < 0 else 'up'],
                                 [f"Stressed (slippage x {STRESS:g})", rs(s['stress']), 'down' if s['stress'] < 0 else 'up'],
                                 ['Gross before costs', rs(s['gross']), ''], ['Average costs per trade', cost_line, '']],
        'rates': rates,
        'shape': [['Profit factor', '—'], ['Max drawdown', '—'], ['Win rate', '—']] if small else
                 [['Profit factor', f"{s['pf']:.2f}"], ['Max drawdown', rs(s['dd']) + (' per trade unit' if kind == 'equity' else ' per lot')],
                  ['Win rate after costs', f"{s['win'] * 100:.0f}% · break-even at these average win / loss: {s['be'] * 100:.0f}%"],
                  ['Average win / loss (net)', f"{rs(s['aw'])} / {rs(-s['al'])}"], ['Longest losing streak', str(s['streak'])]],
        'curve': pts, 'zero': f"{zero_y:.1f}", 'small': small, 'daily': False,
        'stats_debug': {k: (round(v2, 2) if isinstance(v2, float) else v2) for k, v2 in s.items() if k not in ('curve', 'avgc', 'blocks')},
    }

# The daily engine (POST /api/backtest/run today): long-only daily replay of the technicals signal, gross, no costs.
rng = random.Random(119)
daily = [rng.gauss(0.18, 2.1) for _ in range(46)]
dmean = sum(daily) / len(daily)
dwin = sum(1 for x in daily if x > 0) / len(daily)
ORDER.insert(0, 'R-119')
RUNS['R-119'] = {
    'engine': 'daily', 'list': 'RELIANCE · technicals signal (daily)', 'n': str(len(daily)), 'e': f"{dmean:+.2f}% gross", 'v': 'NO EDGE CLAIM POSSIBLE', 'vc': 'tag t-mute',
    'window': f"{fd(SESS[0])} - {fd(SESS[-1])}", 'saved': '08 Oct 2026 09:02', 'sym': 'RELIANCE',
    'title': 'RELIANCE · technicals signal · daily engine', 'verdict': 'NO EDGE CLAIM POSSIBLE',
    'note': ' This engine replays the daily technicals signal long only, in % per trade, with no costs, no lots, no split and no interval. It can describe, not show an edge.',
    'sample': [['Trades', str(len(daily))], ['Candles', 'daily · long only · horizon_days 1'], ['Window', f"{fd(SESS[0])} - {fd(SESS[-1])} (no development / holdout split)"],
               ['Data', 'Kite candle cache, else yfinance with auto_adjust (split and dividend adjusted prices)']],
    'oos': [], 'embargo': '', 'net': [['Average gross return per trade', f"{dmean:+.2f}% (no costs)", ''], ['Win rate (gross)', f"{dwin * 100:.0f}% · no break-even: costs are not modelled", '']],
    'rates': [['Costs', 'not modelled by this engine: no net figure is shown']],
    'shape': [['Sharpe, calibration', 'in the full JSON; not headlines (gross, daily, not per trade)']], 'curve': '', 'zero': '0', 'small': False, 'daily': True}

# ---- Gate evidence cells, from the same generator ---------------------------------------------------------------
CELL_DEF = [
    ('STAGED_BREAKOUT · long call', 'OPTION', 'MODELLED|5minute', 'trend up · vol low · aligned', 'own', 'CURRENT_CATALOGUE', 41, 0.40, 0.46, 1.5, 110.0, 201, 6),
    ('INTRADAY_BREAKOUT · long call', 'OPTION', 'MODELLED|5minute', 'range · vol low · not aligned', 'shrunk (own 63 + peer)', 'CURRENT_CATALOGUE', 63, 0.43, 0.45, 1.5, 120.0, 202, 12),
    ('STAGED_BREAKDOWN · long put', 'OPTION (stock)', 'MODELLED|5minute', 'trend down · vol high · aligned', 'peer (sector, 5+ symbols)', 'CURRENT_CATALOGUE', 9, 0.4, 0.45, 1.5, 40.0, 203, 0),
    ('BREAKOUT · long', 'EQUITY', 'EQUITY|15minute', 'trend up · vol low · aligned', 'own', 'n/a (cash)', 52, 0.40, 0.44, 1.5, 1400.0, 204, None),
]
CELLS = []
for (fam, kind_l, layer, regime, src, lot, n, pt, ps, tr, base, seed, real_n) in CELL_DEF:
    kind = 'equity' if kind_l == 'EQUITY' else 'option'
    tl = [t for t in gen_trades(seed, kind, n, 0, pt, ps, tr, base, 0.012 if kind == 'equity' else 0.25) if t['part'] == 'dev']
    s = stats(tl)
    small = s['n'] < GATE['min_trades']
    checks = []
    add = lambda name, ok, val: checks.append({'k': name, 'v': val, 'c': 'tag t-ok' if ok is True else ('tag t-act' if ok is False else 'tag t-mute'), 'w': 'PASS' if ok is True else ('FAIL' if ok is False else ok)})
    add(f"n >= {GATE['min_trades']}", not small, str(s['n']))
    add('T1 rate >= break-even', None if small else s['t1rate'] >= (s['t1be'] or 1), '—' if small else f"{s['t1rate'] * 100:.0f}% vs {s['t1be'] * 100:.0f}%")
    add('expectancy >= ₹0', None if small else s['exp'] >= 0, '—' if small else rs(s['exp']))
    add('interval low >= ₹0', None if small else (s['lo'] or -1) >= 0, '—' if small else f"{rs(s['lo'])} to {rs(s['hi'])}")
    add(f"stressed (slippage x {STRESS:g}) >= ₹0", None if small else s['stress'] >= 0, '—' if small else rs(s['stress']))
    add(f"drawdown <= {GATE['max_drawdown_daily_budgets']} daily budgets", 'UNAVAILABLE', ('—' if small else rs(s['dd'])) + ' · daily budget unknown -> THRESHOLD_MISSING')
    add(f"walk-forward >= {int(GATE['min_walk_forward_positive_share'] * 100)}% months", None if small else s['wf'][0] / s['wf'][1] >= GATE['min_walk_forward_positive_share'], f"{s['wf'][0]} of {s['wf'][1]}")
    add(f"stats age <= {GATE['max_stats_age_sessions']} session", True, 'as of 07 Oct 2026 (0)')
    if real_n is not None:
        add(f"REAL_OPTION veto (>= {GATE['real_option_veto_min_trades']} real trades negative)", True if real_n < GATE['real_option_veto_min_trades'] else False,
            f"{real_n} real-option trades" + (' · below the veto minimum' if real_n < GATE['real_option_veto_min_trades'] else ' · expectancy negative -> veto'))
    add('holdout certification', 'NONE', 'not certified (ledger empty for this cell)')
    reason = f"n < {GATE['min_trades']}" if small else next(('fails ' + c['k'] for c in checks if c['w'] == 'FAIL'), 'THRESHOLD_MISSING (drawdown)')
    CELLS.append({'fam': fam + ' · ' + kind_l, 'regime': regime, 'n': str(s['n']), 't1': '—' if small else f"{s['t1rate'] * 100:.0f}% vs {s['t1be'] * 100:.0f}%",
                  'exp': '—' if small else f"{rs(s['exp'])} ({rs(s['lo'])} to {rs(s['hi'])})", 'v': 'HOLD · ' + reason,
                  'chips': [layer.split('|')[0] + (' (Black-Scholes, IV proxy UNCALIBRATED)' if 'MODELLED' in layer else ''), 'lot ' + lot, 'source ' + src, 'survivor universe (today\'s catalogue)', 'as of 07 Oct 2026', 'config_version DEMO-7c1e'],
                  'checks': checks})

# ---- page -------------------------------------------------------------------------------------------------------
F = 'research-lab'
canvas(F, 'Research Lab Redesign', STD_BOARDS(1250))
CSS = '''
.form{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px}
.form label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--mu)}
.form input,.form select{background:var(--s2);border:1px solid var(--line2);color:var(--tx);border-radius:6px;padding:6px 8px;min-height:32px}
.verdict{border:1px solid var(--actL);background:var(--actBg);color:var(--act);border-radius:8px;padding:10px 12px;font-size:13.5px}
.verdict.v-mute{border-color:var(--line2);background:var(--s2);color:var(--mu)}
.verdict.v-dec{border-color:var(--decL);background:var(--decBg);color:var(--dec)}
.verdict b{display:block;font-size:14.5px}
.oos{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.oos>div{background:var(--s2);border:1px solid var(--line);border-radius:8px;padding:8px 10px;min-width:0}
.oos b{display:block;font-size:12px;letter-spacing:.05em;text-transform:uppercase;color:var(--dim)}
.oos span{display:block;font-size:12px;color:var(--mu)}
.oos strong{display:block;font-family:"IBM Plex Mono",monospace;font-size:12.5px;font-weight:500;margin-top:4px;overflow-wrap:anywhere}
.chk{display:flex;flex-wrap:wrap;gap:4px 6px}
.chk span{font-size:11.5px}
.cellchips{display:flex;flex-wrap:wrap;gap:4px;margin-top:4px}
.cellchips span{font-size:11px;border:1px solid var(--line2);border-radius:4px;padding:0 5px;color:var(--mu)}
.trial{margin-top:8px;font-size:12.5px;color:var(--mu);border-left:3px solid var(--actL);padding:4px 8px}
@media (max-width:900px){.oos{grid-template-columns:minmax(0,1fr)}}
'''
body = '''<div class="page">
  <header class="strip"><span class="pill">Backtests on recorded history · nothing here approves a trade</span><div class="spacer"></div>
    <div class="seg" role="group" aria-label="View"><sc-for list="{{views}}" as="v" hint-placeholder-count="3"><button type="button" aria-pressed="{{v.p}}" onClick="{{v.pick}}">{{v.l}}</button></sc-for></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <sc-if value="{{isRun}}" hint-placeholder-val="{{true}}">
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(0,5fr) minmax(0,7fr)">
    <div class="stack">
      <section class="card"><h3>Run a backtest <span class="from">daily engine · POST /api/backtest/run</span></h3>
        <p class="note" style="margin-top:0">This engine replays the daily technicals signal, long only, in gross % per trade: no costs, no lots, no split. Intraday families and after-cost results come from the replay lab (nightly, read-only below).</p>
        <div class="form"><label>Symbol<input value="RELIANCE"></input></label><label>Strategy<select><option>Technicals signal (daily, long only)</option></select></label><label>From<input type="date" value="2026-01-01"></input></label><label>To<input type="date" value="2026-09-30"></input></label></div>
        <details style="margin-top:8px"><summary class="note">Advanced: configuration JSON (horizon_days, signal_params)</summary><pre class="note">{ "horizon_days": 1 }</pre></details>
        <div class="chips" style="margin-top:8px"><button type="button" class="btn btn-pri" onClick="{{run}}">Run daily backtest</button><a class="btn" href="#aiad">Evidence for RELIANCE in AIAD</a><span class="note">Runs while you wait (up to 45 s, then "timed out"). A run never approves a trade.</span></div></section>
      <section class="card"><h3>Saved runs <span class="from">newest first · runs and replay-lab results</span><span class="grow"></span><button type="button" class="btn" onClick="{{refresh}}">Refresh</button></h3>
        <div class="wrapx"><table class="tbl"><thead><tr><th>Run</th><th>Engine</th><th>Symbol · strategy</th><th>Window · saved</th><th class="n">n</th><th class="n">Net</th><th>Verdict</th></tr></thead><tbody><sc-for list="{{runs}}" as="r" hint-placeholder-count="5"><tr class="{{r.cls}}"><td><button type="button" class="term" style="border:0" onClick="{{r.open}}">{{r.id}}</button></td><td>{{r.engine}}</td><td>{{r.s}}</td><td>{{r.w}}</td><td class="n">{{r.n}}</td><td class="n">{{r.e}}</td><td><span class="{{r.vc}}">{{r.v}}</span></td></tr></sc-for></tbody></table></div>
        <p class="trial">{{trial}}</p></section>
    </div>
    <section class="card" aria-label="Result"><h3>Result · {{res.title}}</h3>
      <div class="{{res.vcls}}"><b>{{res.verdict}}</b>{{res.note}}</div>
      <h3 style="margin-top:12px">1 · Sample</h3><dl class="kv"><sc-for list="{{res.sample}}" as="x" hint-placeholder-count="5"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl>
      <sc-if value="{{res.hasOos}}" hint-placeholder-val="{{true}}"><h3 style="margin-top:12px">Development, walk-forward, holdout <span class="from">validation.yaml split · holdout {{holdPct}}</span></h3>
        <div class="oos"><sc-for list="{{res.oos}}" as="o" hint-placeholder-count="3"><div><b>{{o.k}}</b><span>{{o.d}}</span><strong>{{o.v}}</strong></div></sc-for></div><p class="note">{{res.embargo}}</p></sc-if>
      <h3 style="margin-top:12px">2 · {{res.netTitle}}</h3><dl class="kv"><sc-for list="{{res.net}}" as="x" hint-placeholder-count="5"><div><dt>{{x.k}}</dt><dd class="{{x.c}}">{{x.v}}</dd></div></sc-for></dl>
      <sc-if value="{{res.small}}" hint-placeholder-val="{{false}}"><p class="note">Not shown: sample too small (n below {{minDev}}).</p></sc-if>
      <details style="margin-top:6px" open=""><summary class="note">Costs: the block and every rate (mia/config/costs.yaml as of {{costsAsOf}})</summary><dl class="kv" style="grid-template-columns:1fr;margin-top:6px"><sc-for list="{{res.rates}}" as="x" hint-placeholder-count="8"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl></details>
      <h3 style="margin-top:12px">3 · Shape</h3><dl class="kv"><sc-for list="{{res.shape}}" as="x" hint-placeholder-count="5"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl>
      <sc-if value="{{learn}}" hint-placeholder-val="{{false}}"><p class="learnline">Read the sample first, then the after-cost expectancy and its interval, then development against walk-forward and the sealed holdout. A win rate means little alone: compare it with the break-even rate after costs.</p></sc-if>
      <sc-if value="{{res.hasCurve}}" hint-placeholder-val="{{true}}"><div class="ondemand" style="margin-top:10px"><span>Equity curve (development, after costs) and the trade list, on request.</span><button type="button" class="btn" onClick="{{openChart}}">Open equity chart</button></div></sc-if>
      <details style="margin-top:8px"><summary class="note">Full result and run settings (JSON)</summary><pre class="note">{ ... }</pre></details></section>
  </div>
  </sc-if>
  <sc-if value="{{isGate}}" hint-placeholder-val="{{false}}">
    <section class="card" style="margin-top:10px"><h3>Backtest gate evidence <span class="from">read-only · risk.yaml backtest_gate (mode shadow) · cache from the nightly backtest_run · grouped by family x regime, 50 per page</span></h3>
      <div class="wrapx"><table class="tbl"><thead><tr><th>Family · kind · evidence</th><th>Regime (trend · vol · alignment)</th><th class="n">n (dev)</th><th class="n">T1 rate vs break-even</th><th class="n">Expectancy per lot or trade ({{ciPct}} interval)</th><th>Every gate check</th><th>Verdict</th></tr></thead>
        <tbody><sc-for list="{{cells}}" as="c" hint-placeholder-count="4"><tr><td>{{c.fam}}<div class="cellchips"><sc-for list="{{c.chips}}" as="h" hint-placeholder-count="5"><span>{{h.t}}</span></sc-for></div></td><td>{{c.regime}}</td><td class="n">{{c.n}}</td><td class="n">{{c.t1}}</td><td class="n">{{c.exp}}</td>
          <td><div class="chk"><sc-for list="{{c.checks}}" as="k" hint-placeholder-count="9"><span><span class="{{k.c}}">{{k.w}}</span> {{k.k}}: {{k.v}}</span></sc-for></div></td><td><span class="tag t-act">{{c.v}}</span></td></tr></sc-for></tbody></table></div>
      <p class="note">Shadow mode: verdicts are shown on cards and hold nothing. MODELLED premiums are Black-Scholes with an UNCALIBRATED realised-volatility IV proxy; rupee figures use today's lot size (lot_size_basis CURRENT_CATALOGUE). The universe is today's catalogue, so delisted symbols are missing (survivorship). Cells tested together get a false-discovery check (Benjamini-Hochberg, q {{fdr}}). Every threshold is UNCALIBRATED (risk.yaml); changes go through T-187 and you.</p></section>
  </sc-if>
  <sc-if value="{{isKb}}" hint-placeholder-val="{{false}}">
    <section class="card" style="margin-top:10px"><h3>Knowledge (managed by AIAD)</h3><p class="note" style="color:var(--mu);font-size:13px">MarketMind publishes session bundles, outcomes and notes to AIAD for search. Evidence search and AI questions live in AIAD (this PC only).</p>
      <div class="chips"><button type="button" class="btn" onClick="{{publish}}">Publish MIA data to AIAD now</button><a class="btn" href="#aiad">Open AIAD Knowledge</a></div><p class="note">{{pubText}}</p></section>
  </sc-if>
  <sc-if value="{{chart}}" hint-placeholder-val="{{false}}"><div class="drawer" role="dialog" aria-modal="false" aria-label="Equity chart"><h3 style="margin:0">Equity after costs, development · {{res.title}}</h3><svg viewBox="0 0 640 220" role="img" aria-label="{{chartAria}}"><rect x="0" y="0" width="640" height="220" rx="4" style="fill:var(--plot)"></rect><line x1="8" x2="632" y1="{{res.zero}}" y2="{{res.zero}}" style="stroke:var(--line2)" stroke-dasharray="3 3"></line><polyline points="{{res.curve}}" fill="none" style="stroke:var(--info)" stroke-width="1.6"></polyline></svg><p class="note">Cumulative net per trade, in trade order; dashed line = zero. Same trade list as every number on the result.</p><div class="drawer-foot"><span>Reference only. Esc closes.</span><button type="button" class="btn" onClick="{{closeChart}}">Close</button></div></div></sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-399 (revision 2): every figure is computed from one generated trade list per run</span><span>No result here is an approval or a recommendation.</span></div>
</div>'''
script = ('''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { view: 'run', sel: 'R-118', learn: false, chart: false, pub: '' }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var RUNS = __RUNS__, ORDER = __ORDER__, CELLS = __CELLS__;
    var r = RUNS[st.sel];
    var kv = function (a) { return a.map(function (x) { return { k: x[0], v: x[1], c: x[2] || '' }; }); };
    var symRuns = ORDER.filter(function (k) { return RUNS[k].sym === r.sym; }).length;
    return {
      views: [['run', 'Backtests'], ['gate', 'Gate evidence'], ['kb', 'Knowledge']].map(function (v) { return { l: v[1], p: st.view === v[0] ? 'true' : 'false', pick: function () { put({ view: v[0] }); } }; }),
      isRun: st.view === 'run', isGate: st.view === 'gate', isKb: st.view === 'kb',
      learn: st.learn, learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      run: function () { put({ sel: 'R-119' }); }, refresh: function () { put({}); },
      runs: ORDER.map(function (k) { var x = RUNS[k]; return { id: k, engine: x.engine === 'daily' ? 'daily engine' : 'replay lab', s: x.list, w: x.window + ' · ' + x.saved, n: x.n, e: x.e, v: x.v, vc: x.vc, cls: st.sel === k ? 'sel' : '', open: function () { put({ sel: k }); } }; }),
      trial: symRuns + ' saved run' + (symRuns === 1 ? '' : 's') + ' on ' + r.sym + ' (DEMO). The best of many runs looks good by chance: judge a setup by its walk-forward and its one holdout check, not by picking the best run.',
      res: { title: r.title, verdict: r.verdict, note: ' ' + r.note, vcls: 'verdict' + (r.vc.indexOf('t-mute') >= 0 ? ' v-mute' : r.vc.indexOf('t-dec') >= 0 ? ' v-dec' : ''),
        sample: kv(r.sample), hasOos: r.oos.length > 0, oos: r.oos.map(function (o) { return { k: o[0], d: o[1], v: o[2] }; }), embargo: r.embargo,
        netTitle: r.daily ? 'Gross only (this engine has no costs)' : 'After costs (the headline)', net: kv(r.net), small: r.small, rates: kv(r.rates), shape: kv(r.shape),
        hasCurve: !!r.curve, curve: r.curve, zero: r.zero },
      holdPct: '__HOLDPCT__', minDev: '__MINDEV__', costsAsOf: '__ASOF__', ciPct: '__CIPCT__', fdr: '__FDR__',
      cells: CELLS.map(function (c) { return { fam: c.fam, regime: c.regime, n: c.n, t1: c.t1, exp: c.exp, v: c.v, chips: c.chips.map(function (t) { return { t: t }; }), checks: c.checks }; }),
      chart: st.chart, openChart: function () { put({ chart: true }); }, closeChart: function () { put({ chart: false }); }, chartAria: 'Equity after costs for ' + r.title + ' (DEMO)',
      publish: function () { put({ pub: 'Publishing… accepted 42 · rejected 0 · AIAD indexes them for search. Status is checked every 2 s while this tab is visible (max 3 min).' }); }, pubText: st.pub || 'Last publish 07 Oct 20:12 · accepted 40 · rejected 0'
    };
  }
}''').replace('__RUNS__', json.dumps({k: {kk: vv for kk, vv in v.items() if kk != 'stats_debug'} for k, v in RUNS.items()}, ensure_ascii=False)).replace('__ORDER__', json.dumps(ORDER)).replace('__CELLS__', json.dumps(CELLS, ensure_ascii=False)) \
    .replace('__HOLDPCT__', f"{int(HOLDOUT_FRACTION * 100)}% sealed").replace('__MINDEV__', str(MIN_DEV)).replace('__ASOF__', COSTS['as_of']).replace('__CIPCT__', f"{int(BOOT['ci_level'] * 100)}%").replace('__FDR__', str(VAL['backtest_gate']['fdr_q']))
write(F, 'Main.dc.html', page('Research lab', body, script, 1440, 1250, CSS))

# ---- Phone: read-only cards that open a read-only detail (review should-fix)
pbody = '''<div class="app"><header class="ptop"><b>Research lab</b><div class="chips" style="margin-top:6px"><span class="pill ro">Read-only</span><span class="pill demo">DEMO</span></div></header><div class="plist">
  <sc-if value="{{list}}" hint-placeholder-val="{{true}}"><sc-for list="{{cards}}" as="c" hint-placeholder-count="5"><button type="button" class="pcard" onClick="{{c.open}}"><b>{{c.t}}</b><div class="note">{{c.s}}</div></button></sc-for><div class="empty">Runs start on the desk PC.</div></sc-if>
  <sc-if value="{{detail}}" hint-placeholder-val="{{false}}"><button type="button" class="btn" onClick="{{back}}">Back to runs</button><div class="card"><h3>{{d.title}}</h3><p class="note" style="color:var(--tx)"><b>{{d.verdict}}</b>{{d.note}}</p><dl class="kv" style="grid-template-columns:1fr"><sc-for list="{{d.rows}}" as="x" hint-placeholder-count="6"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl></div></sc-if>
</div><div class="pfoot">DEMO DATA · read-only</div></div>'''
pscript = ('''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { open: '' }; }
  renderVals() { var self = this, st = this.state, RUNS = __RUNS__, ORDER = __ORDER__, r = RUNS[st.open];
    return { list: !r, detail: !!r, back: function () { self.setState({ open: '' }); },
      cards: ORDER.map(function (k) { var x = RUNS[k]; return { t: k + ' · ' + x.list, s: 'n ' + x.n + ' · ' + (x.e === '—' ? 'no headline' : x.e) + ' · ' + x.v, open: function () { self.setState({ open: k }); } }; }),
      d: r ? { title: r.title, verdict: r.verdict, note: ' ' + r.note, rows: r.net.concat(r.oos.map(function (o) { return [o[0], o[2]]; })).concat(r.shape).map(function (x) { return { k: x[0], v: x[1] }; }) } : { title: '', verdict: '', note: '', rows: [] } }; }
}''').replace('__RUNS__', json.dumps({k: {kk: v[kk] for kk in ('list', 'n', 'e', 'v', 'title', 'verdict', 'note', 'net', 'oos', 'shape')} for k, v in RUNS.items()}, ensure_ascii=False)).replace('__ORDER__', json.dumps(ORDER))
write(F, 'Phone.dc.html', page('Research phone', pbody, pscript, 390, 844))

gen_states.write(F, {'title': 'Research states', 'h1': 'Research lab: result states', 'intro': 'A result is read sample first, costs second, shape third, with development, walk-forward and the sealed holdout apart. Small samples show no headline number. The daily engine says plainly that it cannot show an edge.', 'lanes_title': 'Run and validation lifecycle',
    'lanes': [['Daily run', 'POST /api/backtest/run (synchronous, answers or times out at 45 s)', True, [['RUNNING', 'form locked, "running, up to 45 s"', 'dec'], ['DONE', 'gross % per trade; NO EDGE CLAIM POSSIBLE', 'ok'], ['TIMED OUT', 'after 45 s; nothing saved', 'act'], ['FAILED', 'reason; nothing inferred', 'crit']]],
              ['Verdict', 'from the numbers, never a recommendation', False, [['NO EDGE SHOWN', 'net <= 0 or the interval low <= 0', 'act'], ['SAMPLE TOO SMALL', f'n < {MIN_DEV} (development)', 'end'], ['POSITIVE, UNVALIDATED', 'development interval above zero; walk-forward and holdout decide', 'dec'], ['NO EDGE CLAIM POSSIBLE', 'daily engine: gross, no costs, no split', 'end']]],
              ['Holdout (one-time)', f'last {int(HOLDOUT_FRACTION * 100)}% of sessions, after a {EMBARGO}-session embargo', True, [['SEALED', 'never shown before certification', 'end'], ['CERTIFIED', f'on a date, n >= {MIN_HOLD}, ledger entry', 'ok'], ['FAILED', 'on a date, ledger entry; never re-run on the same config', 'crit']]]],
    'tiles_title': 'States', 'tiles': [['Proxy error', 'UNAVAILABLE', 't-crit', 'backtest proxy HTTP 502', 'red', 'Retry; the saved runs list still loads.', ''], ['No runs yet', 'EMPTY', 't-info', 'Saved runs · 0', 'grey', 'No backtest runs returned yet.', ''],
        ['Costs missing', 'UNKNOWN', 't-act', 'costs not modelled', 'amber', 'No net figure is shown without costs; the block name is shown when it exists.', 'R-087.'],
        ['Daily engine result', 'NO EDGE CLAIM POSSIBLE', 't-mute', 'RELIANCE · daily · gross %', 'grey', 'Gross % per trade, long only, no costs, no lots, no split: it describes, it cannot show an edge.', 'backtest_service.py.'],
        ['Data source', 'ADJUSTED', 't-info', 'yfinance auto_adjust', 'blue', 'When the Kite cache has no candles the daily engine uses yfinance adjusted prices; the result names the source.', 'backtest_service.py _fetch_ohlcv.'],
        ['Kite cache ending', 'CACHE FREEZE', 't-act', 'cache freezes around 4 Nov 2026', 'amber', 'Results after that date say the window ends at the last cached session.', 'T-225.'],
        ['Many gate cells', 'GROUPED', 't-info', 'family x regime · 50 per page', 'blue', 'The gate view opens grouped by family and regime, paginated; cells are never all rendered at once.', ''],
        ['Holdout sealed', 'SEALED', 't-mute', 'Holdout · 45 sessions', 'grey', 'No holdout figure before the one-time certification; the ledger records each use.', 'validation.yaml backtest_gate.'],
        ['Publish running', 'PUBLISHING', 't-info', 'accepted 12 / ...', 'blue', 'Polls every 2 s while visible, stops after 3 min.', ''],
        ['Phone', 'READ-ONLY', 't-info', 'Read-only', 'blue', 'Results open as a read-only detail; runs and publishing start on the PC (server refuses LAN writes).', 'Ticket proposed (LAN POST denial).']]})

# ---- Teaching built for this page (review must-fix 7); 24 px why-button target applied here.
r118 = RUNS['R-118']['stats_debug']
TEACH = {'title': 'Research teaching', 'h1': 'Research lab: teaching the user',
    'intro': 'The lab teaches how to read a backtest honestly: sample, then after-cost expectancy with its interval, then shape; development, walk-forward and the sealed holdout apart. A win rate is always shown beside its break-even.',
    'why': {'chip': 'NO EDGE SHOWN', 'chipCls': 'chip t-act', 'text': f"R-118 nets {rs(r118['exp'])} per trade after costs and its {int(BOOT['ci_level'] * 100)}% interval runs {rs(r118['lo'])} to {rs(r118['hi'])}. The interval is not above zero, so the run does not show an edge (rule: expectancy > 0 and interval low > 0)."},
    'gl0': {'pre': 'Interval', 'term': 'session-clustered bootstrap', 'post': f"· {int(BOOT['ci_level'] * 100)}%", 'plain': 'Resample whole sessions with replacement many times and recompute the expectancy; the middle 90% of results is the interval. Trades on the same day move together, so days are resampled, not trades.', 'source': 'backtest.yaml gate_cache.bootstrap'},
    'review': [['Development trades', f"{r118['n']} (minimum {MIN_DEV})"], ['Net expectancy per trade', rs(r118['exp']), 'bad' if r118['exp'] < 0 else 'ok'], ['Interval', f"{rs(r118['lo'])} to {rs(r118['hi'])}"],
               ['Win rate vs break-even', f"{r118['win'] * 100:.0f}% vs {r118['be'] * 100:.0f}%"], ['Walk-forward', f"{r118['wf'][0]} of {r118['wf'][1]} months positive"], ['Holdout', 'SEALED'], ['Reading', 'facts from the run; no recommendation']],
    'cmp': {'title': 'R-118 · after costs', 'rows': [['Net expectancy', rs(r118['exp'])], ['Interval (90%)', f"{rs(r118['lo'])} to {rs(r118['hi'])}"], [f'Stressed (slippage x {STRESS:g})', rs(r118['stress'])]],
            'learn': 'Expectancy is the average net result per trade after every charge in the named costs block. The interval shows how far that average could move with other days; if it includes zero, the sign itself is uncertain.',
            'look': 'the interval low, then the stressed figure; a positive average with a low end below zero is not an edge.'},
    'glossary': [
        ['Expectancy (net)', 'The average result per trade after all costs, in rupees per trade or per lot.', 'The headline of every replay-lab result; never shown below the minimum sample.', 'risk.yaml backtest_gate min_expectancy_rupees'],
        ['Session-clustered bootstrap', 'Resample whole sessions, recompute the expectancy many times, read the middle share as the interval.', f"{int(BOOT['ci_level'] * 100)}%, {BOOT['samples']} samples; no interval below {BOOT['min_trades']} trades.", 'backtest.yaml gate_cache.bootstrap'],
        ['Profit factor (PF)', 'Sum of winning trades divided by the sum of losing trades, after costs.', 'Under 1 means the losses outweigh the wins.', 'replay lab stats'],
        ['Max drawdown', 'The largest fall of the cumulative result from a previous high.', f"The gate compares it with {GATE['max_drawdown_daily_budgets']} daily loss budgets; without a daily budget the check is UNAVAILABLE and the cell holds.", 'risk.yaml max_drawdown_daily_budgets'],
        ['Break-even rate after costs', 'The win rate at which the average win and loss, after costs, cancel out: loss / (win + loss).', 'Always shown beside the win rate; a win rate alone is never a result.', 'D-008; R-087'],
        ['Development / walk-forward / holdout', 'Development: sessions used to measure. Walk-forward: the result month by month, rules fixed. Holdout: the latest sessions, kept sealed.', f"Holdout = last {int(HOLDOUT_FRACTION * 100)}% of sessions, used once at certification; walk-forward needs {int(GATE['min_walk_forward_positive_share'] * 100)}% of months positive.", 'validation.yaml split; risk.yaml backtest_gate'],
        ['Embargo', 'A gap of sessions between development and holdout, so a trade still open at the boundary cannot leak into the holdout.', f"{EMBARGO} sessions = the labelling horizon. Today's code has none: ticket proposed.", 'validation.yaml labelling.horizon_sessions'],
        ['Modelled vs real premium', 'MODELLED: option premiums priced by Black-Scholes from the underlying, with an IV proxy. REAL_OPTION: recorded option prices.', 'The IV proxy is UNCALIBRATED; the real-option layer can veto a cell.', 'backtest.yaml modelled; risk.yaml real_option_layer'],
        ['Lot basis', 'Which lot size turned points into rupees.', 'CURRENT_CATALOGUE (today\'s lot, modelled history) or CONTRACT (the traded contract).', 'backtest.yaml lot_size_basis'],
        ['Survivorship', 'Testing only on symbols that still exist today, which leaves out the ones that were delisted or dropped.', 'The universe is today\'s catalogue: results lean optimistic.', 'backtest.yaml equity.universe'],
        ['Multiple testing', 'Trying many setups or runs and keeping the best: some look good by chance.', f"Gate cells get a Benjamini-Hochberg false-discovery check (q {VAL['backtest_gate']['fdr_q']}); the page shows how many runs exist per symbol.", 'validation.yaml backtest_gate.fdr_q'],
        ['Trade R', 'A trade\'s net result divided by its own planned risk (entry to stop).', 'Needs a stop at entry; never guessed.', 'T-353'],
        ['Minimum sample', 'The fewest trades before a figure is shown.', f"{MIN_DEV} development trades, {MIN_HOLD} holdout trades; below that, SAMPLE TOO SMALL.", 'validation.yaml minimum_sample'],
    ],
    'tour': [['Run', 'The daily engine runs here (gross, no costs); after-cost results come from the replay lab, read-only.'], ['Sample', f"How many trades and sessions; under {MIN_DEV} shows no headline."], ['After costs', 'Expectancy with its interval and the stressed figure, with the costs block and every rate.'], ['Out of sample', 'Development, walk-forward and the sealed holdout side by side, with the embargo.'], ['Gate evidence', 'Every gate check per cell, with its evidence labels, in shadow mode.']]}
html = (gen_teaching.TEMPLATE.replace('min-height:22px', 'min-height:24px').replace('__TITLE__', TEACH['title']).replace('__H1__', TEACH['h1']).replace('__INTRO__', TEACH['intro'])
        .replace('__DATA__', json.dumps({k: TEACH[k] for k in ('why', 'gl0', 'review', 'cmp', 'glossary', 'tour')}, ensure_ascii=False)))
out = os.path.join(_CANVASES, F, 'project', 'Teaching.dc.html')
open(out, 'w', encoding='utf-8').write(html)
print('wrote', out)

if __name__ == '__main__':
    for k in ORDER:
        if 'stats_debug' in RUNS[k]:
            print(k, RUNS[k]['verdict'], json.dumps(RUNS[k]['stats_debug'], default=str)[:600])
    print('sessions', len(SESS), 'dev', len(DEV), 'embargo', [str(d) for d in EMB], 'holdout', len(HOLD))
    for c in CELLS:
        print(c['fam'], c['n'], c['t1'], c['exp'], c['v'])
