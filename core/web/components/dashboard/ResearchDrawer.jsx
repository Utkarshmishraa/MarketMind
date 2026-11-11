'use client';
import {ageSeconds, ageText, timestampAge} from '@/lib/ist-format';
// T-395 company research drawer: opens on demand only (nothing is requested before it opens), Esc closes. Price and
// age from the heatmap quote, cited research from /api/knowledge/ask, and a link to the Live chart page: no chart is
// drawn or requested here (charts on demand). T-1666: shown in the app's one drawer (ui/Drawer), no overlay of its own.
import {useEffect, useState} from 'react';
import {DrawerEntry} from '@/components/ui/Drawer';
import {askResearch} from '@/lib/api-client';
import AiLabel from '@/components/ui/AiLabel';
import FactTiles from '@/components/ui/FactTiles';
import {safeHttpUrl} from '@/lib/safe-url';
import styles from './Dashboard.module.css';
import {isNum} from './model';
import {istClock} from '@/lib/ist-format';
import {exactMoney, moveText} from '@/lib/ui-core/money.js';
import {factValue} from '@/lib/ui-core/fact-format.js';

export const liveChartHref = symbol => `/chart?symbol=${encodeURIComponent(symbol)}`;
const quoteStatusText = status => status === 'LAST_CLOSE' ? 'last close' : factValue(status);

export const RULE_TEXT_LABEL = 'MarketMind rule text';

/** T-2451: the AI label only when a model wrote the answer and says which; anything else is MarketMind's fixed wording. */
export function AnswerLabel({research}) {
  const model = research?.model || research?.provider_model || null;
  if (research?.answer_source === 'model' && (model || research?.provider)) {
    return <AiLabel model={model} provider={research.provider || null} local={research.local === true ? true : undefined} />;
  }
  return <span className="ui-chip" data-tone="info" data-source-label="rule" title="Fixed wording from MarketMind's code; no AI wrote it.">{RULE_TEXT_LABEL}</span>;
}

export function DrawerBody({symbol, item, indexName, now, research, error, aiHidden = false}) {
  // T-1082: with the owner's demo switch on, an answer a model wrote is not drawn (the cited sources still are)
  const modelAnswer = research?.answer_source === 'model';
  const has = item && isNum(item.currentPrice) && Number(item.currentPrice) > 0;
  const age = item?.quoteTimestamp ? ageSeconds(item.quoteTimestamp, now) : null;
  const sources = research?.results || [];
  return (
    <>
      {/* owner 12 Nov 2026: the popup's figures as KPI tiles (label, value, source and age) */}
      <FactTiles testId="research-tiles" label={`${symbol}: figures`} tiles={[
        {key: 'price', label: 'Price', value: has ? exactMoney(item.currentPrice) : null,
          foot: <span title={timestampAge(item?.quoteTimestamp, now).title}>{item?.quoteTimestamp ? `Kite · ${istClock(item.quoteTimestamp, true)} · ${ageText(age)}` : 'no quote time'}{item && item.quoteStatus !== 'VALID' ? ` · ${quoteStatusText(item.quoteStatus)}` : ''}</span>},
        {key: 'move', label: 'Since previous close', value: item ? moveText(item.dayChangePct) : null, foot: 'Kite quote'},
        {key: 'sector', label: 'Sector', value: item?.sector || 'Not known', foot: `${indexName || 'index'} member list (NSE)`},
      ]} />
      <h3 className={styles.h3}>Research summary (cited sources)</h3>
      {!research && !error && <p role="status" className={styles.from}>Looking up indexed sources…</p>}
      {error && <p role="alert" className={styles.unavailable}>{error}</p>}
      {/* T-1403: every AI answer names its provider and says not advice (the shared AiLabel). T-2451: only model
          output carries it; the server's fixed sentences (answer_source "rule_text") are labelled as rule text */}
      {research && !(aiHidden && modelAnswer) && <p>{research.answer ? <><AnswerLabel research={research} /> {research.answer}</> : 'No research summary was returned.'}</p>}
      {research && (
        <ul className={styles.sources}>
          {!sources.length && <li>No supporting documents returned for this lookup.</li>}
          {sources.map((s, i) => (
            <li key={s.documentId || i}><b>{s.title || s.symbol || 'Source'}</b> <small>{s.sourceName || 'Indexed source'}{s.publishedAt ? ` · published ${s.publishedAt}` : ' · publication time unavailable'}</small>
              {(s.citations || []).slice(0, 1).map((c, j) => safeHttpUrl(c.url) && <a key={j} href={safeHttpUrl(c.url)} target="_blank" rel="noopener noreferrer"> original ↗</a>)}</li>
          ))}
        </ul>
      )}
      <p className={styles.from}>Research evidence is context; it does not approve a trade or validate a risk check.</p>
      <div className={styles.actions}>
        <a className={`${styles.btn} ${styles.primary}`} href={liveChartHref(symbol)}>Open in Live chart</a>
        {aiHidden ? null : <a className={styles.btn} href="/system?tab=ai">AI library: System › AI</a>}
      </div>
    </>
  );
}

export default function ResearchDrawer({symbol, item, indexName, now, onClose, aiHidden = false}) {
  const [research, setResearch] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    setResearch(null); setError('');
    askResearch({query: `Reported news and research for ${symbol}`, symbol})
      .then(r => { if (active) setResearch(r); })
      .catch(() => { if (active) setError('Research evidence unavailable. Try again later.'); });
    return () => { active = false; };
  }, [symbol]);
  return (
    <DrawerEntry open={Boolean(symbol)} id="research" openKey={symbol} onClose={onClose} title={`${symbol} · company research`}>
      <DrawerBody symbol={symbol} item={item} indexName={indexName} now={now} research={research} error={error} aiHidden={aiHidden} />
    </DrawerEntry>
  );
}
