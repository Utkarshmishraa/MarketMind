// T-2771: Tomorrow's watchlist (GET /premarket-plan `tomorrow_watchlist`) in words, ONE builder for the Desk card
// (components/desk/TomorrowWatchlist.jsx), the Dashboard card and the Morning brief line. Pure: no DOM, no fetch, no
// clock; the ideas service decides the picks, the window (before the open only), every number and every sentence.
// RESEARCH, advisory only: a pick is not an alert, an idea or an order.
// Owner 7 Nov 2026: the move since the list, against the call. The service decides the phase, the price and every word
// (ideas/tomorrow_watchlist_read.py live_pick); here it is only put in a line, with the shared number formats.
import {exactMoney, fixed, signedNumber} from './ui-core/money.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
type Body = Served | null | undefined;
const str = (v: unknown): string => (typeof v === 'string' ? v : v == null ? '' : String(v));
const list = (v: unknown): Served[] => (Array.isArray(v) ? v : []);

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** '−1.2 % since Fri close · with the call'; the sign and the word say it, never a colour alone. */
export function moveWords(m: Body): string {
  if (!m || !isNum(m.pct)) return '';
  return [`${signedNumber(m.pct, 1, ' %')} ${str(m.since)}`.trim(), str(m.word)].filter(Boolean).join(' · ');
}

/** One pick's live answer in lines. null before any answer. */
export function liveView(l: Body) {
  if (!l || typeof l !== 'object') return null;
  return {
    state: str(l.state),
    line: moveWords(l) || [str(l.note), str(l.word)].filter(Boolean).join(' · '),
    triggers: list(l.triggers).map(t => `Level ${fixed(t.level)}: ${str(t.state)}`),
  };
}

/** One pick's lines, in the words the ideas service made (ideas/tomorrow_watchlist_read.py plain_pick). */
export function pickView(p: Body, liveAnswer: Body = null) {
  const plain = (p && p.plain) || {};
  return {
    live: liveView(liveAnswer || (p && p.live)),
    symbol: str(p && p.symbol),
    direction: str(plain.direction),
    stretched: str(plain.stretched),
    runner: str(plain.runner),   // T-3780: a strong runner, kept and flagged (the service's words)
    stretch: str(plain.stretch),
    why: str(plain.why),
    whyAll: str(plain.why_all),
    trigger: str(plain.trigger),
    more: list(plain.also).map(str).filter(Boolean),
    record: str(plain.record),
    gapNote: str(p && p.gap_note),
    // owner 11 Nov 2026: the day's move the list ranked, and on the provisional list the owner's hold rule
    dayMove: str(plain.day_move),
    hold: str(plain.hold),
  };
}

/** How the last closed list did (`results`, ideas/tomorrow_watchlist_result.py). Every number and sentence is the
 *  service's; nothing is worked out here. null when there is nothing to draw. */
export function resultsView(results: Body) {
  if (!results || results.state !== 'READY') return null;
  return {
    title: str(results.title) || 'How the last list did',
    summary: str(results.summary && results.summary.text),
    overTime: str(results.over_time && results.over_time.text),
    overTimeRows: list(results.over_time && results.over_time.rows).map(r => str(r.text)).filter(Boolean),
    // T-3216: the ideas on the lists' names against every other idea, over the same lists (the service's sentence)
    groups: str(results.over_time && results.over_time.groups_text),
    asOf: [results.as_of, results.source].map(str).filter(Boolean).join(' · '),
    planNote: str(results.plan_note),
    picks: list(results.picks).map(r => ({
      symbol: str(r.symbol),
      verdict: str(r.verdict),
      word: str(r.verdict_word),
      move: r.move && isNum(r.move.pct) ? `${[str(r.move.call), moveWords(r.move)].filter(Boolean).join(' · ')} · ${str(r.move.at)}` : '',
      // owner 12 Nov 2026 (compact result tiles): the call's side and the move in % for chips; the sentence above is their title
      side: str(r.move && r.move.call).split(',')[0].trim(),
      movePct: r.move && isNum(r.move.pct) ? signedNumber(r.move.pct, 2, ' %') : '',
      moveWord: str(r.move && r.move.word),
      moveTone: !(r.move && isNum(r.move.pct)) || r.move.pct === 0 ? 'none' : r.move.pct > 0 ? 'gain' : 'loss',
      href: heatmapHref(r.symbol),
      text: str(r.verdict_text),
      also: list(r.also).map(str),
      ideas: str(r.ideas_text),
      metrics: list(r.metrics).map(m => ({label: str(m.label), value: str(m.value)})),
    })).filter(r => r.symbol),
  };
}

