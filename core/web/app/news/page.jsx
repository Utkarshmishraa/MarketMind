import NewsOnePage from '@/components/news/NewsOnePage';
import {routeMetadata} from '@/components/shell/nav';

export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}
// Owner 12 Dec 2026: News is one page (India stories, Drishti, Insights and World in sections, no tabs).
// T-2448: ?tab=knowledge lands on /ai. T-2507: ?symbol= one symbol (the India board).
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  return <NewsOnePage symbol={typeof params.symbol === 'string' ? params.symbol : ''} />;
}
