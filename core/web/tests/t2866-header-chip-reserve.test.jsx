// T-2866 (live 5 Nov 09:13, 1366 frame: CLS 0.22 Charts, 0.10 Desk, 0.215 Trades): on first load the header was one row
// while the status chips said their loading words ("Session …", "Kite …"), then wrapped to a second row when the answer
// arrived and pushed the Market strip and the page 17 px down (measured again 5 Nov 16:10: header 36 -> 53 px, the
// shift's sources app-content, the strip and the header tail). Now every status chip keeps the width of its usual words
// from its first frame (layout.json header.chipCh, generated into ui-tokens.css), so the header settles once. Behaviour:
// each chip the header draws has a reserved width in the one layout config and a CSS rule that applies it. No pixels.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import StatusChips from '../components/shell/StatusChips.jsx';
import {LAYOUT} from '../lib/ui-layout.js';

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');

describe('T-2866 the status chips take their room from the first frame', () => {
  it('every chip with changing words (phase, Kite, the Status button) has a reserved width in layout.json, applied in CSS', () => {
    // the loading frame: nothing read yet (old code: no reserve, so these words were all the width the chips took)
    const html = renderToStaticMarkup(<StatusChips status={{}} now={NaN} risk={null} />);
    const drawn = [...html.matchAll(/data-chip="([a-z]+)"/g)].map((m) => m[1]);
    const tokens = read('../app/ui-tokens.css'), css = read('../components/shell/Shell.module.css');
    for (const chip of drawn) {
      expect(LAYOUT.header.chipCh[chip], chip).toBeGreaterThan(0);
      expect(tokens).toContain(`--chip-${chip}-w: ${LAYOUT.header.chipCh[chip]}ch;`);
      expect(css).toContain(`.chip[data-chip='${chip}'] { min-width: var(--chip-${chip}-w);`);
    }
    // T-3410: the header row draws Session and the one Kite chip; Data, Ready and Open risk are in the Status popover
    expect(drawn).toEqual(['phase', 'kite']);
    expect(tokens).toContain(`--chip-status-w: ${LAYOUT.header.chipCh.status}ch;`);
    expect(css).toContain(".chip[data-control='status-why'] { min-width: var(--chip-status-w); }");
    // T-2970: while the checks are read the Status button is '…' inside its room
    const loading = renderToStaticMarkup(<StatusChips status={{operationsPending: true}} now={NaN} risk={null} />);
    expect(loading).toMatch(/data-control="status-why"[^>]*>…<\/button>/);
  });

  it('the reserve covers the usual answer words, so the loading frame is never the narrower one', () => {
    // T-2970: the session chip carries its countdown ('IN SESSION · 3 h 19 min left'); 'PRE-OPEN' alone left it 7ch wide
    const usual = {phase: 'IN SESSION · 3 h 19 min left', kite: 'Kite A ✓ B ✓ until 06:00', status: '5 to check'};
    // a character of the 12 px sans face is narrower than 1ch (the "0" width): the usual words fit inside their reserve
    for (const [chip, words] of Object.entries(usual)) expect(LAYOUT.header.chipCh[chip], chip).toBeGreaterThanOrEqual(Math.ceil(words.length * 0.8));
  });
});
