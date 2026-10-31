import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { configContext } from './support/config-context.js';
import { TradeHead, tradeCards } from '../components/personal/TradeFile.jsx';
import { openRowLevels, ruleLevels } from '../components/personal/model.js';
import { keyCards, priceLadder } from '../components/personal/plain.js';
import { adoptOffer, adoptNeed, feedRowOf, runAdopt, tradeEvidence } from '../components/personal/trade-plan-link.js';
import { adoptIdeaPlan } from '../lib/personal-trades.js';

// T-2513 (T-2507 B2 follow-up): "Track with this plan" (POST /links/adopt with an override reason) and the T-1896
// trade-evidence chip lived only in the Desk's My trades lane, deleted on 31 Oct; they are on Trades > Selected trade now,
// from the shell's alerts feed. And Trades reads an open leg's levels through the registry's one reader
// (lib/position-levels.js positionLevels, fact-homes trade-levels). Fails on the old code: Trades had no adopt control and
// no evidence chip, and read the targets from the raw `levels` block. SIMULATED data, fixed clock; the API call is mocked.
const config = configContext();
const NOW = Date.parse('2026-10-08T11:45:00+05:30');
const ctxFor = (extra = {}) => ({ config, now: NOW, phone: false, day: { entries_today: 1 }, learn: false, strip: {}, ...extra });
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

const SOURCES = { in_force: { stop: 96, source: 'MIA_RULE', label: 'MIA rule stop' },
  mia: { source: 'MIA_RULE', status: 'AVAILABLE', stop: 96, initial_stop: 96, trailed: false, targets: [125, 140] },
  yours: { source: 'BROKER_GTT', gtt_status: 'NO_GTT', gtt_stop: null, gtt_target: null, own_stop: null } };
const OPEN = { id: 'P-SIM-7', status: 'OPEN', source: 'PERSONAL', tradingsymbol: 'NIFTY26O1325200CE', display_name: 'NIFTY 13th w OCT 25200 CE',
  underlying: 'NIFTY', option_type: 'CE', kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  avg_price: 110, anchor_entry: 110, ltp: 112, gross_since_entry: 130, opened_at: '2026-10-08T05:00:00Z',
  // the raw rule block the Tracker also sends; Trades must read the one level block (level_sources), never this
  levels: { status: 'AVAILABLE', stop: 96, targets: [999, 1999] }, level_sources: SOURCES,
  risk_now: { stop: 96, stop_source: 'MIA_RULE', r_multiple_now: 0.14 } };
// the shell's alerts feed (GET /monitor?view=alerts, ideas read_views._alerts_active_row): the open row of this position
const feedWith = row => ({ data: { view: 'alerts', active: [{ position_id: 'P-SIM-7', key: 'P-SIM-7', link: null, ...row }] }, error: '' });
const UNLINKED = feedWith({ hint: { idea_ids: ['I-SIM-1'] }, evidence: { state: 'SUPPORTED', reason: 'The entry direction matches your recorded alert.' } });

const render = ctx => renderToStaticMarkup(<section><TradeHead row={{ id: OPEN.id, kind: 'open', p: OPEN }} ctx={ctx} />
  {tradeCards({ id: OPEN.id, kind: 'open', p: OPEN }, ctx).map(c => <article key={c.id} data-card={c.id}>{c.chip || null}{c.body}</article>)}</section>);

