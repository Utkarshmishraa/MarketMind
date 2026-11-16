'use client';
// T-3747 (owner 16 Nov 2026 "build sentiment"): News › Insights. The market mood of every index with its parts and its
// measured record, the day's news flow by class, the mood of your watch and position names, and the facts extracted
// from their stored news and filings ('unknown' where a document did not say). Information only: nothing here changes
// an idea or an alert. The shared page frame and components only (docs/ARCHITECTURE.md section 8).
import {DetailPanel, KeyValueRows, PageLayout} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {useMoodInsights} from '@/hooks/useMood';
import {useNewsMine} from '@/components/ai/news/useNewsMine';
import {MoodBadge} from './MoodLine';
import {insightsCards} from './insights-model';
import {safeHttpUrl} from '@/lib/safe-url';

function linkRows(rows) {
  return rows.map(r => {
    const href = safeHttpUrl(r.url);
    return {label: r.label, value: href ? <a href={href} target="_blank" rel="noreferrer">{r.value}</a> : r.value};
  });
}

/** The cards of the page from the server's model (pure model in insights-model.js; React nodes here). */
export function insightCardNodes(model) {
  return insightsCards(model).map(c => ({
    id: c.id, title: c.title, urgency: 'info', calm: true, closed: c.closed, provenance: c.provenance,
    chip: c.mood ? <MoodBadge mood={c.mood} /> : null,
    state: c.na ? 'na' : undefined, reason: c.na || undefined,
    body: c.glance ? <GlanceRows scope="mood" label={c.title} rows={c.glance} />
      : <KeyValueRows label={c.title} rows={c.links ? linkRows(c.rows) : c.rows} />,
    footer: c.foot ? <p className="ui-state">{c.foot}</p> : undefined,
    detail: c.detailRows?.length ? <DetailPanel label={`${c.title}: figures`} rows={c.detailRows} why={c.why} /> : undefined,
  }));
}

export default function InsightsView() {
  const {mine} = useNewsMine();
  const names = [...(mine.positions || []), ...(mine.ideas || []), ...(mine.holdings || [])];
  const read = useMoodInsights(names);
  const state = read.isLoading ? 'loading' : read.error && !read.data ? 'error' : null;
  return (
    <PageLayout label="News · Insights" state={state} stateReason={state === 'error' ? 'The mood could not be read now.' : ''}
      cards={read.data ? insightCardNodes(read.data) : []} />
  );
}
