'use client';
// T-2450 Ask MarketMind (owner decision D1, 30 Oct): one floating button at the bottom right of EVERY page (mounted
// once by the app shell). Opened from a page it carries that page's subject (?symbol=, or a page's own
// window.dispatchEvent(new CustomEvent('mm:ask', {detail: {symbol}}))). D2: the facts card first (MarketMind's own
// facts, no AI), then the AI answer's sentences appended one by one, each already checked by AIAD before it was sent,
// with sources and the provider label. The panel is a non-modal dialog: Esc closes it and the focus returns to the
// button; on a phone the button is small and the panel is a bottom sheet. The model is lib/ask-marketmind.ts.
// T-2524: loaded on first use by the shell's launcher (./AskLauncher.jsx), which hands over its first request (openWith).
// T-2458: the answer is read as a stream (lib/ask-marketmind.ts readAskStream): each sentence appears the moment AIAD
// has checked it. When the AI could not stream, the one-piece answer is shown sentence by sentence as before; an older
// ideas service without the stream route is asked the one-piece way.
import {useCallback, useEffect, useReducer, useRef, useState} from 'react';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {ASK_PATH, ASK_STREAM_PATH, askBody, evidencePath, askReducer, citeMark, factRows, initialAsk, providerLabel, readAskStream,
  sourceLines} from '@/lib/ask-marketmind';
import {ASK_EVENT, symbolFromSearch} from '@/lib/ask-open';
import {wordTone} from '@/components/trades/trades-words';
import {isOwn, ownCard} from './ask-own';
import AskButton from './AskButton';
import styles from './AskMarketMind.module.css';

const SENTENCE_GAP_MS = 120;

async function fetchJson(url, init) {
  const r = await fetch(url, {cache: 'no-store', headers: {Accept: 'application/json', ...(init?.headers || {})}, ...init});
  if (!r.ok) {
    let detail = '';
    try { detail = (await r.json())?.detail || ''; } catch { /* the status says enough */ }
    throw new Error(typeof detail === 'string' && detail ? detail : `HTTP ${r.status}`);
  }
  return r.json();
}

// T-3808: a question about your own trades: one block per open position and live idea (the Trades page's figures and
// words), the one line of what could not be answered, or one clarifying question whose choices ask again.
export function OwnFacts({turn, onChoose, busy}) {
  const card = ownCard(turn.facts);
  return (
    <section className={styles.facts} aria-label="Facts (computed by MarketMind, no AI)" data-testid="ask-facts" data-subject="own">
      <h3 className={styles.factsHead}>Facts · computed, no AI · your open positions and live ideas</h3>
      {card.total ? <p className={styles.blockHead} data-testid="ask-pnl-total"><b>Open P&amp;L, {card.total.count} position{card.total.count === 1 ? '' : 's'}</b> <span>{card.total.value}</span></p> : null}
      {card.blocks.map((b) => (
        <div key={b.key} className={styles.block} data-testid={`ask-${b.kind}`} data-word={b.word || undefined}>
          <p className={styles.blockHead}><b title={b.fullName}>{b.title}</b>{b.word ? <span className="ui-chip" data-tone={wordTone(b.word)}>{b.word}</span> : null}</p>
          <dl>{b.lines.map((l) => (
            <div key={l.label} className={styles.fact}><dt>{l.label}</dt><dd><span>{l.value}</span>{l.detail ? <small>{l.detail}</small> : null}</dd></div>
          ))}</dl>
          {b.source ? <p className={styles.dim}>{b.source}</p> : null}
        </div>
      ))}
      {card.notAnswered ? <p className={styles.dim} data-testid="ask-not-answered">{card.notAnswered}</p> : null}
      {card.clarify ? (
        <div data-testid="ask-clarify">
          <p className={styles.q}>{card.clarify.question}</p>
          {card.clarify.choices.length ? <p className={styles.choices}>{card.clarify.choices.map((c) => (
            <button key={c.symbol} type="button" className={styles.plain} disabled={busy} data-kind={c.kind}
              onClick={() => onChoose(turn.question, c.symbol)}>{c.label}</button>))}</p> : null}
        </div>
      ) : null}
    </section>
  );
}

