'use client';
import {useEffect, useRef, useState} from 'react';
import {askResearch} from '@/lib/api-client';
import {aiadKnowledgeUrl} from '@/lib/aiad';
import {useOnThisPc} from '@/lib/app-access';
import styles from './MarketResearchPanel.module.css';
import {istStamp} from '@/lib/ist-format';

function sourceUrl(value) {try{const url=new URL(value);return ['http:','https:'].includes(url.protocol)?url.href:null;}catch{return null;}}
function timestamp(value) {
  if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value))
    return `${new Date(`${value}T00:00:00Z`).toLocaleDateString('en-IN', {timeZone:'UTC',day:'numeric',month:'short',year:'numeric'})} (date only)`;
  if (typeof value === 'string' && /T\d{2}:\d{2}/.test(value) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(value))
    return `${value} (timezone not supplied)`;
  const date=value?new Date(value):null;
  return date&&Number.isFinite(date.getTime())?istStamp(date):'Time unavailable';
}
function numeric(value) {return value!==null&&value!==undefined&&value!==''&&Number.isFinite(Number(value));}
function containFocus(event) {
  if (event.key !== 'Tab') return;
  const controls = [...event.currentTarget.querySelectorAll('button:not([disabled]),a[href],summary,input,select,textarea,[tabindex="0"]')].filter(node => node.getClientRects().length);
  const first = controls[0], last = controls.at(-1);
  if (first && (event.shiftKey ? document.activeElement === first : document.activeElement === last)) {
    event.preventDefault(); (event.shiftKey ? last : first).focus();
  }
}

