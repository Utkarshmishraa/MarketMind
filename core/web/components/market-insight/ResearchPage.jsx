'use client';
// T-2449: Options as ONE page per symbol (rules and reads: ./research-model.js), T-2507 (design 8.2). Container: the reads
// the app already shares (the ticker universe, the history ideas list); view: the index row with the links to the symbol's
// chart and news, the options tool for an option index (its Find a contract card holds the search), and the research cards
// (past ideas, Ask) in the page's urgency order. Read-only.
import {useEffect, useMemo, useRef, useState} from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import {useSearchParams} from 'next/navigation';
import {PageLayout} from '@/components/ui';
import {DrawerProvider} from '@/components/ui/Drawer';
import Loading from '@/components/ui/Loading';
import {useQuery} from '@tanstack/react-query';
import {useDataset} from '@/hooks/query-core';
import {getJson} from '@/lib/get-json';
import {stockDayChange} from '@/lib/market-day';
import {UNAVAILABLE_VALUE as NOT_AVAILABLE} from '@/lib/missing-words';
import {layoutPhase, marketPhase, sessionPeriod} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {openAsk} from '@/lib/ask-open';
import {parseDeepLink} from './model';
import {MeaningLine} from './parts';
import {CARD_MEANINGS} from './page-words';
import {chartHref, stockQuoteUrl, contractChartHref, contractSearchUrl, looksLikeContract, newsHref, researchFromParams, researchHref, researchPageModel, researchSymbol, symbolPicks} from './research-model';
import s from './ResearchPage.module.css';
import {useIndexList} from '@/hooks/useMarketInsight';
import {NOT_RECORDED, coverageLine, notRecordedLine} from './lib/index-list';
import MoodLine from '@/components/mood/MoodLine';
import PretradeCheck from './PretradeCheck';   // T-3757: the check before you trade on a found contract (information only)   // T-3747: the chosen underlying's market mood (information only)

// owner 30 Oct 23:40: "i want the old tool as before ... why we need charts on this page again": the Options tool is
// the page's main screen for an index (always shown, first); no chart here, a button opens Charts.
// T-2507 L (owner 31 Oct: big empty holes): the research cards (past ideas, Ask) are cards of the options tool's ONE grid
// (InsightScreen extraCards), never a second grid under it, so a short column takes them. T-2428 still holds: they
// arrive with the options cards (nothing on screen moves), and while the tool's code loads the placeholder is the same
// page template, so the shell lays the page out the same way from the first paint.
const InsightScreen = dynamic(() => import('./InsightScreen'),
  {ssr: false, loading: () => <PageLayout label="Option chain"><Loading label="Loading the options detail" /></PageLayout>});

const readOf = q => ({data: q?.data ?? null, loading: Boolean(q?.isPending ?? q?.loading), error: q?.error ? (q.error.message || String(q.error)) : ''});

// T-2456 part 2: a stock's day change, from ONE cheap quote read (market-data's NSE quote batch, stream first, through
// the read-only relay): every minute in session, at the slow off-market cadence otherwise (lib/poll-cadence); worded by
// lib/market-day.ts stockDayChange (the shared move format, the price's own time).
const STOCK_QUOTE_MS = 60_000;
function StockDay({subject}) {
  const q = useQuery({queryKey: ['research-stock-quote', subject.symbol],
    queryFn: () => getJson(stockQuoteUrl(subject.symbol), {maxAgeMs: Math.floor(STOCK_QUOTE_MS * 0.8), timeoutMs: 8_000}),
    refetchInterval: () => sessionPeriod(STOCK_QUOTE_MS), refetchIntervalInBackground: false, retry: false});
  const day = q.error ? {text: NOT_AVAILABLE, reason: q.error.message || 'quote unavailable'}
    : stockDayChange(q.data, subject.symbol, {open: marketPhase() !== 'off'});
  return (
    <p className={s.dim} data-testid="research-day-change" title={day?.reason || undefined}>
      <b>{subject.label}</b> {day ? day.text : 'Reading the price…'}{day?.reason ? ` · ${day.reason}` : ''}
    </p>
  );
}

/** Every index of the shared list as a button (owner 16 Nov 2026: one without a recorded option chain says so), with the
 *  links to this symbol's chart and news (one home each: Charts, News). */
