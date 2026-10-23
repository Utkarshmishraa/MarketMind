import NewsBoard from '@/components/ai/news/NewsBoard';
import {NewsKnowledge} from '@/components/ai/AiScreens';

// T-1403 (T-1394 sections 6.6, 6.9): News is a page of its own again (was /ai/news, which redirects here). Tabs:
// India (default), World (?tab=world) and Knowledge (?tab=knowledge: what the local AI knows).
export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  if (params.tab === 'knowledge') return <NewsKnowledge />;
  return <NewsBoard key={params.tab === 'world' ? 'world' : 'india'} tab={params.tab === 'world' ? 'world' : 'india'} />;
}
