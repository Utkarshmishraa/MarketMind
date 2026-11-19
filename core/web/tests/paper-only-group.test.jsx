// Owner 19 Nov 2026 (21:00): the rules that lost on the record are paper only. Ideas shows them under their own group,
// Paper only, each with its measured record, and says once what promotion takes; the three bands are unchanged and the
// group is there only while it has a row. A sent card that is still running stays where it is (served by the server's
// standing_rows, core/ideas/tests/test_family_standing.py). Fixed SIMULATED rows, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import DeskRows from '../components/desk/DeskRows';
import {deskSections, screenStrings} from '../components/desk/desk-view-model';
import {paperHead} from '../components/desk/paper-only';
import {cardDetail, cardRow} from '../components/backtesting/day-review';

const NOW = Date.parse('2026-11-20T10:34:00+05:30');
const STANDING = {label: 'Paper only: no edge yet', source: 'owner', gate: 'Does not pass the gate yet',
  record: '138 ideas, 17 % reached target 1, −₹1,024 per lot after costs, no edge',
  promote: 'Needs a variant with a positive result after costs on later days: at least 30 priced ideas over 10 or more trading days.'};
const paper = (key, label) => ({key, band: 'watch', group: 'stock_option', kind: 'idea', label, status: 'Paper', numbers: [],
  lines: [STANDING.record], paper_standing: STANDING, idea_kind: 'stock_options', underlying: 'BSE', side: 'put'});
const watch = {key: 'idea:w', band: 'watch', group: 'stock_option', kind: 'idea', label: 'Buy CDSL NOV 1460 CE', status: 'Watch', numbers: []};
const ready = {key: 'idea:r', band: 'act', part: 'take', group: 'stock_option', kind: 'idea', label: 'Buy BSE NOV 4000 CE', status: 'Ready', numbers: []};

describe('Ideas: the Paper only group (owner 19 Nov 2026)', () => {
  it('has its own group after the three, only while a paper only row exists, and never takes a Take now row', () => {
    const sections = deskSections({rows: [ready, watch, paper('idea:p1', 'Buy BSE NOV 4000 PE')]});
    expect(sections.map(s => [s.id, s.title, s.rows.map(r => r.key)])).toEqual([
      ['act', 'Act now', ['idea:r']], ['watch', 'Watch', ['idea:w']], ['info', 'Info', []], ['paper', 'Paper only', ['idea:p1']]]);
    expect(deskSections({rows: [ready, watch]}).map(s => s.id)).toEqual(['act', 'watch', 'info']);   // no row: no group
  });
  it('a paper only row the server ever placed in Act now still waits in the Paper only group', () => {
    const [, , , group] = deskSections({rows: [{...paper('idea:p2', 'Buy BSE NOV 4000 PE'), band: 'act'}]});
    expect(group.id).toBe('paper');
  });
  it('shows each row with its measured record and says once what promotion takes', () => {
    const html = render(<DeskRows sections={deskSections({rows: [paper('idea:p1', 'Buy BSE NOV 4000 PE'), paper('idea:p3', 'Buy PNB NOV 100 PE')]})}
      now={NOW} selected={null} onSelect={() => {}} />);
    const group = html.slice(html.indexOf('data-testid="desk-band-paper"'));
    expect(group).toContain('138 ideas, 17 % reached target 1, −₹1,024 per lot after costs, no edge');
    expect(group).toContain('Paper only: no edge yet');
    expect(group.split('Needs a variant with a positive result').length - 1).toBe(1);   // the promotion line once, in the head
    expect(group).toContain('they send no alert') ;
  });
  it('the Day review card says Paper only with its record and what promotion takes', () => {
    const card = {idea_id: 'P', state: 'watch_only', state_words: 'Paper only: no edge yet', outcome: {group: 'stop'}, levels: {},
      paper_only: {label: 'Paper only: no edge yet', record: STANDING.record, promote: STANDING.promote, gate: STANDING.gate}};
    const facts = cardDetail(card).facts;
    expect(cardRow(card).state).toBe('Paper only: no edge yet');
    expect(facts.find(f => f[0] === 'In Ideas')[1]).toBe('Paper only: no edge yet');
    expect(facts.find(f => f[0] === 'Paper only record')[1]).toBe(STANDING.record);
    expect(facts.find(f => f[0] === 'To be promoted')[1]).toBe(STANDING.promote);
    expect(cardDetail({...card, paper_only: undefined, state_words: 'Watch only'}).facts.map(f => f[0])).not.toContain('Paper only record');
  });
  it('the words the page draws carry no ticket number or internal code', () => {
    const body = {rows: [paper('idea:p1', 'Buy BSE NOV 4000 PE')]};
    const words = screenStrings(body, NOW).join(' ');
    expect(words).toContain('Paper only');
    expect(words).not.toMatch(/\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/);
    expect(paperHead({rows: []})).toBeNull();
  });
});
