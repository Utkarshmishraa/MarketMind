// T-2687 (owner 2 Nov 2026): "Monitor this idea" recorded APPROVED and nothing showed what happened after; a click that
// lapsed showed a message that vanished with its row. Before T-2687 the Monitored model, card and the click wording
// (decisionFeedback) did not exist, so every test here failed. SIMULATED fixtures, fixed clock; nothing is ordered.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {QUERY_KEYS} from '../hooks/query-core';
import {MONITORED_LABEL, decisionFeedback, eventWord, fetchMonitored, monitoredView} from '../components/desk/monitored-model.js';
import DeskMonitored, {MonitoredList, NotAddedList} from '../components/desk/Monitored.jsx';

const NOW = Date.parse('2026-11-02T11:00:00+05:30');
const row = (over = {}) => ({event_id: 'ev-1', idea_id: 'i-1', symbol: 'COFORGE', contract: 'COFORGE26NOV2100CE',
  contract_label: 'COFORGE NOV 2100 CE', clicked_at: '2026-11-02T09:48:00+05:30', label: MONITORED_LABEL,
  levels: {entry: 61.9, t1: 72.6, t2: null, stop: 47.1}, urgency: 'watch',
  outcome: {first: 'OPEN', words: 'Still open', first_at: null, exit_type: null}, events: [],
  live: {price: 63.4, basis: 'BEST_BID', age_s: 4, reason: null, label: null},
  paper: {status: 'MARK', entry_fill: 62.2, entry_fill_basis: 'CLICK_QUOTE', exit_fill: 63.4, exit_fill_basis: 'LIVE_BID',
    net_rupees_1_lot: 210.5, costs_rupees_1_lot: 89.5}, ...over});
const STOPPED = row({event_id: 'ev-2', contract_label: 'HINDUNILVR NOV 1900 CE', clicked_at: '2026-11-02T10:44:00+05:30',
  urgency: 'act', outcome: {first: 'STOP', words: 'Stop first', first_at: '2026-11-02T10:58:00+05:30', exit_type: 'STOP_HIT'},
  events: [{type: 'STOP_HIT', at: '2026-11-02T10:58:00+05:30', price: 19.75, after_click: true}], live: null,
  live_reason: 'closed: no live premium needed',
  paper: {status: 'CLOSED', entry_fill: 29.1, entry_fill_basis: 'CLICK_QUOTE', exit_fill: 19.75, exit_fill_basis: 'CANDLE',
    net_rupees_1_lot: -2900.5, costs_rupees_1_lot: 95.5}});
const OLD = row({event_id: 'ev-3', contract_label: 'OLD CE', clicked_at: '2026-10-20T10:00:00+05:30', urgency: 'info',
  outcome: {first: 'T1', words: 'Target 1 first', first_at: '2026-10-20T11:00:00+05:30', exit_type: 'TIME_EXIT'}});
const BODY = {items: [OLD, row(), STOPPED], label: MONITORED_LABEL, in_session: true, days: 30, note: 'Recorded only.'};

describe('Monitored: the read and the order', () => {
  it('reads GET /api/ideas/monitored under the ideas base', async () => {
    const fetcher = vi.fn().mockResolvedValue({ok: true, json: async () => BODY});
    await fetchMonitored(fetcher, '/api/ideas');
    expect(fetcher.mock.calls[0][0]).toBe('/api/ideas/monitored');
    expect(QUERY_KEYS.monitored()).toEqual(['orchestrator', '/api/ideas/monitored']);
  });

  it('ranks a stop or target hit today first, then the open ideas, then the rest', () => {
    const view = monitoredView(BODY, NOW);
    expect(view.rows.map(r => r.title)).toEqual(['HINDUNILVR NOV 1900 CE', 'COFORGE NOV 2100 CE', 'OLD CE']);
    expect(view.rows[0]).toMatchObject({urgency: 'act', tone: 'bad', label: MONITORED_LABEL});
  });

  it('says the plan, what came first with its time, the live premium and the paper result since the click', () => {
    const [stopped, open] = monitoredView(BODY, NOW).rows;
    const text = Object.fromEntries(stopped.lines);
    expect(text['What came first']).toBe('Stop first at 10:58');
    expect(text['Since then']).toBe('Stop hit 10:58 (19.75)');
    expect(text['Live premium']).toBe('none (closed: no live premium needed)');
    expect(text['Paper since your click']).toContain('in at 29.10 (the ask when you clicked)');
    expect(text['Paper since your click']).toContain('−₹2,900.50 after ₹95.50 costs, 1 lot');
    const o = Object.fromEntries(open.lines);
    expect(o.Plan).toBe('entry 61.90 · T1 72.60 · stop 47.10');
    expect(o['Live premium']).toBe('63.40 (best bid, 4 s old)');
    expect(o['Paper since your click']).toContain('if closed now');
    expect(eventWord('TARGET_2_HIT')).toBe('Target 2 hit');
  });
});

describe('Monitor click: the answer stays and says whether it was added', () => {
  it('success says Added to Monitored', () => {
    expect(decisionFeedback('approve', {status: 'APPROVED'}, null)).toEqual({notAdded: false, text: '✓ Added to Monitored · recorded only, nothing is ordered'});
  });

  it('a lapsed or refused click says NOT added and why, and is kept as not added', () => {
    const lapsed = decisionFeedback('approve', null, new Error('Lapsed: entry window passed at 10:05. This item is no longer actionable.'));
    expect(lapsed.notAdded).toBe(true);
    expect(lapsed.text).toMatch(/^✗ NOT added to Monitored: its entry window had passed: entry window passed at 10:05/);
    expect(decisionFeedback('approve', null, new Error('Already LAPSED'))).toEqual({notAdded: true, text: '✗ NOT added to Monitored: it was already lapsed (decided earlier)'});
    expect(decisionFeedback('approve', null, new Error('HTTP 503')).text).toBe('✗ NOT added to Monitored: HTTP 503');
    expect(decisionFeedback('approve', null, new Error('Already APPROVED')).notAdded).toBe(false);
    expect(decisionFeedback('reject', null, new Error('Already LAPSED')).notAdded).toBe(false);
  });

  it('the Desk card lists the clicks not added beside the monitored ideas', () => {
    const qc = new QueryClient();
    qc.setQueryData(QUERY_KEYS.monitored(), BODY);
    const notAdded = [{event_id: 'ev-9', title: 'TCS NOV 3200 CE', text: '✗ NOT added to Monitored: it was already lapsed (decided earlier)'}];
    const html = renderToStaticMarkup(<QueryClientProvider client={qc}><DeskMonitored notAdded={notAdded} fetcher={vi.fn()} /></QueryClientProvider>);
    expect(html).toContain('data-testid="desk-monitored"');
    expect(html).toContain('TCS NOV 3200 CE');
    expect(html).toContain('NOT added to Monitored: it was already lapsed');
    expect(html).toContain(MONITORED_LABEL);
    expect(html.indexOf('HINDUNILVR')).toBeLessThan(html.indexOf('COFORGE'));
    expect(renderToStaticMarkup(<NotAddedList items={[]} />)).toBe('');
    // owner 2 Nov: on the Desk the list is folded to one summary line (closed by default), the not-added clicks stay outside it
    expect(html).toMatch(/<details data-testid="desk-monitored-fold"><summary[^>]*><strong>Monitored · \d+ in the last \d+ days/);
    expect(html.indexOf('NOT added to Monitored')).toBeLessThan(html.indexOf('desk-monitored-fold'));
    expect(renderToStaticMarkup(<MonitoredList data={{items: [], days: 30}} />)).toContain('No idea monitored in the last 30 days');
  });
});