/** The list's view, or null before any read. ``desk``: the Desk shows it only while the service says so (before the
 *  list's session opens). ``live``: the page's live read (GET /premarket-plan/watchlist-live), used only for this list. */
type SectorOf = ((symbol: string) => unknown) | null;
export function watchlistView(block: Body, live: Body = null, sectorOf: SectorOf = null) {
  if (!block || typeof block !== 'object') return null;
  const moves: Served = live && live.target_session === block.target_session && live.picks ? live.picks : {};
  const items = list(block.picks).map(p => ({...pickView(p, moves[p && p.symbol]), row: pickRow(p, moves[p && p.symbol], sectorOf)}))
    .filter(i => i.symbol);
  return {
    title: str(block.title) || 'Tomorrow\'s watchlist',
    text: str(block.text) || 'Tomorrow\'s watchlist: not available',
    // the session it is for and the close it comes from, in the service's words
    heading: str(block.heading) || str(block.text) || 'Tomorrow\'s watchlist: not available',
    desk: block.desk_visible === true,
    tone: block.state === 'UPCOMING' ? '' : 'mute',
    label: str(block.label) || 'RESEARCH',
    items,
    gap: block.gap && block.gap.line ? str(block.gap.line) : '',
    previous: block.previous ? str(block.previous.text) : '',
    resultNote: str(block.results && block.results.note),
    results: resultsView(block.results),
    note: str(block.advisory),
    streamText: str(block.stream_list && block.stream_list.text),
    streamNames: list(block.stream_list && block.stream_list.names)
      .map(n => ({symbol: str(n && n.symbol), why: str(n && n.why)})).filter(n => n.symbol),
    // owner 11 Nov 2026: the in-session list for the next session, its overnight note, and what the after-close list changed
    provisional: block.provisional === true,
    overnight: str(block.overnight),
    changes: str(block.changes && block.changes.text),
  };
}

/** T-3216: the plain mark of an idea whose name is on its session's evening list ('On tonight's list (#3 of 12)'), from
 *  the fact the ideas service stamped when it saw the idea: a GET /ideas row's `on_list`, else the alert's own
 *  `payload.detail.on_tonights_list`; '' when it is not on the list. A label only. */
export function onListLine(idea: Body, alert: Body = null): string {
  const fact = (idea && idea.on_list) || (alert && alert.payload && alert.payload.detail && alert.payload.detail.on_tonights_list);
  return fact && typeof fact === 'object' ? str(fact.label) : '';
}

/** The Dashboard heatmap focused on one stock and its sector (owner 12 Nov 2026). */
export const heatmapHref = (symbol: unknown): string => `/home?heatmap=${encodeURIComponent(str(symbol))}`;

const sideOf = (p: Body): 'PE' | 'CE' => (str(p && p.plain && p.plain.direction).startsWith('PE') ? 'PE' : 'CE');

/** Owner 12 Nov 2026: one pick's row everywhere the Dashboard lists picks: name, sector, the CE / PE level, the price now
 *  (off-market: the last close with its time), its change against the previous close (₹ and %) and how far the price
 *  is from each level. Prices are the service's (the plan's pick and its live answer); the sector is the heatmap's map.
 *  Before the list's session the price is the close the list was made from against the close before it; in and after
 *  the session, the live answer's price against that close. */
