import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';

const INSIGHT_URL =
  process.env.NEXT_PUBLIC_INSIGHT_URL || 'http://127.0.0.1:4173';

export default function InsightPage() {
  return (
    <main className="insight-embed-page">
      <PageHeader
        title="Market insights"
        meta="FYERS workspace · supplied by the independent Insight application"
        actions={<IconButton icon="external" label="Open Insight standalone" href={INSIGHT_URL} />}
      />
      <iframe
        className="insight-embed-frame"
        src={INSIGHT_URL}
        title="Project Insight market dashboard"
        loading="lazy"
      />
    </main>
  );
}
