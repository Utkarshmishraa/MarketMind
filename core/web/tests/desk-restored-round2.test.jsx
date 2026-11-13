// Owner 11 Nov 2026, round 2 of the Desk audit: the old Desk's TEST time slider (now over a replayed day), the Stock in
// play / index-closed chips with their sentence, the My strategy sides line and "I took this" / Skip on an approved idea
// waiting for your entry (bookkeeping through the write proxy). Old behaviour: none of these were on the rebuilt Desk.
// Fixed SIMULATED bodies; behaviour only, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskCase, DeskScreen} from '../components/desk/DeskView';
import WaitingActions, {linkRequest} from '../components/desk/WaitingActions';
import {LINK_PATH, replaySteps, rowsAt, screenStrings} from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-06T15:00:00+05:30');
const row = (key, band, at, extra = {}) => ({key, band, group: 'lane', label: key, status: 'Alerted', numbers: [], why: null, at, kind: 'replay', ...extra});
const REPLAY = {view: 'desk', mode: 'replay', label: 'Replay of 2026-11-06 · SIMULATED', live_href: '/orchestrator', version: 'r1',
  day: {text: null}, parts: {replay: {state: 'ok'}}, kpis: [],
  rows: [row('lane:0', 'act', '2026-11-06T10:16:00+05:30'), row('lane:1', 'info', '2026-11-06T13:01:20+05:30'),
    row('watch:0', 'watch', null, {status: 'Not crossed'})]};
const page = props => render(<QueryClientProvider client={new QueryClient()}><DeskScreen now={NOW} {...props} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('the replay time slider (the old TEST slider, T-3293)', () => {
  it('steps over the minutes something happened and shows the Desk as it stood then', () => {
    const steps = replaySteps(REPLAY);
    expect(steps.map(s => new Date(s).toISOString())).toEqual(['2026-11-06T04:46:00.000Z', '2026-11-06T07:31:00.000Z']);
    expect(rowsAt(REPLAY, steps[0]).rows.map(r => r.key)).toEqual(['lane:0', 'watch:0']);   // a level stands all day
    expect(rowsAt(REPLAY, steps[1]).rows.map(r => r.key)).toEqual(['lane:0', 'lane:1', 'watch:0']);
    expect(rowsAt(REPLAY, null)).toBe(REPLAY);
    const html = page({body: REPLAY, mode: {kind: 'replay', run: 'R1'}});
    expect(html).toContain('data-testid="replay-slider"');
    expect(text(html)).toContain('(whole day)');
    expect(page({body: {...REPLAY, mode: undefined}, mode: {kind: 'live'}})).not.toContain('data-testid="replay-slider"');
  });
});

describe('row chips with their sentence; no My strategy sides line (owner 12 Nov 2026)', () => {
  it('draws Stock in play with the news sentence as its title, and no sides line above the list', () => {
    const body = {view: 'desk', version: 'v', parts: {}, kpis: [], day: {my_sides: 'My strategy signals today: 2 long (calls), 1 short (puts)'},
      rows: [row('idea:1', 'act', null, {kind: 'idea', status: 'Ready', chips: [{text: 'Stock in play', tone: 'info', title: 'Stock in play: 3 news stories on INFY in the last 24 h'}]})]};
    const html = page({body, mode: {kind: 'live'}});
    expect(html).toContain('title="Stock in play: 3 news stories on INFY in the last 24 h"');
    expect(text(html)).not.toContain('My strategy signals today');
    expect(screenStrings(body, NOW)).not.toContain('My strategy signals today: 2 long (calls), 1 short (puts)');
  });
});

describe('"I took this" and Skip on an approved idea (bookkeeping through the write proxy)', () => {
  const WAIT = {key: 'waiting:L1', kind: 'waiting', label: 'HDFCBANK', status: 'Approved', band: 'watch', link_id: 'L1', numbers: [],
    choices: [{id: 'P7', label: 'HDFCBANK · BUY 550 @ 1,700.00'}]};
  it('builds the old requests: enter with the position you took, skip with none', () => {
    expect(linkRequest(WAIT, 'enter', 'P7')).toEqual([LINK_PATH('L1', 'enter'), {position_id: 'P7', note: ''}]);
    expect(linkRequest(WAIT, 'skip')).toEqual(['/api/ideas/links/L1/skip?mode=live', {note: ''}]);
    expect(linkRequest(WAIT, 'enter', '')).toBeNull();   // never a link without the position
    expect(linkRequest({...WAIT, link_id: null}, 'skip')).toBeNull();
  });
  it('shows the two buttons only on the owner\'s machine, never on a read-only screen', () => {
    const own = render(<WaitingActions row={WAIT} readOnly={false} />);
    expect(own).toContain('I took this trade');
    expect(own).toContain('Skip this idea');
    expect(render(<WaitingActions row={WAIT} readOnly />)).toBe('');
    expect(render(<WaitingActions row={{...WAIT, kind: 'idea'}} readOnly={false} />)).toBe('');
    expect(render(<DeskCase row={WAIT} now={NOW} actions={<WaitingActions row={WAIT} readOnly={false} />} />)).toContain('data-testid="waiting-actions"');
  });
});
