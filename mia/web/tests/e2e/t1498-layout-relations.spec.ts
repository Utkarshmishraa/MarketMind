import {test, expect} from './support/test';
import {boxOf, expectAligned, expectAtMostFraction, expectBelow, expectInside, expectNoOverlap, expectSamePlace, expectSameSize,
  viewport} from './support/layout-relations';

// T-1498: the one relation helper the layout specs share must fail on the defects they guard (an overlap, a box out
// of the screen, a placeholder that does not reserve its content's size), not only pass on good layouts. A static
// page, no backend and no clock.
const PAGE = `<body style="margin:0">
  <div id="top" style="position:absolute; left:0; top:0; width:300px; height:100px"></div>
  <div id="under" style="position:absolute; left:0; top:100px; width:300px; height:50px"></div>
  <div id="over" style="position:absolute; left:100px; top:50px; width:300px; height:100px"></div>
  <div id="wide" style="position:absolute; left:0; top:200px; width:500px; height:20px"></div>
</body>`;

test('the layout relations pass on good layouts and fail on the defects', async ({page}) => {
  await page.setViewportSize({width: 400, height: 300});
  await page.setContent(PAGE);
  const [top, under, over, wide] = ['#top', '#under', '#over', '#wide'].map(s => page.locator(s));
  await expectBelow(under, top);
  await expectAligned(under, top, 'one column', true);
  await expectNoOverlap(under, top);
  await expectInside(under, viewport(page));
  await expectAtMostFraction(top, viewport(page), 0.75);
  await expectInside(wide, viewport(page), 'inside vertically', 'y');
  await expect(expectBelow(over, top)).rejects.toThrow(/starts at or under/);
  await expect(expectNoOverlap(over, top)).rejects.toThrow(/not overlapping/);
  await expect(expectInside(wide, viewport(page), 'off the screen', 'x')).rejects.toThrow(/off the screen/);
  await expect(expectAtMostFraction(wide, viewport(page), 0.67)).rejects.toThrow(/not full width/);
  await expect(expectAligned(over, top)).rejects.toThrow(/one column/);
  const t = await boxOf(top);
  expectSameSize(t, {...t, x: 50});
  expect(() => expectSameSize(t, {...t, height: t.height + 30}, 'placeholder')).toThrow(/placeholder/);
  expect(() => expectSameSize(t, {...t, width: 0})).toThrow(/both drawn/);
  expectSamePlace(t, {...t, y: t.y + 2}, 'settle', 2);
  expect(() => expectSamePlace(t, {...t, x: t.x + 287}, 'jump')).toThrow(/jump/);
  await page.locator('#under').evaluate(el => { el.style.display = 'none'; });
  await expect(boxOf(under, 'the hidden box')).rejects.toThrow(/the hidden box is rendered/);
});
