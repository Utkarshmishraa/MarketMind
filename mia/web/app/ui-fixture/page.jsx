'use client';
// T-1398: the one-layout component check page (FIXTURE data only, no backend read). It renders the page template of
// T-1394 section 3 with KPIs in every state (fine, to decide, at risk, stale, not available) and 12 cards (wide, tall,
// stale, not available, More). ?list=1 adds the list column. Not linked from the navigation; used by the Playwright
// specs t1394-components / t1394-ui-parity and for the owner's preview.
import {useSearchParams} from 'next/navigation';
import {Suspense, useMemo} from 'react';
import {PageLayout, Chip} from '@/components/ui';
import {FIXTURE_CARDS, FIXTURE_KPIS} from './fixture';

function asCards(now) {
  return FIXTURE_CARDS.map(({ageS, chipWord, chipTone, ...c}) => ({...c,
    ...(Number.isFinite(ageS) ? {asOf: now - ageS * 1000} : {}),
    ...(chipWord ? {chip: <Chip tone={chipTone}>{chipWord}</Chip>} : {})}));
}

function FixtureList() {
  return ['AXISBANK NOV 1200 PE', 'RELIANCE NOV 1190 PE', 'KALYANKJIL OCT 530 PE', 'BHARTIARTL NOV 1880 CE'].map((name, i) => (
    <button key={name} type="button" className="ui-card" data-list-row={i} style={{flex: '0 0 var(--row-card)', padding: '6px 8px', textAlign: 'left', font: 'inherit'}}>
      <b>{name} (FIXTURE)</b><span className="ui-state">row {i + 1} · 4-line list card</span>
    </button>
  ));
}

function Fixture() {
  const params = useSearchParams();
  const list = params.get('list') === '1';
  // the card ages are relative to the page clock at first render (the tests fix the clock)
  const cards = useMemo(() => asCards(Date.now()), []);
  return <PageLayout label="Layout check (FIXTURE)" kpis={FIXTURE_KPIS} cards={cards} list={list ? <FixtureList /> : undefined} />;
}

export default function UiFixturePage() {
  return <Suspense fallback={null}><Fixture /></Suspense>;
}
