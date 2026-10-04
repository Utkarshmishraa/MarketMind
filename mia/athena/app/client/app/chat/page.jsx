import { redirect } from 'next/navigation';
import { aiadKnowledgeUrl } from '@/lib/aiad';

// Evidence questions moved to AIAD (Knowledge tab); old links keep working.
export default async function ChatPage({ searchParams }) {
  const params = await searchParams;
  redirect(aiadKnowledgeUrl(typeof params?.symbol === 'string' ? params.symbol : ''));
}
