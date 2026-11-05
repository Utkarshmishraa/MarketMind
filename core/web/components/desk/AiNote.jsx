'use client';
// T-1574: the case file's AI note in React, on the old Desk's own queue (desk-ai.js createCore: one request at a time,
// once per subject, paused while AIAD is unavailable, an answer that fails the evidence check withheld, the approve /
// size / execute wording guard). Watch-only rows are explained from their own figures (desk-ai.js rowExplain: computed,
// never labelled AI). The AI never approves, sizes or executes a trade; every answer carries the app's AI label.
import {useEffect, useMemo, useRef, useState} from 'react';
import AiLabel from '@/components/ui/AiLabel';
import {markdownBlocks} from '@/lib/ui-core/fact-format.js';
import {AI, F, deskUrl} from './desk-core';
import styles from './Desk.module.css';

/** One AI-note queue for the page (the old Desk's createCore and reader); re-renders its readers on every change. */
export function useAiCore() {
  const [, setTick] = useState(0);
  const ref = useRef(null);
  if (!ref.current) ref.current = AI.createCore({fetchJson: (url, init) => AI.aiFetchJson(deskUrl(url), init), now: () => Date.now(), isCritical: () => false, setTimer: (fn, ms) => setTimeout(fn, ms), onChange: () => setTick(t => t + 1)});
  return ref.current;
}

function AiText({text}) {
  return markdownBlocks(text).map((b, i) => {
    const parts = ps => ps.map((x, j) => (x.bold ? <strong key={j}>{x.text}</strong> : <span key={j}>{x.text}</span>));
    if (b.type === 'ul' || b.type === 'ol') { const L = b.type; return <L key={i}>{b.items.map((it, j) => <li key={j}>{parts(it)}</li>)}</L>; }
    return <p key={i} className={styles.notice}>{parts(b.parts)}</p>;
  });
}

function Block({res, label, brief = false}) {
  return (
    <div data-testid="ai-block">
      {label ? <p className={styles.state}>{label}</p> : null}
      {!res || res.status === 'queued' ? <p className={styles.state}>AI explanation queued (one request at a time; held during a critical alert).</p>
        : res.status === 'loading' ? <p className={styles.state}>{res.pending ? 'The AI is writing this explanation; it appears here when ready.' : 'Asking the AI assistant…'}</p>
          : res.status === 'unavailable' ? <p className={styles.note}>AI assistant unavailable: {res.reason}</p>
            : res.status === 'withheld' ? <p className={styles.note}>{res.reason}</p>
              : <div className={styles.ai}><AiLabel provider={String(res.provider || 'local AI').replace(/^.*?\bvia\b/i, 'via')} /> {brief
                ? <p className={styles.notice} data-testid="ai-brief">{AI.briefText(res.text)}</p> : <AiText text={res.text} />}
                {res.dataQuality && !brief ? <p className={styles.state}>data quality (computed): {res.dataQuality}</p> : null}</div>}
    </div>
  );
}

/** T-2507 (design 8.2 Desk): `brief` = the card face, one sentence with its provider label; the drawer shows the whole note. */
export default function AiNote({core, row, brief = false}) {
  const subject = useMemo(() => AI.subjectOf(row), [row]);
  const own = subject ? null : AI.rowExplain(row, F);
  const [extras, setExtras] = useState([]);
  const [q, setQ] = useState('');
  useEffect(() => { setExtras([]); if (subject) core.opened(row); }, [subject?.key]);   // eslint-disable-line react-hooks/exhaustive-deps
  const stored = subject ? core.result(subject.key) : null;
  // T-2816: an answer that states a premium the card no longer shows is withheld and asked again (at most once a minute,
  // the core's refresh rule); the card's own price is the fact
  const moved = AI.premiumMoved(stored, row);
  useEffect(() => { if (moved && subject) core.request(subject, {refresh: true}); });   // eslint-disable-line react-hooks/exhaustive-deps
  const res = moved ? {status: 'withheld', reason: `AI explanation withheld: it was written when the option's ${moved.key === 'ltp' ? 'last price' : moved.key} was ₹${F.price(moved.then)}; the card now shows ₹${F.price(moved.now)}. It is being written again.`} : stored;
  const down = core.unavailable();
  const ask = async (ev) => {
    ev.preventDefault();
    const text = q.trim();
    if (!text) return;
    const i = extras.length;
    setExtras(x => [...x, {q: `You asked: ${text}`, res: {status: 'loading'}}]);
    const answer = await core.ask(text, subject, subject ? null : own?.focus);
    setExtras(x => x.map((e, k) => (k === i ? {...e, res: answer} : e)));
    setQ('');
  };
  return (
    <div data-testid="ai-note">
      {own ? <div data-testid="ai-own">
        <p className={styles.state}>This {own.noun}, from its own figures (computed, not AI):</p>
        {own.text ? <p className={styles.notice}>{brief ? AI.briefText(own.text) : own.text}</p> : null}
        {own.why.length && !brief ? <p className={styles.state}>Why it is listed: {own.why.join('; ')}.</p> : null}
        {brief ? null : <p className={styles.state}>{own.note}</p>}
      </div> : !subject ? <p className={styles.state} title="This row has no idea or decision behind it: nothing for the AI to explain. You can still ask about today below.">AI: no idea to explain · Ask ▸</p>
        : down && core.aiOff() && (!res || res.status === 'queued') ? <p className={styles.note} data-testid="ai-off">{down}</p>
        : down && (!res || res.status === 'queued') ? <Block res={{status: 'unavailable', reason: `${down} (asked again automatically in about 2 minutes)`}} />
          : <Block res={res} brief={brief} />}
      {brief ? null : extras.map((x, i) => <Block key={i} res={x.res} label={x.q} />)}
      {brief ? null : <form className={styles.aiask} onSubmit={ask}>
        <input type="text" maxLength={500} value={q} onChange={e => setQ(e.target.value)} placeholder="Ask about this row or today" aria-label="Ask the AI"
          title="Ask the AI about this row or today (e.g. which risk checks applied?)" />
        <button type="submit" className="ui-btn">Ask</button>
      </form>}
    </div>
  );
}
