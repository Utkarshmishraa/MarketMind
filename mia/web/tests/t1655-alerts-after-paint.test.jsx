// T-1655: the shell's alert rules load after the first paint. The rail's box frame needs none of them, and the hook's first
// read keeps the time it had when the hook mounted with the shell (1.5 s after the rail mounted), whenever its code arrives.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {renderToStaticMarkup} from 'react-dom/server';
import GlobalAlerts from '../components/alerts-global/GlobalAlerts.jsx';
import {FIRST_READ_MS, firstReadDelay} from '../components/alerts-global/useGlobalAlerts.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = rel => readFileSync(path.join(here, '..', rel), 'utf8');

describe('T-1655 alert rules after the first paint', () => {
  it('times the first read from the rail mount, never later than before', () => {
    expect(FIRST_READ_MS).toBe(1500);
    expect(firstReadDelay(100, 100)).toBe(1500);        // the code was there at once: as before
    expect(firstReadDelay(100, 700)).toBe(900);         // it took 600 ms to arrive: the read is not moved later
    expect(firstReadDelay(100, 5000)).toBe(0);          // arrived after the read was due: read at once
    expect(firstReadDelay(null, 700)).toBe(1500);
    expect(firstReadDelay(100, NaN)).toBe(1500);
  });

  it('draws the box frame before its code arrives, with nothing to press', () => {
    const html = renderToStaticMarkup(<GlobalAlerts pathname="/ai/news" readOnly={false} risk={{text: 'Open risk ₹1'}} help={c => <button className={c}>About this page</button>} />);
    expect(html).toContain('data-testid="alert-box-pending"');
    expect(html).toContain('checking');
    expect(html).toContain('Not checked yet');
    expect(html).toContain('About this page');
    expect(html).not.toContain('data-sound-toggle');    // the one sound button comes with the rules
    expect(html).not.toContain('data-testid="alert-box"');
  });

  it('the eager half imports none of the rules; the shell data layer neither', () => {
    const eager = src('components/alerts-global/GlobalAlerts.jsx');
    expect(eager).not.toMatch(/from '\.\/(fx|model|AlertBox|useGlobalAlerts|LiveAlerts)'/);
    expect(eager).toContain("import('./LiveAlerts')");
    const core = src('hooks/query-core.ts');
    expect(core).not.toMatch(/alerts-global\/model|lib\/personal-trades'/);
  });

});
