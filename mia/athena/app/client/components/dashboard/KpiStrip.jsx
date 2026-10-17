'use client';
import Link from 'next/link';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {isNum, istShort, pct, shortSector} from './format';
import {researchAll} from '@/lib/market-display';

const SERVICES = {athena: 'Research API', orchestrator: 'Orchestrator', tracker: 'Trade tracker', insight: 'Insight feed', zerodha: 'Kite session', notifier: 'Telegram'};
const OK = new Set(['healthy', 'connected', 'deferred', 'disabled', 'unconfigured']);
const dir = value => (!isNum(value) ? undefined : Number(value) > 0 ? 'up' : Number(value) < 0 ? 'down' : undefined);

function Kpi({label, children, hover, detail, href, tone}) {
  const body = <><span className={styles.kpiLabel}>{label}</span><span className={styles.kpiValue}>{children}</span></>;
  const props = {className: styles.kpi, 'data-tone': tone, ...hover.bind(detail)};
  return href ? <Link href={href} {...props}>{body}</Link> : <span tabIndex={0} {...props}>{body}</span>;
}

// 7 Oct: ONE small line (no wrapping, no big cards). VIX, breadth, best/worst sector, research counts, service dots.
// News and "My trades" were removed from the Dashboard on user feedback (own pages; trades were duplicated).
export default function KpiStrip({stats, universe, ideas, health, hover, insight, stale = false}) {
  const ranked = stats.sectors.filter(s => s.avg !== null);
  const best = ranked[0], worst = ranked.length > 1 ? ranked[ranked.length - 1] : null;
  const bullish = researchAll(ideas.data, 'buy', 'stocks').length + researchAll(ideas.data, 'buy', 'fno').length;
  const bearish = researchAll(ideas.data, 'sell', 'fno').length;
  const vix = insight.data?.vix, breadth = insight.data?.breadth;
  const unhealthy = health.data ? Object.keys(SERVICES).filter(key => health.data[key] && !OK.has(health.data[key]) && health.data[key] !== 'unverified') : [];
  const mark = stale ? <sup title="Last received value, not live">•</sup> : null;
  return (
    <div className={styles.kpiStrip} aria-label="Session summary" role="group">
      {vix && <Kpi label="VIX" hover={hover} detail={<><strong>INDIA VIX</strong><small>{Number(vix.current) > 20 ? 'Elevated expected volatility' : Number(vix.current) < 13 ? 'Low expected volatility' : 'Normal range'}</small></>}>
        {isNum(vix.current) ? Number(vix.current).toFixed(2) : '—'} <em data-dir={dir(vix.percent_change)}>{pct(vix.percent_change, 1)}</em>{mark}</Kpi>}
      {breadth && <Kpi label="Breadth" hover={hover}
        detail={<><strong>Market breadth (NIFTY 50)</strong><HoverRows rows={[['Advancing', breadth.advances], ['Declining', breadth.declines], ['A/D ratio', breadth.ratio ?? '—'], ...(breadth.constituents_quoted != null ? [['Quoted', breadth.constituents_quoted]] : [])]} />{stale && <small>Counts from the last received quotes — not current.</small>}</>}>
        <em data-dir="up">{breadth.advances}▲</em> <em data-dir="down">{breadth.declines}▼</em>{mark}</Kpi>}
      <Kpi label="Sectors" hover={hover}
        detail={ranked.length ? <><strong>Sectors by average move</strong><HoverRows rows={ranked.map(s => [`${shortSector(s.name)} (${s.count})`, pct(s.avg)])} /><small>Equal-weighted, priced companies in {universe.name}.</small></> : <small>Needs company quotes.</small>}>
        {best ? <>{shortSector(best.name)} <em data-dir={dir(best.avg)}>{pct(best.avg, 1)}</em>{worst && <> · {shortSector(worst.name)} <em data-dir={dir(worst.avg)}>{pct(worst.avg, 1)}</em></>}</> : '—'}</Kpi>
      <Kpi label="Research" href="/orchestrator" hover={hover} tone={ideas.error ? 'warn' : undefined}
        detail={<><strong>Research setups</strong><HoverRows rows={[['Bullish: stocks + bought calls', bullish], ['Bearish: bought puts', bearish], ['As of', ideas.data?.as_of ? (/^\d{4}-\d{2}-\d{2}$/.test(ideas.data.as_of) ? `${istShort(`${ideas.data.as_of}T15:30:00+05:30`).replace(/ \d\d:\d\d$/, '')} close` : `${istShort(ideas.data.as_of)} IST`) : '—']]} /><small>{ideas.error || 'Rule-based research. Live alerts need Orchestrator approval.'}</small></>}>
        {ideas.error && !ideas.data ? 'Offline' : ideas.data ? <>{bullish} bullish · {bearish} bearish</> : '…'}</Kpi>
      <Kpi label="System" href="/orchestrator" hover={hover} tone={health.error ? 'warn' : unhealthy.length ? 'bad' : undefined}
        detail={<><strong>Services</strong><HoverRows rows={Object.entries(SERVICES).map(([key, name]) => [name, health.error ? 'unreachable from this browser' : health.data?.[key] || 'unknown'])} /></>}>
        <span className={styles.dots}>{Object.entries(SERVICES).map(([key, name]) => {
          const state = health.error ? 'unknown' : health.data?.[key] || 'unknown';
          return <i key={key} data-state={OK.has(state) ? (state === 'healthy' || state === 'connected' ? 'ok' : 'off') : state === 'unknown' || state === 'unverified' ? 'unknown' : 'bad'} aria-label={`${name}: ${state}`} />;
        })}</span></Kpi>
    </div>
  );
}
