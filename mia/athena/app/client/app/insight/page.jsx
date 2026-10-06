import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';

const INSIGHT_URL =
  process.env.NEXT_PUBLIC_INSIGHT_URL || 'http://127.0.0.1:4173';

export default function InsightPage() {
  return (
    <main className="insight-embed-page">
      <PageHeader
        title="Market insights"
        purpose="See where traders are positioned in index options (open interest, put/call). Open interest (OI) is contracts still open; put/call ratio (PCR) compares puts with calls. Start with the index and expiry selectors."
        meta="Option chain and OI workspace · market data from Kite via MIA (original remote Insight: System links → Insight original)"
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