export default function MarketResearchPanel({symbol, selectedItem, indexName, membershipSource, onClose}) {
  const [data,setData]=useState(null), [error,setError]=useState('');
  const dialog=useRef(null), closeButton=useRef(null);
  const aiadHere=useOnThisPc();   // AIAD (:3100) is separate from the Tailscale Serve client entry point.
  useEffect(()=>{
    const previousFocus=document.activeElement, modal=dialog.current;
    modal.showModal();
    closeButton.current?.focus({preventScroll:true});
    return()=>{modal.close();if(previousFocus?.isConnected)previousFocus.focus({preventScroll:true});};
  },[]);
  useEffect(()=>{
    let active=true;setData(null);setError('');
    askResearch({query:`Reported news and research for ${symbol}`,symbol})
      .then(result=>{if(active)setData(result);})
      .catch(()=>{if(active)setError('Research evidence unavailable. Try again in AIAD Knowledge.');});
    return()=>{active=false;};
  },[symbol]);
  const item=selectedItem?.symbol===symbol?selectedItem:null;
  const price=numeric(item?.currentPrice)&&Number(item.currentPrice)>0?`₹${Number(item.currentPrice).toLocaleString('en-IN',{maximumFractionDigits:2})}`:'Unavailable';
  const change=numeric(item?.dayChangePct)?Number(item.dayChangePct):null;
  const valid=item?.quoteStatus==='VALID';
  const sources=data?.results || [];
  return <dialog ref={dialog} className={styles.dialog} aria-labelledby="market-research-title" aria-describedby="market-research-description" onKeyDown={containFocus} onCancel={event=>{event.preventDefault();onClose();}}>
    <div className={styles.frame}>
      <header className={styles.header}>
        <div><p className={styles.eyebrow}>COMPANY RESEARCH</p><h2 id="market-research-title">Research evidence · {symbol}</h2><p id="market-research-description">Market snapshot and indexed source evidence</p></div>
        <button ref={closeButton} type="button" onClick={onClose}>Close</button>
      </header>
      <div className={styles.body}>
        <section className={styles.snapshot} aria-label="Selected company market snapshot">
          <div className={styles.company}><div><h3>{item?.companyName || symbol}</h3><p>{item?.sector || 'Sector unavailable'}{indexName?` · ${indexName}`:''}</p></div><span className={`${styles.badge} ${!valid?styles.caution:''}`}>Quote · {item?.quoteStatus || 'MISSING'}</span></div>
          <dl className={styles.metrics}>
            <div><dt>Quoted price</dt><dd>{price}</dd></div>
            <div><dt>Since previous close</dt><dd className={valid&&change!==null?(change>0?styles.positive:change<0?styles.negative:undefined):undefined}>{change===null?'Unavailable':`${change>0?'+':''}${change.toFixed(2)}%`}</dd></div>
            <div><dt>Quote time</dt><dd className={styles.time}>{timestamp(item?.quoteTimestamp)}</dd></div>
          </dl>
          {!valid&&<p className={styles.quality}>The quote is {item?.quoteStatus?.toLowerCase() || 'missing'}. Any displayed price or movement needs a current source check.</p>}
          <p className={styles.provenance}>Existing dashboard snapshot · Athena / Kite quotes · Membership: {typeof membershipSource==='string'&&membershipSource?membershipSource:'source unavailable'}</p>
        </section>
        <section className={styles.section} aria-labelledby="research-summary-title">
          <div className={styles.sectionHeading}><h3 id="research-summary-title">Research summary</h3>{data?.status&&<span className={styles.badge}>{data.status.replaceAll('_',' ')}</span>}</div>
          {!data&&!error&&<p className={styles.message} role="status">Looking up indexed sources…</p>}
          {error&&<p className={`${styles.message} ${styles.caution}`} role="alert">{error}</p>}
          {data&&<><p className={styles.answer}>{data.answer || 'No research summary was returned. Review the available sources below.'}</p>{data.answered_at&&<p className={styles.provenance}>Retrieved {timestamp(data.answered_at)}</p>}</>}
        </section>
        {data&&<section className={styles.section} aria-labelledby="research-sources-title">
          <div className={styles.sectionHeading}><h3 id="research-sources-title">Source evidence</h3><span className={styles.count}>{sources.length} {sources.length===1?'document':'documents'}</span></div>
          {!sources.length&&<p className={styles.message}>No supporting documents returned for this lookup. The available evidence cannot explain this company’s price movement.</p>}
          <div className={styles.sources}>{sources.map((source,index)=><article key={source.documentId || index} className={styles.source}>
            <h4>{source.title || source.symbol || 'Source evidence'}</h4>
            <p className={styles.provenance}>{source.sourceName || 'Indexed source'}{source.sourceType?` · ${source.sourceType}`:''} · Published {timestamp(source.publishedAt)}</p>
            {source.citations?.length?source.citations.map((citation,i)=><blockquote className={styles.citation} key={citation.chunkId || i}>
              <p>{citation.excerpt}</p>
              <footer>{citation.sourceName&&<span>{citation.sourceName}</span>}<span>Published {timestamp(citation.publishedAt || source.publishedAt)}</span><span>Indexed {timestamp(citation.indexedAt)}</span>{sourceUrl(citation.url)&&<a href={sourceUrl(citation.url)} target="_blank" rel="noopener noreferrer">Read original source ↗</a>}</footer>
            </blockquote>):<p className={styles.provenance}>No excerpt or citation was supplied for this document.</p>}
          </article>)}</div>
        </section>}
        <details className={styles.limits}><summary>Evidence & interpretation limits</summary><ul><li>Daily movement describes a quote; retrieved news does not establish what caused it.</li><li>Publication time and indexing time are different. Older evidence may remain relevant but does not confirm current conditions.</li>{data?.limitations?.map((text,index)=><li key={index}>{text}</li>)}<li>Research evidence does not supply trade approval or validated risk checks.</li></ul></details>
      </div>
      <footer className={styles.footer}>{aiadHere ? <><span>Continue with a specific question and its sources</span><a href={aiadKnowledgeUrl(symbol)} target="_blank" rel="noopener noreferrer">Ask a follow-up in AIAD ↗</a></>
        : aiadHere === false && <span>AIAD runs as a separate local service and is not exposed through Tailscale Serve.</span>}</footer>
    </div>
  </dialog>;
}
