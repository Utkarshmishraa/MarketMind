// Owner 12 Nov 2026: the Desk case flickered to "Reading this idea's case…" on every Desk view version.
// A new view version of the SAME idea keeps the last case as placeholder; another idea never shows the old one.
import {describe, expect, it} from 'vitest';
import {keepSameIdea} from '@/components/desk/case/IdeaCase';
import {IDEA_KEY} from '@/components/desk/case/case-model';

describe('desk case keeps the last answer while a new view version reads', () => {
  const prev = {idea: {idea_id: 'a'}};
  it('same idea, new view version: the last case stays', () => {
    expect(keepSameIdea('ev1')(prev, {queryKey: [...IDEA_KEY('ev1'), 'v1']})).toBe(prev);
  });
  it('another idea: no stale case', () => {
    expect(keepSameIdea('ev2')(prev, {queryKey: [...IDEA_KEY('ev1'), 'v1']})).toBeUndefined();
  });
  it('nothing read yet: nothing kept', () => {
    expect(keepSameIdea('ev1')(undefined, undefined)).toBeUndefined();
  });
});
