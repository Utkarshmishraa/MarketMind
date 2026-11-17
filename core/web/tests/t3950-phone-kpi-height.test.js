// T-3950 (17 Nov 2026 click audit at 390 px: on News, AI, Research, System and Logs every key-figure tile was 108 px tall
// with 53-61 px of content). Root cause: the shared phone / medium KPI block of lib/ui-core/ui.css gave every tile
// min-height: calc(var(--kpi-h) + 48px). A tile there is as tall as its content (the tallest of its row). Fails on the
// old code. Reads the shared stylesheet's rules, never pixels on screen.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = readFileSync(path.join(WEB, 'lib/ui-core/ui.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

/** the one KPI wrap block (phones and medium screens, up to bp.phone.landscapeMaxWidth) */
const wrap = (() => {
  const at = css.indexOf(`@media (max-width: ${LAYOUT.bp.phone.landscapeMaxWidth}px) {`);
  return at < 0 ? '' : css.slice(at, css.indexOf('\n}', at));
})();

describe('T-3950 phone: a key-figure tile is as tall as its content', () => {
  it('no tile rule of the wrap block adds a fixed height or a minimum past the content', () => {
    expect(wrap).not.toBe('');
    const tileRules = [...wrap.matchAll(/([^{}]*\.ui-kpi(?![\w-])[^{}]*)\{([^}]*)\}/g)].map(m => ({sel: m[1].trim(), body: m[2]}));
    expect(tileRules.length).toBeGreaterThan(0);
    for (const r of tileRules) {
      expect(r.body, r.sel).not.toMatch(/(^|[;\s])height:(?!\s*auto\s*(;|$))/);
      const min = (r.body.match(/min-height:\s*([^;]+)/) || [])[1];
      if (min) expect(['0', 'auto', 'max-content', 'min-content'], r.sel).toContain(min.trim());
    }
  });
});
