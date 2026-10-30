'use client';
// T-2449: Market insight as ONE research page per symbol (rules and reads: ./research-model.js). Container: the reads the
// app already shares (the ticker universe, the shell's index copy, market-data's OI read, the Desk's and the history
// ideas lists, the News page's read); view: a symbol picker above the cards, the cards in the page's urgency order, and
// for an option index the full options detail (the earlier Options screen) one click below. Read-only.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import {useSearchParams} from 'next/navigation';
import {PageLayout} from '@/components/ui';
import {DrawerProvider} from '@/components/ui/Drawer';
import Loading from '@/components/ui/Loading';
import {useDataset} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {INSIGHT_QUERIES, useInsight} from '@/hooks/useMarketInsight';
import {useNews} from '@/hooks/useNews';
import {safeHttpUrl} from '@/lib/safe-url';
import {mapStory} from '@/components/ai/news/model';
import {layoutPhase} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {URGENCY_WORDS} from '@/lib/urgency';
import {openAsk} from '@/lib/ask-marketmind';
import {searchContracts} from '@/components/paper-ledger/outside-calls';
import {parseDeepLink} from './model';
import {chartHref, contractChartHref, looksLikeContract, researchFromParams, researchHref, researchPageModel, researchSymbol, symbolPicks} from './research-model';
import s from './ResearchPage.module.css';

// owner 30 Oct 23:40: "i want the old tool as before ... why we need charts on this page again": the Options tool is
// the page's main screen for an index (always shown, first); the research details sit below it; no chart here, a
// button opens Charts
// T-2428 (layout shift 0.31 on first open): the research details below wait until the options tool is drawn, so its code
// arriving never pushes cards that are already on screen (new content below moves nothing); while it loads, the
// placeholder is the same page template, so the shell lays the page out the same way from the first paint
const InsightScreen = dynamic(() => import('./InsightScreen').then(m => function OptionsDrawn({onDrawn, ...props}) {
  useEffect(() => { onDrawn(); }, [onDrawn]);
  return <m.default {...props} />;
}), {ssr: false, loading: () => <PageLayout label="Options"><Loading label="Loading the options detail" /></PageLayout>});

const readOf = q => ({data: q?.data ?? null, loading: Boolean(q?.isPending ?? q?.loading), error: q?.error ? (q.error.message || String(q.error)) : ''});

function SymbolPicker({subject}) {
  const [query, setQuery] = useState('');
  const universe = useDataset('tickerUniverse');
  const picks = useMemo(() => symbolPicks({universe: universe.data, query}), [universe.data, query]);
  // owner 30 Oct 23:30: "nifty nov 23000 ce" finds the option contracts too (the one in-memory contract search of the
  // outside-call watchlist, T-2435; no Kite call per keystroke); a contract opens on Charts
  const [contracts, setContracts] = useState({q: '', items: [], error: ''});
  const timer = useRef(null);
  const wantsContract = looksLikeContract(query);
  useEffect(() => {
    clearTimeout(timer.current);
    if (!wantsContract) return undefined;
    const q = query.trim();
    timer.current = setTimeout(async () => {
      try { const out = await searchContracts(fetch, q); setContracts({q, items: (out.items || []).slice(0, 8), error: ''}); }
      catch (error) { setContracts({q, items: [], error: error.message || String(error)}); }
    }, 250);
    return () => clearTimeout(timer.current);
  }, [query, wantsContract]);
  const contractHits = wantsContract && contracts.q === query.trim() ? contracts.items : [];
  // a plain link per symbol (the URL is the page's state; Back returns to the previous symbol)
  const go = sym => { setQuery(''); window.location.assign(researchHref(sym)); };
  return (
    <div className={s.picker} data-testid="research-picker">
      <div role="group" aria-label="Indices" className={s.indexRow}>
        {picks.indices.map(i => (
          <Link key={i.symbol} href={researchHref(i.symbol)} scroll={false} className="ui-btn" aria-current={subject.symbol === i.symbol ? 'page' : undefined} data-pressed={subject.symbol === i.symbol ? 'yes' : undefined}>{i.label}</Link>
        ))}
      </div>
      <form role="search" className={s.search} onSubmit={e => { e.preventDefault(); const first = picks.stocks[0]?.symbol || researchSymbol(query)?.symbol; if (first) go(first); }}>
        <label className="ui-sr" htmlFor="research-search">Find a stock or option contract</label>
        <input id="research-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a stock or option (e.g. NIFTY NOV 23000 CE)" autoComplete="off" />
        {query.trim() ? (
          <ul className={s.matches} data-testid="research-matches">
            {universe.isLoading ? <li className={s.dim}>Loading the stock list…</li> : null}
            {universe.error ? <li className={s.dim}>Stock list unavailable.</li> : null}
            {picks.stocks.map(m => (
              <li key={m.symbol}><Link href={researchHref(m.symbol)} scroll={false} onClick={() => setQuery('')}><b>{m.symbol}</b> {m.companyName}</Link></li>
            ))}
            {contractHits.map(c => (
              <li key={c.tradingsymbol}><Link href={contractChartHref(c)}><b>{c.label}</b> · open on Charts</Link></li>
            ))}
            {wantsContract && contracts.error && contracts.q === query.trim() ? <li className={s.dim}>Contract search unavailable: {contracts.error}</li> : null}
            {!universe.isLoading && !universe.error && !picks.stocks.length && !contractHits.length
              ? <li className={s.dim}>{wantsContract ? `No stock or contract matches “${query.trim()}”.` : `No stock matches “${query.trim()}”.`}</li> : null}
          </ul>
        ) : null}
      </form>
    </div>
  );
}

