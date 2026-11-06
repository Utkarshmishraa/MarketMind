'use client';
// T-3133: Next.js's error boundary for every page. It renders inside the root layout, so the shell (header, alerts, sound) survives.
import PageCrash from '@/components/PageCrash';

export default function PageError({error, reset}) {
  return <PageCrash error={error} reset={reset} where="page" />;
}
