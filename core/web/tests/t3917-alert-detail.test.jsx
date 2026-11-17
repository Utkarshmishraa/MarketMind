// T-3917 (live 17 Nov 2026, Ideas click audit): a 'Not offered · <contract>' Info row opened a card titled 'Details'
// with nothing in it. The served alert row now carries its reason (core/ideas/desk_view.py alert_reason); its card is
// titled 'The alert' and says why it was not offered. Fails on the old code ('Details', no reason). SIMULATED row.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/components/desk/TakeThis', () => ({default: () => null}));
vi.mock('@/components/ui/Drawer', async (orig) => ({...(await orig()), useDrawer: () => ({open: () => {}})}));

import {tradeTitle} from '../components/desk/kinds.js';
import {caseCards} from '../components/desk/DeskView.jsx';

const NOW = Date.parse('2026-11-17T06:40:00Z');
const NOT_OFFERED = {key: 'alert:N1', band: 'info', group: 'alert', kind: 'alert', status: 'New', numbers: [],
  label: 'Not offered · FINNIFTY NOV 28350 CE (SIMULATED)', why: 'Not alerted: spread 1.18% (max 1%)',
  at: '2026-11-17T06:30:20+00:00'};

describe('a not-offered alert row opens a card that says why', () => {
  it('names the card for what it is and draws the reason', () => {
    expect(tradeTitle(NOT_OFFERED)).toBe('The alert');
    const [card] = caseCards(NOT_OFFERED, {now: NOW});
    expect(card.title).toBe('The alert');
    expect(renderToStaticMarkup(<>{card.body}</>)).toContain('Not alerted: spread 1.18% (max 1%)');
  });
});
