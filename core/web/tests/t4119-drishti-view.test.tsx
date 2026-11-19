// @vitest-environment node
// T-4119 (owner 19 Nov 2026): News › Drishti, every Drishti measure in one place. The presenter's plain words on a
// SIMULATED fixture of ai's view (label shares, by label with random days, the fit, freshness, per company, newest
// items with every company named), the state of an empty or unreachable view, the sample warning and the label line on
// the cards, the read on open and on focus (never a poll), the tab. Failed on the old code: none of these existed.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DrawerProvider} from '../components/ui/Drawer';
import {drishtiCards} from '../components/ai/news/DrishtiView';
import {fitRows, freshnessRows, itemRows, labelRows, LABEL_LINE, nameRows, noteLines, ret, retCell, sampleLine, shareRows,
  viewState, type DrishtiBody} from '../components/ai/news/drishti-view';
import {drishtiQueryOptions} from '../hooks/useDrishtiIntel';
import {pageTabs} from '../components/shell/nav';

const S = (n: number, mean: number | null, hit: number | null, up = 0.5) => ({n, mean, median: mean, hit_rate: hit, up_share: up});
const OK = (value: number) => ({value, state: 'OK', reason: null});
const BODY: DrishtiBody = {
  store_status: 'OK', status: 'OK', window_days: 30, credits: 0, min_sample: 30, reasons: [], pending: 1,
  sentiment: {total: 4, counts: {positive: 2, negative: 1, neutral: 1}, share: {positive: 0.5, negative: 0.25, neutral: 0.25}},
  by_sentiment: {
    positive: {next_1: {...S(2, 0.0123, 1), placebo: S(2, -0.001, 0.5)}, next_3: {...S(1, 0.02, 1), placebo: S(0, null, null)}},
    negative: {next_1: {...S(1, -0.004, 1), placebo: S(1, 0.002, 0)}, next_3: {...S(0, null, null), placebo: S(0, null, null)}},
    neutral: {next_1: {...S(1, 0.001, null, 1), placebo: S(1, 0, null)}, next_3: {...S(0, null, null), placebo: S(0, null, null)}},
  },
  regression: {next_1: {n: 4, slope: 0.0081, t: 2.345, r2: 0.4321}, next_3: {n: 1, slope: null, t: null, r2: null}},
  sample: {items: 4, linked: 4, scored_next_1: 4, small: true, warning: 'Only 4 scored items: too few to judge; at least 30 are needed'},
  per_name: [{symbol: 'INFY', items: 2, counts: {positive: 1, negative: 1, neutral: 0}, share: {positive: 0.5, negative: 0.5, neutral: 0},
    last_at: '2026-11-18T05:30:00+00:00', next_1: S(2, 0.004, null), next_3: S(0, null, null)}],
  items: [{key: 'k1', title: 'SIMULATED Infosys wins a large deal', url: 'https://example.invalid/a', publisher: 'Economic Times',
    published_at: '2026-11-18T05:30:00+00:00', first_seen_at: '2026-11-19T12:00:00+00:00', sentiment: 'positive',
    companies: ['INFY', 'TCS'], mentions: ['NOTLISTED'], event_session: '2026-11-18',
    returns: [{symbol: 'INFY', next_1: OK(0.0123), next_3: {value: null, state: 'PENDING', reason: 'prices not available yet'}},
      {symbol: 'TCS', next_1: {value: null, state: 'NO_PRICE', reason: 'no recorded close'}, next_3: OK(-0.002)}]}],
  freshness: {newest_item_at: '2026-11-18T05:30:00+00:00', newest_first_seen_at: '2026-11-19T12:00:00+00:00',
    last_checked_at: null, last_check: {}, live_switch_on: false},
};

