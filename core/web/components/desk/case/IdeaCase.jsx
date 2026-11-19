'use client';
// Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): the selected idea's case file in Ideas, as
// the old Desk drew it (components/desk/DeskCase.jsx + deskCards.jsx before the 8 Nov rebuild): the header (contract,
// side, expiry, Kite symbol with Copy, Open Kite where YOU place the order, the quick-view chart, the chart at the alert)
// and the case cards in urgency order: Decision and Money needed per lot (act now), Trade levels, Exit liquidity,
// Against the plan and Past results (watch), the option strike context, this idea's alerts, the AI note and your
// process note (information). The facts are ONE prepared read (core/ideas/idea_detail.py); the Size card, the strike
// line, the AI note and the process note read their own part for this idea only. Nothing here orders anything.
import {lazy, Suspense, useEffect, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import CardGrid from '@/components/ui/CardGrid';
import ReadError from '@/components/ui/ReadError';
import CopyKiteSymbol from '@/components/personal/CopyKiteSymbol';
import {useContractQuickView} from '@/components/chart/quick-view-context';
import {getJson} from '@/lib/get-json';
import {copyPlainText} from '@/lib/clipboard';
import {KITE_URL, kiteFind} from '@/lib/kite-find';
import {ideasBaseUrl, isTrustedAppHostname} from '@/lib/backend-transport';
import {alertChartHref} from '@/lib/alert-chart-link';
import {lastGoodText} from '@/lib/read-failure';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {BODIES} from './CaseCards';
// T-4237: the signal chart's code (and the chart library under it) is downloaded only when a case with a trigger opens
const TriggerSnippet = lazy(() => import('@/components/chart/TriggerSnippet'));
import AiNote from './AiNote';
import OptionWallsLine from './OptionWallsLine';
import ProcessNote from './ProcessNote';
import SizeCard from './SizeCard';
import {CARD_NAMES, IDEA_KEY, IDEA_PATH, PROCESS_PATH, caseCardIds, servedCard, sideWords, sizeTitle, urgencyOf} from './case-model';
import styles from './Case.module.css';

/** The idea's case read (one per selected idea; the server keeps it until the idea changes). */
/** Owner 12 Nov (flicker): a new Desk view version re-reads the same idea's case; the last case stays on screen until
 *  the new one answers (only for the same idea; another idea shows its own loading line). */
export function keepSameIdea(eventId) {
  return (prev, prevQuery) => (prev && prevQuery?.queryKey?.[1] === String(eventId || '') ? prev : undefined);
}

export function useIdeaCase(eventId, viewVersion) {
  return useQuery({queryKey: [...IDEA_KEY(eventId || ''), viewVersion || ''], enabled: Boolean(eventId), retry: false,
    refetchOnWindowFocus: false, staleTime: 10_000, placeholderData: keepSameIdea(eventId),
    queryFn: () => getJson(`${ideasBaseUrl()}${IDEA_PATH(eventId)}`, {maxAgeMs: 0})});
}

async function saveProcess(ideaId, body) {
  const r = await fetch(`${ideasBaseUrl()}${PROCESS_PATH(ideaId)}`, {method: 'POST',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const d = await r.json().catch(() => ({}));
  const listed = Array.isArray(d.detail) ? d.detail.map(x => (x && x.msg ? `${(x.loc || []).slice(-1)[0] || 'note'}: ${x.msg}` : '')).filter(Boolean).join('; ') : '';
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : listed || `HTTP ${r.status}`);
  return d;
}

/** The contract the shell's one quick view opens for this idea (old desk-quick-view.js contractOf). */
export function quickContract(idea) {
  const h = idea?.head;
  if (!h?.symbol) return null;
  return {symbol: String(h.symbol).slice(0, 40), exchange: h.exchange || null, ideaId: idea.idea_id || null, label: h.label,
    underlying: h.chart?.symbol || null, kind: h.chart?.contract ? 'OPTION' : 'EQUITY'};
}

/** A Copy button for plain text (the Kite search words), with the shared clipboard's fallbacks; Copied / Copy failed. */
export function CopyText({text, label, title}) {
  const [state, setState] = useState('idle');
  const copy = (event) => {
    event.preventDefault();
    copyPlainText(text).then(() => setState('done'), () => setState('failed'));
  };
  return <button type="button" className="ui-btn" onClick={copy} title={title} data-copy-state={state} data-testid="case-copy-search">
    {state === 'done' ? 'Copied' : state === 'failed' ? `Copy failed: ${text}` : label}</button>;
}

function CaseHead({idea}) {
  const qv = useContractQuickView();
  const h = idea.head || {};
  const c = h.chart || {};
  const href = alertChartHref({symbol: c.symbol, contract: c.contract, exchange: c.exchange, strike: c.strike,
    optionType: c.optionType, expiry: c.expiry, timeframe: c.timeframe, at: c.at, what: 'alert', entry: c.entry,
    stop: c.stop, t1: c.t1});
  const contract = quickContract(idea);
  // T-3826: the contract as Kite lists it, its segment and expiry date, and the text Kite's search finds (lib/kite-find.ts)
  const find = kiteFind({tradingsymbol: c.contract || h.symbol, exchange: c.exchange || h.exchange, expiry: c.expiry,
    strike: c.strike, optionType: c.optionType, underlying: c.contract ? c.symbol : null});
  const copySearch = () => (find ? copyPlainText(find.search).catch(() => {}) : null);
  return <div className={styles.head} data-testid="idea-case-head">
    {h.side ? <span data-field="direction">{sideWords(h.side, c.optionType)}</span> : null}
    {find ? <span data-field="kite-name" data-testid="case-kite-name">{find.name}</span> : null}
    {find?.segment ? <span className="ui-chip" data-tone="mute" data-field="segment" title="Exchange segment">{find.segment}</span> : null}
    {find?.expiry ? <span className="ui-chip" data-tone="mute" data-field="expiry">{find.expiry}</span> : null}
    {h.expiry ? <span className="ui-chip" data-tone="mute" data-field="horizon">{h.expiry}</span> : null}
    {find && find.search !== find.code ? <CopyText text={find.search} label="Copy for Kite search"
      title={`Copies "${find.search}": Kite's search lists this strike's expiries; pick ${find.expiry || 'the expiry above'}`} /> : null}
    {h.symbol ? <span data-field="code" title="Trading code. Whether Kite's search takes it is not verified">
      <CopyKiteSymbol symbol={find?.code || h.symbol} exchange={find?.segment || h.exchange} /></span> : null}
    {h.symbol ? <a className="ui-btn" href={KITE_URL} target="_blank" rel="noopener noreferrer" onClick={copySearch}
      data-testid="case-open-kite" aria-label="Open Kite and paste in its search (you place the order)"
      title={`Opens Kite's home in a new tab and copies "${find?.search || h.symbol}" for its search. Nothing is pre-filled; MarketMind places no orders.`}>
      Open Kite, paste in search</a> : null}
    {contract ? <button type="button" className="ui-btn" data-quick-view="desk" data-testid="case-chart"
      title="Chart, price and your levels (key F; Esc closes)" onClick={() => qv.open(contract)}>Quick view</button> : null}
    {href ? <a className="ui-btn" href={href} data-testid="case-alert-chart" title="Opens Charts on this contract at the alert time, with the idea's levels">Chart at the alert ›</a> : null}
  </div>;
}

/** The cards of one served idea (GridCard[]), in the old Desk's order. */
export function ideaCards(idea, {now = null, readOnly = true, band = null} = {}) {
  const live = provenanceLabel('LIVE', 'market');
  return caseCardIds(idea).map(id => {
    const card = servedCard(idea, id);
    const title = id === 'size' ? sizeTitle(idea.size?.sizing?.unit) : CARD_NAMES[id];
    const base = {id, title: card?.title || title, urgency: urgencyOf(id, band),
      provenance: card?.provenance === 'MODELLED_BACKTEST' ? provenanceLabel('MODELLED_BACKTEST', 'backtest') : card?.provenance ? live : null};
    if (card && BODIES[id]) { const Body = BODIES[id]; return {...base, body: <Body card={card} />}; }
    if (id === 'signal') return {...base, provenance: live, body: <Suspense fallback={<p className={styles.state} role="status">Loading the chart…</p>}><TriggerSnippet trigger={idea.trigger} /></Suspense>};
    if (id === 'size') return {...base, provenance: live, body: <SizeCard size={idea.size} />};
    if (id === 'strike') return {...base, provenance: live, body: <OptionWallsLine subject={idea.strike} now={now} />};
    // the card grid draws `full` under `body` when the card is opened: the whole note, without the face's label again
    if (id === 'ai') return {...base, body: <AiNote ideaId={idea.idea_id} brief />, full: <AiNote ideaId={idea.idea_id} under />};
    return {...base, body: <ProcessNote key={idea.idea_id} ideaId={idea.idea_id} readOnly={readOnly} save={saveProcess} />};
  });
}

/** `lead`: owner 16 Nov 2026, the selected row's own cards (components/desk/DeskView caseCards), drawn first in the ONE
 *  grid of the main column, so the case is one card grid and not a column of boxes; while the case reads they stand alone. */
export default function IdeaCase({eventId, viewVersion = '', now = null, lead = [], band = null}) {
  const read = useIdeaCase(eventId, viewVersion);
  const [readOnly, setReadOnly] = useState(true);
  useEffect(() => { setReadOnly(!isTrustedAppHostname(window.location.hostname)); }, []);
  if (!eventId) return null;
  const alone = lead.length ? <CardGrid cards={lead} hasList label="Case cards" /> : null;
  if (read.error && !read.data) {
    return <>{alone}<div data-testid="idea-case-error"><ReadError what="this idea's case" lastGood={lastGoodText(read.dataUpdatedAt)} onRetry={() => read.refetch()} /></div></>;
  }
  const idea = read.data?.idea;
  if (!idea) return <>{alone}<p className={styles.state} role="status" data-testid="idea-case-loading">{read.data ? 'This idea is the owner’s own setup.' : 'Reading this idea’s case…'}</p></>;
  return <section data-testid="idea-case" data-event={eventId} aria-label={`Case: ${idea.head?.label || 'idea'}`}>
    <CaseHead idea={idea} />
    <CardGrid cards={[...lead, ...ideaCards(idea, {now, readOnly, band})]} hasList label="Case cards" />
  </section>;
}
