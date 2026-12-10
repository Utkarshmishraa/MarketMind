// T-4307 (live 10 Dec 2026, 375 px): Home stacked a KPI's first line in a column, so '+2 more' sat above the value and
// the pair of tiles grew. The shared strip rule (lib/ui-core/ui.css) is the only owner of a tile's first line.
import {readFileSync} from 'node:fs';
import {describe, expect, it} from 'vitest';

const css = (rel) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

describe('Home KPI tiles follow the shared strip', () => {
  it('no page rule re-lays a tile line', () => {
    expect(css('components/dashboard/Dashboard.module.css')).not.toMatch(/ui-kpi-(l1|label)/);
    expect(css('lib/ui-core/ui.css')).toMatch(/\.ui-kpi-l1:has\(> \.ui-kpi-more\) \{ flex-wrap: nowrap; \}/);
  });
});
