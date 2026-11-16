'use client';
// T-3273: the Backtest page's one Details drawer: everything that is not a tab's first view, each as a short section (a
// label, numbers, one status word; the sentence behind the row's "?"). Paper families waiting for your review (T-3075),
// closest to passing every test (T-2432), the last certification run (T-2870), how much was tried (T-2872), idea type
// stages (T-2642), tuning so far, alert flaws and the research loop (the old Tuning tab), your own strategy builder
// (T-1245), and how to read the figures. The facts come from the Families tab's prepared read (shared, cached); the
// tuning sections and the builder read their own data only when this drawer opens. Never an order or an approval.
import Loading from '@/components/ui/Loading';
import GlanceRows from '@/components/ui/GlanceRows';
import {istStamp} from '@/lib/ist-format';
import {LAYOUT} from '@/lib/ui-layout.js';
import {certChecklist, certifyRunView, studyEvidenceRows} from './evidence-model';
import {stagesModel} from './idea-type-stages';
import {AlertFlaws} from './AlertReviewSections';
import {useResearchLoopCard} from './ResearchLoop';
import {useTuningSoFarCard} from './TuningProgress';
import MyStrategies from './MyStrategies';
import {useBacktestView} from './use-backtest-view';
import own from './BacktestScreens.module.css';

function Section({title, testId, children}) {
  return <section className={own.dsection} data-testid={testId}><h3 className={own.sub}>{title}</h3>{children}</section>;
}

/** A tuning card (its own read) as a drawer section: its body, or "could not be read" with the reason. */
function CardSection({card, testId}) {
  if (!card) return null;
  return <Section title={card.title} testId={testId}>
    {card.state === 'na' ? <p className={own.line}>Could not be read: {card.reason}</p> : card.body}
  </Section>;
}

const reviewRows = list => list.map(r => ({key: r.family, label: r.label || r.family, value: 'Your review', level: 'act',
  sentence: [r.why, r.step].filter(Boolean).join(' ')}));

/** The evidence sections from the Families read (`drawer` block of GET /api/ideas/backtest/view/families). */
export function EvidenceSections({families, error}) {
  if (error) return <p className={own.line}>Backtest details could not be read: {error}</p>;
  if (!families) return <Loading label="Loading…" lines={1} />;
  const d = families.drawer || {};
  const body = {closest_to_certified: d.closest_to_certified, study_evidence: d.study_evidence};
  const check = certChecklist(body);
  const run = certifyRunView(body, istStamp);
  const study = studyEvidenceRows(body);
  const stages = d.stages ? stagesModel(d.stages) : {state: 'na', reason: 'not read', rows: []};
  const review = reviewRows(d.owner_review || []);
  const unread = Object.entries(d.sources || {}).filter(([, v]) => v === 'UNAVAILABLE').map(([k]) => k.replace(/_/g, ' '));
  return <>
    <Section title="Paper trials for your review" testId="details-owner-review">
      {review.length ? <GlanceRows scope="owner-review" label="Paper trials for your review" rows={review} /> : <p className={own.line}>None waiting</p>}
    </Section>
    <Section title="Closest to passing" testId="details-closest">
      {check.state === 'na' ? <p className={own.line}>Could not be read: {check.reason}</p>
        : check.rows.length ? <GlanceRows scope="closest" label="Closest to passing" testId="closest-list" rows={check.rows.map(r => ({key: r.key, testId: 'closest-row',
          label: `${r.rank}. ${r.title}`, value: r.failing === 1 ? '1 test missing' : `${r.failing} tests missing`,
          sentence: `${r.title}: missing ${r.missing}. ${r.checks.map(k => `${k.label}: has ${k.have}${k.need ? `, needs ${k.need}` : ''}`).join('; ')}.`}))} />
          : <p className={own.line} data-testid="closest-empty">None waiting on tests</p>}
      <GlanceRows scope="closest-rule" label="Passing every test" rows={[
        ...(check.old ? [{key: 'old', testId: 'closest-old', label: 'This list', value: 'Older rules', level: 'watch', sentence: check.old}] : []),
        ...(check.bar ? [{key: 'bar', label: 'To pass', value: 'Every test', sentence: check.bar}] : [])]} />
    </Section>
    {run ? <Section title="Last certification run" testId="details-certify-run">
      <GlanceRows scope="certrun" label="Last certification run" testId="backtest-certify-run" rows={run.rows.map(r => ({...r, testId: `certify-${r.key}`}))} />
      <p className={own.line}>{run.when}</p></Section> : null}
    {study ? <Section title="How much was tried" testId="details-study">
      <GlanceRows scope="studyevidence" label="How much was tried" testId="backtest-study-evidence" rows={study.map(r => ({...r, testId: `study-${r.key}`}))} />
    </Section> : null}
    <Section title="Idea type stages" testId="details-stages">
      {stages.rows.length ? <GlanceRows scope="stages" label="Idea type stages" testId="idea-type-stages" rows={stages.rows} />
        : stages.state === 'na' ? <p className={own.line}>Could not be read: {stages.reason}</p>
          : <GlanceRows scope="stages-none" label="Idea type stages" rows={[{key: 'none', label: 'Stages', value: 'None yet', sentence: stages.reason}]} />}
    </Section>
    {unread.length ? <Section title="Not readable now" testId="details-sources">{unread.map(u => <p key={u} className={own.line}>Could not be read: {u}</p>)}</Section> : null}
    <Section title="How to read the figures" testId="details-how">
      <GlanceRows scope="how-to-read" label="How to read the figures" rows={[
        ...(families.judged_exit ? [{key: 'exit', label: 'Exit judged', value: families.judged_exit, sentence: `Figures judge the ${families.judged_exit}, after costs.`}] : []),
        ...(families.basis ? [{key: 'basis', label: 'Basis', value: 'Modelled trades', sentence: families.basis}] : []),
        ...(families.recent?.basis ? [{key: 'recent', label: 'Recent windows', value: 'Last 20 · 60', sentence: families.recent.basis}] : []),
        ...(families.modelled_upper_bound?.text ? [{key: 'bound', label: 'Option prices', value: 'Upper bound', sentence: families.modelled_upper_bound.text}] : []),
        ...(families.older_note ? [{key: 'older', label: 'Rules', value: 'Older version', level: 'watch', sentence: families.older_note}] : []),
        {key: 'advisory', label: 'Use', value: 'Advisory', sentence: 'Figures are advisory: a past loss never holds a card.'}]} />
    </Section>
  </>;
}

/** The old Tuning tab's sections (their own reads: the research loop and the alert review board). */
export function TuningSections() {
  const tuning = useTuningSoFarCard();
  const loop = useResearchLoopCard();
  return <>
    <CardSection card={tuning} testId="details-tuning" />
    <Section title="Alert flaws" testId="details-flaws"><AlertFlaws limit={LAYOUT.tuning.flawsInCard} /></Section>
    <CardSection card={loop} testId="details-research-loop" />
  </>;
}

export default function DetailsDrawer() {
  const q = useBacktestView('families');
  return <div data-testid="backtest-details-body">
    <EvidenceSections families={q.data?.families} error={q.error?.message} />
    <TuningSections />
    <Section title="Build your own" testId="details-user-strategies"><MyStrategies /></Section>
  </div>;
}