export function IndexRow({subject, indices = null}) {
  const picks = symbolPicks({indices});
  return (
    <div className={s.picker} data-testid="research-picker">
      <div role="group" aria-label="Indices" className={s.indexRow}>
        {picks.indices.map(i => (
          <Link key={i.symbol} href={researchHref(i.symbol, indices)} scroll={false} className="ui-btn" aria-current={subject.symbol === i.symbol ? 'page' : undefined} data-pressed={subject.symbol === i.symbol ? 'yes' : undefined}
            data-index={i.symbol} data-recorded={i.recorded ? 'yes' : 'no'}>{i.label}{i.recorded ? null : <span className={s.dim}> · {NOT_RECORDED.toLowerCase()}</span>}</Link>
        ))}
      </div>
      <div className={s.indexRow}>
        <a className="ui-btn" href={chartHref(subject.symbol)} data-testid="research-open-chart">Open {subject.label} in Charts ›</a>
        <a className="ui-btn" href={newsHref(subject.symbol)} data-testid="research-news-link">News on {subject.label} ›</a>
      </div>
    </div>
  );
}

/** Find a stock or an option contract: stocks of the loaded ticker universe, and contracts from the one in-memory search. */
function ContractSearch() {
  const [query, setQuery] = useState('');
  const universe = useDataset('stockList');
  const picks = useMemo(() => symbolPicks({universe: universe.data, query}), [universe.data, query]);
  // owner 30 Oct 23:30: "nifty nov 23000 ce" finds the option contracts too (the in-memory contract search of the
  // Kite instrument list, GET /api/ideas/watch/search; no Kite call per keystroke); a contract opens on Charts
  const [contracts, setContracts] = useState({q: '', items: [], error: ''});
  const timer = useRef(null);
  const wantsContract = looksLikeContract(query);
  useEffect(() => {
    clearTimeout(timer.current);
    if (!wantsContract) return undefined;
    const q = query.trim();
    timer.current = setTimeout(async () => {
      try { const out = await getJson(contractSearchUrl(q), {timeoutMs: 8_000}); setContracts({q, items: (out.items || []).slice(0, 8), error: ''}); }
      catch (error) { setContracts({q, items: [], error: error.message || String(error)}); }
    }, 250);
    return () => clearTimeout(timer.current);
  }, [query, wantsContract]);
  const contractHits = wantsContract && contracts.q === query.trim() ? contracts.items : [];
  // a plain link per symbol (the URL is the page's state; Back returns to the previous symbol)
  const go = sym => { setQuery(''); window.location.assign(researchHref(sym)); };
  // T-3757: a found contract's check before you trade, under the search (kept while a new search is typed)
  const [checking, setChecking] = useState('');
  return (
    <>
    <form role="search" className={s.search} data-testid="research-search" onSubmit={e => { e.preventDefault(); const first = picks.stocks[0]?.symbol || researchSymbol(query)?.symbol; if (first) go(first); }}>
      <label className="ui-sr" htmlFor="research-search">Find a stock or option contract</label>
      <input id="research-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a stock or option (e.g. NIFTY Nov 23000 Call)" autoComplete="off" />
      {query.trim() ? (
        <ul className={s.matches} data-testid="research-matches">
          {universe.isLoading ? <li className={s.dim}>Loading the stock list…</li> : null}
          {universe.error ? <li className={s.dim}>Stock list unavailable.</li> : null}
          {picks.stocks.map(m => (
            <li key={m.symbol}><Link href={researchHref(m.symbol)} scroll={false} onClick={() => setQuery('')}><b>{m.symbol}</b> {m.companyName}</Link></li>
          ))}
          {contractHits.map(c => (
            <li key={c.tradingsymbol}><Link href={contractChartHref(c)}><b>{c.label}</b> · open on Charts</Link>{' '}
              <button type="button" data-testid="pretrade-open" onClick={() => setChecking(c.tradingsymbol)}>Check before you trade</button></li>
          ))}
          {wantsContract && contracts.error && contracts.q === query.trim() ? <li className={s.dim}>Contract search unavailable: {contracts.error}</li> : null}
          {!universe.isLoading && !universe.error && !picks.stocks.length && !contractHits.length
            ? <li className={s.dim}>{wantsContract ? `No stock or contract matches “${query.trim()}”.` : `No stock matches “${query.trim()}”.`}</li> : null}
        </ul>
      ) : null}
    </form>
    {checking ? <PretradeCheck contract={checking} /> : null}
    </>
  );
}

const Missing = ({section}) => <p className={s.dim} data-state={section.state}>{section.reason}</p>;

function sectionBody(section) {
  if (section.state !== 'ok' && section.state !== 'slot') return <Missing section={section} />;
  if (section.id === 'ideas') {
    // T-3218: the face is one line (open now, how the closed ones ended); the list is the card's drawer (its title)
    return <><p className={s.lead} data-lead="ideas">{section.lead}</p><p className={s.dim}>{section.note}</p></>;
  }
  if (section.id === 'ask') {
    // T-2475: the button opens the one Ask panel (mounted by the shell) with this page's symbol. T-3813: the card's
    // meaning line already says what Ask answers from, so the slot does not say it a second time
    return (
      <div data-testid="research-ask-slot" data-subject={section.subject} title={section.reason}>
        <button type="button" data-testid="research-ask-open" onClick={() => openAsk(section.subject)}>Ask about {section.label || section.subject}</button>
      </div>
    );
  }
  return null;
}

