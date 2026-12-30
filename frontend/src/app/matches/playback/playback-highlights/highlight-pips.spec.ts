import { Highlight } from '../../../api/rounds.models';
import { highlight } from '../../testing/timeline-fixtures';
import { currentPips, highlightPips } from './highlight-pips';

const at = (tick: number | null, overrides: Partial<Highlight> = {}): Highlight =>
  highlight({ tick, ...overrides });

describe('highlightPips', () => {
  it('places each Highlight at its share of the Round', () => {
    const pips = highlightPips([at(0), at(450), at(1800)], 1800);
    expect(pips.map((p) => [p.tick, p.percent])).toEqual([
      [0, 0],
      [450, 25],
      [1800, 100],
    ]);
  });

  it('skips a Highlight with no tick and keeps one past the end on the timeline', () => {
    expect(highlightPips([at(null), at(2000)], 1800).map((p) => p.percent)).toEqual([100]);
  });

  it('stacks pips that would cover each other, and returns to the bottom row after', () => {
    const pips = highlightPips([at(224), at(224), at(230), at(400)], 1800);
    expect(pips.map((p) => p.lane)).toEqual([0, 1, 2, 0]);
  });

  it('orders the pips by time', () => {
    expect(highlightPips([at(400), at(20)], 1800).map((p) => p.tick)).toEqual([20, 400]);
  });

  it('puts everything at the start of a Round with no length', () => {
    expect(highlightPips([at(0)], 0).map((p) => p.percent)).toEqual([0]);
  });
});

describe('currentPips', () => {
  const ticksAt = (highlights: Highlight[], cursor: number): number[] =>
    currentPips(highlightPips(highlights, 1800), cursor).map((p) => p.tick);

  it('is current from its tick for 10 seconds', () => {
    const one = [at(240)];
    expect(ticksAt(one, 239.8)).toEqual([]);
    expect(ticksAt(one, 240)).toEqual([240]);
    expect(ticksAt(one, 259.8)).toEqual([240]);
    expect(ticksAt(one, 260)).toEqual([]);
  });

  it('keeps a scoring burst current for its whole 30 seconds', () => {
    const burst = [at(240, { kind: 'scoring_burst' })];
    expect(ticksAt(burst, 299.8)).toEqual([240]);
    expect(ticksAt(burst, 300)).toEqual([]);
  });

  it('can have several current at once', () => {
    expect(ticksAt([at(240), at(250)], 255)).toEqual([240, 250]);
  });
});
