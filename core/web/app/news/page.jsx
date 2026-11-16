import {redirect} from 'next/navigation';
import NewsBoard from '@/components/ai/news/NewsBoard';
import {routeMetadata} from '@/components/shell/nav';
import BeingBuilt from '@/components/ui/BeingBuilt';

export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}

// T-1403: tabs India, World (?tab=world), Insights (being built). T-2448: ?tab=knowledge lands on /ai. T-2507: ?symbol= one symbol.
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'knowledge') redirect('/ai'); if (params.tab === 'insights') return <BeingBuilt tab="insights" />;
  return <NewsBoard key={params.tab === 'world' ? 'world' : 'india'} tab={params.tab === 'world' ? 'world' : 'india'} symbol={typeof params.symbol === 'string' ? params.symbol : ''} />;
}
