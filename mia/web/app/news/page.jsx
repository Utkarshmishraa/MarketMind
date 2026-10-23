import NewsBoard from '@/components/ai/news/NewsBoard';
import {NewsKnowledge} from '@/components/ai/AiScreens';
import {routeMetadata} from '@/components/shell/nav';

// T-1011: the first title names the tab (News · Knowledge)
export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}

// T-1403 (T-1394 6.6, 6.9): News tabs India (default), World (?tab=world), Knowledge (?tab=knowledge). /ai/news redirects here.
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'knowledge') return <NewsKnowledge />;
  return <NewsBoard key={params.tab === 'world' ? 'world' : 'india'} tab={params.tab === 'world' ? 'world' : 'india'} />;
}
