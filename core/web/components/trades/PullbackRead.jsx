'use client';
// Owner 7 Nov 2026: the Pullback read of a held position, labelled AI. One panel, updated in place: the rule facts appear
// at once and the AI's answer arrives into the same place (GET /api/trades/personal/positions/:id/pullback-read; the
// service reads only what it has stored, so this never waits on the model). It shows; every figure was worked out by the
// trades service or ai/. Nothing on it places, changes or blocks anything: you decide.
import {useEffect, useState} from 'react';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {istClock} from '@/lib/ist-format';
import {percentOf, signedNumber} from '@/lib/ui-core/money';
import cs from '@/components/desk/case/Case.module.css';
import {Chip} from '@/components/ui';

const POLL_WAITING_MS = 5000;
const POLL_QUIET_MS = 30000;
const NOT_AVAILABLE = 'not available';
const num = v => (typeof v === 'number' ? v.toLocaleString('en-IN', {maximumFractionDigits: 2}) : null);
const change = v => (typeof v === 'number' ? signedNumber(v) : '?');
const yesNo = (v, yes, no) => (v ? yes : no);

/** One fact in plain words; a fact we do not hold says why, never a softer read. */
const held = (fact, words) => (!fact || fact.available === false ? `${NOT_AVAILABLE}${fact?.why ? `: ${fact.why}` : ''}` : words(fact));

/** T-3339: the near-month future's open interest as chips: OI now, its 30-minute change (ok when OI rose with price your
 *  way, act when it rose with price against the leg), the future's price change, and a warning chip when price went
 *  against the leg while OI rose. A part not held is one short reason line. */
export function futuresOiChips(v = {}) {
  const chips = [{key: 'oi', text: `OI ${num(v.oi)}${v.at_ist ? ` at ${v.at_ist}` : ''}`}];
  const c = v.change || {};
  if (c.available === false) return {chips, reason: `30-min change: ${c.why || NOT_AVAILABLE}`, contract: v.contract};
  const against = v.price_against_leg_with_oi_rising === true;
  const tone = against ? 'act' : (c.oi > 0 && v.price_against_leg_with_oi_rising === false ? 'ok' : undefined);
  chips.push({key: 'change', tone, text: `OI ${typeof c.pct === 'number' ? signedNumber(c.pct, 1, '%') : change(c.oi)} since ${c.since_ist}`});
  if (typeof c.future_price_pct === 'number') chips.push({key: 'price', text: `future ${signedNumber(c.future_price_pct, 2, '%')}`});
  if (against) chips.push({key: 'against', tone: 'crit', text: 'price against your leg while OI rose'});
  return {chips, reason: typeof c.future_price_pct === 'number' ? null : 'future price change: not held', contract: v.contract};
}

function FuturesOi({fact}) {
  const {chips, reason, contract} = futuresOiChips(fact);
  return <span data-testid="pullback-futures-oi" title={contract}>
    {chips.map(c => <Chip key={c.key} tone={c.tone} data-testid={`futures-oi-${c.key}`}>{c.text}</Chip>)}
    {reason ? <span className={cs.label}> {reason}</span> : null}
  </span>;
}

