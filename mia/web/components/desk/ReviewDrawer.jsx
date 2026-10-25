'use client';
// T-1923: one drawer, three Desk Review views. Moved evidence lives on its approved destination page.
import {useState} from 'react';
import {REVIEW} from './desk-core';
import {useDeskLive} from './DeskLive';
import {PORTED} from './ReviewSections';
import styles from './Desk.module.css';
import rs from './Review.module.css';

export const REVIEW_KEY = 'mia.desk.review';
const readPref = () => { try { return window.localStorage.getItem(REVIEW_KEY); } catch { return null; } };
const writePref = value => { try { window.localStorage.setItem(REVIEW_KEY, value); } catch { /* preference only */ } };

export default function ReviewDrawer() {
  const live = useDeskLive();
  const [id, setId] = useState(() => { const saved = readPref(); return REVIEW.SECTIONS.some(section => section.id === saved) ? saved : 'today'; });
  const open = next => { if (!REVIEW.SECTIONS.some(section => section.id === next)) return; setId(next); writePref(next); };
  const section = REVIEW.SECTIONS.find(item => item.id === id);
  const View = PORTED[id];
  return <div className={styles.review} data-testid="desk-review">
    <nav className={rs.nav} aria-label="Review sections">
      {REVIEW.SECTIONS.map(item => <button key={item.id} type="button" className="ui-btn" data-section={item.id} aria-pressed={item.id === id} title={item.blurb} onClick={() => open(item.id)}>{item.title}</button>)}
    </nav>
    <section key={id} className={rs.sec} data-review={id}>
      <h2>{section.title}</h2><p className={styles.state}>{section.blurb}</p>
      {View && live ? <View onOpen={open} now={live.now} /> : null}
    </section>
  </div>;
}
