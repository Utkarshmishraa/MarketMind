'use client';
// T-2445 (owner 30 Oct: "one health screen first"): System › Health. One card per question, ranked act now / watch /
// info (T-1473): Kite login (with the login and the morning F&O ban-list load), market data, services, incidents,
// tonight's jobs, backups, AI; each card that is not fine says what to do and links its technical tab one level down
// (Services = the per-service cards that were this page before, Checks, Kite, Jobs, Storage, AI). Container only: the
// reads the System tabs already make (operations board, batch-health, Kite status, storage, data collection) ->
// health-summary.js (every word and level) -> PageLayout. Read-only except the Kite login and the ban-list load.
// Places, modifies or cancels no order.
import {PageLayout, Chip} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useBatchHealth, useDataCollection, useKiteStatus, useStorage} from '@/hooks/useSystem';
import {banListHint} from '@/lib/batch-health';
import BanListPanel from '@/components/BanListPanel';
import KiteLoginSection from './KiteLoginSection';
import {healthPlaced} from './system-screens';
import {healthSummary, RELIABILITY_SLOT, summaryKpis} from './health-summary';
import styles from './SystemScreens.module.css';

const TONE = Object.freeze({act: 'crit', watch: 'act', info: 'ok', unknown: 'act'});
const BOARD_ITEMS = new Set(['market', 'services', 'incidents', 'ai']);

/** KiteLoginSection draws its own folding section; inside the Kite card the card is the frame. */
function Bare({id, title, children, open = false}) {
  return <div data-system-section={id} data-open={open ? 'true' : 'false'}><h3 className={styles.sub}>{title}</h3>{children}</div>;
}

function ItemBody({x, children = null}) {
  return <div data-testid={`health-${x.id}`} data-level={x.level}>
    <p className={styles.lead} data-tone={TONE[x.level]}>{x.text}</p>
    {x.todo ? <p className={styles.warn} data-testid={`health-${x.id}-todo`}>What to do: {x.todo}</p> : null}
    {children}
    {x.link ? <p className={styles.links}><a href={x.link[0]}>{x.link[1]} →</a></p> : null}
  </div>;
}

export default function SystemStatus({config, kiteConfig = null}) {
  const dev = config?.machine?.role === 'dev';
  const board = useOpsBoard();
  const batch = useBatchHealth();
  const kite = useKiteStatus({enabled: !dev});
  const storage = useStorage();
  const collection = useDataCollection();
  const body = q => (q.isError ? null : q.data);
  const banMissing = Boolean(banListHint(batch.data));
  const summary = healthSummary({
    board: body(board), batch: body(batch), kite: dev ? undefined : kite.isError ? null : kite.data,
    storage: body(storage), collection: body(collection), dev, banMissing, now: Date.now(),
    failed: {board: board.isError, batch: batch.isError, kite: kite.isError, storage: storage.isError},
  });
  const boardAt = board.data?.computed_at || null;
  const cards = [
    ...summary.items.map(x => ({
      // own ids: a viewer's saved card order of the Services page never applies here
      id: `status-${x.id}`, title: x.title, urgency: x.urgency, chip: <Chip tone={TONE[x.level]}>{x.word}</Chip>,
      ...(BOARD_ITEMS.has(x.id) && boardAt ? {asOf: boardAt, staleAfterS: 120} : {}),
      body: x.id === 'kite' ? <ItemBody x={x}>
        <KiteLoginSection config={kiteConfig || config} Section={Bare} />
        <BanListPanel missing={banMissing} onLoaded={() => batch.refetch()} />
      </ItemBody> : <ItemBody x={x} />,
    })),
    // T-2443 adds the daily reliability numbers here; this card is their slot
    {id: RELIABILITY_SLOT, title: 'Daily reliability', urgency: 'info',
      body: <p className={styles.line} data-testid="health-reliability-slot">Not measured yet: how often data, jobs and services were on time each day will show here.</p>},
  ];
  // CLS 0 (T-2163): the cards are placed once every read that decides a card's place has answered or failed
  const placed = healthPlaced({board, kite, batch, collection, dev}) && Boolean(storage.isFetched || storage.status !== 'pending');
  return (
    <main className={styles.screen} data-page="system-health" data-system-page>
      <h1 className="ui-sr">System · Health</h1>
      <PageLayout label="System · Health" kpis={summaryKpis(summary, placed)} cards={placed ? cards : []}
        top={<p className={styles.lead} data-tone={summary.tone} data-testid="health-headline" role="status">{placed ? summary.headline : 'Checking every part of MarketMind…'}</p>} />
    </main>
  );
}
