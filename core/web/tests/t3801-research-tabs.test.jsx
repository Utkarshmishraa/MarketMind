// @vitest-environment node
// T-3801 (owner 17 Nov 2026: "jump risk and companies page are empty"): Research › Jump risk and Research › Companies.
// Fixture: tests/fixtures/t3801-research.json, built by the REAL server writers and reads (core/ideas/tests/
// t3801_web_fixture.py; a Python test checks it is current), so these tests see the real shapes. Behaviour only (no
// pixels): the ranked table, a name's measured figures with their window and sample, the model only where the server
// shows it, the honest empty states (what is missing, which job fills it, when it last ran and runs next), each company
// figure with its source and the AI label, safe links, no internal code on screen, and that both tabs replace "Being
// built". Fails on the old code: both tabs rendered the Being built placeholder and none of these modules existed.
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {jumpRiskCards} from '../components/research/JumpRiskTab';
import {companiesCards, companyCard} from '../components/research/CompaniesTab';
import {measuredRows, modelBlock, tableRows} from '../components/research/jump-risk-model';
import {listRows, orderRows, ratioRows, setupLines, sourceOf} from '../components/research/companies-model';
import {lastRunWords, nextRunWords} from '../components/research/job-words';
import {screenGuardHits} from '../lib/plain-words';

