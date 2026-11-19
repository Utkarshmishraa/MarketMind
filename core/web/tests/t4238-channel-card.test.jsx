// @vitest-environment node
// T-4238 (owner 19 Nov 2026): the Ideas page's owner-only Channel ideas card and Research's one report line, from the body the AI service
// serves (shape of ai/tests/test_channel_watch_chain.py: synthetic ideas, invented numbers). Behaviour only (no pixels): evidence first,
// both measured records side by side with their sample size and "small sample", the AI and UNCALIBRATED labels, our rules in plain
// words, nothing drawn when the watch is off, no internal code or ISO date on screen.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {channelGridCard} from '../components/desk/ChannelIdeas';
import {CARD_TITLE, FOOTER, channelView, ideaView, rateText, reportLine} from '../components/desk/channel-ideas-model';
import {screenGuardHits} from '../lib/plain-words';

const ended = {n: 1965, up: 817, rate: 0.4158, ci95: [0.3939, 0.4381], small_sample: false};
const booked = {n: 2019, up: 1285, rate: 0.6364, ci95: [0.6149, 0.6574], small_sample: false};
const item = (over = {}) => ({
  trade_id: 'C20261119-101', idea_time: '2026-11-19T09:36:00+05:30', action: 'BUY', contract: {underlying: 'NIFTY', strike: 23200, side: 'CE', month: 'NOV'},
  entry: 184, stop: 160, targets: [205, 220, 260], outcome: 'book profit', closed: true, close_price: 204.4, flags: [],
  evidence: {
    label: 'AI', contract: {state: 'OK', expiry: '2026-11-25', basis: 'the posted month and day'},
    takeable: {verdict: 'TAKEABLE', words: 'The ask 185.5 is +0.8% against their entry 184 (within 3%): still takeable.'},
    our_families: [{family: 'INDEX_BREAKOUT', minutes_from_post: 4, same_side: true}],
    channel_record: {shown: {level: 'instrument and side'}, words: 'measured on the channel\'s own posts, not a forecast'},
    win_chance: {label: 'UNCALIBRATED', channel: {ended_up: ended, booked_up: booked}, ours: [{family: 'INDEX_BREAKOUT', side: 'CE', trades: 19243, t1_rate: 0.2044, ci95: [0.1989, 0.2099], small_sample: false}]},
  },
  after_day: {state: 'OK', first_event: 'target_first', best: {pct: 14.13}, worst: {pct: -0.54}, at_their_exit: {pct: 11.09}},
  ...over,
});
const body = (items, state = 'WATCHING') => ({label: 'AI', day: '2026-11-19', items, status: {state, line: 'The Chrome extension is reading the channel.'}});

describe('T-4238 a channel idea as evidence first', () => {
  const view = ideaView(item());
  const keys = view.rows.map((r) => r.key);

  it('titles it in words and orders the rows: takeable, the two records, our rules, after the day, then their own idea and post', () => {
    expect(view.title).toBe('Buy NIFTY 23200 CE 25 Nov');
    expect(view.time).toBe('09:36');
    expect(keys).toEqual(['takeable', 'channel-ended', 'channel-booked', 'ours-INDEX_BREAKOUT-CE', 'ours', 'after', 'theirs', 'life']);
  });

  it('shows the channel\'s record and our rule\'s record side by side, each with its interval and sample, never added', () => {
    const rows = Object.fromEntries(view.rows.map((r) => [r.key, r]));
    expect(rows['channel-ended'].value).toBe('ended above their entry 42% (1,965 ideas, 95% 39 to 44)');
    expect(rows['channel-booked'].value).toBe('booked above their entry at some point 64% (2,019 ideas, 95% 61 to 66)');
    expect(rows['channel-ended'].hint).toContain('instrument and side');
    expect(rows['ours-INDEX_BREAKOUT-CE'].label).toMatch(/^Our rule: Index breakout/i);
    expect(rows['ours-INDEX_BREAKOUT-CE'].value).toBe('first target before the stop 20% (19,243 modelled trades, 95% 20 to 21)');
    expect(rows.ours.value).toMatch(/^Index breakout.* \(4 min after\)$/i);
  });

  it('says small sample, no measurement, other side and none fired in plain words', () => {
    expect(rateText({n: 12, rate: 0.5, ci95: [0.25, 0.75], small_sample: true})).toBe('50% (12 ideas, 95% 25 to 75), small sample');
    expect(rateText({n: 0, rate: null, ci95: null})).toBe('no ideas measured');
    const bare = ideaView(item({evidence: {contract: {state: 'UNMAPPED', reason: 'a future: the option evidence does not apply'}, takeable: {verdict: 'NO_QUOTE', words: 'No quote was read for this contract; nothing is claimed about its price.'},
      our_families: [], channel_record: {state: 'NOT_BUILT', reason: 'no measured record is built yet'}, win_chance: {channel: null, ours: []}}, after_day: null}));
    const rows = Object.fromEntries(bare.rows.map((r) => [r.key, r]));
    expect(rows['channel-none'].value).toBe('no measured record is built yet');
    expect(rows.ours.value).toBe('none fired within 15 minutes');
    expect(rows.contract.value).toBe('a future: the option evidence does not apply');
    expect(rows.takeable.tone).toBe('info');
    const other = ideaView(item({evidence: {...item().evidence, our_families: [{family: 'INDEX_BREAKOUT', minutes_from_post: -2, same_side: false}]}}));
    expect(other.rows.find((r) => r.key === 'ours').value).toMatch(/\(2 min before, other side\)/);
  });

  it('marks a moved entry, a stale quote and a passed stop with their urgency, and a stale price is never worded as takeable', () => {
    for (const [verdict, tone] of [['ABOVE_ENTRY', 'act'], ['STALE', 'act'], ['STOP_PASSED', 'crit'], ['TAKEABLE', 'calm']]) {
      const v = ideaView(item({evidence: {...item().evidence, takeable: {verdict, words: 'x'}}}));
      expect(v.rows[0].tone, verdict).toBe(tone);
    }
  });

  it('reads the after-day check in words', () => {
    const after = view.rows.find((r) => r.key === 'after').value;
    expect(after).toBe('The first target was touched before the stop. Best +14.1%, worst −0.5% against their entry; at their exit +11.1%.');
    const none = ideaView(item({after_day: {state: 'NOT_JUDGED', reason: 'their entry is a trigger on the underlying, not a premium'}}));
    expect(none.rows.find((r) => r.key === 'after').value).toBe('Their entry is a trigger on the underlying, not a premium');
  });
});

