'use client';
// T-3759: the Home "Now" card (first slice of the Now strip): the questions a trader asks at this hour of the session,
// each answered in one line, from reads the page already holds (./now-strip). One glance row per question: its short
// answer on the row, the full line one click away. A row with a page behind it links there. Display only.
import Link from 'next/link';
import GlanceRows from '@/components/ui/GlanceRows';
import {nowRows} from './now-strip';

function Body({view}) {
  return <GlanceRows scope="now" label={`${view.title}: the questions of this hour`} testId="now-strip"
    rows={view.rows.map(r => ({key: r.key, testId: `now-${r.key}`, label: r.question, value: r.short, level: 'info',
      sentence: r.sentence, action: r.href ? <Link href={r.href} aria-label={`${r.question} · open`}>Open ›</Link> : undefined}))} />;
}

/** The Now card for the page, or null when the session phase cannot be said or no row can be built (no empty card). */
export function nowCard(homeView) {
  const view = nowRows(homeView);
  if (!view.stage || !view.rows.length) return null;
  return {id: 'now', title: `Now · ${view.title}`, urgency: 'info', body: <Body view={view} />};
}
