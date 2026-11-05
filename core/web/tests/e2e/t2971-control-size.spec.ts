import fs from 'node:fs';
import {test, expect, type Page} from './support/test';
import {settle} from './support/visible-text';
import {PAGES, MORE_VIEWS, mockOptions} from './support/sweep-pages';
import {SHELL_NOW} from './support/shell-fixtures';
import {type DeskFixture, openNew, readyNew, startDeskFixture} from './support/react-desk';
import {broken, measureControls, sizeRules} from './support/control-size';

// T-2971 (owner 5 Nov 19:40: "the buttons on the screens are bloated ... verify each screen each button on all the
// layouts ... nothing should be bloated on any resolution"). Every page and tab of the app, at a touch phone (390) and
// three mouse widths (768, 1366, 1920): every button, link drawn as a button, chip, tab, toggle, icon button, select and
// text box stays inside the ONE control size config (lib/ui-core/ui.css --ctl-*, read from the page; the touch floor
// --tap-min applies on the phone only), is no wider than its words need, keeps its label on one line, and uses no
// padding or font above the tokens. Root causes it found (5 Nov): the comfort density rule gave every module control a
// 36 px floor with a mouse; modules kept their own 32-44 px heights (44 on any narrow window, mouse too); phone tab rows
// stretched each tab to an equal share and wrapped their labels. SIMULATED backends, fixed clock; no screenshots.
// T2971_OUT=<file> also writes every measured control as a JSON line (the audit table).

type View = {name: string; open: (page: Page) => Promise<void>};
const plain: View[] = [...PAGES, ...MORE_VIEWS, {name: 'Options', path: '/market-insight', when: SHELL_NOW, mock: mockOptions}]
  .map(p => ({name: p.name, open: async (page: Page) => {
    await page.clock.setFixedTime(new Date(p.when));
    await p.mock(page);
    await page.goto(p.path);
    await settle(page);
  }}));
let desk: DeskFixture;
const VIEWS: View[] = [...plain, {name: 'Desk with ideas', open: async page => { await openNew(page, desk); await readyNew(page); }}];

test.beforeAll(async () => { desk = await startDeskFixture(); });
test.afterAll(async () => { await desk?.close(); });

const check = (width: number) => async ({page}: {page: Page}, view: View) => {
  test.setTimeout(120_000);
  await view.open(page);
  // the controls are measured once the page's reads have settled (late words widen a chip or a button)
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  const rules = await sizeRules(page);
  const controls = await measureControls(page);
  const rows = controls.map(c => ({page: view.name, vw: width, ...c, broken: broken(c, rules)}));
  if (process.env.T2971_OUT) fs.appendFileSync(process.env.T2971_OUT, rows.map(r => JSON.stringify(r)).join('\n') + '\n');
  expect(rules.h, 'the control size config is loaded (ui.css --ctl-h-max)').toBeGreaterThan(0);
  expect(rules.coarse, 'pointer kind').toBe(width < 600);
  expect(controls.length, `${view.name}: controls measured`).toBeGreaterThan(0);
  const bad = rows.filter(r => r.broken.length)
    .map(r => `${r.kind} "${r.name}" ${Math.round(r.w)}x${Math.round(r.h)} (${r.where}): ${r.broken.join('; ')}`);
  expect(bad, `${view.name} at ${width}: no bloated control`).toEqual([]);
};

test.describe('touch phone 390', () => {
  test.use({hasTouch: true, isMobile: true, viewport: {width: 390, height: 844}});
  for (const v of VIEWS) test(`T-2971 ${v.name} at 390 (touch): every control within the size config`, async ({page}) => check(390)({page}, v));
});
for (const [w, h] of [[768, 1024], [1366, 768], [1920, 1080]]) {
  test.describe(`mouse ${w}`, () => {
    test.use({viewport: {width: w, height: h}});
    for (const v of VIEWS) test(`T-2971 ${v.name} at ${w} (mouse): every control within the size config`, async ({page}) => check(w)({page}, v));
  });
}