const F = JSON.parse(readFileSync(new URL('./fixtures/t3801-research.json', import.meta.url), 'utf8'));
const html = cards => cards.map(c => renderToStaticMarkup(<>{c.body}{c.footer}</>)).join(' ');
const text = markup => markup.replace(/<[^>]+>/g, ' ').replace(/&#x27;|&quot;|&amp;/g, ' ');
const withModel = () => ({...F.jump, rows: F.jump.rows.map(r => (r.symbol === 'NIFTY' ? {...r, model: F.model_long} : r))});

describe('Research › Jump risk', () => {
  it('ranks the largest share of movement from jumps first and says not enough data where true', () => {
    const rows = tableRows(F.jump);
    expect(rows.map(r => r.name)).toEqual(['NIFTY 50', 'RELIANCE', 'TINY']);
    expect(rows[0]).toMatchObject({segment: 'Index', enough: true, sample: '250 returns'});
    expect(rows[0].worstGap).toBeLessThanOrEqual(-8);   // 20 Nov 2026: the worst gap is a simple percent move now (it was a log return shown as %), the fixture's is exactly -8.0
    expect(rows[2]).toMatchObject({enough: false, jumpShare: null, sample: 'Not enough data (59 of 120 returns)'});
  });

  it("shows a name's measured figures, each tagged measured, with its window and dates in words", () => {
    const rows = measuredRows(F.jump.rows[0]);
    const by = Object.fromEntries(rows.map(r => [r.key, r]));
    expect(rows.every(r => r.tag === 'Measured')).toBe(true);
    expect(by.gap.value).toMatch(/^−8\.\d\d% on \w{3} \d+ \w{3}$/);
    expect(by.count.value).toContain('in 250 sessions');
    expect(by.vol.value).toContain('of the 230 earlier 20-session values');   // review: the value now is not its own history
    expect(measuredRows(F.jump.rows[2])[0]).toMatchObject({label: 'Not enough data'});
    const cards = jumpRiskCards(F.jump, null, () => {});
    expect(cards.map(c => c.id)).toEqual(['jump-table', 'jump-name', 'jump-model']);
    const shown = text(html(cards));
    expect(shown).toContain('Measured: 250 day returns');
    expect(shown).toContain('(window 250 sessions)');
    expect(shown).toContain('Asked for the session of Tue 17 Nov; the newest stored day bars are of Sat 27 Jun.');
    expect(screenGuardHits(shown)).toEqual([]);
  });

  it('lists a split or bonus day it left out, with why, and never as a jump', () => {
    const reliance = F.jump.rows.find(r => r.symbol === 'RELIANCE');
    const rows = measuredRows(reliance);
    const out = rows.find(r => r.key.startsWith('out-'));
    expect(out).toEqual({key: 'out-2026-01-29', label: 'Left out: Thu 29 Jan', value: 'NSE adjusted its F&O contracts that day'});
    expect(out.tag).toBeUndefined();
    expect(rows.find(r => r.key === 'gap').value).not.toContain('29 Jan');
  });

  it('shows the model only where the server marks it shown, labelled modelled; otherwise why not', () => {
    expect(modelBlock(F.jump.rows[0])).toEqual({shown: false, why: expect.stringContaining('Model figures not shown: model confidence')});
    expect(modelBlock(F.jump.rows[1])).toBeNull();                       // RELIANCE: never fitted
    const block = modelBlock(withModel().rows[0]);
    expect(block.shown).toBe(true);
    expect(block.rows.every(r => r.tag === 'Modelled')).toBe(true);
    expect(block.basis).toContain('2699 day returns');
    const shown = text(html(jumpRiskCards(withModel(), 'NIFTY', () => {})));
    expect(shown).toContain('Modelled: Merton jump model');
    expect(screenGuardHits(shown)).toEqual([]);
  });

  it('a picked name gets its own card', () => {
    const cards = jumpRiskCards(F.jump, 'RELIANCE', () => {});
    expect(cards.map(c => c.id)).toEqual(['jump-table', 'jump-name']);
    expect(cards[1].title).toBe('RELIANCE: jump risk');
  });

  it('with nothing stored says what is missing, which job fills it and when it runs', () => {
    const cards = jumpRiskCards(F.jump_empty, null, () => {});
    expect(cards.map(c => c.id)).toEqual(['jump-empty']);
    const shown = text(html(cards));
    expect(shown).toContain('The jump-risk store does not exist yet');
    expect(shown).toContain('Not run on this machine yet');
    expect(shown).toContain('After the close of Wed 18 Nov, from 16:00 IST');
    expect(screenGuardHits(shown)).toEqual([]);
  });
});

describe('Research › Companies', () => {
  it('T-4313: when every Figures cell is 0 the page says no company has a figure yet, and that stopped sources are listed', () => {
    const none = {...F.companies, companies: F.companies.companies.map(c => ({...c, facts: 0})), sources_disabled: [{source: 'NSE', reason: 'disabled'}, {source: 'BSE', reason: 'disabled'}]};
    const shown = text(html(companiesCards(none, {})));
    expect(shown).toContain('No company has a stored figure yet: 2 sources are switched off or refused our reader');
    const some = {...F.companies, companies: F.companies.companies.map((c, i) => ({...c, facts: i + 1}))};
    expect(text(html(companiesCards(some, {})))).not.toContain('No company has a stored figure yet');
  });
  it('lists the companies the store holds with their counts and a search', () => {
    expect(listRows(F.companies)).toEqual([expect.objectContaining({symbol: 'BEL', name: 'Bharat Electronics Limited',
      documents: 3, facts: 4, orders: 1, news: 1})]);
    expect(listRows(F.companies, 'bharat')).toHaveLength(1);
    expect(listRows(F.companies, 'zzz')).toHaveLength(0);
  });

  it('gives every figure its source document and date and labels what the AI read', () => {
    const card = companyCard(F.company, 'BEL');
    const shown = renderToStaticMarkup(<>{card.body}{card.footer}</>);
    expect(card.title).toBe('Bharat Electronics Limited (BEL)');
    expect(shown).toContain('href="https://nsearchives.test/bel-q2.pdf"');
    expect(shown).toContain('Q2 results (NSE (exchange archive), Tue 3 Nov)');
    expect(shown).not.toContain('javascript:');                          // a hostile link is text only
    // review S1: an AI figure is never "confirmed", even when its number was found in the source
    expect(shown).toMatch(/Profit after tax · quarter to Wed 30 Sep, consolidated<\/dt><dd[^>]*>₹900\.0 cr · AI read, number found in the source; needs review <span[^>]*data-ai-label="on"/);
    expect(shown).toMatch(/EBIT · quarter to Wed 30 Sep, consolidated<\/dt><dd[^>]*>₹1,100\.0 cr · needs review <span[^>]*data-ai-label="on"/);
    expect(shown).toMatch(/Revenue · quarter to Wed 30 Sep, consolidated<\/dt><dd[^>]*>₹5,000\.0 cr · confirmed · </);
    expect(ratioRows(F.company).map(r => r.value)).toEqual(['25.0% (calculated from confirmed figures, confidence high)',
      'Not calculated: Profit after tax']);
    expect(orderRows(F.company)[0]).toMatchObject({ai: true, quote: 'orders worth Rs 569 crore'});
    expect(orderRows(F.company)[0].value).toContain('AI read, number found in the source; needs review');
    expect(sourceOf({url: 'javascript:alert(1)', title: 'x'}).href).toBeNull();
    expect(screenGuardHits(text(shown))).toEqual([]);
  });

  it('says what fills the page, when each job ran and what waits on the owner', () => {
    const cards = companiesCards(F.companies, {card: F.company});
    expect(cards.map(c => c.id)).toEqual(['companies-list', 'company', 'companies-setup']);
    expect(setupLines(F.companies)[0]).toContain('Investor-relations page not named yet for BEL, HAL');
    const shown = text(html(cards));
    expect(shown).toContain('Company filings refresh');
    expect(shown).toContain('Facts from stored news');
    // raw scheduler words and an exception text never reach the screen
    expect(shown).toContain('failed (the System page has the details)');
    expect(shown).toContain('put off to later (the System page has the details)');
    expect(shown).not.toMatch(/KeyError|not_before|DEFERRED|FAILED/);
    expect(screenGuardHits(shown)).toEqual([]);
  });

  it('with no store says so and still names the jobs', () => {
    const cards = companiesCards(F.companies_empty);
    expect(cards.map(c => c.id)).toEqual(['companies-empty', 'companies-setup']);
    const shown = text(html(cards));
    expect(shown).toContain('The company research store does not exist yet');
    expect(shown).toContain('Runs next');
    expect(screenGuardHits(shown)).toEqual([]);
  });
});

describe('job words', () => {
  it('says the last run and the next start in words', () => {
    expect(lastRunWords(F.jump.job)).toBe('Tue 17 Nov 16:32 IST, finished: Jump risk Tue 17 Nov: 3 names, 2 measured, 1 with not enough day bars');
    expect(lastRunWords({last_session: '2026-11-16', last_status: 'TIMEOUT', last_result: 'timeout 900s'}))
      .toBe('for the session of Mon 16 Nov, ran out of time (the System page has the details)');
    expect(lastRunWords(null)).toBe('Not run on this machine yet');
    expect(nextRunWords({next_run_at: null})).toContain('After the next session');
  });
});

describe('Research page', () => {
  it('opens the built tabs instead of the Being built placeholder', async () => {
    const {default: ResearchPage} = await import('../app/research/page.jsx');
    const {default: JumpRiskTab} = await import('../components/research/JumpRiskTab');
    const {default: CompaniesTab} = await import('../components/research/CompaniesTab');
    expect((await ResearchPage({searchParams: Promise.resolve({tab: 'jump-risk'})})).type).toBe(JumpRiskTab);
    expect((await ResearchPage({searchParams: Promise.resolve({tab: 'companies'})})).type).toBe(CompaniesTab);
  });
});
