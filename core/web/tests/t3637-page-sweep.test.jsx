// T-3637 (owner 15 Nov 2026 page sweep, Sunday, Kite logged out): Ideas off-market shows what is set for the next open
// and the last session's ideas; News serves the last good holdings with their time instead of "could not read"; the AI
// settings sit in the Local model card; Option chain 'What to check now' and Home 'Events' are a lead line, a few bullets
// and 'more'; System's Overall tile says what the fault is. Fails on the old code: no offMarketSections, holdingsAgeNote,
// localModelCard, lead-bullets or Overall reason; an account not logged in was never asked. SIMULATED bodies, no pixels.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {LAYOUT} from '../lib/ui-layout.js';
import {firstClause, leadBullets} from '../lib/lead-bullets';
import {deskSections, defaultRow} from '../components/desk/desk-view-model.js';
import {offMarketSections} from '../components/desk/kinds.js';
import {getKiteHoldingsResult} from '../lib/api-client.js';
import {overallKpi} from '../components/system/system-screens.js';

vi.mock('next/navigation', () => ({usePathname: () => '/', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {holdingsAgeNote, toCard} = await import('../components/ai/news/NewsBoard.tsx');
const {EventsBody} = await import('../components/dashboard/parts.jsx');
const {CheckNowFace} = await import('../components/market-insight/InsightScreen.jsx');
const {localModelCard} = await import('../components/ai/AiPage.tsx');

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });
const html = node => renderToStaticMarkup(node);
const text = s => s.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('Ideas off-market', () => {
  const LIVE = {rows: [{key: 'lvl:1', kind: 'level', band: 'info', label: 'NIFTY'}, {key: 'pick:1', kind: 'pick', band: 'info', label: 'TCS'}]};
  const REVIEW = {session: '2026-11-13', rows: [{key: 'review:a', kind: 'review', band: 'act', label: 'FORCEMOT', status: 'Alerted'},
    {key: 'review:b', kind: 'level', band: 'info', label: 'NIFTY'}]};

  it('closed with nothing to act on: the next open\'s set-up and the last session, labelled, its keys apart', () => {
    const s = offMarketSections(deskSections(LIVE), REVIEW, true);
    expect(s.map(b => [b.id, b.open, b.rows.length])).toEqual([['next', true, 2], ['last', true, 1]]);
    expect(s[1].title).toBe('Last session · Fri 13 Nov');
    expect(s[1].rows[0].key).toBe('last:review:a');
    expect(defaultRow(s).key).toBe('last:review:a');
  });

  it('in session, or with an idea to act on, the bands stay as served', () => {
    const live = deskSections(LIVE);
    expect(offMarketSections(live, REVIEW, false)).toBe(live);
    const act = deskSections({rows: [...LIVE.rows, {key: 'i:1', kind: 'idea', band: 'act', label: 'X'}]});
    expect(offMarketSections(act, REVIEW, true)).toBe(act);
  });
});

describe('News: the last good holdings with their time', () => {
  it('an account not logged in is asked; its last good copy comes back labelled not logged in', async () => {
    const asked = [];
    vi.stubGlobal('fetch', vi.fn(async (url) => {
      const u = String(url); asked.push(u);
      const json = (body, headers = {}) => ({ok: true, status: 200, headers: new Headers(headers), json: async () => body});
      if (u.includes('/kite/accounts')) return json({accounts: [{account: 'primary', label: 'Account A', role: 'book', connected: false},
        {account: 'second', label: 'Account B', role: 'tracked', connected: true}], multiple: true});
      return json([{symbol: 'SIMCO', quantity: 1}], {'X-Holdings-Source': 'snapshot', 'X-Holdings-Synced-At': '2026-11-13T10:00:00+00:00'});
    }));
    const r = await getKiteHoldingsResult();
    expect(asked.some(u => u.includes('account=primary'))).toBe(true);
    expect(r).toMatchObject({ok: true, loggedIn: false, source: 'snapshot'});
    expect(r.rows.map(x => x.symbol)).toEqual(['SIMCO']);
  });

  it('says the time and that a fresh read needs the Kite login; a fresh read says nothing', () => {
    const note = holdingsAgeNote({ok: true, loggedIn: false, source: 'snapshot', syncedAt: '2026-11-13T10:00:00+00:00'});
    expect(note).toMatch(/^Your holdings as of .*13 Nov.* IST · Kite login needed for a fresh read$/);
    expect(holdingsAgeNote({ok: true, loggedIn: true, source: 'live'})).toBeNull();
    expect(holdingsAgeNote({ok: false})).toBeNull();
    const card = toCard({id: 'mine', title: 'Your trades and holdings', urgency: 'act', rows: []}, 0, [], note);
    expect(html(card.body)).toContain('data-testid="news-holdings-age"');
    expect(text(html(card.body))).not.toMatch(/Could not read/);
  });
});

describe('AI settings in the Local model card', () => {
  it('the Local model card holds the AI settings under its start button; no card of its own', () => {
    const ready = {urgency: 'info', state: 'ready', text: 'Ready', todo: null};
    const settings = {id: 'ai-settings', title: 'AI settings', body: <div data-testid="system-settings">two settings</div>, detail: <p>words</p>};
    const card = localModelCard({ready, chip: null, settings});
    expect(card.id).toBe('start');
    const out = text(html(<QueryClientProvider client={new QueryClient()}>{card.body}</QueryClientProvider>));
    expect(out).toMatch(/AI settings two settings$/);
    expect(text(html(card.detail))).toContain('words');
  });
});

describe('lead line, a few bullets, the rest behind more', () => {
  it('leadBullets keeps the layout config\'s count; firstClause cuts at the first break', () => {
    const r = leadBullets(['a', 'b', 'c', 'd', 'e', 'f']);
    expect(r).toEqual({lead: 'a', bullets: ['b', 'c', 'd'].slice(0, LAYOUT.lists.leadBullets), rest: ['e', 'f']});
    expect(firstClause('NIFTY leans up: direction strong; its inputs vote 3 of 4.')).toBe('NIFTY leans up: direction strong');
    expect(firstClause('Expiry in 3 days. Straddle 210 pts')).toBe('Expiry in 3 days');
    expect(firstClause('Level 25,500.5 holds')).toBe('Level 25,500.5 holds');
  });

  it('What to check now: the lean leads, the others are short bullets, every full sentence behind more', () => {
    const check = {lean: 'up', note: 'Not advice.', lines: [
      {id: 'lean', label: 'Lean', text: 'NIFTY leans up: direction strong; its inputs vote 3 of 4.'},
      {id: 'strength', label: 'Strength', text: 'New positions near the price agree; puts vs calls 1.10.'},
      {id: 'levels', label: 'Levels', text: 'Most calls open at 26,000. Crowded strikes, not proven price barriers.'},
      {id: 'buying', label: 'Buying options', text: 'Expiry in 3 days. Straddle premium 210 pts.'}]};
    const out = html(<CheckNowFace check={check} />);
    const face = out.slice(0, out.indexOf('<details'));
    expect(text(face)).toBe('NIFTY leans up: direction strong Strength New positions near the price agree Levels Most calls open at 26,000 Buying options Expiry in 3 days');
    expect(text(out.slice(out.indexOf('check-now-more')))).toContain('Crowded strikes, not proven price barriers.');
  });

  it('Events: the nearest event leads, a few bullets, the grouped list behind more', () => {
    const ev = n => ({label: `Event ${n}`});
    const events = {groups: [{when: 'Today', items: [ev(1), ev(2)], empty: ''}, {when: 'This week', items: [ev(3), ev(4), ev(5), ev(6)], empty: ''}]};
    const out = html(<EventsBody events={events} />);
    expect(out).toContain('data-testid="dash-event-lead"');
    expect((out.match(/data-testid="dash-event-bullet"/g) || []).length).toBe(LAYOUT.lists.leadBullets);
    expect(out).toMatch(/<details data-testid="dash-events-more">/);
    expect((out.match(/data-testid="dash-event"/g) || []).length).toBe(6);   // every event still listed, behind more
  });
});

describe('System: the Overall tile says what the fault is', () => {
  it('a FAULT tile carries the server\'s reason, beside the part named on its face', () => {
    const board = {computed_at: '2026-11-15T10:00:00+05:30', cards: [],
      header: {overall: 'FAULT', degrading: [], causes: [{id: 'kite', label: 'Kite login', status: 'FAULT', reason: 'Owner: not logged in to Kite'}]}};
    const k = overallKpi({board});
    expect(k).toMatchObject({value: 'Fault', change: 'Kite login'});
    expect(k.reason).toBe('Kite login: Owner: not logged in to Kite');
    expect(overallKpi({board: {...board, header: {overall: 'OK', causes: []}}}).reason).toBeUndefined();
  });
});
