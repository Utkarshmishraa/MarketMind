'use client';

import {useCallback, useEffect, useMemo, useState} from 'react';
import {getTickerScanStatus, triggerTickerScan} from '@/lib/api-client';
import MarketResearchPanel from './MarketResearchPanel';
import PageHeader, {StatusPill} from './ui/PageHeader';
import IconButton from './ui/IconButton';
import styles from './dashboard/Dashboard.module.css';
import IndexStrip, {stripVerdict} from './dashboard/IndexStrip';
import DataSourceSelector from './DataSourceSelector';
import KpiStrip from './dashboard/KpiStrip';
import Heatmap from './dashboard/Heatmap';
import Movers from './dashboard/Movers';
import ResearchRail from './dashboard/ResearchRail';
import {useHoverCard} from './dashboard/HoverCard';
import {isNum, istDay} from './dashboard/format';
import {
  ORCHESTRATOR_URL, useIndexCatalogue, useIndexUniverse, useInsightIndices,
  useOrchestratorIdeas, useScanStatus, useServiceHealth,
} from './dashboard/useDashboardData';

// Labels are the exchange (Kite) index names, never a shortened or invented one ('NIFTY BANK', not 'Bank').
const FAVOURITES = ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100'];

function sessionLabel(now = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'})
    .formatToParts(now).map(p => [p.type, p.value]));
  const minutes = Number(parts.hour) * 60 + Number(parts.minute);
  // Weekday clock only; exchange holidays are not known here, so this never claims the market is open.
  if (['Sat', 'Sun'].includes(parts.weekday)) return {text: 'Weekend', tone: 'neutral'};
  if (minutes >= 555 && minutes < 930) return {text: 'Session hours', tone: 'good'};
  return {text: minutes < 555 ? 'Pre-open' : 'After close', tone: 'neutral'};
}

function summarise(items) {
  let up = 0, down = 0, flat = 0, missing = 0, total = 0;
  const bySector = new Map();
  items.forEach(item => {
    if (!isNum(item.dayChangePct) || item.quoteStatus === 'MISSING') { missing += 1; return; }
    const n = Number(item.dayChangePct);
    total += n;
    if (n > 0) up += 1; else if (n < 0) down += 1; else flat += 1;
    const entry = bySector.get(item.sector) || {name: item.sector, sum: 0, count: 0};
    entry.sum += n; entry.count += 1; bySector.set(item.sector, entry);
  });
  const priced = up + down + flat;
  const sectors = [...bySector.values()].map(s => ({name: s.name, count: s.count, avg: s.sum / s.count})).sort((a, b) => b.avg - a.avg);
  const unpriced = [...new Set(items.map(item => item.sector))].filter(name => !bySector.has(name)).map(name => ({name, count: 0, avg: null}));
  return {up, down, flat, missing, avg: priced ? total / priced : null, sectors: [...sectors, ...unpriced]};
}

