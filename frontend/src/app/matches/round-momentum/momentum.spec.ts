import { RoundPlayback } from '../../api/rounds.models';
import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { highlight, timeline, timelineEvent } from '../testing/timeline-fixtures';
import { momentum, momentumMarks, sideScores } from './momentum';

/** A 5-minute Round with each player's `[tick, score]` steps. Ace 101 is red, Bolt 201 blue. */
function scored(scores: Record<number, [number, number][]>): RoundPlayback {
  return roundPlayback({
    duration_ticks: 600,
    players: Object.entries(scores).map(([id, steps]) =>
      playbackPlayer(Number(id), [
        playbackSnapshot(),
        ...steps.map(([tick, score]) => playbackSnapshot({ tick, score })),
      ]),
    ),
  });
}

const at = (points: { sec: number; lead: number }[], sec: number): number | undefined =>
  points.find((p) => p.sec === sec)?.lead;

describe('momentum', () => {
  it('is above 0 around a red score, fading to 0 a minute either side', () => {
    const line = momentum(timeline(), scored({ 101: [[240, 1000]] })); // 2:00
    expect(at(line, 120)).toBe(1000);
    expect(at(line, 90)).toBe(500);
    expect(at(line, 150)).toBe(500);
    expect(at(line, 60)).toBe(0);
    expect(at(line, 180)).toBe(0);
    expect(line[0].sec).toBe(0);
    expect(line.at(-1)?.sec).toBe(300);
  });

  it('is below 0 around a blue score, and points lost count against their Side', () => {
    const line = momentum(timeline(), scored({ 201: [[240, 100]], 101: [[240, -20]] }));
    expect(at(line, 120)).toBe(-120);
  });

  it('leaves out Bases awarded for the wipe', () => {
    const events = [
      timelineEvent({
        tick: 240,
        event_type: 'base_capture',
        target_id: null,
        points: 1001,
        metadata: { awarded: true },
      }),
      timelineEvent({ tick: 480, event_type: 'base_capture', target_id: null, points: 1001 }),
    ];
    const line = momentum(
      timeline({ events }),
      scored({
        101: [
          [240, 1001],
          [480, 2002],
        ],
      }),
    );
    expect(at(line, 120)).toBe(0);
    expect(at(line, 240)).toBe(1001);
  });
});

describe('sideScores', () => {
  it('adds up each Side’s players, one point per moment', () => {
    const points = sideScores(
      timeline(),
      scored({
        101: [
          [10, 100],
          [20, 200],
        ],
        102: [[20, 50]],
        201: [[10, -20]],
      }),
    );
    expect(points).toEqual([
      { sec: 0, red: 0, blue: 0 },
      { sec: 5, red: 100, blue: -20 },
      { sec: 10, red: 250, blue: -20 },
    ]);
  });
});

describe('momentumMarks', () => {
  it('gives a Nuke to the Side that fired it and an Elimination to the one that lost', () => {
    const marks = momentumMarks(
      timeline({
        events: [
          timelineEvent({ tick: 300, event_type: 'elimination' }),
          timelineEvent({ tick: 310 }),
        ],
        highlights: [
          highlight({ kind: 'nuke_detonation', tick: 400, team: 'red', actor: 'Ace' }),
          highlight({ kind: 'nuke_cancelled', tick: 410, team: 'red', actor: 'Ace' }),
        ],
      }),
    );
    expect(marks).toEqual([
      { sec: 150, kind: 'elimination', side: 'blue', name: 'Bolt' },
      { sec: 200, kind: 'nuke', side: 'red', name: 'Ace' },
    ]);
  });
});
