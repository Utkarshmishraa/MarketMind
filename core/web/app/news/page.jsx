import {redirect} from 'next/navigation';
import NewsBoard from '@/components/ai/news/NewsBoard';
import {routeMetadata} from '@/components/shell/nav';

export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}

// T-1403: News tabs India (default), World (?tab=world). T-2448: the Knowledge tab is gone; the AI library figures are on
// the AI page (T-3409: /ai), so an old ?tab=knowledge link lands there. /ai/news redirects here. T-2507: ?symbol= shows one symbol's stories.
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'knowledge') redirect('/ai');
  return <NewsBoard key={params.tab === 'world' ? 'world' : 'india'} tab={params.tab === 'world' ? 'world' : 'india'} symbol={typeof params.symbol === 'string' ? params.symbol : ''} />;
}
