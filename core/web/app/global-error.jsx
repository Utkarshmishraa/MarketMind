'use client';
// T-3133: Next.js's boundary for a crash in the root layout or the shell. It replaces the root layout, so it brings its own
// html and body (Next.js contract), and without it the browser shows Next's bare "Application error" line.
import PageCrash from '@/components/PageCrash';

export default function GlobalError({error, reset}) {
  return (
    <html lang="en">
      <head><title>MarketMind</title></head>
      <body style={{margin: 0, colorScheme: 'light dark', fontFamily: 'system-ui, sans-serif'}}>
        <PageCrash error={error} reset={reset} where="root" />
      </body>
    </html>
  );
}
