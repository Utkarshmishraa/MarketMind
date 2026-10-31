'use client';
// T-2507 (design 8.1 / 8.2 Desk): the selected idea's Size card, "Money needed per lot": what 1 lot needs, what it risks
// to the stop, how many lots your cash (or margin) covers and how many today's room allows. Limits only: the app never
// suggests or sets a size. Every figure is lib/desk-logic/size-view.js sizeView (the idea's server sizing, the one Kite
// cash reader, lib/room-today.js); this file draws it.
import FactRows from '@/components/ui/FactRows';
import {SIZE} from './desk-core';
import styles from './Desk.module.css';

export default function SizeCard({sizing, budget, room}) {
  const v = SIZE.sizeView(sizing, {budget, room});
  return <div data-testid="size-card" data-margin={v.margin || undefined}>
    <FactRows rows={v.rows.map(r => ({key: r.key, label: r.label, value: r.value, tone: r.tone && r.tone !== 'mute' ? r.tone : 'calm'}))} label="Money needed per lot" />
    <p className={styles.label}>{v.note}</p>
  </div>;
}
