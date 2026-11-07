// T-2771: Tomorrow's watchlist (GET /premarket-plan `tomorrow_watchlist`) in words, ONE builder for the Desk card
// (components/desk/TomorrowWatchlist.jsx), the Dashboard card and the Morning brief line. Pure: no DOM, no fetch, no
// clock; the ideas service decides the picks, the window (before the open only), every number and every sentence.
// RESEARCH, advisory only: a pick is not an alert, an idea or an order.

const str = v => (typeof v === 'string' ? v : v == null ? '' : String(v));
const list = v => (Array.isArray(v) ? v : []);

/** One pick's lines, in the words the ideas service made (ideas/tomorrow_watchlist_read.py plain_pick). */
export function pickView(p) {
  const plain = (p && p.plain) || {};
  return {
    symbol: str(p && p.symbol),
    direction: str(plain.direction),
    stretch: str(plain.stretch),
    why: str(plain.why),
    whyAll: str(plain.why_all),
    trigger: str(plain.trigger),
    more: list(plain.also).map(str).filter(Boolean),
    record: str(plain.record),
    gapNote: str(p && p.gap_note),
  };
}

/** How the last closed list did (`results`, ideas/tomorrow_watchlist_result.py). Every number and sentence is the
 *  service's; nothing is worked out here. null when there is nothing to draw. */
export function resultsView(results) {
  if (!results || results.state !== 'READY') return null;
  return {
    title: str(results.title) || 'How the last list did',
    summary: str(results.summary && results.summary.text),
    overTime: str(results.over_time && results.over_time.text),
    overTimeRows: list(results.over_time && results.over_time.rows).map(r => str(r.text)).filter(Boolean),
    asOf: [results.as_of, results.source].map(str).filter(Boolean).join(' · '),
    planNote: str(results.plan_note),
    picks: list(results.picks).map(r => ({
      symbol: str(r.symbol),
      verdict: str(r.verdict),
      word: str(r.verdict_word),
      text: str(r.verdict_text),
      also: list(r.also).map(str),
      ideas: str(r.ideas_text),
      metrics: list(r.metrics).map(m => ({label: str(m.label), value: str(m.value)})),
    })).filter(r => r.symbol),
  };
}

/** The list's view, or null before any read. ``desk``: the Desk shows it only while the service says so (before the
 *  list's session opens). */
export function watchlistView(block) {
  if (!block || typeof block !== 'object') return null;
  const items = list(block.picks).map(pickView).filter(i => i.symbol);
  return {
    title: str(block.title) || 'Tomorrow\'s watchlist',
    text: str(block.text) || 'Tomorrow\'s watchlist: not available',
    // the session it is for and the close it comes from, in the service's words
    heading: str(block.heading) || str(block.text) || 'Tomorrow\'s watchlist: not available',
    desk: block.desk_visible === true,
    tone: block.state === 'UPCOMING' ? '' : 'mute',
    label: str(block.label) || 'RESEARCH',
    items,
    // T-3183: the picks the stretch rule took off the list, and the rule, in the service's words
    leftOut: list(block.left_out).map(p => ({symbol: str(p && p.symbol), direction: str(p && p.direction), stretch: str(p && p.stretch)}))
      .filter(p => p.symbol),
    stretchRule: str(block.stretch_rule),
    gap: block.gap && block.gap.line ? str(block.gap.line) : '',
    previous: block.previous ? str(block.previous.text) : '',
    resultNote: str(block.results && block.results.note),
    results: resultsView(block.results),
    note: str(block.advisory),
    streamText: str(block.stream_list && block.stream_list.text),
    streamNames: list(block.stream_list && block.stream_list.names)
      .map(n => ({symbol: str(n && n.symbol), why: str(n && n.why)})).filter(n => n.symbol),
  };
}

/** The Morning brief's one line (premarket plan `morning_brief.watchlist`), or '' when there is none. */
export function briefLine(brief) {
  const w = brief && brief.watchlist;
  return w && w.state === 'UPCOMING' ? str(w.text) : '';
}
