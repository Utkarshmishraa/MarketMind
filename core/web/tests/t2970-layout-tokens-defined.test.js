import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// T-2970 (nightly 5 Nov: KPI strip shifts on Dashboard 0.13, News 0.095, Options 0.03, Charts 0.035, the shell fixture
// 0.002): root cause, scripts/ui_tokens.py's T-2866 line put ("kpi-h", ...) inside its own comment, so ui-tokens.css lost
// --kpi-h; every `var(--kpi-h)` in the shared stylesheet (the KPI strip's fixed row and height) became invalid and the
// strip took its content's height, which changes as each figure lands. A layout token the shared stylesheet reads must
// exist: every var(--name) without a fallback in lib/ui-core/ui.css is defined in ui-tokens.css or ui.css itself.
const ROOT = join(__dirname, '..');
const read = (...p) => readFileSync(join(ROOT, ...p), 'utf8');

const defined = (css) => new Set([...css.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
const usedWithoutFallback = (css) => new Set([...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/var\(\s*(--[\w-]+)\s*\)/g)].map((m) => m[1]));
// set at run time by a component (inline style), never by a stylesheet
const RUNTIME = new Set(['--cols', '--ui-scroller-h', '--shell-content-top', '--shell-content-bottom']);

describe('T-2970 every layout token the shared stylesheet reads exists', () => {
  it('ui.css reads no undefined token (old: --kpi-h missing from ui-tokens.css)', () => {
    const ui = read('lib', 'ui-core', 'ui.css');
    const have = new Set([...defined(read('app', 'ui-tokens.css')), ...defined(ui)]);
    const missing = [...usedWithoutFallback(ui)].filter((t) => !have.has(t) && !RUNTIME.has(t));
    expect(missing).toEqual([]);
  });
  it('the KPI row height is the layout value', () => {
    expect(read('app', 'ui-tokens.css')).toMatch(/--kpi-h: \d+px;/);
  });
});
