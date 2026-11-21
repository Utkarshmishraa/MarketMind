// System › Settings, 'Collector and coverage' (T-4244, owner 19 Nov 2026: "I don't see any useful information in here and
// don't understand what those numbers mean"): the collector's read (GET /api/ideas/view/system/strategies, block
// `collector`, core/ideas/system_view/strategies.py collector_block) told as ONE verdict sentence and at most five facts,
// each answering a question a trader asks, every number with its unit and meaning. The service judged nothing new here:
// this file only words what it served. Pure. Off the session nothing streams, so a live count of "0" is never shown as a
// result: the last session's facts are said as such (the stored ticks and bars) and the live counts wait for the open.
import {dayWords, isoDaysInWords} from '@/lib/ist-format';

const n = v => (Number.isFinite(Number(v)) ? Number(v).toLocaleString('en-IN') : '—');
const hm = t => (typeof t === 'string' && /^\d{2}:\d{2}/.test(t) ? t.slice(0, 5) : null);
const plural = (k, one, many) => `${n(k)} ${k === 1 ? one : many}`;
const list = names => (names.length <= 3 ? names.join(', ') : `${names.slice(0, 3).join(', ')} and ${names.length - 3} more`);
const LEFT_OUT = {wings: 'far strikes of the near expiries', futures: 'futures beyond the near months',
  other_options: 'other options (later expiries, strikes far from the price)'};

/** The indexes' fact and what is wrong with them: {fact, problem, level}. */
function indexesFact(idx, inSession, expected = null) {
  if (!idx || !idx.total) return {fact: null, problem: null};
  const rows = idx.rows || [];
  const total = idx.total;
  const fact = (level, text) => ({key: 'indexes', label: 'Indexes', level, text});
  if (inSession && idx.judged) {
    const silent = rows.filter(r => r.state === 'silent'), behind = rows.filter(r => r.state === 'series_behind');
    const ok = rows.filter(r => r.state === 'ok');
    if (silent.length || behind.length) {
      const parts = [...silent.map(r => `${r.label} has had no ticks since ${r.since || 'the open'}`),
        ...behind.map(r => `${r.label} still ticks but its 1-minute bars stop at ${r.since || 'an earlier minute'}`)];
      const bad = [...silent, ...behind];
      return {level: 'act', problem: `${list(bad.map(r => r.label))} ${bad.length === 1 ? 'is' : 'are'} not recording properly`,
        fact: fact('act', `${n(ok.length)} of ${n(total)} are recording. ${parts.join('; ')}. The collector refills missed minutes from Kite by itself.`)};
    }
    const last = rows.map(r => hm(r.last_tick)).filter(Boolean).sort();
    return {level: 'info', problem: null,
      fact: fact('info', `All ${n(total)} are recording live${last.length ? `; the newest tick came at ${last[last.length - 1]}` : ''}.`)};
  }
  if (!idx.stored_read) return {level: 'watch', problem: null, fact: fact('watch', 'What is stored for the indexes could not be read.')};
  const days = [...rows.map(r => r.newest_day).filter(Boolean), ...(expected ? [expected] : [])].sort();
  const newest = days[days.length - 1];   // the last session the stocks' bars name counts too: an index behind it is behind
  if (!newest) return {level: 'watch', problem: 'no index ticks are stored yet', fact: fact('watch', `None of the ${n(total)} indexes has ticks stored yet.`)};
  const behind = rows.filter(r => r.newest_day !== newest);
  if (behind.length) {
    const names = list(behind.map(r => r.label));
    return {level: 'watch', problem: `${names} ${behind.length === 1 ? 'has' : 'have'} no ticks stored for ${dayWords(newest)}`,
      fact: fact('watch', `${n(total - behind.length)} of ${n(total)} have ticks stored for ${dayWords(newest)}; ${names} ${behind.length === 1 ? 'has' : 'have'} not.`)};
  }
  const ticks = rows.map(r => hm(r.last_tick)).filter(Boolean).sort();
  const when = ticks.length === total ? `; the last ticks came between ${ticks[0]} and ${ticks[ticks.length - 1]}` : '';
  return {level: 'info', problem: null, fact: fact('info', `All ${n(total)} have ticks stored for ${dayWords(newest)}${when}.`)};
}