export function factRows(f = {}) {
  const line = f.clock_and_line || {}, candle = f.candle || {}, time = f.time_left || {};
  const other = line.other_timeframe;
  return [
    ['Clock and line', `${line.timeframe} 20 EMA ${num(line.line)}, price ${num(line.underlying_now)}, ${change(line.distance_atr)} ATR from it`
      + (other ? `. ${other.timeframe} 20 EMA ${num(other.line)}` : '')],
    ['Candle', `${candle.at_ist} candle closed ${num(candle.close)}, low ${num(candle.low)}, ${yesNo(candle.closed_back_over_line, 'closed back over the line', 'did not close back over the line')}`],
    ['Volume on the dip', held(f.volume_on_dip, v => `${num(v.ratio_to_prior)} times the candles before (${v.source})`)],
    ['Depth past the line', held(f.depth_under_line, v => `${num(v.atr)} ATR`)],
    ['NIFTY', held(f.nifty, v => `${yesNo(v.trend_same_way, 'trend your way', 'trend not your way')}, ${yesNo(v.above_its_line, 'above', 'below')} its line`)],
    ['Sector', held(f.sector, v => v.name)],
    ['Day and week', `Day: ${held(f.daily_trend, v => yesNo(v.same_way, 'your way', 'not your way'))}. Week: ${held(f.weekly_trend, v => yesNo(v.same_way, 'your way', 'not your way'))}`],
    ['Futures open interest', held(f.futures_oi, v => <FuturesOi fact={v} />)],
    ['Premium since entry', held(f.premium_change, v => `${change(v.since_entry)}: price ${change(v.price)}, decay ${change(v.decay)}, IV ${change(v.iv)} (${v.basis})`)],
    ['Time left', `${time.clock_ist}, ${time.session_minutes_left ?? '?'} min left today`
      + (time.sessions_to_expiry != null ? `, ${time.sessions_to_expiry} sessions to expiry` : '')],
    ['Your record on this type', held(f.own_record, v => `${v.trade_type}: ${v.won} of ${v.closed} won in ${v.days} days, net ₹${num(v.net_rupees)}`)],
    ['Your open book', held(f.book, v => `${v.open_legs} legs, ₹${num(v.open_rupees)} of premium, delta ₹${num(v.delta_rupees)}`
      + (v.legs_without_delta ? ` (${v.legs_without_delta} without a delta)` : ''))],
    ['GIFT', held(f.gift, () => '')],
  ];
}

/** T-4295: true when the AI's record line ("AI right N of M; saying 'fails' every time: K of M") shows it right less often
 *  than always saying 'fails' on the same reads: the card then says so beside the AI label. */
export function aiWorseThanGuess(line) {
  const m = /AI right (\d+) of \d+; saying 'fails' every time: (\d+) of \d+/.exec(line || '');
  return Boolean(m) && Number(m[1]) < Number(m[2]);
}

/** The AI's part: its own call (T-3623: recorded and scored apart, never the verdict), or plainly why there is none. */
export function answerWords(read, limitSeconds) {
  if (read.state === 'PENDING') return `AI ${read.verdict ? 'explanation' : 'read'} coming, up to ${limitSeconds} s`;
  if (read.state === 'READY') return `${read.ai_read || read.read}, ${read.confidence} confidence`;
  return read.reason || 'AI read not available';
}

/** T-3623: the verdict, by numbers (numeric model, or the base rate with the plain measure for an index), labelled with
 *  its source; null for a read from before the verdict existed (its headline is then the AI's). */
export function verdictWords(v) {
  if (!v?.read) return null;
  return {label: v.label || 'MODEL', head: `${v.read} by the ${v.source}`, words: v.words};
}

/** T-3207: the numeric model's line, labelled MODEL, never AI: how often dips like this held, its measured range, the base rate. */
export function modelWords(m) {
  if (!m) return null;
  const part = (k, words) => (m[k] ? `${percentOf(m[k].probability)} ${words} (such reads held ${percentOf(m[k].range[0])} to ${percentOf(m[k].range[1])}; every touch ${percentOf(m[k].base_rate)})` : null);
  const parts = [part('held_day', 'hold the failure level the rest of today'), part('held_second', 'hold it two more sessions')].filter(Boolean);
  return parts.length ? `Numeric model, not AI: ${parts.join('; ')}. Mostly time left and distance to the failure level.` : null;
}

