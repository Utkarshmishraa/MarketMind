import type {Page} from '@playwright/test';

// T-1145 (owner 20 Oct: "configure our playwright more strictly ... clicking each action on page back and forth to
// observe the behaviour and layout shift"): one probe for every page's interaction sweep. From the moment it is
// installed it records layout shifts not caused by input (PerformanceObserver 'layout-shift'), elements torn down
// (MutationObserver) and card heights, so a test can require "this click changed nothing it should not have".
export async function installProbe(page: Page, cardSelector: string) {
  await page.evaluate((sel) => {
    type Stab = {cls: number; removed: string[]; heights: Record<string, number[]>};
    const w = window as unknown as {__stab: Stab};
    const cls = (n: Element) => {
      const c = (n as unknown as {className: unknown}).className;
      const text = typeof c === 'string' ? c : (c as {baseVal?: string})?.baseVal || '';
      return `${n.tagName.toLowerCase()}.${text.split(' ')[0]}`;
    };
    w.__stab = {cls: 0, removed: [], heights: {}};
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as Array<{hadRecentInput: boolean; value: number}>) if (!e.hadRecentInput) w.__stab.cls += e.value;
    }).observe({type: 'layout-shift', buffered: false});
    new MutationObserver(ms => {
      for (const m of ms) m.removedNodes.forEach(n => { if (n.nodeType === 1) w.__stab.removed.push(cls(n as Element)); });
    }).observe(document.body, {childList: true, subtree: true});
    // T-1145 RECURRING: widths too (the 20 Oct re-flow changed the page's columns, not any card's height)
    const sample = () => document.querySelectorAll(sel).forEach((c, i) => {
      const k = c.getAttribute('data-mi-card') || c.getAttribute('data-testid') || String(i);
      const r = c.getBoundingClientRect();
      (w.__stab.heights[k] ||= []).push(Math.round(r.height));
      (w.__stab.heights[`${k}:width`] ||= []).push(Math.round(r.width));
    });
    sample();
    document.querySelectorAll(sel).forEach(c => new ResizeObserver(sample).observe(c));
  }, cardSelector);
}

export async function readProbe(page: Page) {
  return page.evaluate(() => {
    const s = (window as unknown as {__stab: {cls: number; removed: string[]; heights: Record<string, number[]>}}).__stab;
    const jumps: Record<string, number> = {};
    for (const [k, hs] of Object.entries(s.heights)) {
      const d = Math.max(...hs) - Math.min(...hs);
      if (d > 2) jumps[k] = d;
    }
    return {cls: Number(s.cls.toFixed(4)), removed: s.removed, jumps};
  });
}
