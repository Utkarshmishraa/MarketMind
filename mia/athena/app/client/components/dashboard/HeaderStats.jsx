'use client';
import Link from 'next/link';
import {useCallback, useState} from 'react';
import {TradeJournalDialog, useTradeJournal} from '../trades/TradeJournal';
import {dayFigures, dayRows} from '@/lib/day-summary';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {istDateTime, istShort, pct, shortSector} from './format';
import {stripVerdict} from './IndexStrip';

const SERVICES = {athena: 'Research API', orchestrator: 'Orchestrator', tracker: 'Trade tracker', insight: 'Insight feed', zerodha: 'Kite session', notifier: 'Telegram'};
const OK = new Set(['healthy', 'connected', 'deferred', 'disabled', 'unconfigured']);

function Stat({label, children, hover, detail, href, onClick, tone, wide, ariaLabel}) {
  const body = <><span className={styles.statLabel}>{label}</span><span className={styles.statValue}>{children}</span></>;
  const props = {className: styles.stat, 'data-tone': tone, 'data-wide': wide || undefined, ...hover.bind(detail)};
  if (onClick) return <button type="button" aria-label={ariaLabel} {...props} onClick={onClick}>{body}</button>;
  if (href) return <Link href={href} {...props}>{body}</Link>;
  return <span tabIndex={0} {...props}>{body}</span>;
}

// Dashboard summary as one header row: each stat is a single value with its detail on hover.
export default function HeaderStats({universe, stats, ideas, news, health, hover, insight, day = {data: null, error: ''}}) {
  const journal = useTradeJournal();
  const [tradesOpen, setTradesOpen] = useState(false);
  const openTrades = useCallback(() => { hover.hide(); setTradesOpen(true); }, [hover]);
  const closeTrades = useCallback(() => setTradesOpen(false), []);
  const {sectors} = stats;
  const ranked = sectors.filter(s => s.avg !== null);
  const best = ranked[0], worst = ranked.length > 1 ? ranked[ranked.length - 1] : null;
  const buys = (ideas.data?.buy || []).length, sells = (ideas.data?.sell || []).length;
  const stories = news.data?.items || [];
  // 'unverified' = no recent Kite call to judge by (T-212): neutral, not a red failure. 'expired' stays red.
  const unhealthy = health.data ? Object.keys(SERVICES).filter(key => health.data[key] && !OK.has(health.data[key]) && health.data[key] !== 'unverified') : [];
  // T-256 / A-8: ONE breadth, the Nifty 50 figure from the index feed (same source and stale marker as the strip tile).
  const breadth = insight?.data?.breadth;
  const verdict = stripVerdict(insight);
  const figures = dayFigures(day.data);
  const dayUnavailable = !day.data && Boolean(day.error);

  return (
    <div className={styles.headerStats} aria-label="Session summary" role="group">
      <Stat label="Breadth" hover={hover} tone={breadth && verdict.stale ? 'warn' : undefined}
        detail={breadth ? <><strong>Market breadth (NIFTY 50)</strong><HoverRows rows={[['Advancing', breadth.advances], ['Declining', breadth.declines], ['A/D ratio', breadth.ratio ?? '—'], ['Source', verdict.label], ['As of', verdict.asOf], ['Status', verdict.statusText]]} />{verdict.stale && <small>Counts from the last received quotes — not current.</small>}</> : <small>{insight?.error || 'Breadth is not available from the index feed.'}</small>}>
        {breadth ? <>{breadth.advances}<em className={styles.up}>▲</em> {breadth.declines}<em className={styles.down}>▼</em></> : '—'}
      </Stat>
      <Stat label="Sectors" hover={hover}
        detail={ranked.length ? <><strong>Sectors by average move</strong><HoverRows rows={ranked.map(s => [`${shortSector(s.name)} (${s.count})`, pct(s.avg)])} /><small>Equal-weighted, priced companies in {universe.name}.</small></> : <small>Needs company quotes.</small>}>
        {best ? <>{shortSector(best.name)} <em className={best.avg >= 0 ? styles.up : styles.down}>{pct(best.avg, 1)}</em>{worst && <> · {shortSector(worst.name)} <em className={worst.avg >= 0 ? styles.up : styles.down}>{pct(worst.avg, 1)}</em></>}</> : '—'}
      </Stat>
      <Stat label="Research" href="/orchestrator" hover={hover} tone={ideas.error ? 'warn' : undefined}
        detail={<><strong>Research setups</strong><HoverRows rows={[['Buy', buys], ['Sell', sells], ['As of', ideas.data?.as_of ? `${istShort(ideas.data.as_of)} IST` : '—']]} /><small>{ideas.error || 'Rule-based research. Live alerts need Orchestrator approval.'}</small></>}>
        {ideas.error && !ideas.data ? 'Offline' : ideas.data ? <>{buys}<em className={styles.up}>▲</em> {sells}<em className={styles.down}>▼</em></> : '…'}
      </Stat>
      <Stat label="My trades" ariaLabel="Trades & session review" hover={hover} onClick={openTrades} tone={dayUnavailable ? 'warn' : undefined}
        detail={<><strong>My trades · today</strong>{dayUnavailable ? <small>{day.error}</small> : <HoverRows rows={dayRows(day.data)} />}<small>Day figures come from the Trade Tracker (fills basis, gross). Click for the session review.</small></>}>
        {dayUnavailable ? 'Offline' : <em data-tone={figures.totalTone} className={figures.totalTone === 'up' ? styles.up : figures.totalTone === 'down' ? styles.down : undefined}>{figures.total}</em>}
      </Stat>
      <Stat label="News" href="/news" hover={hover} wide
        detail={stories.length ? <><strong>Recent headlines</strong><ul className={styles.hoverList}>{stories.slice(0, 3).map(s => <li key={s.id || s.url || s.title}>{s.title}<small>{[s.source, istDateTime(s.publishedAt)].filter(Boolean).join(' · ')}</small></li>)}</ul></> : <small>{news.error ? 'News unavailable' : 'No recent stories'}</small>}>
        <span className={styles.statHeadline}>{stories[0]?.title || (news.error ? 'Unavailable' : '…')}</span>
      </Stat>
      <Stat label="System" href="/orchestrator" hover={hover} tone={health.error ? 'warn' : unhealthy.length ? 'bad' : undefined}
        detail={<><strong>Services</strong><HoverRows rows={Object.entries(SERVICES).map(([key, name]) => [name, health.error ? 'unreachable from this browser' : health.data?.[key] || 'unknown'])} /></>}>
        <span className={styles.dots}>{Object.entries(SERVICES).map(([key, name]) => {
          const state = health.error ? 'unknown' : health.data?.[key] || 'unknown';
          return <i key={key} data-state={OK.has(state) ? (state === 'healthy' || state === 'connected' ? 'ok' : 'off') : state === 'unknown' || state === 'unverified' ? 'unknown' : 'bad'} aria-label={`${name}: ${state}`} />;
        })}</span>
      </Stat>
      {tradesOpen && <TradeJournalDialog journal={journal} onClose={closeTrades} />}
    </div>
  );
}
