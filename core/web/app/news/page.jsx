import {redirect} from 'next/navigation';
import NewsBoard from '@/components/ai/news/NewsBoard';
import {routeMetadata} from '@/components/shell/nav';
import InsightsView from '@/components/mood/InsightsView';

export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}

// T-1403: tabs India, World (?tab=world), Insights (the market mood, T-3747). T-2448: ?tab=knowledge lands on /ai. T-2507: ?symbol= one symbol.
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'knowledge') redirect('/ai'); if (params.tab === 'insights') return <InsightsView />;
  return <NewsBoard key={params.tab === 'world' ? 'world' : 'india'} tab={params.tab === 'world' ? 'world' : 'india'} symbol={typeof params.symbol === 'string' ? params.symbol : ''} />;
}