export function pickRow(p: Body, liveAnswer: Body = null, sectorOf: SectorOf = null) {
  const live = liveAnswer || (p && p.live) || null;
  const symbol = str(p && p.symbol);
  const inDay = Boolean(live && (live.state === 'LIVE' || live.state === 'CLOSED') && isNum(live.price));
  const price: number | null = inDay ? (live as Served).price : isNum(p && p.close) ? (p as Served).close : null;
  const ref: number | null = inDay ? (isNum((live as Served).reference) ? (live as Served).reference : null) : isNum(p && p.previous_close) ? (p as Served).previous_close : null;
  const change = isNum(price) && isNum(ref) && ref ? price - ref : null;
  const levels = list(live && live.triggers).filter(t => isNum(t.level)).map(t => {
    const side = t.side || sideOf(p);
    const up = side !== 'PE';
    const gap = isNum(price) ? (up ? t.level - price : price - t.level) : null;
    return {side, text: `${side} ${up ? 'above' : 'below'} ${fixed(t.level)}`,
      distance: gap === null ? '' : gap <= 0 ? `${side} level passed` : `${exactMoney(gap)} (${fixed(gap / (price as number) * 100, 1)} %) to the ${side} level`,
      // owner 12 Nov 2026 (compact pick tiles): the short form for a chip; the full sentence stays its title.
      // T-3799 (owner 17 Nov 2026: "0.5 % to the level" and "Level broken" on an up pick that rose 6.63% were unclear):
      // where the price is against the trigger, with the trigger's price
      near: gap === null ? '' : gap <= 0 ? `already ${up ? 'above' : 'below'} its trigger ${fixed(t.level)}`
        : `${fixed(gap / (price as number) * 100, 1)}% ${up ? 'below' : 'above'} its trigger ${fixed(t.level)}`};
  });
  return {
    symbol,
    sector: str(sectorOf && sectorOf(symbol)) || 'Sector not known',
    levels: levels.map(l => l.text).join(' · ') || str(p && p.plain && p.plain.direction),
    distance: levels.map(l => l.distance).filter(Boolean).join(' · '),
    price: isNum(price) ? exactMoney(price) : 'No price',
    at: !isNum(price) ? '' : inDay ? str((live as Served).at) : str(live && live.at) || 'last close',
    change: change === null ? '' : `${exactMoney(change, {sign: true})} (${signedNumber(change / (ref as number) * 100, 2, ' %')})`,
    tone: change === null || change === 0 ? 'none' : change > 0 ? 'gain' : 'loss',
    href: heatmapHref(symbol),
    // owner 12 Nov 2026 (compact pick tiles): the side chip, the change in % only and the distance in short chips
    side: [...new Set(levels.map(l => l.side))].join(' · ') || (str(p && p.plain && p.plain.direction) ? sideOf(p) : ''),
    changePct: change === null ? '' : signedNumber(change / (ref as number) * 100, 2, ' %'),
    near: levels.map(l => l.near).filter(Boolean).join(' · '),
    // T-4086: a strong runner kept on the list is a chip on the compact tile too (the service's words are its tooltip)
    runner: str(p && p.plain && p.plain.runner),
    ...(live && live.status && typeof live.status === 'object' ? {status: live.status} : {}),
    ...(list(live && live.news).length ? {news: list(live && live.news).map(a => ({
      title: str(a && a.title), sentiment: str(a && a.sentiment), age: str(a && a.age),
    })).filter(a => a.title)} : {}),
  };
}

/** The Morning brief's one line (premarket plan `morning_brief.watchlist`), or '' when there is none. */
export function briefLine(brief: Body): string {
  const w = brief && brief.watchlist;
  if (!w || w.state !== 'UPCOMING') return '';
  // T-3799 (owner 17 Nov 2026: "Tomorrow's watchlist: 12 picks for today" read wrong on the morning it is for): one
  // complete sentence from the count; the served text only when it carries no count
  return isNum(w.count) ? `Today's watchlist has ${w.count} ${Number(w.count) === 1 ? 'share' : 'shares'} to watch (research, not ideas).` : str(w.text);
}
