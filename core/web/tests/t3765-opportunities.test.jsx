// T-3765 (the opportunity board, wired to Ideas and Home): the words of GET /api/ideas/opportunities. Behaviour and words, not
// pixels; SIMULATED rows. Fails on the old code: there was no opportunities read, section or Home line.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {OPPORTUNITIES_PATH, boardView, distanceText, gradeWord, homeLine} from '../components/opportunities/opportunities-model.js';
import {OpportunitiesBody} from '../components/opportunities/OpportunitiesBoard.jsx';
import {deskCard} from '../components/dashboard/pickCards.jsx';
import {screenGuardHits} from '../lib/plain-words';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const row = (name, grade, distance_pct, why_not = null, side = 'CE') => ({name, side, grade, distance_pct, why_not, family: 'F'});
const BODY = {state: 'READY', label: 'DECISION SUPPORT / UNCALIBRATED ORDER: not a forecast', scope: "The scanner's list of F&O stocks nearest a watch level (not every instrument)",
  sample: {scanned: 180, universe: 200, listed: 3}, grades_note: 'Grades are the Backtest page evidence grades.',
  ranked: [row('AAA', 'SMALL EDGE', 0.2), row('CCC', 'SMALL EDGE', 2.5, 'price is not yet near its trigger')],
  unproven: [row('BBB', 'NO EDGE', 0, 'its rule family has not shown an edge (no edge)', 'PE')], near: ['AAA'], silence: null};

describe('the opportunity board words', () => {
  it('reads the one path and says every grade in the Backtest page words, an unknown grade never as an edge', () => {
    expect(OPPORTUNITIES_PATH).toBe('/api/ideas/opportunities');
    expect(['PROVEN', 'SMALL EDGE', 'NO EDGE', 'NOT TESTED', 'weird', undefined].map(gradeWord))
      .toEqual(['Proven', 'Small edge', 'No edge yet', 'Not tested', 'Not tested', 'Not tested']);
    expect([0.2, 0, null, -0.4].map(distanceText)).toEqual(['0.20% from its trigger', 'at its trigger', 'trigger not read', '0.40% from its trigger']);
  });

  it('keeps the served order, shows the sample size and folds the unproven group under the ranked rows', () => {
    const view = boardView(BODY);
    expect(view.ranked.map(r => r.name)).toEqual(['AAA', 'CCC']);
    expect(view.unproven.map(r => r.name)).toEqual(['BBB']);
    expect(view.sample).toBe('3 names listed of 180 scanned');
    const html = renderToStaticMarkup(<OpportunitiesBody view={view} />);
    expect(html.indexOf('opportunities-ranked')).toBeLessThan(html.indexOf('opportunities-unproven'));
    expect(html).toContain('<details data-testid="opportunities-unproven"');          // grey group, folded (no open attribute)
    expect(html).not.toMatch(/<details[^>]* open/);
    expect(text(html)).toContain('0.20% from its trigger');
    expect(text(html)).toContain('Decision support, an order not yet calibrated: not a forecast');
    expect(screenGuardHits(text(html))).toEqual([]);                                   // no internal code, path or ISO date on screen
  });

  it('says when the bar that just closed is big for this time of day, in the words the server gave', () => {
    const view = boardView({...BODY, ranked: [{...BODY.ranked[0], unusual: ['volume 5,000 is above 95% of this time of day over the last 20 sessions']}, BODY.ranked[1]]});
    const html = renderToStaticMarkup(<OpportunitiesBody view={view} />);
    expect(text(html)).toContain('Unusual for this time of day: volume 5,000 is above 95%');
    expect(html.match(/opportunity-unusual/g)).toHaveLength(1);                          // only the flagged name
  });

  it('says how the day is moving across sectors and how each name moved against its own sector, in points', () => {
    const view = boardView({...BODY, day_shape: ['Since yesterday\'s close: all together: 2 of 11 sectors moving against the index'],
      ranked: [{...BODY.ranked[0], strength: '+0.80 points against its sector since yesterday\'s close'}, BODY.ranked[1]]});
    const shown = text(renderToStaticMarkup(<OpportunitiesBody view={view} />));
    expect(shown).toContain('all together: 2 of 11 sectors moving against the index');
    expect(shown).toContain('+0.80 points against its sector since yesterday');
    expect(renderToStaticMarkup(<OpportunitiesBody view={boardView(BODY)} />)).not.toContain('opportunities-day-shape');
  });

  it('points to the silence card when nothing verified is near a trigger, and says so before the first scan', () => {
    const quiet = boardView({...BODY, ranked: [], near: [], silence: 'Nothing verified is near a trigger right now. The silence card says why no alert has come.'});
    const html = renderToStaticMarkup(<OpportunitiesBody view={quiet} />);
    expect(html).toContain('opportunities-silence');
    expect(html).toContain('opportunities-no-ranked');
    expect(text(renderToStaticMarkup(<OpportunitiesBody view={boardView({state: 'NONE', note: 'Built from the 5-minute closes'})} />))).toContain('Built from the 5-minute closes');
  });

  it('draws Home\'s one line only once the read has answered, naming the near names or saying none is near', () => {
    expect(homeLine(null)).toBeNull();
    expect(homeLine(BODY).text).toBe('Opportunities: 1 verified name near a trigger (AAA)');
    expect(homeLine({...BODY, near: []}).text).toBe('Opportunities: nothing verified is near a trigger');
    expect(homeLine({state: 'NONE'}).text).toContain('once the market is scanning');
    const withLine = renderToStaticMarkup(deskCard({desk: {count: 0}, opportunities: BODY}).body);
    const without = renderToStaticMarkup(deskCard({desk: {count: 0}}).body);
    expect(text(withLine)).toContain('Opportunities: 1 verified name near a trigger (AAA)');
    expect(without).not.toContain('home-opportunities');
  });
});
