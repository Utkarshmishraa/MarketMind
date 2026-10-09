import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const tokens = JSON.parse(read('../../../../../docs/designs/design-system/tokens.json'));
const mapping = {
  bg: 'bg', s1: 'surface1', s2: 'surface2', s3: 'surface3', plot: 'plot',
  line: 'line', line2: 'lineStrong', tx: 'text', mu: 'textMuted', dim: 'textDim',
  focus: 'focus', pri: 'primary', priL: 'primaryLine', onpri: 'onPrimary',
  up: 'up', down: 'down', crit: 'critical', critBg: 'criticalBg', critL: 'criticalLine',
  act: 'action', actBg: 'actionBg', actL: 'actionLine',
  dec: 'decide', decBg: 'decideBg', decL: 'decideLine',
  info: 'info', infoBg: 'infoBg', ok: 'ok', okBg: 'okBg',
  learn: 'learn', learnBg: 'learnBg', learnL: 'learnLine', demo: 'demo', onDemo: 'onDemo',
};
const variables = (block) => Object.fromEntries(
  [...block.matchAll(/--([\w]+):\s*(#[\da-f]+)\s*;/gi)].map(([, key, value]) => [key, value.toLowerCase()]),
);

for (const module of ['dashboard-v2/DashboardV2.module.css', 'market-insight/v2/MarketInsightV2.module.css']) {
  describe(`${module} approved colour tokens`, () => {
    const css = read(`../components/${module}`);
    const dark = variables(css.match(/\.root\s*\{([^}]+)\}/)[1]);
    const light = variables(css.match(/:global\([^\n]+\)\s*\.root\s*\{([^}]+)\}/)[1]);
    for (const [theme, values] of [['dark', dark], ['light', { ...dark, ...light }]]) {
      for (const [variable, token] of Object.entries(mapping)) {
        // Dashboard has no plot/demo colours; Insight supplies them.
        if (module.startsWith('dashboard') && ['plot', 'demo', 'onDemo'].includes(variable)) continue;
        it(`${theme} --${variable} equals ${token}`, () => {
          expect(values[variable]).toBe(tokens.color[theme][token]);
        });
      }
    }
  });
}
