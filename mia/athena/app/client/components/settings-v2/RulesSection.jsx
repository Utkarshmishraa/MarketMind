'use client';
// T-397 Rules → Rules and limits: the risk % change panel (trader review must-fix 5) and the registry rows with chips
// that say whether an override is possible (must-fix 6), on the corrected T-400 basis (must-fix 7). Read-only: there
// is no safe write path for these settings, so the page shows HOW a change is made instead of a control that would
// pretend to make it.
import {useMemo, useState} from 'react';
import {KEY_GROUPS, STREAK, UNAVAILABLE, baseLine, enforcementChip, gateBlock, parseProposed, riskEffect} from './model';
import {Banner, Chip, LearnLine} from './parts';
import {LEARN} from './teaching';
import styles from './SettingsV2.module.css';

export const RISK_TEXT = {
  lots: 'Lots are recalculated; the stop never moves (R-083).',
  when: "Takes effect next session via the 15:45-20:00 release window: today's 1R stays frozen, and the next session's 1R uses its first margins read.",
  how: 'How it is changed: there is no write control here on purpose. Ask your developer or assistant to set risk_budget.risk_pct in mia/config/risk_budget.yaml (checked and logged, never clamped), release it through the 15:45-20:00 window (docs/PROCESS.md), then click Update MarketMind on the live machine.',
};

export function RiskChangePanel({budget, budgetError = '', learn, initialProposed = ''}) {
  const [text, setText] = useState(initialProposed);
  const proposed = parseProposed(text);
  const effect = riskEffect(budget, proposed);
  const range = budget?.recommended?.risk_pct?.range;
  const picks = [...new Set([...(Array.isArray(range) ? range : []), budget?.risk_pct].filter(v => typeof v === 'number'))].sort((a, b) => a - b);
  return (
    <section className={styles.card} aria-labelledby="risk-h">
      <h2 id="risk-h" className={styles.h2}>Change risk per trade: the effect in money <span className={styles.from}>from today&apos;s base; nothing changes here</span></h2>
      <LearnLine on={learn}>{LEARN.risk}</LearnLine>
      {budgetError ? <Banner tone="warn" word={UNAVAILABLE}>Risk budget unreadable: {budgetError}</Banner> : null}
      <div className={styles.row}>
        <label className={styles.field}><span>Proposed risk per trade (%)</span>
          <input inputMode="decimal" value={text} onChange={e => setText(e.target.value)} placeholder={budget?.risk_pct != null ? String(budget.risk_pct) : 'e.g. a percent'} aria-describedby="risk-rec" /></label>
        <span className={styles.chips} role="group" aria-label="Quick picks">
          {picks.map(p => <button key={p} type="button" className={styles.chip} aria-pressed={proposed === p} onClick={() => setText(String(p))}>{p} %</button>)}
        </span>
        <span id="risk-rec" className={styles.note}>
          Your setting {budget?.risk_pct != null ? `${budget.risk_pct} %` : UNAVAILABLE}{effect.recommended ? ` · recommended ${effect.recommended} (T-400 §8)` : ''} · never clamped
        </span>
      </div>
      {!effect.available ? <Banner tone="warn" word="NO MARGINS READ">The money columns read UNAVAILABLE: {effect.reason}. No default figure is used.</Banner> : null}
      {effect.outside ? <p className={styles.note}>The proposed value is outside the recommended range; it would be shown as you set it, not clamped.</p> : null}
      <div className={styles.wrapx}>
        <table className={styles.tbl} data-testid="risk-effect">
          <thead><tr><th>Figure</th><th className={styles.n}>Now ({effect.current ?? '?'} %)</th><th className={styles.n}>Proposed ({effect.proposed ?? '-'} %)</th></tr></thead>
          <tbody>
            {effect.rows.map(r => <tr key={r.k}><td>{r.k}</td><td className={styles.n}>{r.now}</td><td className={styles.n}>{effect.proposed === null ? '-' : r.next}</td></tr>)}
          </tbody>
        </table>
      </div>
      <p className={styles.note}>{baseLine(budget)}</p>
      <p className={styles.note}>Streak arithmetic: {STREAK.source}; loss after the streak = 1 − (1 − p)^{STREAK.losses}. {effect.note ? `risk_budget.yaml note: ${effect.note}.` : ''}</p>
      <p className={styles.note}>{RISK_TEXT.lots}</p>
      <p className={styles.note}><strong>{RISK_TEXT.when}</strong></p>
      <p className={styles.note}>{RISK_TEXT.how}</p>
    </section>
  );
}

export function RulesRegistry({overview, overviewError = '', rows, learn, phone = false}) {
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
                <td>{phone ? null : <div>{r.meaning}</div>}<Chip chip={r.chip} /> <span className={styles.src}>{r.source}</span></td>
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
      {!phone ? (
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
      ) : null}
    </section>
  );
}
