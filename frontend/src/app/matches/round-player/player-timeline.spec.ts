import { highlight, timeline, timelineEvent, timelinePlayer } from '../testing/timeline-fixtures';
import { medicHitsBy, otherPlayer, playerTimeline } from './player-timeline';

const ACE = 101;
const BOLT = 201;
const CLEO = 102;
const DAX = 202;

/** Ace's nuke detonates on Bolt only. */
const nuke = timelineEvent({
  tick: 300,
  event_type: 'special',
  points: 500,
  description: 'Ace nuke detonates',
  target_id: null,
  target_name: null,
  target_side: null,
  metadata: { targets: [{ pid: BOLT, name: 'Bolt', lives_delta: -3 }] },
});

describe('playerTimeline', () => {
  const byDax = timelineEvent({ actor_id: DAX, actor_name: 'Dax', actor_side: 'blue' });

  it('keeps the events the player acted in or was the target of, in log order', () => {
    const acted = timelineEvent({ tick: 10 });
    const targeted = timelineEvent({ ...byDax, tick: 20, target_id: ACE, target_name: 'Ace' });
    const other = timelineEvent({ ...byDax, tick: 15, target_id: CLEO, target_name: 'Cleo' });
    const t = timeline({ events: [acted, other, targeted] });
    expect(playerTimeline(t, ACE).events).toEqual([acted, targeted]);
  });

  it('keeps a special that names the player only among its targets', () => {
    const t = timeline({ events: [nuke] });
    expect(playerTimeline(t, BOLT).events).toEqual([nuke]);
    expect(playerTimeline(t, DAX).events).toEqual([]);
  });

  it('keeps only the player, and the detonation Highlights of the events kept', () => {
    const detonation = highlight({ kind: 'nuke_detonation', tick: 300, actor: 'Ace' });
    const t = timeline({ events: [nuke], highlights: [detonation, highlight()] });
    expect(playerTimeline(t, BOLT).highlights).toEqual([detonation]);
    expect(playerTimeline(t, BOLT).players.map((p) => p.name)).toEqual(['Bolt']);
    expect(playerTimeline(t, DAX).highlights).toEqual([]);
  });
});

describe('medicHitsBy', () => {
  it("is the player's Tags on an enemy Medic, and nothing else", () => {
    const hit = timelineEvent({ tick: 10 });
    const t = timeline({
      players: [
        timelinePlayer(),
        timelinePlayer({ id: CLEO, name: 'Cleo', role: 'medic' }),
        timelinePlayer({ id: BOLT, name: 'Bolt', side: 'blue', role: 'medic' }),
        timelinePlayer({ id: DAX, name: 'Dax', side: 'blue', role: 'heavy' }),
      ],
      events: [
        hit,
        timelineEvent({ tick: 20, target_id: DAX }),
        timelineEvent({ tick: 30, actor_id: CLEO }),
        timelineEvent({ tick: 40, target_id: CLEO, target_side: 'red' }),
        timelineEvent({ tick: 50, event_type: 'miss' }),
      ],
    });
    expect(medicHitsBy(t, ACE)).toEqual([hit]);
  });
});

describe('otherPlayer', () => {
  it('is the target of an event the player acted in, and the actor otherwise', () => {
    const tag = timelineEvent();
    expect(otherPlayer(tag, ACE)).toEqual({ id: BOLT, name: 'Bolt', side: 'blue' });
    expect(otherPlayer(tag, BOLT)).toEqual({ id: ACE, name: 'Ace', side: 'red' });
    expect(otherPlayer(nuke, BOLT)).toEqual({ id: ACE, name: 'Ace', side: 'red' });
  });

  it('is null when the player acted alone or on themselves', () => {
    expect(otherPlayer(nuke, ACE)).toBeNull();
    expect(
      otherPlayer(timelineEvent({ target_id: ACE, target_name: 'Ace', target_side: 'red' }), ACE),
    ).toBeNull();
  });
});
