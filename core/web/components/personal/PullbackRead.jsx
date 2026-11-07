'use client';
// Owner 7 Nov 2026: the Pullback read of a held position, labelled AI. One panel, updated in place: the rule facts appear
// at once and the AI's answer arrives into the same place (GET /api/trades/personal/positions/:id/pullback-read; the
// service reads only what it has stored, so this never waits on the model). It shows; every figure was worked out by the
// trades service or ai/. Nothing on it places, changes or blocks anything: you decide.
import {useEffect, useState} from 'react';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {istClock} from '@/lib/ist-format';
import {signedNumber} from '@/lib/ui-core/money';

const POLL_WAITING_MS = 5000;
const POLL_QUIET_MS = 30000;
const NOT_AVAILABLE = 'not available';
const num = v => (typeof v === 'number' ? v.toLocaleString('en-IN', {maximumFractionDigits: 2}) : null);
const change = v => (typeof v === 'number' ? signedNumber(v) : '?');
const yesNo = (v, yes, no) => (v ? yes : no);

/** One fact in plain words; a fact we do not hold says why, never a softer read. */
const held = (fact, words) => (!fact || fact.available === false ? `${NOT_AVAILABLE}${fact?.why ? `: ${fact.why}` : ''}` : words(fact));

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
    ['Sector', held(f.sector, () => '')],
    ['Day and week', `Day: ${held(f.daily_trend, v => yesNo(v.same_way, 'your way', 'not your way'))}. Week: ${held(f.weekly_trend, v => yesNo(v.same_way, 'your way', 'not your way'))}`],
    ['Futures open interest', held(f.futures_oi, () => '')],
    ['Premium since entry', held(f.premium_change, v => `${change(v.since_entry)}: price ${change(v.price)}, decay ${change(v.decay)}, IV ${change(v.iv)} (${v.basis})`)],
    ['Time left', `${time.clock_ist}, ${time.session_minutes_left ?? '?'} min left today`
      + (time.sessions_to_expiry != null ? `, ${time.sessions_to_expiry} sessions to expiry` : '')],
    ['Your record on this type', held(f.own_record, v => `${v.trade_type}: ${v.won} of ${v.closed} won in ${v.days} days, net ₹${num(v.net_rupees)}`)],
    ['Your open book', held(f.book, v => `${v.open_legs} legs, ₹${num(v.open_rupees)} of premium, delta ₹${num(v.delta_rupees)}`
      + (v.legs_without_delta ? ` (${v.legs_without_delta} without a delta)` : ''))],
    ['GIFT', held(f.gift, () => '')],
  ];
}

/** The answer's headline: what the AI said, or plainly why it did not. */
export function answerWords(read, limitSeconds) {
  if (read.state === 'PENDING') return `AI read coming, up to ${limitSeconds} s`;
  if (read.state === 'READY') return `${read.read}, ${read.confidence} confidence`;
  return read.reason || 'AI read not available';
}

const pct = v => `${Math.round(v * 100)} %`;

/** T-3207: the numeric model's line, labelled MODEL, never AI: how often dips like this held, its measured range, the base rate. */
export function modelWords(m) {
  if (!m) return null;
  const part = (k, words) => (m[k] ? `${pct(m[k].probability)} ${words} (such reads held ${pct(m[k].range[0])} to ${pct(m[k].range[1])}; every touch ${pct(m[k].base_rate)})` : null);
  const parts = [part('held_day', 'hold the failure level the rest of today'), part('held_second', 'hold it two more sessions')].filter(Boolean);
  return parts.length ? `Numeric model, not AI: ${parts.join('; ')}. Mostly time left and distance to the failure level.` : null;
}

export function PullbackView({body}) {
  const reads = body?.reads || [];
  if (!reads.length) {
    return <p data-testid="pullback-none">No read yet. One starts when this name comes near its 5 or 15 minute 20 EMA in a trend your way, in session.</p>;
  }
  const [read, ...earlier] = reads;
  const facts = read.facts || {};
  return <div data-testid="pullback-read" data-state={read.state}>
    <p data-testid="pullback-answer"><strong>{answerWords(read, body.limit_seconds)}</strong>
      {read.state === 'READY' && read.provider ? <> · AI: {read.provider}{read.model ? ` (${read.model})` : ''}{typeof read.seconds === 'number' ? `, ${Math.round(read.seconds)} s` : ''}</> : null}
    </p>
    {(read.why || []).map(line => <p key={line.text} data-testid="pullback-why">{line.text}</p>)}
    {read.model_read ? <p data-testid="pullback-model">{modelWords(read.model_read)} {read.model_record_line}</p> : null}
    <p data-testid="pullback-wrong">Proves it wrong: {facts.proves_it_wrong?.words}</p>
    {read.add ? <p data-testid="pullback-add">{read.add.words} Cap {read.add.cap_lots} lot{read.add.cap_lots === 1 ? '' : 's'}, {read.add.cap_label}.</p> : null}
    <p data-testid="pullback-record">{read.record_line}</p>
    <p data-testid="pullback-tested">{body.tested_record}</p>
    <dl data-testid="pullback-facts">
      {factRows(facts).map(([name, words]) => <div key={name}><dt>{name}</dt><dd>{words}</dd></div>)}
    </dl>
    {earlier.length ? <details data-testid="pullback-earlier"><summary>Earlier reads ({earlier.length})</summary>
      {earlier.map(r => <p key={r.read_id}>{istClock(r.at)} {r.timeframe}: {answerWords(r, body.limit_seconds)}</p>)}
    </details> : null}
    <p>{body.note}</p>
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