/** T-3218: the past-ideas card's drawer: its one line, then every idea with how it ended. */
function ideasDetail(section) {
  if (section.id !== 'ideas' || section.state !== 'ok') return undefined;
  return (
    <div data-testid="research-ideas-detail">
      <p className={s.lead}>{section.lead}</p>
      <ul className={s.rows}>{section.rows.map(r => (
        <li key={r.id} data-tone={r.result.tone}><b>{r.name}</b> <span className={s.dim}>{[r.side, r.family, r.when, r.entry !== '—' ? `entry ${r.entry}` : ''].filter(Boolean).join(' · ')}</span><br />{r.result.text}</li>
      ))}</ul>
      {section.more ? <p className={s.dim}>{section.more} earlier ideas not shown.</p> : null}
      <p className={s.dim}>{section.note}</p>
    </div>
  );
}

/** The research page. `initialParams`: the page's search params (the server's), read once; the URL then leads. */
/** The research cards (past ideas, Ask). T-3728 (live 19 Nov 2026: 'WatchWatch' in the head of five Option chain cards): a
 *  card's urgency word is drawn by the card grid from `urgency` (T-2875); this page drew a second chip of the same word.
 *  It sets `urgency` only. */
export function researchCards(sections) {
  return sections.map(section => ({
    id: section.id, title: section.title, urgency: section.urgency, help: CARD_MEANINGS[section.id]?.help,
    body: <div data-testid={`research-${section.id}`} data-state={section.state}><MeaningLine id={section.id} />{sectionBody(section)}</div>,
    detail: ideasDetail(section),
  }));
}

export default function ResearchPage({initialParams = {}}) {
  const urlParams = useSearchParams();
  const fromUrl = researchFromParams(urlParams && urlParams.toString() ? urlParams : initialParams);
  const indices = useIndexList();   // owner 16 Nov 2026: every index the app follows (null while unread)
  const subject = researchSymbol(fromUrl.symbol, indices);
  const isIndex = subject.kind === 'index';
  const phase = layoutPhase(useShellSession());

  const ideas = useDataset('ideasHistory');
  const model = researchPageModel({symbol: subject.symbol, phase, reads: {ideas: readOf(ideas)}});
  // T-3403: each card says what it means for you first (page-words.js), its longer help in its drawer
  const cards = researchCards(model.sections);
  // a stock: the search is its own card (option positions are recorded for the indices only)
  const findCard = {id: 'find', title: 'Find a contract', urgency: 'info', help: CARD_MEANINGS.find.help,
    body: <div data-testid="research-find"><MeaningLine id="find" /><ContractSearch /><p className={s.dim} data-index-coverage="">{coverageLine(indices)}</p></div>};
  // owner 16 Nov 2026: an index of the list without a recorded option chain gets its page, saying so in plain words
  const notRecordedCard = {id: 'nolive', title: `${subject.label}: not recorded`, urgency: 'info',
    body: <p data-testid="research-not-recorded">{notRecordedLine(subject)}</p>};
  return (
    <div className={s.page} data-testid="research-page" data-symbol={subject.symbol} data-kind={subject.kind}>
      <h1 className="ui-sr">Option chain · {subject.label}</h1>
      {isIndex && subject.recorded ? (
        // T-2428: one drawer scope above the picker and the options tool, so the page holds one closed drawer (the app's
        // one-drawer rule, T-1666); T-2507 L: the research cards are the tool's own grid's cards (one grid per page)
        <DrawerProvider>
          <IndexRow subject={subject} indices={indices} />
          <MoodLine symbol={subject.symbol} />
          <section aria-label={`Option chain · ${subject.label}`} data-testid="research-options-detail">
            {/* T-4052 (owner 17 Nov 2026: choosing an index made the cards show and hide): one options tool for every
                index; it follows the URL's index and keeps the last index's cards, marked updating, until the new one answers */}
            <InsightScreen index={subject.symbol} find={<ContractSearch />} extraCards={cards} indices={indices} initial={{...parseDeepLink(urlParams || initialParams), index: subject.symbol}} />
          </section>
        </DrawerProvider>
      ) : (
        <PageLayout label={`Option chain · ${subject.label}`} top={<><IndexRow subject={subject} indices={indices} /><MoodLine symbol={subject.symbol} />{isIndex ? null : <StockDay subject={subject} />}</>}
          cards={isIndex ? [notRecordedCard, findCard, ...cards] : [findCard, ...cards]} />
      )}
    </div>
  );
}
