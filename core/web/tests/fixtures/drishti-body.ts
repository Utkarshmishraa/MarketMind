// SIMULATED fixture of ai's Drishti view (GET /api/broker/news/drishti/intelligence): the page test and the screen guard read it.
import type {DrishtiBody} from '../../components/ai/news/drishti-view';

const S = (n: number, mean: number | null, hit: number | null, up = 0.5) => ({n, mean, median: mean, hit_rate: hit, up_share: up});
const V = (state: 'EDGE' | 'NO_EDGE' | 'EARLY' | 'TOO_FEW', word: string, n: number, sessions: number) => ({state, word, n, sessions});
const OK = (value: number) => ({value, state: 'OK', reason: null});
export const BODY: DrishtiBody = {
  store_status: 'OK', status: 'OK', window_days: 30, credits: 0, min_sample: 30, min_sessions: 20, reasons: [], pending: 1,
  sentiment: {total: 4, counts: {positive: 2, negative: 1, neutral: 1}, share: {positive: 0.5, negative: 0.25, neutral: 0.25}},
  by_sentiment: {
    positive: {next_1: {...S(2, 0.0123, 1), ci95: [-0.001, 0.0256] as [number, number], placebo: S(2, -0.001, 0.5)}, next_3: {...S(1, 0.02, 1), placebo: S(0, null, null)}},
    negative: {next_1: {...S(1, -0.004, 1), placebo: S(1, 0.002, 0)}, next_3: {...S(0, null, null), placebo: S(0, null, null)}},
    neutral: {next_1: {...S(1, 0.001, null, 1), placebo: S(1, 0, null)}, next_3: {...S(0, null, null), placebo: S(0, null, null)}},
  },
  regression: {next_1: {n: 4, slope: 0.0081, t: 2.345, r2: 0.4321}, next_3: {n: 1, slope: null, t: null, r2: null}},
  sample: {items: 4, linked: 4, scored_next_1: 4, small: true, sessions: 2, warning: 'Only 4 scored items: too few to judge; at least 30 are needed'},
  record: {
    positive: {next_1: V('TOO_FEW', 'too few to judge', 2, 2), next_3: V('TOO_FEW', 'too few to judge', 1, 1)},
    negative: {next_1: V('TOO_FEW', 'too few to judge', 1, 1), next_3: V('TOO_FEW', 'too few to judge', 0, 0)},
  },
  by_category: [
    {category: 'Financial Performance', items: 3, counts: {positive: 2, negative: 1, neutral: 0}, share: {positive: 2 / 3, negative: 1 / 3, neutral: 0},
      next_1: {...S(2, 0.0042, 1), ci95: [-0.002, 0.0104] as [number, number], sessions: 1, state: 'TOO_FEW' as const, word: 'too few to judge'},
      next_3: {...S(0, null, null), sessions: 0, state: 'TOO_FEW' as const, word: 'too few to judge'}},
    {category: 'Not recorded', items: 1, counts: {positive: 0, negative: 0, neutral: 1}, share: {positive: 0, negative: 0, neutral: 1},
      next_1: {...S(0, null, null), sessions: 0, state: 'TOO_FEW' as const, word: 'too few to judge'},
      next_3: {...S(0, null, null), sessions: 0, state: 'TOO_FEW' as const, word: 'too few to judge'}}],
  per_name: [{symbol: 'INFY', items: 2, counts: {positive: 1, negative: 1, neutral: 0}, share: {positive: 0.5, negative: 0.5, neutral: 0},
    last_at: '2026-11-18T05:30:00+00:00', next_1: S(2, 0.004, null), next_3: S(0, null, null)},
  {symbol: 'TCS', items: 3, counts: {positive: 2, negative: 0, neutral: 1}, share: {positive: 2 / 3, negative: 0, neutral: 1 / 3},
    last_at: '2026-11-18T06:30:00+00:00', next_1: S(3, -0.002, null), next_3: S(0, null, null)}],
  items: [{key: 'k1', title: 'SIMULATED Infosys wins a large deal', url: 'https://example.invalid/a', publisher: 'Economic Times',
    published_at: '2026-11-18T05:30:00+00:00', first_seen_at: '2026-11-19T12:00:00+00:00', sentiment: 'positive',
    companies: ['INFY', 'TCS'], mentions: ['NOTLISTED'], event_session: '2026-11-18',
    returns: [{symbol: 'INFY', next_1: OK(0.0123), next_3: {value: null, state: 'PENDING', reason: 'prices not available yet'}},
      {symbol: 'TCS', next_1: {value: null, state: 'NO_PRICE', reason: 'no recorded close'}, next_3: OK(-0.002)}]}],
  freshness: {newest_item_at: '2026-11-18T05:30:00+00:00', newest_first_seen_at: '2026-11-19T12:00:00+00:00',
    last_checked_at: null, last_check: {}, live_switch_on: false},
};
