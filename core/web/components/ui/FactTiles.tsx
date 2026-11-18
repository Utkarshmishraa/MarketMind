// T-1943 (owner 26 Oct: "modals show raw data ... use the KPI tile format"): a drawer's facts as KPI tiles (StatTile:
// label, value, unit, then "source · as of time"), in a grid that wraps to the drawer's width. Presentation only: the
// tiles arrive ready from lib/ui-core/fact-format.ts factTile() (codes in words, real times or "not read yet").
import type {ReactNode} from 'react';
import StatTile from './StatTile';
import styles from './ui.module.css';

export interface FactTile { key: string; label: ReactNode; value: ReactNode | null; unit?: ReactNode; foot?: ReactNode; tone?: string }

export default function FactTiles({tiles, label, testId}: {tiles: FactTile[]; label?: string; testId?: string}) {
  if (!tiles?.length) return null;
  return (
    <div className={styles.tiles} role="group" aria-label={label} data-testid={testId}>
      {tiles.map((t) => (
        <div key={t.key} className={styles.tile} data-tile={t.key} data-tone={t.tone || 'calm'}>
          <StatTile label={t.label} value={t.value} unit={t.unit} footnote={t.foot} />
        </div>
      ))}
    </div>
  );
}
