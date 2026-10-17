'use client';
// T-391: mounts the current Personal trades page (default) or Personal trades v2 (?pt=v2, or the remembered choice).
// With no query the remembered choice is read after mount, so nothing renders (and nothing polls) until it is known.
import {useEffect, useState} from 'react';
import PersonalTrades from '@/components/personal/PersonalTrades';
import PersonalTradesV2 from './PersonalTradesV2';
import {pickPtMode, queryChoice} from './switch';

export default function PersonalTradesSwitch({query, config}) {
  const [mode, setMode] = useState(queryChoice(query));
  useEffect(() => { setMode(pickPtMode(query)); }, [query]);
  if (!mode) return null;
  if (mode === 'v2') return <PersonalTradesV2 config={config} />;
  return (
    <>
      <p style={{margin: '6px 16px 0', fontSize: 12}}>
        <a href="?pt=v2" title="Try the T-391 Personal trades layout; ?pt=v1 returns here (remembered in this browser)">Try the new Personal trades layout</a>
      </p>
      <PersonalTrades schedule={config?.schedule ?? null} />
    </>
  );
}
