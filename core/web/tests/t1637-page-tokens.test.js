// T-1637 (finishes T-1486; design review #15): outside the chart files too, a page holds no colour value of its own. The
// Dashboard, Options (market-insight) and the Holdings candle chart, and the Desk stylesheets, take their colours from
// the UI tokens (core/config/ui/tokens.json: app/ui-tokens.css as CSS variables, or
// lib/chart-palette.js for canvas colours). Fails on the old code: Dashboard.module.css and InsightScreen.module.css each
// held a hex copy of the palette, CandleChart.jsx its own EMA / Bollinger colours, the Desk CSS ~600 hex values and an
// olive :root palette that overrode the token names.
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
// the same literal rule as tests/t1486-chart-tokens.test.js: #rgb / #rrggbb / #rrggbbaa, or rgb()/rgba()/hsl() with
// numbers; plain transparent black (shadows, no colour) is allowed
const literal = /#[0-9a-f]{3}(?:[0-9a-f]{3}(?:[0-9a-f]{2})?)?\b(?![\w-])|\b(?:rgba?|hsla?)\(\s*(?!0\s*,\s*0\s*,\s*0\s*[,)])\d/gi;
const hits = file => readFileSync(file, 'utf8').split('\n')
  .flatMap((line, i) => (line.replace(/\/\*.*?\*\/|\/\/.*$/g, '').match(literal) || []).map(m => `${i + 1}: ${m}`));

describe('T-1637 no page colour of its own (web)', () => {
  for (const rel of ['components/dashboard/Dashboard.module.css', 'components/market-insight/InsightScreen.module.css',
    'components/market-insight/MarketInsight.module.css', 'components/market-insight/OptionChainTab.jsx',
    'components/market-insight/OiAnalyticsTab.jsx', 'components/holdings/CandleChart.jsx']) {
    it(rel, () => expect(hits(path.join(web, rel))).toEqual([]));
  }
});

// T-1645: the Desk is the React Desk; its stylesheets are CSS modules (the old dashboard.css / desk-v2.css are deleted).
// T-1637 30 Oct: the Desk chart drawer's level lines held three hex colours of their own (DeskChart.jsx TONE_COLOR).
describe('T-1637 no page colour of its own (Desk)', () => {
  for (const rel of ['components/desk/Desk.module.css', 'components/desk/DeskTools.module.css', 'components/desk/Review.module.css',
    'components/desk/DeskChart.jsx']) {
    it(rel, () => expect(hits(path.join(web, rel))).toEqual([]));
  }
});
