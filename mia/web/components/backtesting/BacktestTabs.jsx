'use client';
// T-1245: the Backtest page's results column as two tabs: the nightly family results (default, unchanged) and the
// user's own strategies (RESEARCH / USER). #my-strategies in the address opens the second tab directly.
import {useEffect, useRef, useState} from 'react';
import MyStrategies from './MyStrategies';
import styles from './MyStrategies.module.css';

const TABS = [{id: 'nightly', label: 'Nightly results'}, {id: 'my-strategies', label: 'My strategies'}];

export default function BacktestTabs({nightly}) {
  const [tab, setTab] = useState('nightly');
  const refs = useRef({});
  useEffect(() => { if (window.location.hash === '#my-strategies') setTab('my-strategies'); }, []);
  function onKey(e) {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const i = TABS.findIndex(t => t.id === tab);
    const next = TABS[(i + (e.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length].id;
    setTab(next);
    refs.current[next]?.focus();
  }
  return <>
    <div role="tablist" aria-label="Backtest results" className={styles.tabs} onKeyDown={onKey}>
      {TABS.map(t => <button key={t.id} type="button" role="tab" id={`tab-${t.id}`} aria-controls={`panel-${t.id}`}
        aria-selected={tab === t.id} tabIndex={tab === t.id ? 0 : -1} className={styles.tab}
        ref={el => { refs.current[t.id] = el; }} onClick={() => setTab(t.id)}>{t.label}</button>)}
    </div>
    <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className={styles.wrap}>
      {tab === 'nightly' ? nightly : <MyStrategies />}
    </div>
  </>;
}