const Missing = ({section}) => <p className={s.dim} data-state={section.state}>{section.reason}</p>;

function sectionBody(section, subject) {
  if (section.state !== 'ok' && section.state !== 'slot' && section.id !== 'price') return <Missing section={section} />;
  if (section.id === 'price') {
    return (
      <div data-testid="research-price">
        {section.quote ? (
          <p className={s.quote} data-direction={section.quote.direction}>
            <b>{section.quote.last}</b> <span>{section.quote.change} ({section.quote.changePct})</span>
            <span className={s.dim}> · {section.quote.at} · {section.quote.source}</span>
          </p>
        ) : section.state !== 'ok' ? <Missing section={section} /> : <p className={s.dim}>{section.note}</p>}
        <p><a className="ui-btn" href={chartHref(subject.symbol)} data-testid="research-open-chart">Open {subject.label} in Charts</a></p>
      </div>
    );
  }
  if (section.id === 'levels') {
    return (
      <>
        <ul className={s.rows}>{section.rows.map(r => <li key={r.id} data-near={r.near ? 'yes' : undefined}><span>{r.label}</span> <b>{r.price}</b> <span className={s.dim}>{r.from}{r.near ? ' · close to the price' : ''}</span></li>)}</ul>
        {section.note ? <p className={s.dim}>{section.note}</p> : null}
      </>
    );
  }
  if (section.id === 'options') {
    return (
      <>
        <dl className={s.facts}>{section.facts.map(f => <div key={f.id}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}</dl>
        <p className={s.dim}>{section.at} · {section.source}{section.timeline.points ? ` · ${section.timeline.points} recorded minutes (${section.timeline.first}–${section.timeline.last})` : ' · no minutes recorded today yet'}</p>
        {section.gapNote ? <p className={s.watch} data-testid="research-gap-note">{section.gapNote}</p> : null}
        <p className={s.dim}>{section.note}</p>

      </>
    );
  }
  if (section.id === 'ideas') {
    return (
      <>
        <ul className={s.rows}>{section.rows.map(r => (
          <li key={r.id} data-tone={r.result.tone}><b>{r.name}</b> <span className={s.dim}>{[r.side, r.family, r.when, r.entry !== '—' ? `entry ${r.entry}` : ''].filter(Boolean).join(' · ')}</span><br />{r.result.text}</li>
        ))}</ul>
        {section.more ? <p className={s.dim}>{section.more} earlier ideas not shown.</p> : null}
        <p className={s.dim}>{section.note}</p>
      </>
    );
  }
  if (section.id === 'news') {
    return (
      <>
        <ul className={s.rows}>{section.rows.map(r => (
          <li key={r.id}>{safeHttpUrl(r.url) ? <a href={safeHttpUrl(r.url)} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title} <span className={s.dim}>{r.when} · {r.source}</span></li>
        ))}</ul>
        <p className={s.dim}><a href={section.href}>All news</a></p>
      </>
    );
  }
  if (section.id === 'ask') {
    // T-2475: the button opens the one Ask panel (mounted by the shell) with this page's symbol
    return (
      <div data-testid="research-ask-slot" data-subject={section.subject}>
        <p className={s.dim}>{section.reason}</p>
        <button type="button" data-testid="research-ask-open" onClick={() => openAsk(section.subject)}>Ask about {section.subject}</button>
      </div>
    );
  }
  return null;
}

/** The research page. `initialParams`: the page's search params (the server's), read once; the URL then leads. */
export default function ResearchPage({initialParams = {}}) {
  const urlParams = useSearchParams();
  const fromUrl = researchFromParams(urlParams && urlParams.toString() ? urlParams : initialParams);
  const subject = researchSymbol(fromUrl.symbol);
  const isIndex = subject.kind === 'index';
  const phase = layoutPhase(useShellSession());
  const [optionsDrawn, setOptionsDrawn] = useState(false);
  const markDrawn = useCallback(() => setOptionsDrawn(true), []);

  const indices = useMarketIndices();
  const config = useInsight(INSIGHT_QUERIES.config());
  const oi = useInsight(INSIGHT_QUERIES.oi(subject.symbol, {enabled: isIndex}));
  const todayIdeas = useDataset('deskIdeas');
  const ideas = useDataset('ideasHistory');
  const news = useNews({windowHours: 72, offset: 0, limit: 60});
  const stories = useMemo(() => (news.data?.items || []).map(x => mapStory(x)), [news.data]);

  const model = researchPageModel({symbol: subject.symbol, phase, stories, nearWallPct: config.data?.near_wall_pct ?? null, reads: {
    indices: readOf(indices), oi: {data: oi.data, loading: oi.loading, error: oi.error ? String(oi.error) : ''},
    todayIdeas: readOf(todayIdeas), ideas: readOf(ideas), news: readOf(news),
  }});
  const cards = model.sections.filter(section => !(isIndex && section.id === 'options')).map(section => ({
    id: section.id, title: section.title, urgency: section.urgency,
    chip: URGENCY_WORDS[section.urgency] ? <span className="ui-chip" data-urgency={section.urgency}>{URGENCY_WORDS[section.urgency]}</span> : null,
    w: section.id === 'price' ? 2 : 1,
    body: <div data-testid={`research-${section.id}`} data-state={section.state}>{sectionBody(section, subject)}</div>,
  }));
  return (
    <div className={s.page} data-testid="research-page" data-symbol={subject.symbol} data-kind={subject.kind}>
      <h1 className="ui-sr">Market insight · {subject.label}</h1>
      {isIndex ? (
        // T-2428: the options tool and the research details are two templates on one page: one drawer scope above both,
        // so the page holds one closed drawer (the app's one-drawer rule, T-1666)
        <DrawerProvider>
          <SymbolPicker subject={subject} />
          <section aria-label={`Options · ${subject.label}`} data-testid="research-options-detail">
            <InsightScreen key={subject.symbol} onDrawn={markDrawn} initial={{...parseDeepLink(urlParams || initialParams), index: subject.symbol}} />
          </section>
          {optionsDrawn ? <PageLayout label={`More about ${subject.label}`} cards={cards} /> : null}
        </DrawerProvider>
      ) : (
        <PageLayout label={`Market insight · ${subject.label}`} top={<SymbolPicker subject={subject} />} cards={cards} />
      )}
    </div>
  );
}
