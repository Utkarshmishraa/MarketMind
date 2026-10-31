import {expect, type Locator, type Page} from '@playwright/test';

// T-1498 (owner 22 Oct: "tests check behaviour and what a trader needs; layout values live in one config"): layout
// specs assert RELATIONS between boxes (below, inside, not overlapping, the same size before and after a load), never
// pixel coordinates, so a padding or token change does not break a spec while a real overlap or overflow still does.
// One helper for every spec; the only number here is the measuring tolerance (sub-pixel rounding of boxes).
export const TOLERANCE_PX = 1;

/** Let layout, ResizeObserver and layout-shift observers process two browser paints without sleeping for a guessed time. */
export async function afterLayoutPaint(page: Page) {
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
}

export type Box = {x: number; y: number; width: number; height: number};
type Target = Locator | Box;
type Axis = 'x' | 'y' | 'both';

const show = (b: Box) => `{x ${Math.round(b.x)}, y ${Math.round(b.y)}, w ${Math.round(b.width)}, h ${Math.round(b.height)}}`;

/** The element's box; fails (with the element named) when it is not rendered. */
export async function boxOf(target: Target, name = 'element'): Promise<Box> {
  if (!('boundingBox' in target)) return target;
  const b = await target.boundingBox();
  expect(b, `${name} is rendered (has a box)`).not.toBeNull();
  return b!;
}

/** The viewport as a box (for "inside the screen"). */
export function viewport(page: Page): Box {
  const v = page.viewportSize();
  expect(v, 'the page has a viewport size').not.toBeNull();
  return {x: 0, y: 0, width: v!.width, height: v!.height};
}

/** ``lower`` starts at or below the bottom edge of ``upper`` (stacked, not overlapping). */
export async function expectBelow(lower: Target, upper: Target, what = 'below') {
  const [l, u] = [await boxOf(lower, 'lower'), await boxOf(upper, 'upper')];
  expect(l.y >= u.y + u.height - TOLERANCE_PX, `${what}: ${show(l)} starts at or under ${show(u)}`).toBe(true);
}

/** ``inner`` lies inside ``outer`` along ``axis`` (both by default). */
export async function expectInside(inner: Target, outer: Target, what = 'inside', axis: Axis = 'both') {
  const [i, o] = [await boxOf(inner, 'inner'), await boxOf(outer, 'outer')];
  const inX = i.x >= o.x - TOLERANCE_PX && i.x + i.width <= o.x + o.width + TOLERANCE_PX;
  const inY = i.y >= o.y - TOLERANCE_PX && i.y + i.height <= o.y + o.height + TOLERANCE_PX;
  expect(axis === 'x' ? inX : axis === 'y' ? inY : inX && inY, `${what}: ${show(i)} inside ${show(o)} (${axis})`).toBe(true);
}

/** The two boxes share no area (side by side or stacked, either way). */
export async function expectNoOverlap(a: Target, b: Target, what = 'not overlapping') {
  const [p, q] = [await boxOf(a, 'first'), await boxOf(b, 'second')];
  const apart = p.x >= q.x + q.width - TOLERANCE_PX || q.x >= p.x + p.width - TOLERANCE_PX
    || p.y >= q.y + q.height - TOLERANCE_PX || q.y >= p.y + p.height - TOLERANCE_PX;
  expect(apart, `${what}: ${show(p)} and ${show(q)}`).toBe(true);
}

/** Same left edge (and, with ``sameWidth``, the same width): one column. */
export async function expectAligned(a: Target, b: Target, what = 'one column', sameWidth = false) {
  const [p, q] = [await boxOf(a, 'first'), await boxOf(b, 'second')];
  const ok = Math.abs(p.x - q.x) <= TOLERANCE_PX && (!sameWidth || Math.abs(p.width - q.width) <= TOLERANCE_PX);
  expect(ok, `${what}: ${show(p)} and ${show(q)}`).toBe(true);
}

/** Two drawn boxes of the same size, e.g. a loading placeholder and the content that replaces it (no layout shift). */
export function expectSameSize(before: Box, after: Box, what = 'same size', dims: Array<'width' | 'height'> = ['width', 'height']) {
  expect(before.width > 0 && before.height > 0 && after.width > 0 && after.height > 0, `${what}: both drawn (${show(before)}, ${show(after)})`).toBe(true);
  expect(dims.every(d => Math.abs(before[d] - after[d]) <= TOLERANCE_PX), `${what}: ${show(before)} -> ${show(after)}`).toBe(true);
}

/** The box did not move (``slack`` px allowed for a row-height settle that cannot move a click off the control). */
export function expectSamePlace(before: Box, after: Box, what = 'same place', slack = TOLERANCE_PX) {
  expect(Math.abs(before.x - after.x) <= slack && Math.abs(before.y - after.y) <= slack, `${what}: ${show(before)} -> ${show(after)}`).toBe(true);
}

/** ``part`` takes at most ``fraction`` of ``whole`` along the width (R-108: a card is never a full-width band). */
export async function expectAtMostFraction(part: Target, whole: Target, fraction: number, what = 'not full width') {
  const [p, w] = [await boxOf(part, 'part'), await boxOf(whole, 'whole')];
  expect(p.width <= w.width * fraction + TOLERANCE_PX, `${what}: ${show(p)} is at most ${fraction} of ${show(w)}`).toBe(true);
}
