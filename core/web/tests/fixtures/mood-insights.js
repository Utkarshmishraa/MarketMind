// SIMULATED GET /api/ideas/mood/insights body (T-3747): stored codes the page must turn into words (event classes,
// part keys, categories) and the not-enough-data paths.
export const NIFTY_MOOD = {symbol: 'NIFTY', kind: 'index', label: 'Bearish', score: -0.6, tone: 'dec', confidence: '4 of 5 parts',
  drivers: ['Option positioning', 'Breadth'], against: ['News flow'], status: 'UNCALIBRATED', information_only: true,
  market_closed: true, as_of_label: 'As of the close, Fri 13 Nov', as_of: '2026-11-13T15:29:00+05:30',
  parts: [
    {key: 'positioning', name: 'Option positioning', reading: -1, status: 'OK', reason: 'calls: short build-up',
      facts: {pcr_oi: 0.82, pcr_volume: 0.91, walls: {call_wall: 25200, put_wall: 24800},
        walls_shift_since_open: {call_wall: -50, put_wall: 0}, walls_shift_since_yesterday: null, max_pain: 25000, atm_iv: 12.4,
        iv_rank: {status: 'NOT_ENOUGH_DATA', sessions: 4, min_sessions: 20}, skew: 1.8, buildup: {ce: 'Short build-up', pe: null}}},
    {key: 'breadth', name: 'Breadth', reading: -1, status: 'OK', reason: '18 up, 32 down of 50', facts: {basis: 'NIFTY 50 constituents'}},
    {key: 'volatility', name: 'Volatility', reading: 0, status: 'OK', reason: 'India VIX 13.1, rising 1.2 % today', facts: {}},
    {key: 'cues', name: 'Overnight cue', reading: null, status: 'UNAVAILABLE', reason: 'the overnight gap (-0.20 %) counts only in the first hour of the session', facts: {}},
    {key: 'news', name: 'News flow', reading: 1, status: 'OK', reason: '3 stories in 24 h: 2 positive, 0 negative',
      facts: {class_effects: {MONETARY_POLICY: {status: 'NOT_ENOUGH_DATA', events: 2, min_events: 20},
        ORDER_WIN: {status: 'OK', events: 25, median_same_day_pct: 0.8, same_day_up: 15, median_next_day_pct: 0.1, next_day_events: 24, next_day_up: 12}}}},
  ],
  record: {point: '10:15', label: {text: 'Not measured yet: 3 of the 40 sessions needed (so far NIFTY closed higher on 1 of 3 after a Bearish read at 10:15).'},
    parts: {positioning: {text: 'Not measured yet: 12 of the 40 sessions needed.'}}},
  chip: 'Market mood: Bearish · 4 of 5 parts'};

export const STOCK_MOOD = {symbol: 'TCS', kind: 'stock', label: 'Not enough data', tone: 'info', confidence: '1 of 6 parts',
  drivers: [], against: [], parts: [{key: 'positioning', name: 'Option positioning', reading: null, status: 'UNAVAILABLE',
    reason: 'option chains are recorded for the indices only (no stock chain is stored)'},
  {key: 'news', name: 'News flow', reading: 1, status: 'OK', reason: '1 stories in 24 h: 1 positive, 0 negative'}],
  market_closed: false, as_of_label: 'Read at 10:19'};

export const INSIGHTS = {indices: [NIFTY_MOOD], status: 'UNCALIBRATED', information_only: true,
  news_flow: {stories: 5, window_hours: 24, by_category: {COMPANY: 3, MACRO: 1, REGULATORY: 1}, by_class: {RESULTS: 2},
    tone: {POSITIVE: 2, NEGATIVE: 1, MIXED: 0, NEUTRAL: 0, UNKNOWN: 2}},
  stocks: [STOCK_MOOD],
  extracted: [{symbol: 'TCS', status: 'OK', items: [{kind: 'ORDER', state: 'ACCEPTED', title: 'SIMULATED order win',
    url: 'https://x.test/order', by: 'AI', facts: {order_value: 120, customer: 'unknown'}}]}]};
