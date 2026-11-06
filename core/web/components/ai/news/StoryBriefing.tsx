'use client';
// T-3109 (owner 6 Nov 2026: "can we use rag and vectordb to build up details around each" story): a story's briefing in the
// News drawer, from GET /api/broker/news/{id}/briefing: what is known (every sentence with its report's link, labelled with
// its local model), earlier related stories, the price since the first report (data times shown, never a cause), and what
// it touches (the stocks named, with your holdings, positions and ideas on them, from the reads this page already makes).
// The story has already opened: a missing briefing says "No briefing yet" and this read asks again for a short while.
import {useState, type ReactNode} from 'react';
import {useQuery} from '@tanstack/react-query';
import {AiLabel} from '@/components/ui';
import {getJson} from '@/lib/get-json';
import {istDateTime} from '@/lib/ist-format';
import {safeHttpUrl} from '@/lib/safe-url';
import {useAiHidden} from '@/lib/ai-visibility';
import {ContractLink} from '@/components/chart/quick-view-context';
import {movePct, TIE_WORD} from './priority';
import {useNewsMine} from './useNewsMine';
import own from './News.module.css';

export const ONLY_HEADLINE = 'Only the headline was captured';
export const NO_BRIEFING_YET = 'No briefing yet';
const ASK_AGAIN_MS = 5_000;       // while the model is writing it
const ASK_AGAIN_TIMES = 12;       // a minute, then "No briefing yet" stands until the drawer opens again
/** Only a dedup key has a briefing (a story copied from the old store has none). */
export const hasBriefing = (id: string | null | undefined) => /^[0-9a-f]{32}$/.test(String(id || ''));

export interface BriefingCitation {ref?: string; id?: string; publisher?: string; url?: string | null; publishedAt?: string | null}
export interface BriefingLine {text: string; citations: BriefingCitation[]}
export interface BriefingRelated {id?: string; title: string; publisher?: string; url?: string | null; publishedAt?: string | null}
export interface PricePoint {price: number; at: string; interval?: string; kind?: string}
export interface PriceMove {symbol: string; status: string; start: PricePoint | null; end: PricePoint | null; pct: number | null}
export interface Briefing {
  key: string; status?: string; symbols: string[]; firstReportedAt?: string | null;
  known: {status: string; note?: string | null; lines: BriefingLine[]; label?: string | null; provider?: string | null; model?: string | null};
  related: {status: string; how?: string | null; note?: string | null; items: BriefingRelated[]};
  price: {status: string; note?: string | null; moves: PriceMove[]};
}
export interface MineSymbols {positions: string[]; holdings: string[]; ideas: string[]}

export function briefingQuery(id: string) {
  return {
    queryKey: ['news-briefing', id],
    queryFn: () => getJson(`/api/broker/news/${id}/briefing`, 6000) as Promise<Briefing>,
    staleTime: 60_000,
    retry: false,
    refetchOnWindowFocus: false,
    refetchInterval: (query: {state: {data?: Briefing; dataUpdateCount: number}}) =>
      (query.state.data?.known?.status === 'NOT_YET' && query.state.dataUpdateCount < ASK_AGAIN_TIMES ? ASK_AGAIN_MS : false),
  };
}

const money = (value: number) => `₹${value.toLocaleString('en-IN', {maximumFractionDigits: 2})}`;
const dataTime = (value: string | null | undefined) => (value ? `${istDateTime(value)} IST` : '');

/** One sentence and the links of the reports it came from; a report with no safe address stays plain text. */
function KnownLine({line}: {line: BriefingLine}) {
  return <li data-testid="news-briefing-line" className={own.text}>{line.text}{' '}
    {line.citations.map((c, i) => {
      const href = safeHttpUrl(c.url);
      const name = c.publisher || `Report ${i + 1}`;
      return <span key={`${c.ref}-${i}`} className={own.cite}>{href
        ? <a href={href} target="_blank" rel="noopener noreferrer" data-testid="news-briefing-cite">{name}</a> : name}</span>;
    })}
  </li>;
}

function PriceLine({move}: {move: PriceMove}) {
  if (!move.start) {
    return <li className={own.text} data-testid="news-briefing-price"><span className={own.label}>{move.symbol}</span> {move.status === 'UNAVAILABLE'
      ? 'recorded prices could not be read just now.' : 'no recorded price from before the first report.'}</li>;
  }
  const from = <>{money(move.start.price)} <span className={own.dataTime}>({dataTime(move.start.at)})</span></>;
  if (!move.end) {
    return <li className={own.text} data-testid="news-briefing-price"><span className={own.label}>{move.symbol}</span> {from}; no recorded price since the first report.</li>;
  }
  return <li className={own.text} data-testid="news-briefing-price"><span className={own.label}>{move.symbol}</span> {from} to {money(move.end.price)}{' '}
    <span className={own.dataTime}>({move.end.kind === 'close' ? 'at the close, ' : 'latest recorded, '}{dataTime(move.end.at)})</span>{' '}
    <span className={`ui-tone ${own.move}`} data-tone={(move.pct || 0) > 0 ? 'up' : (move.pct || 0) < 0 ? 'down' : 'info'}>{movePct(move.pct)}</span></li>;
}