export function PullbackView({body}) {
  const reads = body?.reads || [];
  if (!reads.length) {
    return <p data-testid="pullback-none">No read yet. One starts when this name comes near its 5 or 15 minute 20 EMA in a trend your way, in session.</p>;
  }
  const [read] = reads;
  const facts = read.facts || {};
  const verdict = verdictWords(read.verdict);
  // owner 10 Nov 2026: the verdict on top, a short timeline (time | event per line), the label and value columns
  // aligned, the longer reasoning folded; the Desk case cards' styles (desk/case/Case.module.css)
  return <div className={cs.facts} data-testid="pullback-read" data-state={read.state}>
    {verdict ? <p className={cs.head} data-testid="pullback-verdict"><Chip>{verdict.label}</Chip>
      <strong>{verdict.head}</strong> <span className={cs.state}>{verdict.words}</span></p> : null}
    <p className={verdict ? undefined : cs.head} data-testid="pullback-answer"><Chip tone="info">AI</Chip>
      {aiWorseThanGuess(read.record_line) ? <Chip tone="mute" data-testid="pullback-worse-chip">measured worse than a coin</Chip> : null}
      {verdict ? <span>AI's own call, scored apart: </span> : null}<strong>{answerWords(read, body.limit_seconds)}</strong>
      {read.state === 'READY' && read.provider ? <span className={cs.state}>AI: {read.provider}{read.model ? ` (${read.model})` : ''}{typeof read.seconds === 'number' ? `, ${Math.round(read.seconds)} s` : ''}</span> : null}
    </p>
    <dl className={cs.keys}>
      <div data-testid="pullback-wrong"><dt>Proves it wrong</dt><dd>{facts.proves_it_wrong?.words}</dd></div>
      {read.add ? <div data-testid="pullback-add"><dt>Add</dt><dd>{read.add.words}{read.add.cap_lots > 0 ? ` Cap ${read.add.cap_lots} lot${read.add.cap_lots === 1 ? '' : 's'}, ${read.add.cap_label}.` : ''}</dd></div> : null}
      <div data-testid="pullback-record"><dt>Record</dt><dd>{read.record_line}</dd></div>
      {read.verdict_record_line ? <div data-testid="pullback-verdict-record"><dt>Verdict record</dt><dd>{read.verdict_record_line}</dd></div> : null}
      {read.hallucination_line ? <div data-testid="pullback-hallucinations"><dt>Checked</dt><dd>{read.hallucination_line}</dd></div> : null}
    </dl>
    <h4>Timeline</h4>
    <ul className={cs.events} data-testid="pullback-timeline">
      {reads.map(r => <li key={r.read_id || r.at}><span className={cs.tm}>{istClock(r.at)}</span>
        <span className={cs.dot} data-tone={r.state === 'READY' ? 'ok' : r.state === 'PENDING' ? 'act' : undefined} aria-hidden="true" />
        <span>{r.timeframe ? `${r.timeframe}: ` : ''}{verdictWords(r.verdict)?.head || answerWords(r, body.limit_seconds)}</span></li>)}
    </ul>
    <details data-testid="pullback-reasoning"><summary className={cs.label}>Why, and how it was tested</summary>
      {(read.why || []).map(line => <p key={line.text} className={cs.why} data-testid="pullback-why">{line.text}</p>)}
      {read.model_read ? <p className={cs.why} data-testid="pullback-model">{modelWords(read.model_read)} {read.model_record_line}</p> : null}
      <p className={cs.why} data-testid="pullback-tested">{body.tested_record}</p>
    </details>
    <details data-testid="pullback-facts-fold"><summary className={cs.label}>The facts it read</summary>
      <dl className={cs.keys} data-testid="pullback-facts">
        {factRows(facts).map(([name, words]) => <div key={name}><dt>{name}</dt><dd>{words}</dd></div>)}
      </dl>
    </details>
    <p className={cs.label}>{body.note}</p>
  </div>;
}

export default function PullbackRead({positionId}) {
  const [body, setBody] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true, timer = null;
    const read = async () => {
      let waiting = false;
      try {
        const got = await getJson(`${trackerBaseUrl()}/api/trades/personal/positions/${encodeURIComponent(positionId)}/pullback-read`);
        if (!live) return;
        setBody(got);
        setFailed(false);
        waiting = (got?.reads || []).some(r => r.state === 'PENDING');
      } catch {
        if (live) setFailed(true);
      }
      if (live) timer = setTimeout(read, waiting ? POLL_WAITING_MS : POLL_QUIET_MS);
    };
    read();
    return () => { live = false; clearTimeout(timer); };
  }, [positionId]);
  if (failed && !body) return <p data-testid="pullback-failed">The pullback read cannot be reached right now.</p>;
  return body ? <PullbackView body={body} /> : <p>Reading…</p>;
}