export default function SignalHeatmapDashboard() {
  const [selected, setSelected] = useState('NSE:NIFTY 50');
  const [hydrated, setHydrated] = useState(false);
  const [researchSymbol, setResearchSymbol] = useState('');
  const [startingScan, setStartingScan] = useState(false);
  const [scanError, setScanError] = useState('');
  const hover = useHoverCard();

  useEffect(() => { setHydrated(true); }, []);

  const catalogue = useIndexCatalogue();
  const universe = useIndexUniverse(selected);
  const insight = useInsightIndices();
  const ideas = useOrchestratorIdeas();
  const health = useServiceHealth();
  const scan = useScanStatus(getTickerScanStatus);

  const stats = useMemo(() => summarise(universe.items), [universe.items]);
  // Only indices with a verified official constituent list are offered (catalogue has_members); nothing without data.
  // While the catalogue is still loading the favourites stay so the page is not blank.
  const verified = useMemo(() => catalogue.rows.filter(row => row.has_members === true), [catalogue.rows]);
  const selectable = useMemo(() => new Set(verified.map(row => row.provider_symbol)), [verified]);
  const choices = useMemo(() => FAVOURITES
    .filter(symbol => !catalogue.rows.length || verified.some(row => row.symbol === symbol))
    .map(symbol => ({value: `NSE:${symbol}`, label: symbol, title: symbol})), [catalogue.rows.length, verified]);
  const extraIndices = useMemo(() => verified.filter(row => !FAVOURITES.includes(row.symbol)), [verified]);

  const scanning = Boolean(scan.data?.running);
  const runScan = useCallback(async () => {
    setStartingScan(true); setScanError('');
    try {
      await Promise.all([
        triggerTickerScan({forceUniverseRefresh: false, maxSymbols: 50}),
        fetch(`${ORCHESTRATOR_URL}/api/orchestrator/ideas/scan`, {method: 'POST'}).then(r => { if (!r.ok) throw new Error('Research scan rejected'); }),
      ]);
      await Promise.all([scan.reload(), ideas.reload()]);
    } catch (error) {
      setScanError(error instanceof Error ? error.message : 'Could not start the scan.');
    } finally { setStartingScan(false); }
  }, [scan, ideas]);

  const testMode = ideas.data?.test_mode;
  const session = hydrated ? sessionLabel() : null;
  const quote = universe.indexQuote;
  const staleQuotes = universe.items.filter(item => isNum(item.dayChangePct) && item.quoteStatus !== 'VALID').length
    + (quote && quote.status !== 'VALID' ? 1 : 0);
  // Same verdict as the index strip (T-213), so the pill and the tiles can never disagree.
  const strip = stripVerdict(insight);
  const indexStale = Boolean(insight.data) && strip.stale;
  // After the session ends every quote is the last close: say so once, with its date, instead of "N stale" everywhere.
  const closeDay = strip.closed ? istDay(insight.data?.orchestrator?.observed_at) : '';
  const progress = Math.max(0, Math.min(100, Number(scan.data?.progressPct || 0)));

  return (
    <main className={`container ${styles.dash}`} onScroll={hover.hide}>
      <PageHeader
        title="Dashboard"
        purpose="The market at a glance: index levels first, then which stocks and sectors are moving, then research ideas."
        status={<>
          {/* F6-02: the pill follows the ACTIVE flag (replay is switched off while the market session is live); a setting that is merely enabled shows nothing. */}
          {(testMode?.active ?? testMode?.enabled) && <StatusPill tone="warn" title={`${testMode.label}: replay results stay in the Orchestrator's test store and are never forwarded. Live alerts are not affected.`}>Test mode</StatusPill>}
          {universe.status === 'DEGRADED' && <StatusPill tone="bad" title="Kite quote requests are failing — refresh the broker session from Settings">Quotes offline</StatusPill>}
          {universe.status !== 'DEGRADED' && closeDay && <StatusPill tone="neutral" title="The session has ended: prices are the last session close, not live. Live quotes resume at the next open.">{`Last close · ${closeDay} IST`}</StatusPill>}
          {universe.status !== 'DEGRADED' && !closeDay && (staleQuotes > 0 || indexStale) && <StatusPill tone="warn" title={`${staleQuotes} company/index prices${indexStale ? ' and the index strip' : ''} are not live (last received values). Check the source before relying on any price or move.`}>Quotes stale</StatusPill>}
          {session && <StatusPill tone={session.tone} title="Weekday clock in IST; exchange holidays are not checked here">{session.text}</StatusPill>}
        </>}
        actions={<>
          <IconButton icon="scan" label={scanning ? `Scanning ${scan.data?.symbolsProcessed || 0}/${scan.data?.symbolsTotal || 50}` : 'Run research scan'} busy={scanning || startingScan} onClick={runScan} />
          <IconButton icon="refresh" label="Refresh research" onClick={() => { ideas.reload(); scan.reload(); }} />
        </>}>
      </PageHeader>
      <KpiStrip universe={universe} stats={stats} ideas={ideas} health={health} hover={hover} insight={insight} stale={indexStale} />
      {(scanning || startingScan) && <div className={styles.progress} role="progressbar" aria-label="Scan progress" aria-valuenow={Math.round(progress)}><span style={{width: `${progress}%`}} /></div>}
      {(scanError || scan.error) && <p className={styles.alert} role="alert">{scanError || scan.error}</p>}

      <DataSourceSelector compact />

      <div className={styles.body}>
        <IndexStrip feed={insight} selected={selected} onSelect={setSelected} hover={hover} selectable={selectable} />
        <Heatmap key={selected} universe={universe} sectors={stats.sectors} hover={hover} onOpen={setResearchSymbol}
          choices={choices} more={extraIndices} selected={selected} onSelect={setSelected} closeDay={closeDay} />
        <div className={styles.rail}>
          <Movers items={universe.items} hover={hover} onOpen={setResearchSymbol} />
          <ResearchRail ideas={ideas} hover={hover} onScan={runScan} scanning={scanning || startingScan} />
        </div>
      </div>

      {hover.node}
      {researchSymbol && <MarketResearchPanel key={researchSymbol} symbol={researchSymbol}
        selectedItem={universe.items.find(item => item.symbol === researchSymbol)} indexName={universe.name}
        membershipSource={universe.source} onClose={() => setResearchSymbol('')} />}
    </main>
  );
}
