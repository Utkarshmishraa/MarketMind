'use client';
// T-2449: Market insight as ONE research page per symbol (rules and reads: ./research-model.js). Container: the reads the
// app already shares (the ticker universe, the shell's index copy, market-data's OI read, the Desk's and the history
// ideas lists, the News page's read); view: a symbol picker above the cards, the cards in the page's urgency order, and
// for an option index the full options detail (the earlier Options screen) one click below. Read-only.
import {useMemo, useState} from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import {useSearchParams} from 'next/navigation';
import {PageLayout} from '@/components/ui';
import Loading from '@/components/ui/Loading';
import {useDataset} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {INSIGHT_QUERIES, useInsight} from '@/hooks/useMarketInsight';
import {useNews} from '@/hooks/useNews';
import {mapStory} from '@/components/ai/news/model';
import {quickContract} from '@/components/chart/quick-contract';
import {layoutPhase} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {URGENCY_WORDS} from '@/lib/urgency';
import {openAsk} from '@/lib/ask-marketmind';
import {parseDeepLink} from './model';
import {researchFromParams, researchHref, researchPageModel, researchSymbol, symbolPicks} from './research-model';
import s from './ResearchPage.module.css';

// the chart card is the app's one Contract quick view (price, source, today's chart, MIA levels), loaded with the page
const ContractQuickView = dynamic(() => import('@/components/chart/ContractQuickView').then(m => m.ContractQuickView),
  {ssr: false, loading: () => <Loading label="Loading the chart" />});
// the earlier Options screen, now the full options detail of an index: downloaded only when opened
const InsightScreen = dynamic(() => import('./InsightScreen'), {ssr: false, loading: () => <Loading label="Loading the options detail" />});

const readOf = q => ({data: q?.data ?? null, loading: Boolean(q?.isPending ?? q?.loading), error: q?.error ? (q.error.message || String(q.error)) : ''});

function SymbolPicker({subject}) {
  const [query, setQuery] = useState('');
  const universe = useDataset('tickerUniverse');
  const picks = useMemo(() => symbolPicks({universe: universe.data, query}), [universe.data, query]);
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
        <label className="ui-sr" htmlFor="research-search">Find a stock</label>
        <input id="research-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a stock (name or symbol)" autoComplete="off" />
        {query.trim() ? (
          <ul className={s.matches} data-testid="research-matches">
            {universe.isLoading ? <li className={s.dim}>Loading the stock list…</li> : null}
            {universe.error ? <li className={s.dim}>Stock list unavailable.</li> : null}
            {picks.stocks.map(m => (
              <li key={m.symbol}><Link href={researchHref(m.symbol)} scroll={false} onClick={() => setQuery('')}><b>{m.symbol}</b> {m.companyName}</Link></li>
            ))}
            {!universe.isLoading && !universe.error && !picks.stocks.length ? <li className={s.dim}>No stock matches “{query.trim()}”.</li> : null}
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
        <ContractQuickView key={subject.symbol} contract={quickContract({symbol: subject.symbol, exchange: subject.exchange, label: subject.label})} />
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
        <p><a className="ui-btn" href={section.detailHref}>Full options detail</a></p>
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
          <li key={r.id}>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title} <span className={s.dim}>{r.when} · {r.source}</span></li>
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
  const cards = model.sections.map(section => ({
    id: section.id, title: section.title, urgency: section.urgency,
    chip: URGENCY_WORDS[section.urgency] ? <span className="ui-chip" data-urgency={section.urgency}>{URGENCY_WORDS[section.urgency]}</span> : null,
    w: section.id === 'price' ? 2 : 1,
    body: <div data-testid={`research-${section.id}`} data-state={section.state}>{sectionBody(section, subject)}</div>,
  }));
  return (
    <div className={s.page} data-testid="research-page" data-symbol={subject.symbol} data-kind={subject.kind}>
      <h1 className="ui-sr">Market insight · {subject.label}</h1>
      <PageLayout label={`Market insight · ${subject.label}`} top={<SymbolPicker subject={subject} />} cards={cards} />
      {isIndex && fromUrl.detail ? (
        <section aria-label={`Full options detail · ${subject.label}`} data-testid="research-options-detail">
          <p><a className="ui-btn" href={researchHref(subject.symbol)}>Close full options detail</a></p>
          <InsightScreen key={subject.symbol} initial={{...parseDeepLink(urlParams || initialParams), index: subject.symbol}} />
        </section>
      ) : null}
    </div>
  );
}
