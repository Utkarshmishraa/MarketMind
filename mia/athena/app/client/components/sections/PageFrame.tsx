import type { ReactNode } from 'react';
import SectionDeck from '../SectionDeck';
import PageHeader from '../ui/PageHeader';
import IconButton from '../ui/IconButton';
import { istStamp } from '@/lib/ist-format';

type PageFrameProps = {
  title: string;
  lastUpdated?: Date | null;
  onRefresh?: () => void;
  actions?: ReactNode;
  purpose?: ReactNode;
  children: ReactNode;
};

export default function PageFrame({ title, lastUpdated, onRefresh, actions, purpose, children }: PageFrameProps) {
  return (
    <main className="container framed-workspace">
      <PageHeader
        title={title}
        purpose={purpose}
        meta={lastUpdated ? `Updated ${istStamp(lastUpdated)}` : undefined}
        actions={(onRefresh || actions) && <>{actions}{onRefresh && <IconButton icon="refresh" label="Refresh" onClick={onRefresh} />}</>}
      />
      <SectionDeck>{children}</SectionDeck>
    </main>
  );
}
