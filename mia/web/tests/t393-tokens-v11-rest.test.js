import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const tokens = JSON.parse(read('../../../docs/designs/design-system/tokens.json'));
const colorNames = {
  bg: 'bg', s1: 'surface1', s2: 'surface2', s3: 'surface3', plot: 'plot', line: 'line', line2: 'lineStrong',
  tx: 'text', mu: 'textMuted', dim: 'textDim', focus: 'focus', pri: 'primary', priL: 'primaryLine',
  up: 'up', down: 'down', crit: 'critical', critBg: 'criticalBg', critL: 'criticalLine',
  act: 'action', actBg: 'actionBg', actL: 'actionLine', dec: 'decide', decBg: 'decideBg', decL: 'decideLine',
  info: 'info', infoBg: 'infoBg', ok: 'ok', okBg: 'okBg', learn: 'learn', learnBg: 'learnBg', learnL: 'learnLine',
};
const modules = [
  'chart/LiveChart.module.css',
  'session/Session.module.css',
  'settings/Settings.module.css',
  // T-1399: the shell reads the generated layout tokens (app/ui-tokens.css from mia/config/ui; tests/ops/test_ui_tokens.py)
  'market-insight/InsightScreen.module.css',
];
const variables = (block) => Object.fromEntries(
  [...block.matchAll(/--([\w-]+):\s*(#[\da-f]+)\s*;/gi)].map(([, key, value]) => [key, value.toLowerCase()]),
);

for (const module of modules) {
  describe(`${module} token v1.1 colours`, () => {
    const css = read(`../components/${module}`);
    const darkBlock = css.match(/\.root\s*\{([^}]+)\}/)[1];
    const lightBlock = css.match(/:global\([^\n]+\)\s*\.root\s*\{([^}]+)\}/)[1];
    const prefix = module.startsWith('shell/') ? 'sh-' : '';   // the shell's variables are prefixed --sh-
    const dark = variables(darkBlock);
    const light = { ...dark, ...variables(lightBlock) };

    for (const theme of ['dark', 'light']) {
      const values = theme === 'dark' ? dark : light;
      for (const [variable, token] of Object.entries(colorNames)) {
        const property = `${prefix}${variable}`;
        if (!(property in values)) continue;
        it(`${theme} --${property} matches ${token}`, () => {
          expect(values[property]).toBe(tokens.color[theme][token]);
        });
      }
    }
  });
}

describe('chart series palette', () => {
  const chart = read('../components/chart/LiveChart.jsx');
  it('uses chart grid and directional token colours in both themes', () => {
    expect(chart).toContain(`grid = light ? '${tokens.color.light.line}' : '${tokens.color.dark.line}'`);
    expect(chart).toContain(`down = light ? '${tokens.color.light.down}' : '${tokens.color.dark.down}'`);
  });
});

for (const [module, selector] of [
  ['chart/LiveChart.module.css', 'why'],
  ['session/Session.module.css', 'why'],
  ['settings/Settings.module.css', 'why'],
  ['shell/Shell.module.css', 'why'],
  ['market-insight/InsightScreen.module.css', 'whyBtn'],
]) {
  describe(`${module} ${selector} target`, () => {
    const css = read(`../components/${module}`);
    const base = css.match(new RegExp(`\\.${selector}\\s*\\{([^}]+)\\}`))?.[1] ?? '';
    it('has a 24 px minimum target', () => {
      expect(base).toMatch(/min-height:\s*(?:24px|(?:2[4-9]|[3-9]\d|\d{3,})px)\b/);
    });
    it('has a 44 px coarse-pointer target', () => {
      expect(css).toMatch(new RegExp(`@media\\s*\\(pointer:\\s*coarse\\)[^{]*\\{[^}]*\\.${selector}\\s*\\{[^}]*min-height:\\s*44px`));
    });
  });
}
