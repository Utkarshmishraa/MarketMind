'use client';
import {ageSeconds, ageText, timestampAge} from '@/lib/ist-format';
// T-395 company research drawer: opens on demand only (nothing is requested before it opens), Esc closes. Price and
// age from the heatmap quote, the company's own news, and a link to the Live chart page: no chart is
// drawn or requested here (charts on demand). T-1666: shown in the app's one drawer (ui/Drawer), no overlay of its own.
import {useEffect, useState} from 'react';
import {DrawerEntry} from '@/components/ui/Drawer';
import {InstrumentNews} from '@/components/ai/news/NewsIntel';
import FactTiles from '@/components/ui/FactTiles';
import styles from './Dashboard.module.css';
import {isNum} from './model';
import {istClock} from '@/lib/ist-format';
import {exactMoney, moveText} from '@/lib/ui-core/money.js';
import {factValue} from '@/lib/ui-core/fact-format';

export const liveChartHref = symbol => `/charts?symbol=${encodeURIComponent(symbol)}`;
const quoteStatusText = status => status === 'LAST_CLOSE' ? 'last close' : factValue(status);

// the news read starts once the drawer is on screen: nothing is requested before it opens
function CompanyNews({symbol}) {
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(true), []);
  return open ? <InstrumentNews symbol={symbol} /> : null;
}

export function DrawerBody({symbol, item, indexName, now}) {
  const has = item && isNum(item.currentPrice) && Number(item.currentPrice) > 0;
  const age = item?.quoteTimestamp ? ageSeconds(item.quoteTimestamp, now) : null;
  return (
    <>
      {/* owner 12 Nov 2026: the popup's figures as KPI tiles (label, value, source and age) */}
      <FactTiles testId="research-tiles" label={`${symbol}: figures`} tiles={[
        {key: 'price', label: 'Price', value: has ? exactMoney(item.currentPrice) : null,
          foot: <span title={timestampAge(item?.quoteTimestamp, now).title}>{item?.quoteTimestamp ? `Kite · ${istClock(item.quoteTimestamp, true)} · ${ageText(age)}` : 'no quote time'}{item && item.quoteStatus !== 'VALID' ? ` · ${quoteStatusText(item.quoteStatus)}` : ''}</span>},
        {key: 'move', label: 'Since previous close', value: item ? moveText(item.dayChangePct) : null, foot: 'Kite quote'},
        {key: 'sector', label: 'Sector', value: item?.sector || 'Not known', foot: `${indexName || 'index'} member list (NSE)`},
      ]} />
      <CompanyNews symbol={symbol} />
      <div className={styles.actions}>
        <a className={`${styles.btn} ${styles.primary}`} href={liveChartHref(symbol)}>Open in Live chart</a>
      </div>
    </>
  );
}

export default function ResearchDrawer({symbol, item, indexName, now, onClose}) {
  return (
    <DrawerEntry open={Boolean(symbol)} id="research" openKey={symbol} onClose={onClose} title={`${symbol} · company research`}>
      <DrawerBody symbol={symbol} item={item} indexName={indexName} now={now} />
    </DrawerEntry>
  );
}
