// T-2971 (owner 5 Nov: "the buttons on the screens are bloated ... nothing should be bloated on any resolution"): the ONE
// measurement of every small control on a page (button, link drawn as a button, chip, tab, toggle, icon button, select,
// text box) and the ONE check of it against the control size config. The bounds are never numbers in a spec: they are
// the --ctl-* tokens of lib/ui-core/ui.css (read from the page, so the pointer's own values apply: a coarse pointer
// gets the touch floor, a mouse never does). Behaviour only: getBoundingClientRect and computed style, no screenshots.
import type {Page} from './test';

export type Control = {kind: 'button' | 'link-button' | 'chip' | 'tab' | 'icon' | 'field'; name: string; where: string;
  w: number; h: number; natural: number; lines: number; font: number; padX: number; padY: number; boxed: boolean};
export type SizeRules = {coarse: boolean; tap: number; h: number; chipH: number; tabH: number; fieldH: number; font: number;
  padX: number; padY: number; slack: number};

/** The control size config in force on this page (ui.css --ctl-* and --tap-min), in px. */
export async function sizeRules(page: Page): Promise<SizeRules> {
  return page.evaluate(() => {
    const probe = document.createElement('div');
    probe.style.cssText = 'position:absolute;visibility:hidden;pointer-events:none';
    document.body.appendChild(probe);
    const px = (v: string) => { probe.style.width = `var(${v})`; return parseFloat(getComputedStyle(probe).width) || 0; };
    const out = {coarse: matchMedia('(pointer: coarse)').matches, tap: px('--tap-min'), h: px('--ctl-h-max'), chipH: px('--ctl-chip-h-max'),
      tabH: px('--ctl-tab-h-max'), fieldH: px('--ctl-field-h-max'), font: px('--ctl-font-max'), padX: px('--ctl-pad-x-max'),
      padY: px('--ctl-pad-y-max'), slack: px('--ctl-fit-slack')};
    probe.remove();
    return out;
  });
}

/** Every visible small control on the page. A box that holds block content (a list row, a KPI tile, a card face, a heatmap
 *  tile) is a row, not a button, and is not measured here; nor is a link inside a sentence. */
