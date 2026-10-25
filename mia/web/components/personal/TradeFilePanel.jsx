'use client';
import {plainText} from '@/lib/plain-words';
import {GLOSSARY} from './teaching';
import styles from './PersonalTrades.module.css';
import {TradeHead, tradeCards} from './TradeFile';

export function TradeFileHead({row, ctx}) {
  return <TradeHead key={row?.id || 'none'} row={row} ctx={ctx} />;
}

export function TradeFileCards({row, ctx, gridCols}) {
  const cards = tradeCards(row, {...ctx, gridCols});
  return cards.map(card => card.id === 'basis'
    ? {...card, detail: <>{card.detail}<section data-testid="pt-glossary"><h3>Words on this page</h3><dl>{GLOSSARY.map(([term, what, why, src]) => <div key={term}><dt>{term}</dt><dd>{plainText(what)} {plainText(why)} <span className={styles.dim} title={plainText(src) !== src ? src : undefined}>{plainText(src)}</span></dd></div>)}</dl></section></>}
    : card);
}