/** The whole briefing, from its body; `aiHidden` (the owner's demo switch) leaves the AI-written part out. */
export function BriefingView({body, mine, aiHidden = false, older = null}: {body: Briefing; mine: MineSymbols; aiHidden?: boolean; older?: ReactNode}) {
  const {known, related, price, symbols} = body;
  const ties = (symbol: string) => (['position', 'holding', 'idea'] as const).filter((tie) =>
    ({position: mine.positions, holding: mine.holdings, idea: mine.ideas}[tie]).includes(symbol));
  return <div className={own.briefing} data-testid="news-briefing" data-known={known.status}>
    {aiHidden ? null : <section aria-label="What is known">
      <p className={own.label}>What is known</p>
      {known.status === 'HEADLINE_ONLY' ? <p className={own.note} data-testid="news-briefing-headline-only">{ONLY_HEADLINE}</p> : null}
      {known.status === 'NOT_YET' ? <>{older}<p className={own.note} data-testid="news-briefing-not-yet">{known.note || NO_BRIEFING_YET}</p></> : null}
      {known.status === 'CHECKS_FAILED' ? <p className={own.note}>{known.note}</p> : null}
      {known.status === 'READY' ? <>
        <p className={own.meta}><span data-testid="news-briefing-label">{known.label}</span><AiLabel model={known.model} provider={known.provider} /></p>
        <ul className={own.known}>{known.lines.map((line, i) => <KnownLine key={i} line={line} />)}</ul>
      </> : null}
    </section>}
    {related.items.length || related.note ? <section aria-label="Earlier related stories">
      <p className={own.label}>Earlier related stories</p>
      {related.items.length ? <ul className={own.reports}>{related.items.map((r, i) => {
        const href = safeHttpUrl(r.url);
        return <li key={r.id || i} data-testid="news-briefing-related"><p className={own.text}>{href
          ? <a href={href} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title}</p>
          <p className={own.meta}><span>{r.publisher || 'Publisher unavailable'}</span> · <span>{dataTime(r.publishedAt)}</span></p></li>;
      })}</ul> : null}
      {related.note ? <p className={own.note}>{related.note}</p> : null}
    </section> : null}
    {price.moves.length ? <section aria-label="Price since the first report">
      <p className={own.label}>Price since the first report</p>
      <ul className={own.known}>{price.moves.map((move) => <PriceLine key={move.symbol} move={move} />)}</ul>
      {price.note ? <p className={own.note} data-testid="news-briefing-not-cause">{price.note}</p> : null}
    </section> : null}
    {symbols.length ? <section aria-label="What it touches">
      <p className={own.label}>What it touches</p>
      <p className={own.meta}>{symbols.map((symbol) => <span key={symbol} className={own.touch} data-testid="news-briefing-touch" data-symbol={symbol}>
        <ContractLink contract={{symbol, exchange: 'NSE', kind: 'EQUITY'}} className="ui-chip" title={`${symbol}: quick view (chart, price, levels)`}>{symbol}</ContractLink>
        {ties(symbol).map((tie) => <span key={tie} className="ui-chip" data-tone={tie === 'idea' ? 'dec' : 'act'}>{tie === 'idea' ? 'Live idea' : `Your ${TIE_WORD[tie].toLowerCase()}`}</span>)}
      </span>)}</p>
    </section> : null}
  </div>;
}

/** The read and the view. */
function BriefingRead({id, older}: {id: string; older?: ReactNode}) {
  const read = useQuery(briefingQuery(id));
  const {mine} = useNewsMine();
  const aiHidden = useAiHidden();
  if (read.isPending) return <p className={own.note} data-testid="news-briefing-reading">Reading the briefing…</p>;
  if (!read.data) return <p className={own.note} data-testid="news-briefing-not-yet">{NO_BRIEFING_YET}</p>;
  return <BriefingView body={read.data} mine={mine} aiHidden={aiHidden} older={older} />;
}

/** The drawer's slot. `open`: read at once (a drawer of one story). Otherwise read on first opening, so a symbol's drawer of
 * 30 stories does not ask for 30 briefings. */
export default function StoryBriefing({id, open = true, older = null}: {id: string | null; open?: boolean; older?: ReactNode}) {
  const [shown, setShown] = useState(open);
  if (!hasBriefing(id)) return older ? <>{older}</> : null;
  if (open) return <BriefingRead id={id as string} older={older} />;
  return <details className={own.briefingMore} onToggle={(e) => { if ((e.target as HTMLDetailsElement).open) setShown(true); }}>
    <summary>Briefing</summary>
    {shown ? <BriefingRead id={id as string} older={older} /> : null}
  </details>;
}
