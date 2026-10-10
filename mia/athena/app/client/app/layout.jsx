import './globals.css';
import AppShell from '@/components/AppShell';
import QueryProvider from '@/components/QueryProvider';

export const metadata = {
  title: 'Athena Market Intelligence',
  description: 'Interview-grade market dashboard with clear explainability.',
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" data-density="comfort">
      <body>
        <QueryProvider>
          <AppShell>{children}</AppShell>
        </QueryProvider>
      </body>
    </html>
  );
}