function FactsCard({turn, onChoose, busy}) {
  if (turn.factsState === 'loading') return <p className={styles.dim} role="status">Reading MarketMind&apos;s facts…</p>;
  if (turn.factsState === 'failed') return <p className={styles.dim}>Facts {`not available: ${turn.factsError}`}</p>;
  if (isOwn(turn.facts)) return <OwnFacts turn={turn} onChoose={onChoose} busy={busy} />;
  const rows = factRows(turn.facts);
  return (
    <section className={styles.facts} aria-label="Facts (computed by MarketMind, no AI)" data-testid="ask-facts">
      <h3 className={styles.factsHead}>Facts · computed, no AI{turn.facts?.contract ? ` · ${turn.facts.contract_name || turn.facts.contract}` : turn.facts?.symbol ? ` · ${turn.facts.symbol}` : turn.facts?.market_symbol ? ` · market (${turn.facts.market_symbol})` : ''}</h3>
      <dl>
        {rows.map((r) => (
          <div key={r.key} className={styles.fact} data-available={r.available ? 'true' : 'false'}>
            <dt>{r.label}</dt>
            <dd>
              <span>{r.value}</span>
              {r.detail ? <small>{r.detail}</small> : null}
              {r.stories?.length ? (
                <ul className={styles.stories}>
                  {r.stories.map((s, k) => <li key={k}>{s.title}<small>{[s.when, s.source].filter(Boolean).join(' · ')}</small></li>)}
                </ul>
              ) : null}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const codeOwnAnswer = (turn) => turn.provider?.location === 'code' && isOwn(turn.facts);

export function Answer({turn}) {
  const sources = sourceLines(turn.sources);
  return (
    <section className={styles.answer} aria-label="AI answer" aria-live="polite" data-testid="ask-answer">
      {turn.answerState === 'waiting' ? <p className={styles.dim} role="status">The local AI is writing (checked sentence by sentence)…</p> : null}
      {/* T-2458: each sentence with what it rests on (library source numbers, MarketMind fact names) */}
      {/* T-4297: sentences MarketMind wrote in code about your own trades only repeat the facts card above: one short line instead */}
      {turn.sentences.length && codeOwnAnswer(turn) ? <p className={styles.dim} data-testid="ask-facts-only">The AI's explanation did not stand, so the facts above are the answer.</p> : null}
      {turn.sentences.length && !codeOwnAnswer(turn) ? <p>{turn.sentences.map((s, k) => { const mark = citeMark(turn.citations?.[k]);
        return <span key={k} data-sentence={k}>{s}{mark ? <sup className={styles.dim} data-cite={k}> {mark}</sup> : null}{' '}</span>; })}</p> : null}
      {turn.withheld ? <p className={styles.withheld}>{turn.withheld}</p> : null}
      {turn.cut ? <p className={styles.dim} data-testid="ask-cut">{turn.cut}</p> : null}
      {turn.answerState === 'unavailable' && turn.reason ? <p className={styles.dim} data-testid="ask-ai-off">{turn.reason}</p> : null}
      {sources.length ? (
        <div className={styles.sources}><strong>Library sources</strong><ul>{sources.map((s) => <li key={s}>{s}</li>)}</ul></div>
      ) : null}
      {/* T-3808: sentences MarketMind wrote in code (the AI's text failed a check) are never labelled AI */}
      {turn.provider ? <span className="ui-chip" data-tone="info" data-ai-label={turn.provider.location === 'code' ? 'off' : 'on'}>{providerLabel(turn.provider)}</span> : null}
    </section>
  );
}

export default function AskMarketMind({search = '', openWith = null}) {
  const [state, dispatch] = useReducer(askReducer, initialAsk);
  const [question, setQuestion] = useState('');
  const latest = useRef(state);
  latest.current = state;
  const button = useRef(null), input = useRef(null), panel = useRef(null), timers = useRef([]), handed = useRef(false);
  const pageSymbol = symbolFromSearch(search);
  const busy = state.turns.some((t) => t.answerState === 'waiting' || t.answerState === 'writing');

  const open = useCallback((symbol) => dispatch({type: 'open', symbol: symbol ?? pageSymbol}), [pageSymbol]);
  const close = useCallback(() => { dispatch({type: 'close'}); requestAnimationFrame(() => button.current?.focus()); }, []);

  useEffect(() => {   // the launcher's first request (a press, or a page's "Ask about this" before this code was here)
    if (!openWith || handed.current) return;
    handed.current = true;   // once: a later page change (a new `open`) never reopens it
    open(openWith.symbol);
  }, [openWith, open]);
  useEffect(() => {   // a page's "Ask about this" opens the panel with its subject
    const onAsk = (e) => open(e?.detail?.symbol ? String(e.detail.symbol).toUpperCase() : undefined);
    window.addEventListener(ASK_EVENT, onAsk);
    return () => window.removeEventListener(ASK_EVENT, onAsk);
  }, [open]);
  useEffect(() => { if (state.open) input.current?.focus(); }, [state.open]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  const ask = useCallback(async (text, chosen = null) => {   // chosen: a clarifying question's choice (T-3808)
    const now = latest.current;
    const body = askBody(text, chosen || now.symbol, now.conversationId);
    if (body.question.length < 3) return;
    dispatch({type: 'ask', question: body.question, symbol: body.symbol});
    const base = ideasBaseUrl();
    const facts = fetchJson(`${base}${evidencePath(body)}`)
      .then((f) => dispatch({type: 'facts', facts: f}))
      .catch((e) => dispatch({type: 'factsFailed', reason: e.message}));
    const whole = async (answer, card) => {   // a one-piece answer: its checked sentences shown one by one
      await facts;
      dispatch({type: 'answer', answer, facts: card});
      const sentences = Array.isArray(answer?.sentences) ? answer.sentences : [];
      sentences.forEach((sentence, k) => timers.current.push(setTimeout(() => dispatch({type: 'sentence', sentence}), k * SENTENCE_GAP_MS)));
      timers.current.push(setTimeout(() => dispatch({type: 'done'}), sentences.length * SENTENCE_GAP_MS));
    };
    const post = {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    let streaming = false;
    try {
      const r = await fetch(`${base}${ASK_STREAM_PATH}`, {...post, cache: 'no-store', headers: {...post.headers, Accept: 'text/event-stream'}});
      if (r.status === 404 || r.status === 405) {   // an ideas service from before the stream route
        const out = await fetchJson(`${base}${ASK_PATH}`, post);
        await whole(out.answer, out.facts);
        return;
      }
      if (!r.ok || !r.body) throw new Error(`HTTP ${r.status}`);
      streaming = true;
      await readAskStream(r, dispatch, (answer) => whole(answer, null));
    } catch (e) {
      await facts;
      dispatch(streaming ? {type: 'streamCut', reason: e.message} : {type: 'answerFailed', reason: e.message});
    }
  }, []);

  const submit = (e) => {
    e.preventDefault();
    if (busy || question.trim().length < 3) return;
    ask(question);
    setQuestion('');
  };

  return (
    <>
      <AskButton ref={button} subject={pageSymbol} expanded={state.open} onClick={() => (state.open ? close() : open())} />
      {state.open ? (
        <div id="ask-panel" ref={panel} className={styles.panel} role="dialog" aria-label="Ask MarketMind" data-testid="ask-panel"
          onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } }}>
          <header className={styles.head}>
            <strong>Ask MarketMind</strong>
            <span className={styles.dim}>facts first, then a checked AI explanation · never advice, never an order</span>
            <button type="button" className={styles.plain} onClick={() => dispatch({type: 'reset'})} disabled={busy}>New chat</button>
            <button type="button" className={styles.plain} onClick={close} aria-label="Close Ask MarketMind">Close</button>
          </header>
          <div className={styles.turns}>
            {state.turns.length ? null : <p className={styles.dim}>Ask about a share, an index, an option or the market, e.g. &quot;How is {state.symbol || 'NIFTY'} doing today and is there news?&quot;</p>}
            {state.turns.map((t, k) => (
              <article key={k} className={styles.turn}>
                <p className={styles.q}>{t.question}</p>
                <FactsCard turn={t} busy={busy} onChoose={ask} />
                <Answer turn={t} />
              </article>
            ))}
          </div>
          <form className={styles.form} onSubmit={submit}>
            <label className={styles.subject}>
              <span>About</span>
              <input value={state.symbol || ''} placeholder="market" maxLength={30} aria-label="Share or index (empty: the market)"
                onChange={(e) => dispatch({type: 'symbol', symbol: e.target.value.trim().toUpperCase()})} />
            </label>
            <input ref={input} className={styles.q2} value={question} maxLength={500} placeholder="Your question"
              aria-label="Your question" onChange={(e) => setQuestion(e.target.value)} />
            <button type="submit" className={styles.send} disabled={busy || question.trim().length < 3}>{busy ? 'Writing…' : 'Ask'}</button>
          </form>
        </div>
      ) : null}
    </>
  );
}
