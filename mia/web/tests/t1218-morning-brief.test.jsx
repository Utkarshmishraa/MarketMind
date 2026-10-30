import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import MorningBrief from '../components/dashboard/MorningBrief.jsx';
import EveningRecap from '../components/dashboard/EveningRecap.jsx';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&gt;/g, '>').replace(/&lt;/g, '<')
  .replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const BRIEF_AT = '2026-10-08T09:09:00+05:30';
const PREMARKET_PLAN = {
  schema: 'premarket_plan/1', as_of: BRIEF_AT, rebuilding: false,
  morning_brief: {
    bias: {value: 'RANGE', source: 'Orchestrator regime snapshot', as_of: BRIEF_AT, stale: false},
    levels: {
      // T-2382: each side is the plan rule's ladder (previous-day high/low + daily-ATR steps); OI levels are context
      above: {text: 'above 25,250 -> 25,302 -> 25,346 -> 25,430', trigger: {text: '25,250', source: 'Kite daily candle', as_of: BRIEF_AT, stale: false},
        next: [25302, 25346, 25430].map(v => ({text: v.toLocaleString('en-IN'), label: 'previous-day high + ATR step', source: 'Kite daily candles to 2026-10-07 (stored), the 09:30 plan rule', as_of: BRIEF_AT, stale: false}))},
      below: {text: 'below 25,000: no further level below is on record (no daily ATR held)', trigger: {text: '25,000', source: 'Kite daily candle', as_of: BRIEF_AT, stale: false},
        next: []},
      option_interest: [{label: 'OI resistance', text: '25,300', source: 'Insight OI resistance', as_of: BRIEF_AT, stale: false}],
    },
    india_vix: {value: 13.12, source: 'Insight index snapshot', as_of: BRIEF_AT, stale: true},
    pcr: {value: null, reason: 'option data not published yet'},
    events: {items: [{kind: 'POLICY', label: 'RBI policy', symbols: []}], source: 'config/event_calendar.yaml', as_of: BRIEF_AT},
    fno_ban: {items: [], source: 'F&O ban list · 8 Oct 2026', as_of: BRIEF_AT},
    yesterday: {session: '2026-10-07', counts: {t1_before_stop: 2, stop_first: 1}, total_r: 1.5, wins: 2, losses: 1,
      source: 'Orchestrator session outcomes', as_of: BRIEF_AT},
  },
  evening_recap: {visible: false, session: '2026-10-08', ideas: null, hits: null, stops: null, total_r: null, biggest_mover: null,
    source: 'Orchestrator session outcomes', as_of: null, reasons: {summary: 'today’s outcomes are not available before the close'}},
};

describe('T-1218 Dashboard brief and evening recap', () => {
  it('renders the same pre-open plan fixture with sourced levels and unavailable/stale words', () => {
    const html = renderToStaticMarkup(<MorningBrief plan={PREMARKET_PLAN} leaders={[]} laggards={[]} movers={{rising: [], falling: []}} />);
    const brief = text(html);
    expect(brief).toContain('RANGE');
    expect(brief).toContain('above 25,250 -> 25,302 -> 25,346 -> 25,430');
    expect(brief).toContain('below 25,000: no further level below is on record');
    expect(brief).toContain('the 09:30 plan rule');
    expect(brief).toContain('Option interest (context, not part of the ladder)');
    expect(brief).toContain('OI resistance 25,300');
    expect(brief).toContain('Not available (option data not published yet)');
    expect(brief).toContain('older than the session');
    expect(brief).toContain('Kite daily candle');
    expect(text(renderToStaticMarkup(<EveningRecap plan={PREMARKET_PLAN} />))).toBe('');
  });

  it('keeps unavailable Insight metric copy to one plain sentence without repeating the subject', () => {
    const plan = {...PREMARKET_PLAN, morning_brief: {...PREMARKET_PLAN.morning_brief,
      india_vix: {value: null, reason: 'India VIX not available from the Insight data service'},
      pcr: {value: null, reason: 'market-context unavailable: the Insight data service did not return a chain'}}};
    const brief = text(renderToStaticMarkup(<MorningBrief plan={plan} leaders={[]} laggards={[]} movers={{rising: [], falling: []}} />));
    expect(brief).toContain('Not available - the Insight data service has no India VIX yet');
    expect(brief).toContain('Not available - the Insight data service has no NIFTY PCR yet');
    expect(brief).not.toContain('Not available (India VIX not available');
    expect(brief).not.toContain('Not available (market-context unavailable');
  });

  it('renders the same 15:35 recap fixture and its sourced R figures', () => {
    const closeAt = '2026-10-08T15:35:00+05:30';
    const plan = {...PREMARKET_PLAN, evening_recap: {visible: true, session: '2026-10-08', ideas: 4, hits: 2, stops: 1,
      total_r: 1.25, biggest_mover: {symbol: 'NIFTY', r: 1.5, source: 'Orchestrator session outcomes', as_of: closeAt},
      source: 'Orchestrator session outcomes', as_of: closeAt, reasons: {}}};
    const recap = text(renderToStaticMarkup(<EveningRecap plan={plan} />));
    expect(recap).toContain('After the close · 2026-10-08');
    expect(recap).toContain('4');
    expect(recap).toContain('+1.25 R');
    expect(recap).toContain('NIFTY · +1.50 R');
    expect(recap).toContain("MIA's idea results");
    expect(recap).toContain('as of');
    expect(plan.as_of).toBe(BRIEF_AT);
  });
});
