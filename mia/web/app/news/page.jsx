import NewsBoard from '@/components/ai/news/NewsBoard';
import {NewsKnowledge} from '@/components/ai/AiScreens';
import {routeMetadata} from '@/components/shell/nav';

// T-1011: the first title names the tab (News · Knowledge)
export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}

// T-1403 (T-1394 section 6.9): News is a page of its own again (was /ai/news, which redirects here); its Knowledge tab
// (?tab=knowledge) is what the local AI knows. Stories stay on the default tab until P7 moves them onto the template.
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  return params.tab === 'knowledge' ? <NewsKnowledge /> : <NewsBoard />;
}
