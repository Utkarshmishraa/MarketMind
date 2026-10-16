'use client';
// T-397 Rules → Rules and limits: the account facts (T-885: facts only, no personal risk percent, 1R, daily budget or
// capital cap since T-882) and the registry rows with chips that say whether an override is possible (must-fix 6).
// Read-only: there is no write path for these settings, so the page shows HOW a change is made instead of a control.
import {useMemo, useState} from 'react';
import {KEY_GROUPS, UNAVAILABLE, baseLine, enforcementChip, gateBlock, liveCashLine} from './model';
import {Banner, Chip, LearnLine} from './parts';
import {LEARN} from './teaching';
import styles from './SettingsV2.module.css';

export const FACTS_TEXT = {
  sizing: 'Idea cards show the risk per lot at the stop (all-in), the premium per lot and the lots the Kite cash allows. These are facts, never a size instruction; the stop never moves (R-083).',
  owner: 'Owner decision 16 Oct 2026 (T-882): a market standard application; MarketMind sets no personal sizing rule.',
};

export function AccountFactsPanel({budget, budgetError = '', learn}) {
  return (
    <section className={styles.card} aria-labelledby="facts-h" data-testid="account-facts">
      <h2 id="facts-h" className={styles.h2}>Account facts <span className={styles.from}>from Kite (read-only margins); nothing changes here</span></h2>
      <LearnLine on={learn}>{LEARN.risk}</LearnLine>
      {budgetError ? <Banner tone="warn" word={UNAVAILABLE}>Account facts unreadable: {budgetError}</Banner> : null}
      <p className={styles.note}>{baseLine(budget)}</p>
      <p className={styles.note} data-testid="settings-kite-cash">{liveCashLine(budget)}</p>
      <p className={styles.note}>{FACTS_TEXT.sizing}</p>
      <p className={styles.note}>{FACTS_TEXT.owner}</p>
    </section>
  );
}

export function RulesRegistry({overview, overviewError = '', rows, learn}) {
  const [group, setGroup] = useState('All');
  const [showAll, setShowAll] = useState(false);
  const shown = rows.filter(r => group === 'All' || r.group === group);
  const all = Array.isArray(overview?.settings) ? overview.settings : [];
  const gate = useMemo(() => gateBlock(all), [all]);
  return (
    <section className={styles.card} aria-labelledby="rules-h">
      <h2 id="rules-h" className={styles.h2}>Rules and limits · <span data-testid="rules-count">{rows.length}</span> key rules
        <span className={styles.from}>read-only here · each with its enforcement and source · {all.length} registry settings in all</span></h2>
      <LearnLine on={learn}>{LEARN.rules}</LearnLine>
      {overviewError ? <Banner tone="warn" word={UNAVAILABLE}>Settings registry unreadable: {overviewError}. The Kite connection is still usable.</Banner> : null}
      <div className={styles.chips} role="group" aria-label="Group">
        {KEY_GROUPS.map(g => <button key={g} type="button" className={styles.chip} aria-pressed={group === g} onClick={() => setGroup(g)}>{g}</button>)}
      </div>
      <div className={styles.wrapx}>
        <table className={styles.tbl}>
          <thead><tr><th>Setting</th><th>Value now</th><th>Meaning · enforcement · source</th></tr></thead>
          <tbody>
            {shown.map(r => (
              <tr key={r.key} data-key={r.key}>
                <td><b>{r.label}</b><div className={styles.mu}>{r.group}</div></td>
                <td className={styles.val}>{r.value}{r.rec ? <div className={styles.mu}>{r.rec}</div> : null}</td>
                <td><div>{r.meaning}</div><Chip chip={r.chip} /> <span className={styles.src}>{r.source}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={styles.note}>
        ENFORCED · override with written reason: a gate blocks, and approval needs a written reason{gate?.min_override_chars ? ` of ${gate.min_override_chars}+ characters` : ''} (risk.yaml min_override_chars).
        ENFORCED · never overridable: no override ({(gate?.non_overridable_checks || []).join(', ') || 'list UNAVAILABLE'}). ADVISORY: shown, never blocks (D-006). NOT ENFORCED: not a protection.
        Retired settings are removed (T-400 section 10).
      </p>
      <>
          <button type="button" className={styles.btn} aria-expanded={showAll} onClick={() => setShowAll(v => !v)}>
            {showAll ? 'Hide' : 'Show'} every registry setting ({all.length})
          </button>
          {showAll ? (
            <div className={styles.wrapx}>
              <table className={styles.tbl}>
                <thead><tr><th>Setting</th><th>Value now</th><th>Enforcement · where</th></tr></thead>
                <tbody>
                  {all.map(r => (
                    <tr key={r.id}>
                      <td><b>{r.label}</b><div className={styles.mu}>{r.meaning}</div></td>
                      <td className={styles.val}>{r.secret ? (r.secret_set ? 'set' : 'not set') : (r.display ?? UNAVAILABLE)}{r.unit ? ` ${r.unit}` : ''}
                        {r.changed_since_start ? <div><span className={styles.tag}>RESTART NEEDED · outside market hours</span></div> : null}</td>
                      <td><Chip chip={enforcementChip(r, gate)} /> <span className={styles.src}>{r.where}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
      </>
    </section>
  );
}
