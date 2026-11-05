// T-2771: Tomorrow's watchlist (GET /premarket-plan `tomorrow_watchlist`) in words, ONE builder for the Desk card
// (components/desk/TomorrowWatchlist.jsx), the Dashboard card and the Morning brief line. Pure: no DOM, no fetch, no
// clock; the ideas service decides the picks, the window (before the open only) and every number. RESEARCH, advisory
// only: a pick is not an alert, an idea or an order.

const str = v => (typeof v === 'string' ? v : v == null ? '' : String(v));
const list = v => (Array.isArray(v) ? v : []);

/** One pick's lines: why it was picked, the idea type that could trigger and its level, that type's evidence. */
export function pickView(p) {
  const types = list(p && p.types);
  const first = types[0] || {};
  const ev = first.evidence || null;
  return {
    symbol: str(p && p.symbol),
    why: list(p && p.reasons).map(str).filter(Boolean).join(', '),
    trigger: str(first.words),
    stage: ev ? str(ev.stage_text) : '',
    evidence: ev ? [ev.backtest_text, ev.paper_text].map(str).filter(Boolean).join(' · ') : '',
    more: types.slice(1).map(t => str(t.words)).filter(Boolean),
    gapNote: str(p && p.gap_note),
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
    desk: block.desk_visible === true,
    tone: block.state === 'UPCOMING' ? '' : 'mute',
    label: str(block.label) || 'RESEARCH',
    items,
    gap: block.gap && block.gap.line ? str(block.gap.line) : '',
    previous: block.previous ? str(block.previous.text) : '',
    note: str(block.advisory),
  };
}

/** The Morning brief's one line (premarket plan `morning_brief.watchlist`), or '' when there is none. */
export function briefLine(brief) {
  const w = brief && brief.watchlist;
  return w && w.state === 'UPCOMING' ? str(w.text) : '';
}
