import {redirect} from 'next/navigation';

// Owner 12 Dec 2026 (two System pages): the logs sit under System's Health; the old address opens them there.
export default function LogsRoute() {
  redirect('/system#system-logs');
}
