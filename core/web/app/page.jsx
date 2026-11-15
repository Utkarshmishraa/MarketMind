import {redirect} from 'next/navigation';
import {withSearchParams} from '@/lib/page-routing';

// Next 15: searchParams is a Promise (async request APIs)
export default async function Page({searchParams}) {
  redirect(withSearchParams('/home', (await searchParams) || {}));
}