describe('T-2513 Track with this plan and the trade evidence on Trades > Selected trade', () => {
  it('the selected open trade offers "Track with this plan" for its one matching idea and shows the evidence chip', () => {
    const html = render(ctxFor({ feed: UNLINKED, onAdoptPlan: vi.fn() }));
    expect(html).toMatch(/data-card="plan"[\s\S]*data-testid="track-with-plan" data-idea="I-SIM-1"[\s\S]*>Track with this plan</);
    expect(text(html)).toContain('Recorded only; no order is placed.');
    expect(html).toMatch(/data-testid="trade-evidence"/);
    expect(text(html)).toContain('Evidence · Supported');
    expect(html).toContain('aria-label="Trade evidence: Supported. The entry direction matches your recorded alert."');
  });

  it('no offer for a linked trade, two matching ideas, no hint or a closed trade; no chip without evidence', () => {
    expect(adoptOffer(feedRowOf(UNLINKED, OPEN), OPEN)).toEqual({ ideaId: 'I-SIM-1', positionId: 'P-SIM-7' });
    expect(adoptOffer(feedRowOf(feedWith({ link: { idea_id: 'I-SIM-1' }, hint: { idea_ids: ['I-SIM-1'] } }), OPEN), OPEN)).toBeNull();
    expect(adoptOffer(feedRowOf(feedWith({ hint: { idea_ids: ['I-1', 'I-2'] } }), OPEN), OPEN)).toBeNull();
    expect(adoptOffer(feedRowOf(feedWith({}), OPEN), OPEN)).toBeNull();
    expect(adoptOffer(feedRowOf(UNLINKED, OPEN), { ...OPEN, status: 'CLOSED' })).toBeNull();
    expect(feedRowOf(UNLINKED, { ...OPEN, id: 'OTHER' })).toBeNull();   // another position's row is never used
    const bare = render(ctxFor({ feed: feedWith({}) }));
    expect(bare).not.toContain('data-testid="track-with-plan"');
    expect(bare).not.toContain('data-testid="trade-evidence"');
    expect(render(ctxFor({ feed: { data: null, error: 'HTTP 503' } }))).not.toContain('data-testid="trade-evidence"');
  });

  it('evidence words: each server state in plain words with its reason; an unknown state shows nothing', () => {
    expect(tradeEvidence({ evidence: { state: 'CONTRADICTED', reason: 'You bought puts; the alert was for calls.' } }))
      .toEqual({ word: 'Does not line up', reason: 'You bought puts; the alert was for calls.', title: 'Does not line up: You bought puts; the alert was for calls.' });
    expect(tradeEvidence({ evidence: { state: 'NO_ALERT', reason: '' } })).toMatchObject({ word: 'No matching alert', reason: 'Reason not provided' });
    expect(tradeEvidence({ evidence: { state: 'SOMETHING_NEW' } })).toBeNull();
    expect(tradeEvidence({})).toBeNull();
  });

  it('adopt posts the idea and the position (and an override reason) to the Orchestrator; nothing else', async () => {
    const fetcher = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ link_id: 'L-SIM' }) }));
    await adoptIdeaPlan({ positionId: 'P-SIM-7', ideaId: 'I-SIM-1' }, fetcher);
    await adoptIdeaPlan({ positionId: 'P-SIM-7', ideaId: 'I-SIM-1', reason: 'I took it before the gate refreshed' }, fetcher);
    const [[url, init], [, init2]] = fetcher.mock.calls;
    expect(url).toMatch(/\/api\/orchestrator\/links\/adopt\?mode=live$/);
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ idea_id: 'I-SIM-1', position_id: 'P-SIM-7' });
    expect(JSON.parse(init2.body)).toEqual({ idea_id: 'I-SIM-1', position_id: 'P-SIM-7', override_reason: 'I took it before the gate refreshed' });
    const refused = vi.fn(async () => ({ ok: false, status: 409, json: async () => ({ detail: 'Adoption needs an override reason (at least 20 characters)' }) }));
    await expect(adoptIdeaPlan({ positionId: 'P-SIM-7', ideaId: 'I-SIM-1' }, refused)).rejects.toThrow('Adoption needs an override reason (at least 20 characters)');
  });

  it('a risk-gate refusal opens the reason box with its minimum length; the reason is sent on confirm; other refusals are said', async () => {
    const offer = { ideaId: 'I-SIM-1', positionId: 'P-SIM-7' };
    const adopt = vi.fn().mockRejectedValueOnce(new Error('Adoption needs an override reason (at least 20 characters)')).mockResolvedValueOnce({});
    const first = await runAdopt(offer, '', adopt);
    expect(first.need).toBe(20);
    expect(first.msg).toContain('at least 20 characters');
    const second = await runAdopt(offer, 'Took it on the 5-minute close', adopt);
    expect(adopt).toHaveBeenLastCalledWith({ ...offer, reason: 'Took it on the 5-minute close' });
    expect(second).toEqual({ need: null, msg: '✓ Adopted after entry · your reason is recorded · nothing ordered' });
    const other = await runAdopt(offer, '', vi.fn().mockRejectedValue(new Error("That open position does not match the idea's exact contract")));
    expect(other).toEqual({ need: null, msg: "Track with this plan failed: That open position does not match the idea's exact contract" });
    expect(adoptNeed('That idea is already being tracked')).toBeNull();
  });
});

describe('T-2513 Trades reads an open leg\'s levels through lib/position-levels.js positionLevels', () => {
  it('the row, the rule table, the key cards and the ladder take the targets from the one level block, never the raw levels', () => {
    expect(openRowLevels(OPEN).find(l => l.key === 't1')).toMatchObject({ value: '125.00', title: 'Target 1 (MIA rule)' });
    expect(ruleLevels(OPEN).rows.filter(r => /^t\d$/.test(r.key)).map(r => r.value)).toEqual([125, 140]);
    expect(keyCards(OPEN, { open: true, now: NOW }).find(c => c.key === 'target')).toMatchObject({ value: '125.00' });
    expect(priceLadder(OPEN, { open: true }).filter(r => r.kind === 'target' && !r.missing).map(r => r.price)).toEqual([140, 125]);
    expect(JSON.stringify([openRowLevels(OPEN), ruleLevels(OPEN), keyCards(OPEN, { open: true, now: NOW })])).not.toMatch(/999/);
  });

  it('a leg without the level block has no MIA target (T-1529), and the stop is still the stop in force', () => {
    const bare = { ...OPEN, level_sources: undefined };
    expect(openRowLevels(bare).find(l => l.key === 't1')).toMatchObject({ value: '—' });
    expect(openRowLevels(bare).find(l => l.key === 'stop')).toMatchObject({ value: '96.00', secondary: 'MIA rule' });
  });
});
