import { PlaybackSnapshot, TimelineEvent } from '../../api/rounds.models';
import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { highlight, timeline, timelineEvent, timelinePlayer } from '../testing/timeline-fixtures';
import { PlayerTrackData, playerTrack } from './track-data';

const ACE = 101;

/** Ace's track over a 100-tick (50 s) Round. */
function track(
  snapshots: Partial<PlaybackSnapshot>[],
  events: Partial<TimelineEvent>[] = [],
  highlights = [highlight()],
): PlayerTrackData {
  const data = playerTrack(
    timeline({ events: events.map((e) => timelineEvent(e)), highlights }),
    roundPlayback({
      duration_ticks: 100,
      players: [
        playbackPlayer(ACE, [playbackSnapshot(), ...snapshots.map((s) => playbackSnapshot(s))]),
      ],
    }),
    ACE,
  );
  if (!data) throw new Error('no track');
  return data;
}

describe('playerTrack', () => {
  it('reads score, shots, lives and SP at each change and each 10-second step', () => {
    const { points, maxSec, hasCounters } = track([
      { tick: 30, score: 100, shots: 29, sp: 1 },
      { tick: 50, score: 80, shots: 29, lives: 14, sp: 5 },
    ]);
    expect(maxSec).toBe(50);
    expect(hasCounters).toBe(true);
    expect(points.map((p) => p.sec)).toEqual([0, 10, 15, 20, 25, 30, 40, 50]);
    expect(points.find((p) => p.sec === 10)).toMatchObject({
      score: 0,
      shots: 30,
      lives: 15,
      sp: 0,
    });
    expect(points.find((p) => p.sec === 20)).toMatchObject({
      score: 100,
      shots: 29,
      lives: 15,
      sp: 1,
    });
    expect(points.at(-1)).toMatchObject({ score: 80, lives: 14, sp: 5 });
  });

  it('counts the shots fired in each 10 seconds, a shot on the boundary in the later one', () => {
    const { points } = track([
      { tick: 4, tags: 1 },
      { tick: 19, tags: 1, misses: 2 },
      { tick: 20, tags: 2, misses: 2 },
      { tick: 90, tags: 2, misses: 3 },
    ]);
    const activity = (at: number) => points.find((p) => p.sec === at)?.activity;
    expect([0, 10, 20, 30, 40].map(activity)).toEqual([3, 1, 0, 0, 1]);
    expect(activity(50)).toBe(1); // The Round's last moment belongs to its last step.
  });

  it('shades 8 seconds down per hit or resupply, cut short by the next one', () => {
    const { downtimes } = track(
      [
        { tick: 10, downed_at: 10 },
        { tick: 20, downed_at: 20 },
        { tick: 60, downed_at: 60 },
        { tick: 95, downed_at: 95 },
      ],
      [{ tick: 60, event_type: 'resupply_ammo', actor_id: 202, target_id: ACE }],
    );
    expect(downtimes).toEqual([
      { start: 5, end: 10, cause: 'hit' },
      { start: 10, end: 18, cause: 'hit' },
      { start: 30, end: 38, cause: 'resupply' },
      { start: 47.5, end: 50, cause: 'hit' },
    ]);
  });

  it('has no downtime from the hit that put the player out', () => {
    const { downtimes, marks } = track(
      [{ tick: 40, downed_at: 40, lives: 0, eliminated: true }],
      [{ tick: 40, event_type: 'elimination', actor_id: 201, target_id: ACE }],
    );
    expect(downtimes).toEqual([]);
    expect(marks).toEqual([{ sec: 20, kind: 'out' }]);
  });

  it('marks missiles, Bases and Nukes from the player’s side, and nobody else’s', () => {
    const nuke = { event_type: 'special', target_id: null } as const;
    const { marks } = track(
      [],
      [
        { tick: 2, event_type: 'missiled', actor_id: ACE, target_id: 201 },
        { tick: 4, event_type: 'missiled', actor_id: 201, target_id: ACE },
        { tick: 6, event_type: 'missiled', actor_id: 201, target_id: 102 },
        { tick: 8, event_type: 'base_capture', actor_id: ACE, target_id: null },
        { ...nuke, tick: 10, actor_id: ACE, actor_name: 'Ace' },
        {
          ...nuke,
          tick: 12,
          actor_id: 201,
          actor_name: 'Bolt',
          metadata: { targets: [{ pid: ACE }] },
        },
        {
          ...nuke,
          tick: 14,
          actor_id: 201,
          actor_name: 'Bolt',
          metadata: { targets: [{ pid: 102 }] },
        },
        // A team heal names its targets too, but is not a detonation.
        {
          ...nuke,
          tick: 16,
          actor_id: 102,
          actor_name: 'Cleo',
          metadata: { targets: [{ pid: ACE }] },
        },
      ],
      [
        highlight({ kind: 'nuke_detonation', tick: 10, actor: 'Ace' }),
        highlight({ kind: 'nuke_detonation', tick: 12, actor: 'Bolt' }),
        highlight({ kind: 'nuke_detonation', tick: 14, actor: 'Bolt' }),
      ],
    );
    expect(marks).toEqual([
      { sec: 1, kind: 'missileGiven' },
      { sec: 2, kind: 'missiled' },
      { sec: 4, kind: 'base' },
      { sec: 5, kind: 'ownNuke' },
      { sec: 6, kind: 'nuked' },
    ]);
  });

  it('marks each hit the player lands on an enemy Medic', () => {
    const data = playerTrack(
      timeline({
        players: [timelinePlayer(), timelinePlayer({ id: 201, side: 'blue', role: 'medic' })],
        events: [
          timelineEvent({ tick: 10 }),
          timelineEvent({ tick: 20, target_id: 202 }),
          timelineEvent({ tick: 30, actor_id: 201, target_id: ACE }),
        ],
      }),
      roundPlayback({ players: [playbackPlayer(ACE, [playbackSnapshot()])] }),
      ACE,
    );
    expect(data?.marks).toEqual([{ sec: 5, kind: 'medicHit' }]);
  });

  it('says so when the log recorded no lives or shots', () => {
    const data = playerTrack(
      timeline(),
      roundPlayback({
        players: [playbackPlayer(ACE, [playbackSnapshot({ lives: null, shots: null })])],
      }),
      ACE,
    );
    expect(data?.hasCounters).toBe(false);
  });

  it('is null for a player who is not in the Playback', () => {
    expect(playerTrack(timeline(), roundPlayback(), 999)).toBeNull();
  });
});
