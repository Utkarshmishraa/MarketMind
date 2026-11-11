import {redirect} from 'next/navigation';
import {withSearchParams} from '@/lib/page-routing';

// Keep old bookmarks working while routing everyone through the single native Insight page.
export default async function InsightPage({searchParams}) {
  redirect(withSearchParams('/market-insight', (await searchParams) || {}));
}
