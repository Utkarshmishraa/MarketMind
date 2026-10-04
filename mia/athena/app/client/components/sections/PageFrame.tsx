import type { ReactNode } from 'react';
import SectionDeck from '../SectionDeck';
import PageHeader from '../ui/PageHeader';
import IconButton from '../ui/IconButton';

type PageFrameProps = {
  title: string;
  lastUpdated?: Date | null;
  onRefresh?: () => void;
  actions?: ReactNode;
  children: ReactNode;
};

export default function PageFrame({ title, lastUpdated, onRefresh, actions, children }: PageFrameProps) {
  return (
    <main className="container framed-workspace">
      <PageHeader
        title={title}
        meta={lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit'})} IST` : undefined}
        actions={(onRefresh || actions) && <>{actions}{onRefresh && <IconButton icon="refresh" label="Refresh" onClick={onRefresh} />}</>}
      />
      <SectionDeck>{children}</SectionDeck>
    </main>
  );
}