export async function measureControls(page: Page): Promise<Control[]> {
  return page.evaluate(() => {
    const SEL = "button, a[href], summary, select, input:not([type='hidden'], [type='checkbox'], [type='radio'], [type='range'], [type='file']), [role='button'], [role='tab'], [role='switch'], [role='menuitemradio']";
    const out: Control[] = [];
    const seen = new Set<Element>();
    const num = (v: string) => parseFloat(v) || 0;
    const blockish = (d: string) => /^(block|flex|grid|table|list-item|flow-root)$/.test(d);
    for (const el of document.querySelectorAll<HTMLElement>(SEL)) {
      if (seen.has(el)) continue;
      seen.add(el);
      if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
      if (el.closest('.ui-sr, [aria-hidden="true"], .ui-drawer:not([data-open="true"]), [inert]')) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1 || r.bottom < 0 || r.right < 0 || r.left > innerWidth) continue;
      const cs = getComputedStyle(el);
      const tag = el.tagName.toLowerCase();
      const isLink = tag === 'a';
      if (isLink && cs.display === 'inline') continue;   // a link in a sentence
      // a row-sized target: it holds block-level children with text (two lines by design: KPI tile, list row, card face)
      const rowLike = [...el.querySelectorAll<HTMLElement>('*')].some(c => c.textContent!.trim() && blockish(getComputedStyle(c).display)
        && c.getBoundingClientRect().width > 0) || el.matches('.ui-kpi, .ui-card-title, .ui-fold-head, [data-row], [data-tile]');
      if (rowLike) continue;
      const painted = (v: string) => Boolean(v) && v !== 'none' && !/rgba\(0, 0, 0, 0\)|transparent/.test(v);
      const boxed = num(cs.borderTopWidth) > 0 || painted(cs.backgroundColor);
      const text = (el.innerText || (el as HTMLInputElement).value || '').trim().replace(/\s+/g, ' ');
      const field = tag === 'select' || tag === 'input' || tag === 'textarea';
      const chip = el.matches('.ui-chip, [data-chip], .ui-badge');
      const tab = el.matches('[role="tab"], .ui-tab, .ui-tab-more');
      const icon = !field && text.length <= 2;
      if (isLink && !boxed && !chip && !tab && !icon) continue;   // a plain block link (a list entry), not drawn as a button
      const kind: Control['kind'] = field ? 'field' : chip ? 'chip' : tab ? 'tab' : icon ? 'icon' : isLink ? 'link-button' : 'button';
      // the natural width: its content's own extent plus padding and border (what it needs, before any stretch)
      const range = document.createRange();
      range.selectNodeContents(el);
      const rects = [...range.getClientRects()].filter(b => b.width > 0.5 && b.height > 4);
      const content = rects.length ? Math.max(...rects.map(b => b.right)) - Math.min(...rects.map(b => b.left)) : 0;
      const frame = num(cs.paddingLeft) + num(cs.paddingRight) + num(cs.borderLeftWidth) + num(cs.borderRightWidth);
      // T-3185: a header chip below its fold width draws its short words on ::before (data-short) with its own text at font
      // size 0, so a Range sees no words: what it needs, and its font, are then those of the words on screen
      const before = getComputedStyle(el, '::before');
      const drawnBefore = el.hasAttribute('data-short') && num(cs.fontSize) === 0 && before.content !== 'none';
      const natural = Math.max(content + frame, drawnBefore ? num(before.width) + frame : 0, num(cs.minWidth) || 0);
      // lines of the label: distinct line boxes of its text (a wrapped label has two or more)
      const tops = new Set<number>();
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        if (!n.textContent!.trim()) continue;
        const tr = document.createRange();
        tr.selectNodeContents(n);
        for (const b of tr.getClientRects()) if (b.width > 0.5 && b.height > 4) tops.add(Math.round(b.top + b.height / 2));
      }
      // centres closer than half a line are one line (an icon glyph and its label sit a pixel or two apart)
      const lh = num(cs.lineHeight) || num(cs.fontSize) * 1.2;
      const centres = [...tops].sort((a, b) => a - b).filter((c, i, all) => i === 0 || c - all[i - 1] > lh / 2);
      const card = el.closest('[data-card]');
      const where = `${card ? `card ${card.getAttribute('data-card')}` : el.closest('header, [data-shell-bar]') ? 'header' : el.closest('nav') ? 'nav' : 'page'}`
        + ` ${tag}.${String(el.className).split(/\s+/).filter(Boolean).slice(0, 2).join('.').slice(0, 60)}`;
      out.push({kind, name: (el.getAttribute('aria-label') || text || tag).slice(0, 50), where, w: Math.round(r.width * 10) / 10,
        h: Math.round(r.height * 10) / 10, natural: Math.round(natural * 10) / 10, lines: centres.length, font: num(drawnBefore ? before.fontSize : cs.fontSize),
        padX: Math.max(num(cs.paddingLeft), num(cs.paddingRight)), padY: Math.max(num(cs.paddingTop), num(cs.paddingBottom)), boxed});
    }
    return out;
  });
}

/** The rules each control breaks (none: []). Height: no taller than its kind's bound, or the touch floor where one
 *  applies; width: no wider than its natural width (content + padding) plus the slack, or the touch floor; padding and
 *  font at most the tokens; a label on one line. A control drawn without a box (a text link, a disclosure line) has no
 *  face to look bloated: only its height and its one line count (its font is its sentence's). */
export function broken(c: Control, s: SizeRules): string[] {
  const why: string[] = [];
  const kindH = c.kind === 'chip' ? s.chipH : c.kind === 'tab' ? s.tabH : c.kind === 'field' ? s.fieldH : s.h;
  const maxH = Math.max(kindH, s.tap) + 0.5;
  if (c.h > maxH) why.push(`taller than ${Math.round(maxH)} px`);
  const maxW = Math.max(c.natural + s.slack, s.tap) + 0.5;
  if (c.boxed && c.kind !== 'field' && c.w > maxW) why.push(`stretched (${Math.round(c.natural)} px of content)`);
  if (c.kind !== 'field' && c.lines > 1) why.push(`label wraps (${c.lines} lines)`);
  if (c.boxed && c.font > s.font + 0.05) why.push(`font ${c.font} px > ${s.font}`);
  if (c.padX > s.padX + 0.05) why.push(`side padding ${c.padX} px > ${s.padX}`);
  if (c.padY > s.padY + 0.05) why.push(`top/bottom padding ${c.padY} px > ${s.padY}`);
  return why;
}
