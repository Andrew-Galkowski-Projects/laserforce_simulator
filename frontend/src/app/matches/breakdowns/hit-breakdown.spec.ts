import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { TIMELINE_PLAYERS, timeline, timelineEvent } from '../testing/timeline-fixtures';
import { HitGroup, HitRow, hitBreakdown } from './hit-breakdown';

/** Ace (101, red) is the player under test; Cleo (102) red, Bolt (201) and Dax (202) blue. */
const ACE = 101;

/** `actor` hits `target` at `tick`. */
const hit = (
  tick: number,
  actor: number,
  target: number,
  event_type: 'tag' | 'missiled' | 'team_hit' = 'tag',
) => timelineEvent({ tick, event_type, actor_id: actor, target_id: target });

/** A Playback where each listed player goes down at each listed tick. */
function downs(ticks: Record<number, number[]>) {
  return roundPlayback({
    players: TIMELINE_PLAYERS.map((p) =>
      playbackPlayer(p.id, [
        playbackSnapshot(),
        ...(ticks[p.id] ?? []).map((tick) => playbackSnapshot({ tick, downed_at: tick })),
      ]),
    ),
  });
}

const row = (group: HitGroup, name: string): HitRow => {
  const found = group.rows.find((r) => r.name === name);
  if (!found) throw new Error(`no row for ${name}`);
  return found;
};

describe('hitBreakdown', () => {
  it('counts Tags and missiles both ways, per opponent and teammate', () => {
    const events = [
      hit(10, ACE, 201),
      hit(50, ACE, 201),
      hit(90, ACE, 202),
      hit(130, 201, ACE),
      hit(170, ACE, 202, 'missiled'),
      hit(210, 201, ACE, 'missiled'),
      hit(250, ACE, 102, 'missiled'),
      hit(290, 102, ACE, 'team_hit'),
      hit(330, 201, 102), // Nothing to do with Ace.
      timelineEvent({ tick: 340, event_type: 'miss', actor_id: ACE, target_id: 201 }),
    ];
    const { opponents, teammates } = hitBreakdown(timeline({ events }), downs({}), ACE);

    expect(row(opponents, 'Bolt')).toMatchObject({
      hit: { hits: 2 },
      hitBy: { hits: 1 },
      missiles: { hits: 0 },
      missiledBy: { hits: 1 },
    });
    expect(row(opponents, 'Dax')).toMatchObject({ hit: { hits: 1 }, missiles: { hits: 1 } });
    expect(row(teammates, 'Cleo')).toMatchObject({
      hit: { hits: 0 },
      hitBy: { hits: 1 },
      missiles: { hits: 1 },
    });
    expect(opponents.total.hit.hits).toBe(3);
    expect(opponents.total.hitBy.hits).toBe(1);
    expect(teammates.total.missiles.hits).toBe(1);
  });

  it('lists every other player in role order, hits or not', () => {
    const { opponents, teammates } = hitBreakdown(timeline({ events: [] }), downs({}), ACE);
    expect(opponents.rows.map((r) => r.name)).toEqual(['Bolt', 'Dax']);
    expect(teammates.rows.map((r) => r.name)).toEqual(['Cleo']);
    expect(opponents.total.hit).toEqual({ hits: 0, resets: 0 });
  });

  it('marks a hit on a player who is still down as a reset, up to the respawn', () => {
    const events = [
      hit(100, ACE, 201), // Puts Bolt down.
      hit(115, ACE, 201), // 15 ticks later: still down.
      hit(131, ACE, 201), // 16 ticks after the reset: back in play.
    ];
    const playback = downs({ 201: [100, 115, 131] });
    const { opponents } = hitBreakdown(timeline({ events }), playback, ACE);
    expect(row(opponents, 'Bolt').hit).toEqual({ hits: 3, resets: 1 });
  });

  /** Hits at tick 100, one after the other, with the lives each left Bolt on (15 before). */
  const together = (...shots: [actor: number, lives: number][]) =>
    timeline({
      events: shots.map(([actor, lives]) => ({
        ...hit(100, actor, 201),
        metadata: { target_lives: lives },
      })),
    });
  const downAt100 = roundPlayback({
    players: TIMELINE_PLAYERS.map((p) =>
      playbackPlayer(p.id, [
        playbackSnapshot({ lives: 15 }),
        ...(p.id === 201 ? [playbackSnapshot({ tick: 100, lives: 14, downed_at: 100 })] : []),
      ]),
    ),
  });

  it('counts a hit as a reset when an earlier one in the same tick put the player down', () => {
    const events = together([102, 14], [ACE, 14]);
    expect(row(hitBreakdown(events, downAt100, ACE).opponents, 'Bolt').hit.resets).toBe(1);
    expect(row(hitBreakdown(events, downAt100, 102).opponents, 'Bolt').hit.resets).toBe(0);
  });

  it('does not count the hit that breaks the last shield as a reset', () => {
    const events = together([102, 15], [ACE, 14]);
    const { opponents } = hitBreakdown(events, downAt100, ACE);
    expect(row(opponents, 'Bolt').hit).toEqual({ hits: 1, resets: 0 });
  });
});