/** The stocks' fact: the minute bars stored for the last session (off the session) or the stream's own count (in it). */
function stocksFact(col, inSession) {
  const fact = (level, text) => ({key: 'stocks', label: 'Stocks', level, text});
  if (!inSession && col.stock_bars) {
    const b = col.stock_bars;
    if (!b.have && !b.usual) return {fact: fact('watch', `No stock has 1-minute bars stored for ${dayWords(b.day)}.`), problem: `no stock has minute bars for ${dayWords(b.day)}`};
    const missing = Math.max(0, b.usual - b.have);
    if (missing) {
      return {problem: `${n(missing)} stocks have no minute bars for ${dayWords(b.day)}`,
        fact: fact('watch', `${n(b.have)} of ${n(b.usual)} have 1-minute bars stored for ${dayWords(b.day)}; ${n(missing)} that had them the session before do not. The off-market bar repair fills them from Kite.`)};
    }
    // T-4305 (live review 20 Nov 2026: '751 of 717'): the count is against the session before; more stocks than then is said as more
    if (b.have > b.usual && b.usual) return {problem: null, fact: fact('info', `${n(b.have)} have 1-minute bars stored for ${dayWords(b.day)}, ${n(b.have - b.usual)} more than the ${n(b.usual)} the session before.`)};
    return {problem: null, fact: fact('info', `${n(b.have)} of ${n(b.usual || b.have)} have 1-minute bars stored for ${dayWords(b.day)}.`)};
  }
  const s = col.symbols || {};
  if (inSession && s.subscribed) {
    const quiet = s.subscribed - (s.seen || 0);
    return {problem: null, fact: fact(s.seen ? 'info' : 'watch',
      `${n(s.seen || 0)} of ${n(s.subscribed)} streamed instruments (stocks and the core list) have ticked today${quiet > 0 ? `; ${n(quiet)} quiet so far` : ''}.`)};
  }
  return {fact: null, problem: null};
}

/** The options' fact: what the plan holds out of everything listed, and what the stream is doing with it. */
function optionsFact(col, inSession) {
  const c = col.coverage;
  if (!c) return {fact: null, problem: null};
  const base = `Out of ${n(c.intended)} listed option and futures contracts we plan to record the ${n(c.planned)} that matter most: those near the price of every index and stock, and the next expiries.`;
  if (inSession) {
    const short = Math.max(0, c.planned - c.subscribed);
    return {problem: short ? `${n(short)} of the ${n(c.planned)} planned contracts are not streaming` : null,
      fact: {key: 'options', label: 'Options', level: short ? 'watch' : 'info',
        text: `${base} ${n(c.subscribed)} are streaming now and ${n(c.received)} have updated today.`}};
  }
  const tail = c.received > 0 ? `${n(c.received)} of them updated today.`
    : 'Nothing streams after the close, and the collector keeps no count of today’s updates once it restarts, so no recorded total is shown.';
  return {problem: null, fact: {key: 'options', label: 'Options', level: 'info', text: `${base} ${tail}`}};
}

/** The contracts left out on purpose and how the rotation reaches them in turn. */
function leftOutFact(col, inSession) {
  const c = col.coverage;
  if (!c) return null;
  const out = Math.max(0, c.intended - c.planned);
  if (!out) return {key: 'left', label: 'Not watched', level: 'info', text: 'Every listed contract is in the plan.'};
  let text = `${n(out)} contracts are left out on purpose: they are far from the price or in later expiries, and the stream can only hold so many.`;
  const r = c.rotation;
  if (r && r.today) {
    text += ` Contracts that cannot all be streamed at once are sampled in turn: ${n(r.today)} of ${n(r.pool)} each session, the ones read longest ago first (${n(r.never_rotated)} never yet), so each is read about once every ${n(r.cycle_sessions)} sessions.`;
    if (inSession) text += ` Of today's ${n(r.today)}, ${n(r.seen)} have updated.`;
  }
  return {key: 'left', label: 'Not watched', level: 'info', text};
}

function lateFact(late) {
  if (!late) return null;
  const meaning = 'ticks reached us after their minute’s bar had closed, so the bar left them out (counted since the collector last started)';
  return {key: 'late', label: 'Late ticks', level: 'info',
    text: late.total ? `${n(late.total)} ${meaning}.` : 'None: no tick came after its minute’s bar had closed.'};
}