describe('T-4238 the card', () => {
  it('draws nothing when the watch is off or there is no read, and a waiting line when it is on with nothing yet', () => {
    expect(channelView(null)).toBeNull();
    expect(channelView(body([], 'OFF'))).toBeNull();
    const waiting = channelView(body([], 'WATCHING'));
    expect(waiting.empty).toBe('No new idea from the channel yet today.');
    expect(channelView(body([], 'WAITING')).empty).toBe('');
    expect(channelView(body([item()], 'OFF')).items).toHaveLength(1);                   // ideas already kept still show
  });

  it('renders the labels, the facts and the footer; the newest few show and the rest open on request', () => {
    const view = channelView(body([item(), item({trade_id: 'b'}), item({trade_id: 'c'}), item({trade_id: 'd'})]));
    expect(view.title).toBe(CARD_TITLE);
    const card = channelGridCard(view, false, () => {});
    const html = renderToStaticMarkup(card.body);
    expect(html.match(/data-testid="channel-idea"/g)).toHaveLength(3);
    expect(html).toContain('Show all 4');
    expect(html).toContain('still takeable');
    expect(html).toContain('AI · measured, UNCALIBRATED');
    expect(renderToStaticMarkup(channelGridCard(view, true, () => {}).body).match(/data-testid="channel-idea"/g)).toHaveLength(4);
    expect(renderToStaticMarkup(card.footer)).toContain(FOOTER.slice(0, 40));
    expect(FOOTER).toMatch(/not a forecast/);
    expect(FOOTER).toMatch(/Nothing here places or approves a trade/);
    expect(card).toMatchObject({id: 'channel-ideas', urgency: 'info', count: 4});
  });

  it('puts no internal code, ticket id, API path or ISO date on screen', () => {
    const view = channelView(body([item()]));
    const text = renderToStaticMarkup(channelGridCard(view, true, () => {}).body).replace(/<[^>]+>/g, ' ');
    expect(screenGuardHits(text.replace(/UNCALIBRATED/g, 'uncalibrated'))).toEqual([]);
  });
});

describe('T-4238 the Research line', () => {
  const report = {ideas: {total: 3}, takeable: {takeable_at_post: 1}, channel_result: {priced: 1, ended_up: 1}, our_bars: {judged: 2, target_first: 1, stop_first: 1},
    posts: {unknown: 1}, words: 'Measured on 3 ideas of one day: a count, not a rate worth acting on.'};

  it('says the day in one plain line with its sample', () => {
    expect(reportLine(report)).toBe('Channel ideas that day: 3 ideas; 1 still takeable at the post; 1 of 1 priced ended above their entry; our bars: 1 first target first, 1 stop first; '
      + '1 post not understood. Measured on 3 ideas of one day: a count, not a rate worth acting on.');
    expect(reportLine(null)).toBeNull();
    expect(reportLine({ideas: {total: 1}, takeable: {}, words: 'w'})).toBe('Channel ideas that day: 1 idea; 0 still takeable at the post. w');
  });
});