describe('T-4119 the Drishti view in plain words', () => {
  it('says the label shares, the sample warning and the label line', () => {
    expect(shareRows(BODY)).toEqual([{label: 'Positive', value: '50% (2)'}, {label: 'Negative', value: '25% (1)'},
      {label: 'Neutral', value: '25% (1)'}, {label: 'Items', value: '4'}]);
    expect(sampleLine(BODY)).toEqual({small: true, text: 'Only 4 scored items: too few to judge; at least 30 are needed'});
    expect(LABEL_LINE).toBe('Provider label, context not a signal');
    expect(ret(0.0123)).toBe('▲ +1.23%');
    expect(ret(-0.004)).toBe('▼ −0.40%');
    expect(ret(null)).toBe('—');
  });

  it('puts each label beside the same names on random days, and says the fit with its sample', () => {
    const [pos, neg, neu] = labelRows(BODY, 'next_1');
    expect(pos.value).toBe('mean ▲ +1.23% · median ▲ +1.23% · hit 100% · n 2 · random days ▼ −0.10% (n 2)');
    expect(neg.value).toContain('hit 100%');
    expect(neu.value).toContain('up 100%');   // neutral has no direction: the share of ups
    expect(labelRows(BODY, 'next_3')[1].value).toBe('no scored items');
    expect(fitRows(BODY)).toEqual([
      {label: 'Next session', value: 'slope +0.81% per label step · t 2.35 · R² 0.432 · n 4'},
      {label: 'Next 3 sessions', value: 'not enough items (n 1)'}]);
  });

  it('says freshness and that the view costs nothing', () => {
    const rows = Object.fromEntries(freshnessRows(BODY).map((r) => [r.label, r.value]));
    expect(rows['Newest item']).toBe('18 Nov, 11:00 IST');
    expect(rows['Last checked']).toBe('never (saved answers only)');
    expect(rows['Live reads']).toBe('Off');
    expect(rows['Cost of this view']).toBe('0 credits');
  });

  it('lists every company an item names and says why a return is missing', () => {
    const [row] = itemRows(BODY);
    expect(row.companies).toBe('INFY, TCS, NOTLISTED (named)');
    expect(row.next1).toBe('INFY ▲ +1.23% · TCS No recorded price yet');
    expect(row.next3).toBe('INFY Not closed yet · TCS ▼ −0.20%');
    expect(retCell({value: null, state: 'UNVERIFIED', reason: null})).toBe('Session not verified');
    expect(nameRows(BODY)[0]).toMatchObject({symbol: 'INFY', positive: '1 · 50%', next1: '▲ +0.40% (n 2)', next3: 'no scored items'});
    expect(noteLines(BODY)).toEqual(['1 company return is not closed yet']);
  });

  it('tells an empty store and an unreachable AI service apart', () => {
    expect(viewState(BODY).id).toBe('ok');
    expect(viewState({...BODY, status: 'EMPTY'}).id).toBe('empty');
    const off = viewState({store_status: 'UNAVAILABLE', reason: 'The AI service is off'});
    expect(off).toEqual({id: 'unavailable', text: 'Drishti view not available · The AI service is off'});
    expect(viewState(null).id).toBe('unavailable');
  });

  it('draws short cards for the figures and full tables for the lists, with the warning and the label line', () => {
    const cards = drishtiCards(BODY);
    expect(cards.map((c) => c.id)).toEqual(['drishti-share', 'drishti-next_1', 'drishti-next_3', 'drishti-fit',
      'drishti-freshness', 'drishti-names', 'drishti-items']);
    expect(cards.every((c) => c.urgency === 'info')).toBe(true);
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><DrawerProvider>
      {cards.map((c) => <div key={c.id}>{c.chip}{c.body}{c.footer}</div>)}</DrawerProvider></QueryClientProvider>);
    expect(html).toContain('too few to judge');
    expect(html).toContain('Provider label, context not a signal.');
    expect(html).toContain('SIMULATED Infosys wins a large deal');
    expect(html).not.toMatch(/T-\d{3,}/);   // no ticket codes on screen
  });

  it('reads on open and on tab focus, never on a timer, and is a News tab', () => {
    const q = drishtiQueryOptions(30);
    expect(q.refetchInterval).toBe(false);
    expect(q.refetchOnWindowFocus).toBe(true);
    expect(q.queryKey).toEqual(['broker', '/api/broker/news/drishti/intelligence', 30]);
    expect(pageTabs('/news', '?tab=drishti').find((t: {active: boolean}) => t.active).label).toBe('Drishti');
  });
});