function detailRows(col, inSession) {
  const c = col.coverage, r = c && c.rotation;
  const rows = [
    {label: 'Collector says', value: isoDaysInWords(col.text || col.word || '—')},
    {label: 'Kite connection', value: `${col.ws || 'not reported'}; ${plural(col.reconnects_today ?? 0, 'reconnect', 'reconnects')} today`},
  ];
  if (c) {
    rows.push({label: 'Listed contracts', value: `${n(c.intended)} (${n(c.by_kind?.options)} options, ${n(c.by_kind?.futures)} futures)`},
      {label: 'Planned for the day', value: `${n(c.planned)} contracts`},
      {label: 'Streaming now', value: inSession ? `${n(c.subscribed)} contracts` : 'none: nothing streams after the close'},
      {label: 'Updated today', value: inSession || c.received ? `${n(c.received)} contracts` : 'no count held (it restarts with the collector)'});
    for (const [key, words] of Object.entries(LEFT_OUT)) if (c.not_planned?.[key]) rows.push({label: 'Left out', value: `${n(c.not_planned[key])} ${words}`});
  }
  if (r) {
    rows.push({label: 'Rotating window', value: `${n(r.today)} of ${n(r.pool)} contracts today (${n(r.subscribed)} streaming, ${n(r.seen)} updated)`},
      {label: 'Never read yet', value: `${n(r.never_rotated)} contracts`},
      {label: 'Full turn', value: `about ${n(r.cycle_sessions)} sessions${r.oldest_day ? `; the oldest read was ${dayWords(r.oldest_day)}` : ''}`});
  }
  if (inSession) for (const g of col.gaps || []) rows.push({label: 'Not streaming', value: g.text});
  for (const x of col.indexes?.rows || []) {
    const bits = [x.state === 'silent' ? `silent since ${x.since}` : x.state === 'series_behind' ? `bars stop at ${x.since}` : null,
      hm(x.last_tick) ? `last tick ${hm(x.last_tick)}` : null, hm(x.last_bar) ? `last bar ${x.last_bar}` : null,
      x.newest_day ? `stored for ${dayWords(x.newest_day)}` : 'nothing stored'].filter(Boolean);
    rows.push({label: x.label, value: bits.join('; ')});
  }
  if (col.late_ticks?.top?.length) rows.push({label: 'Late ticks by symbol', value: col.late_ticks.top.map(t => `${t.symbol} ${n(t.count)}`).join(', ')});
  if (inSession) for (const line of col.checks || []) rows.push({label: 'Check', value: isoDaysInWords(line)});
  return rows;
}

/** -> {urgency, lead, facts, detail}: the Collector and coverage card. `inSession`: the market is open now. */
export function collectorStory(col, {inSession = false} = {}) {
  // T-4260: off-session the part never waits for the collector; until its background ask has answered the word is 'Being read'
  const reading = col.word === 'Being read' && !col.coverage;
  const resting = (col.word === 'Resting' || reading) && !col.coverage;
  const idx = indexesFact(col.indexes, inSession && !resting, inSession ? null : col.stock_bars?.day);
  const stocks = stocksFact(col, inSession);
  const options = optionsFact(col, inSession);
  const problems = [idx.problem, stocks.problem, options.problem].filter(Boolean);
  const down = inSession && col.ws && col.ws !== 'connected';
  if (down) problems.unshift(`the Kite connection is ${col.ws}`);
  if (inSession && col.tone === 'act' && col.text) problems.unshift(isoDaysInWords(col.text));
  let lead, urgency;
  if (resting) {
    lead = `${reading ? 'The state of the collector is being read.' : 'The collector is resting.'} ${isoDaysInWords(col.text || '')}`.trim();
    urgency = 'info';
  } else if (problems.length) {
    lead = `${inSession ? 'Not capturing everything we need' : 'The last session is not fully recorded'}: ${problems.join('; ')}.`;
    urgency = inSession && (col.tone === 'act' || idx.level === 'act' || down) ? 'act' : 'watch';
  } else if (inSession) {
    lead = 'Capturing everything we need: every index is recording and every planned contract is streaming.';
    urgency = col.tone === 'watch' ? 'watch' : 'info';
  } else {
    const judged = [idx.fact && 'indexes', stocks.fact && 'stocks'].filter(Boolean).join(' and ');
    lead = `Market closed. The last session is fully recorded${judged ? ` for the ${judged}` : ''}; nothing streams until the next open.`;
    urgency = col.tone === 'watch' ? 'watch' : 'info';
  }
  const facts = [idx.fact, stocks.fact, options.fact, leftOutFact(col, inSession), lateFact(col.late_ticks)].filter(Boolean);
  return {urgency, lead, facts, detail: detailRows(col, inSession)};
}
