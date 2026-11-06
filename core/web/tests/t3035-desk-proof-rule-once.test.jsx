// T-3035 (live 6 Nov 07:03): the Desk's long "Proven idea types: none yet (each needs 30+ paper ideas...)" sentence stood
// under each Ready section (Index options, Stock options, Stocks). Fails on the old code: the lane line was the whole
// sentence in every section. Now: a few words per section, the rule one hover or press away, the book count once.
// SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {LaneNote} from '../components/desk/DeskList.jsx';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-06T04:30:00Z');
const RULE = 'Proven idea types: none yet (each needs 30+ paper ideas over 10+ trading days); every card is watch only';
const desk = (proven, book = {text: 'today: 26 bullish / 1 bearish'}) => M.buildDesk({session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: [], book, proven_types: proven}}}, {now: NOW});
// the words on the card face: tags and their attributes (the hover text) left out
const face = el => renderToStaticMarkup(el).replace(/<[^>]*>/g, '').replace(/&amp;/g, '&').trim();
const sections = d => M.assetSections(d.lanes).map((s, i) => ({first: i === 0, lane: s.lanes.find(l => l.id === 'decide')}));

describe('T-3035 one short proof line per Ready section', () => {
  const none = desk({proven: [], text: RULE});
  it('every section says a few words; the rule is on no face; the book count stands once', () => {
    const faces = sections(none).map(({lane, first}) => face(<LaneNote lane={lane} first={first} />));
    expect(faces).toEqual(['Book today: 26 bullish / 1 bearish · None verified · proof rule ›', 'None verified · proof rule ›', 'None verified · proof rule ›']);
  });
  it('the full rule is one hover away on the proof rule button', () => {
    const {lane} = sections(none)[0];
    expect(renderToStaticMarkup(<LaneNote lane={lane} first />)).toContain('title="Proven idea types: none yet (each needs 30+ paper ideas');
    expect(lane.proofRule).toBe(RULE);
  });
  it('a proven type is counted; an unreadable record is not called none', () => {
    const one = desk({proven: [{label: 'Staged breakout (option buy)', n: 41}], text: 'Proven idea types: Staged breakout (option buy) 41 ideas'});
    expect(sections(one)[1].lane.proofShort).toBe('1 verified');
    const unknown = desk({proven: [], text: 'Proven idea types: unknown (the paper record could not be read); every card is watch only'});
    expect(sections(unknown)[1].lane.proofShort).toBe('Proof record not readable');
  });
  it('no answer from the server: no proof line is invented', () => {
    const {lane} = sections(desk(null, null))[1];
    expect(face(<LaneNote lane={lane} first={false} />)).toBe('');
  });
});
