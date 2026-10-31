import {redirect} from 'next/navigation';
import {withSearchParams} from '@/lib/page-routing';

export default function Page({searchParams = {}}) {
  redirect(withSearchParams('/dashboard', searchParams));
}
