// T-1655: the shell's alert rules are not part of any page's first JavaScript. The rail's box frame needs none of them
// (T-1999: their download and the first read start when the rail mounts, tests/t1999-alerts-at-mount.test.jsx).
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {renderToStaticMarkup} from 'react-dom/server';
import GlobalAlerts from '../components/alerts-global/GlobalAlerts.jsx';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = rel => readFileSync(path.join(here, '..', rel), 'utf8');

describe('T-1655 alert rules after the first paint', () => {
  it('draws the box frame before its code arrives, with nothing to press', () => {
    const html = renderToStaticMarkup(<GlobalAlerts pathname="/ai/news" readOnly={false} risk={{text: 'Open risk ₹1'}} />);
    expect(html).toContain('data-testid="alert-box-pending"');
    expect(html).toContain('checking');
    expect(html).toContain('Not checked yet');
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
