import {describe, expect, it} from 'vitest';
import {fetchSignal} from '../components/chart-v2/ChartV2.jsx';

// T-1105 (live 19 Oct 09:38): scroll-back passed a time limit (number) where fetch needs an AbortSignal, so every
// "load older candles" threw "Failed to convert value to 'AbortSignal'".
describe('chart fetch signal', () => {
  it('turns a time limit into an AbortSignal fetch accepts', () => {
    const signal = fetchSignal(25_000);
    expect(signal).toBeInstanceOf(AbortSignal);
    expect(signal.aborted).toBe(false);
  });
  it('passes an AbortSignal through and ignores anything else', () => {
    const controller = new AbortController();
    expect(fetchSignal(controller.signal)).toBe(controller.signal);
    expect(fetchSignal(undefined)).toBeUndefined();
    expect(fetchSignal('25000')).toBeUndefined();
  });
});
