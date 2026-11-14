// T-3554 (owner 14 Nov 2026: a figure the user saw is never silently replaced): a paper session row whose figures the
// nightly rebuild revised shows the server's revision line (its old value); an unrevised row shows none.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {SessionRows} from '../components/paper-ledger/PaperLedger.jsx';

const row = {idea_id: 'I-1', tradingsymbol: 'SBIN26NOV800CE', net_r: 0.95, outcome: 'T1_BEFORE_STOP', family: 'orb',
  provenance: 'LIVE'};

describe('paper session rows label revised figures', () => {
  it('shows the revision note with the old value', () => {
    const html = renderToStaticMarkup(<SessionRows kind="LIVE" items={[{...row,
      revision_note: 'Revised 15 Nov: net R was +1.20 R, now +0.95 R'}]} />);
    expect(html).toContain('data-testid="paper-row-revised"');
    expect(html).toContain('net R was +1.20 R, now +0.95 R');
  });

  it('says nothing for a row that was never revised', () => {
    const html = renderToStaticMarkup(<SessionRows kind="LIVE" items={[row]} />);
    expect(html).not.toContain('paper-row-revised');
  });
});
