// T-4238 (owner 19 Nov 2026): the Ideas page's owner-only "Channel ideas" card, as plain data. One studied Telegram option-alert channel
// is watched read-only (the owner's Chrome extension); each new idea of it is checked on OUR system and shown here with the evidence
// FIRST (is the entry still takeable, which of our rules fired on the same name, what the channel's measured record is for the same
// setup beside our own family's, what our recorded bars say after the day). Everything is measured on past ideas, labelled
// UNCALIBRATED, AI-labelled numbers: never a forecast, never an order. Pure functions over the served body; no fetching, no maths.
import {familyName} from '@/lib/plain-words';
import {percentOf, signedNumber} from '@/lib/ui-core/money.js';

export const CARD_TITLE = 'Channel ideas';
// T-4308 item 2 (live 20 Nov: 'UNCALIBRATED' stood alone, unexplained): the label says what it means in the same line
export const LABEL = 'AI · measured, UNCALIBRATED: its chances are not yet checked against results';
export const FOOTER = 'Read-only watch of one channel. Measured on past ideas, not a forecast: the channel\'s own posts and our rules\' modelled trades are different measures and are never added together. Nothing here places or approves a trade.';

const clock = (iso) => (String(iso || '').match(/T(\d{2}:\d{2})/) || [])[1] || '';
const sentence = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const EXPIRY = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const expiryText = (iso) => { const m = EXPIRY.exec(String(iso || '')); return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : ''; };

const TAKEABLE_TONE = {TAKEABLE: 'calm', ABOVE_ENTRY: 'act', STALE: 'act', STOP_PASSED: 'crit', TARGET_PASSED: 'act', NO_QUOTE: 'info', TRIGGER: 'info'};
const FIRST_EVENT = {
  target_first: 'the first target was touched before the stop',
  stop_first: 'the stop was touched before the first target',
  same_bar: 'the stop and the first target were both inside one minute (the order is not recorded)',
  neither: 'neither the stop nor the first target was touched',
};

/** "n ideas" with the interval: 42% (95% 39 to 45, 1,965 ideas). */
export function rateText(r) {
  if (!r || !r.n) return 'no ideas measured';
  const ci = r.ci95 ? `, 95% ${Math.round(r.ci95[0] * 100)} to ${Math.round(r.ci95[1] * 100)}` : '';
  return `${percentOf(r.rate)} (${r.n.toLocaleString('en-IN')} ideas${ci})${r.small_sample ? ', small sample' : ''}`;
}

/** The channel's measured record rows (two outcomes, both shown) and our families' records, side by side. */
export function chanceRows(win, channelRecord) {
  if (!win) return [];
  const rows = [];
  const ch = win.channel;
  if (ch && ch.ended_up) {
    const level = channelRecord?.shown?.level;
    rows.push({key: 'channel-ended', label: 'The channel, same kind of setup', value: `ended above their entry ${rateText(ch.ended_up)}`, tone: 'info',
      hint: `${level ? `Measured on ${level}. ` : ''}${channelRecord?.words || ''}`.trim()});
    rows.push({key: 'channel-booked', label: '', value: `booked above their entry at some point ${rateText(ch.booked_up)}`, tone: 'info'});
  } else {
    rows.push({key: 'channel-none', label: 'The channel, same kind of setup', value: channelRecord?.reason || 'not measured yet', tone: 'info'});
  }
  for (const o of win.ours || []) {
    const ci = o.ci95 ? `, 95% ${Math.round(o.ci95[0] * 100)} to ${Math.round(o.ci95[1] * 100)}` : '';
    rows.push({key: `ours-${o.family}-${o.side}`, label: `Our rule: ${familyName(o.family)}`, tone: 'info',
      value: `first target before the stop ${percentOf(o.t1_rate)} (${o.trades.toLocaleString('en-IN')} modelled trades${ci})${o.small_sample ? ', small sample' : ''}`});
  }
  return rows;
}

