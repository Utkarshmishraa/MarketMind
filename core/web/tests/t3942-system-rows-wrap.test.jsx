// T-3942 (17 Nov 2026 in session, AI page at 1920 px: the Local model drawer printed its settings' words one letter per
// line): the System screens' label / value rows (SystemScreens.module.css .rows, used by every System drawer and the
// AI page's settings words) put a 1fr label beside an `auto` value that could not wrap, so a long value took the whole
// width and the label column collapsed to 0 px. The rule now: both columns are sized by their content and share the
// width (neither can take it all), and a value wraps inside its own column. jsdom draws no layout, so the test reads the
// one stylesheet rule and renders a 300-character value to check it is drawn whole beside its label.
// Fails on the old code: grid-template-columns minmax(0, 1fr) auto and dd white-space: nowrap.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {SettingsWords} from '../components/system/EverySetting.jsx';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CSS = fs.readFileSync(path.join(WEB, 'components/system/SystemScreens.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = sel => {
  const m = new RegExp(`(?:^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*\\{([^}]*)\\}`).exec(CSS);
  if (!m) throw new Error(`no rule ${sel}`);
  return Object.fromEntries(m[1].split(';').map(d => d.split(':').map(x => x.trim())).filter(([k, v]) => k && v));
};

describe('T-3942 System rows: a long value wraps and the label keeps its width', () => {
  it('no column can take the whole width: no fr track beside a content-sized one, both may shrink below their content', () => {
    const tracks = rule('.rows')['grid-template-columns'];
    expect(tracks).not.toMatch(/fr\b/);   // a 1fr label is what an unbreakable auto value squeezed to 0 px
    expect(tracks.split(/\s+(?![^(]*\))/)).toEqual(['minmax(0, auto)', 'minmax(0, auto)']);
  });

  it('the value wraps inside its column (never one unbreakable line)', () => {
    const dd = rule('.row dd');
    expect(dd['white-space'] ?? 'normal').not.toBe('nowrap');
    expect(dd['overflow-wrap']).toBe('break-word');
    expect(dd['min-width']).toBe('0');
  });

  it('the Local model drawer\'s words (long sentences) are drawn whole, each beside its non-empty label in this grid', () => {
    const html = renderToStaticMarkup(<SettingsWords rows={[]} />);
    expect(html).toMatch(/^<dl[ >]/);
    const pairs = [...html.matchAll(/<dt>([^<]*)<\/dt><dd>(.*?)<\/dd>/g)].map(m => [m[1], m[2].replace(/<[^>]+>/g, '')]);
    expect(pairs.length).toBeGreaterThan(1);
    for (const [label, value] of pairs) expect(label.trim().length, value).toBeGreaterThan(0);
    expect(Math.max(...pairs.map(([, v]) => v.length))).toBeGreaterThan(100);   // the sentences that ran one letter per line
  });
});
