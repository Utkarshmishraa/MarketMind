// The ONE visible-text sweep (T-1473, T-1506): forbidden tokens in the text a trader sees on a page, then in each KPI
// drawer and each card drawer of it. Text nodes of rendered elements only (CSS text-transform ignored); a raw code may
// stay in a title tooltip, which is not visible text.
import {expect, type Page} from './test';

export type Finding = {token: string; where: string; text: string};

/** Forbidden tokens (regex source, matched globally) in the visible text under `root`. */
export async function scan(page: Page, forbidden: string, where: string, root = 'body'): Promise<Finding[]> {
  const rows = await page.evaluate(([src, sel]) => {
    const rx = new RegExp(src, 'g');
    const out: {token: string; text: string; el: string}[] = [];
    const walk = document.createTreeWalker(document.querySelector(sel) || document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const text = n.textContent || '';
      if (!text.trim()) continue;
      const el = n.parentElement;
      if (!el || el.closest('script,style,noscript,template')) continue;
      if (el.getClientRects().length === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none') continue;
      for (const m of text.matchAll(rx)) out.push({token: m[0], text: text.trim().slice(0, 140), el: `${el.tagName.toLowerCase()}.${String(el.className).slice(0, 40)}`});
    }
    return out;
  }, [forbidden, root] as const);
  return rows.map(r => ({token: r.token, where: `${where} <${r.el}>`, text: r.text}));
}

/** The page (under `root`), then each visible KPI and each card title drawer one by one (opened, scanned, closed with Esc). */
export async function sweep(page: Page, forbidden: string, label: string, root = 'body'): Promise<Finding[]> {
  const found = await scan(page, forbidden, label, root);
  const targets = [
    ...(await page.locator('.ui-kpi:not([data-kpi-hidden])').all()).map((l, i) => ({l, name: `KPI ${i + 1}`})),
    ...(await page.locator('.ui-card-title').all()).map((l, i) => ({l, name: `card ${i + 1}`})),
  ];
  for (const t of targets) {
    if (!(await t.l.isVisible())) continue;
    await t.l.click({timeout: 5000}).catch(() => undefined);
    const drawer = page.locator('.ui-drawer[data-open="true"]');
    if (await drawer.count()) {
      await expect(drawer).toBeVisible();
      found.push(...(await scan(page, forbidden, `${label} › ${t.name} drawer`, '.ui-drawer[data-open="true"]')));
      await page.keyboard.press('Escape');
      await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
    }
  }
  return found;
}

/** The shell is up, the network is quiet and the KPI strip has its values. */
export async function settle(page: Page) {
  await expect(page.locator('[data-shell="app"]')).toBeAttached({timeout: 40_000});
  await page.waitForLoadState('networkidle');
  const kpis = page.locator('.ui-kpis');
  if (await kpis.count()) await expect(kpis.first()).toHaveAttribute('data-kpi-ready', 'true', {timeout: 40_000});
}

/** One line per distinct token and text. */
export const report = (rows: Finding[]) => [...new Map(rows.map(r => [`${r.token}|${r.text}`, `${r.token}  @ ${r.where}: "${r.text}"`])).values()];