/** One channel idea as a card's content: a title, the evidence-first fact rows and their own post life. */
export function ideaView(item) {
  const ev = item.evidence || {};
  const c = item.contract || {};
  const map = ev.contract || {};
  const title = `${item.action === 'SELL' ? 'Sell' : 'Buy'} ${c.underlying} ${c.strike != null ? `${c.strike} ` : ''}${c.side}${map.expiry ? ` ${expiryText(map.expiry)}` : c.month ? ` ${sentence(c.month.toLowerCase())}` : ''}`;
  const rows = [];
  const t = ev.takeable;
  if (ev.state === 'ERROR') rows.push({key: 'error', label: 'Evidence', value: ev.reason, tone: 'act'});
  if (t) rows.push({key: 'takeable', label: 'Still takeable?', value: t.words, tone: TAKEABLE_TONE[t.verdict] || 'info'});
  if (map.state && map.state !== 'OK') rows.push({key: 'contract', label: 'Contract', value: map.reason, tone: 'info'});
  else if (map.basis && map.basis !== 'the posted month and day') rows.push({key: 'contract', label: 'Contract', value: `Matched on ${map.basis}.`, tone: 'info'});
  rows.push(...chanceRows(ev.win_chance, ev.channel_record));
  const fam = ev.our_families;
  if (Array.isArray(fam)) {
    rows.push({key: 'ours', label: 'Our rules on this name', tone: fam.length ? 'act' : 'calm',
      value: fam.length ? fam.map((f) => `${familyName(f.family)} (${Math.abs(f.minutes_from_post)} min ${f.minutes_from_post < 0 ? 'before' : 'after'}${f.same_side === false ? ', other side' : ''})`).join('; ')
        : 'none fired within 15 minutes'});
  }
  const a = item.after_day;
  if (a && a.state === 'OK') {
    rows.push({key: 'after', label: 'After the day, our bars', tone: 'info',
      value: `${sentence(FIRST_EVENT[a.first_event] || '')}. Best ${signedNumber(a.best?.pct, 1, '%')}, worst ${signedNumber(a.worst?.pct, 1, '%')} against their entry${a.at_their_exit ? `; at their exit ${signedNumber(a.at_their_exit.pct, 1, '%')}` : ''}.`});
  } else if (a && a.reason) rows.push({key: 'after', label: 'After the day, our bars', value: sentence(a.reason), tone: 'info'});
  const own = [];
  if (item.entry != null) own.push(`entry ${item.entry}`);
  if (item.stop != null) own.push(`stop ${item.stop}`);
  if (item.targets?.length) own.push(`targets ${item.targets.join(' / ')}`);
  rows.push({key: 'theirs', label: 'Their idea', value: `${own.join(', ') || 'no levels read'} at ${clock(item.idea_time)}`, tone: 'calm'});
  rows.push({key: 'life', label: 'Their post since', value: sentence(`${item.outcome || 'no closing post'}${item.closed && item.close_price != null ? ` at ${item.close_price}` : ''}`), tone: 'calm'});
  return {key: item.trade_id, title, time: clock(item.idea_time), rows, flags: item.flags || []};
}

/** The card's whole content from the served body; null = draw nothing (off, or not the owner's to see). */
export function channelView(body) {
  if (!body) return null;
  const status = body.status || {};
  const items = (body.items || []).map(ideaView);
  if (status.state === 'OFF' && !items.length) return null;
  return {title: CARD_TITLE, label: LABEL, line: status.line || '', items, footer: FOOTER,
    empty: items.length ? '' : (status.state === 'WATCHING' ? 'No new idea from the channel yet today.' : '')};
}

/** One line for Research: the day's report row in words (counts, the day's hit counts, how many were takeable). */
export function reportLine(report) {
  if (!report) return null;
  const n = report.ideas?.total ?? 0;
  const r = report.channel_result || {};
  const b = report.our_bars || {};
  const parts = [`${n} idea${n === 1 ? '' : 's'}`, `${report.takeable?.takeable_at_post ?? 0} still takeable at the post`];
  if (r.priced) parts.push(`${r.ended_up} of ${r.priced} priced ended above their entry`);
  if (b.judged) parts.push(`our bars: ${b.target_first} first target first, ${b.stop_first} stop first`);
  if (report.posts?.unknown) parts.push(`${report.posts.unknown} post${report.posts.unknown === 1 ? '' : 's'} not understood`);
  return `Channel ideas that day: ${parts.join('; ')}. ${report.words || ''}`.trim();
}
