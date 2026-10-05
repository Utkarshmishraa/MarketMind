import { redirect } from 'next/navigation';
import { headers } from 'next/headers';
import { aiadBaseFor, aiadKnowledgeUrl } from '@/lib/aiad';

// Evidence questions moved to AIAD (Knowledge tab); old links keep working. The target follows the host the
// visitor used (FT-31), so a phone on the home network is not sent to its own 127.0.0.1.
export default async function ChatPage({ searchParams }) {
  const params = await searchParams;
  const host = (await headers()).get('host') || '';
  redirect(aiadKnowledgeUrl(typeof params?.symbol === 'string' ? params.symbol : '', aiadBaseFor(host)));
}
