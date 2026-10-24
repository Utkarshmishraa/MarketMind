'use client';
import {ageSeconds, ageText, timestampAge} from '@/lib/ist-format';
// T-395 company research drawer: opens on demand only (nothing is requested before it opens), Esc closes. Price and
// age from the heatmap quote, cited research from /api/knowledge/ask, and a link to the Live chart page: no chart is
// drawn or requested here (charts on demand).
import {useEffect, useRef, useState} from 'react';
import {askResearch} from '@/lib/api-client';
import AiLabel from '@/components/ui/AiLabel';
import styles from './Dashboard.module.css';
import {istClockSeconds, isNum, price, signedPct} from './model';

export const liveChartHref = symbol => `/chart?symbol=${encodeURIComponent(symbol)}`;
const safeUrl = value => { try { const u = new URL(value); return ['http:', 'https:'].includes(u.protocol) ? u.href : null; } catch { return null; } };

export function DrawerBody({symbol, item, indexName, now, research, error}) {
  const has = item && isNum(item.currentPrice) && Number(item.currentPrice) > 0;
  const age = item?.quoteTimestamp ? ageSeconds(item.quoteTimestamp, now) : null;
  const sources = research?.results || [];
  return (
    <>
      <dl className={styles.kv}>
        <div><dt>Price</dt><dd>{has ? `₹${price(item.currentPrice)}` : 'UNAVAILABLE · no quote'}<small title={timestampAge(item?.quoteTimestamp, now).title}>{item?.quoteTimestamp ? ` · as of ${istClockSeconds(item.quoteTimestamp)} · ${ageText(age)}` : ' · no quote timestamp'}{item && item.quoteStatus !== 'VALID' ? ` · ${item.quoteStatus}` : ''}</small></dd></div>
        <div><dt>Since previous close</dt><dd>{item ? signedPct(item.dayChangePct) : '—'}</dd></div>
        <div><dt>Index · sector</dt><dd>{indexName || '—'} · {item?.sector || 'sector unavailable'}</dd></div>
      </dl>
      <h3 className={styles.h3}>Research summary (cited sources)</h3>
      {!research && !error && <p role="status" className={styles.from}>Looking up indexed sources…</p>}
      {error && <p role="alert" className={styles.unavailable}>{error}</p>}
      {/* T-1403: every AI answer names its provider and says not advice (the shared AiLabel) */}
      {research && <p>{research.answer ? <><AiLabel model={research.model || research.provider_model || null} provider={research.provider || null} local={research.local === true ? true : undefined} /> {research.answer}</> : 'No research summary was returned.'}</p>}
      {research && (
        <ul className={styles.sources}>
          {!sources.length && <li>No supporting documents returned for this lookup.</li>}
          {sources.map((s, i) => (
            <li key={s.documentId || i}><b>{s.title || s.symbol || 'Source'}</b> <small>{s.sourceName || 'Indexed source'}{s.publishedAt ? ` · published ${s.publishedAt}` : ' · publication time unavailable'}</small>
              {(s.citations || []).slice(0, 1).map((c, j) => safeUrl(c.url) && <a key={j} href={safeUrl(c.url)} target="_blank" rel="noopener noreferrer"> original ↗</a>)}</li>
          ))}
        </ul>
      )}
      <p className={styles.from}>Research evidence is context; it does not approve a trade or validate a risk check.</p>
      <div className={styles.actions}>
        <a className={`${styles.btn} ${styles.primary}`} href={liveChartHref(symbol)}>Open in Live chart</a>
        <a className={styles.btn} href="/news?tab=knowledge">More in News › Knowledge</a>
      </div>
    </>
  );
}

export default function ResearchDrawer({symbol, item, indexName, now, onClose}) {
  const [research, setResearch] = useState(null);
  const [error, setError] = useState('');
  const closeRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  useEffect(() => {   // once per opening (the page re-renders every second for the data ages; focus is not moved again)
    const previous = document.activeElement;
    closeRef.current?.focus({preventScroll: true});
    const onKey = e => { if (e.key === 'Escape') onCloseRef.current(); };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); if (previous?.isConnected) previous.focus({preventScroll: true}); };
  }, []);
  useEffect(() => {
    let active = true;
    setResearch(null); setError('');
    askResearch({query: `Reported news and research for ${symbol}`, symbol})
      .then(r => { if (active) setResearch(r); })
      .catch(() => { if (active) setError('Research evidence unavailable. Try again in AI -> News & knowledge.'); });
    return () => { active = false; };
  }, [symbol]);
  return (
    <aside className={styles.drawer} role="dialog" aria-modal="false" aria-labelledby="dash2-drawer-title">
      <div className={styles.cardHead}>
        <h2 id="dash2-drawer-title">{symbol} · company research</h2>
        <span className={styles.grow} />
        <button ref={closeRef} type="button" className={styles.btn} onClick={onClose}>Close (Esc)</button>
      </div>
      <DrawerBody symbol={symbol} item={item} indexName={indexName} now={now} research={research} error={error} />
    </aside>
  );
}
