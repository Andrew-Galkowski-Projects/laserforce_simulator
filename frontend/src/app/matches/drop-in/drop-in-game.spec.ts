import { LIVE_MAP_PLAYERS, liveFrame, liveRow, roundLive } from '../testing/live-fixtures';
import { DropInGame, GameHooks, Hands, PlayerCard } from './drop-in-game';
import { DEFAULT_SETTINGS } from './drop-in-settings';
import { LiveAction, LiveFrame } from './live-protocol';

const IDLE: Hands = {
  x: 0,
  y: 0,
  shoot: false,
  sprint: false,
  sneak: false,
  lock: false,
  aim: null,
};
const CARDS = new Map<number, PlayerCard>(
  LIVE_MAP_PLAYERS.map((p) => [
    p.id,
    {
      id: p.id,
      name: p.name,
      side: p.team,
      role: p.role,
      maxLives: p.max_lives,
      maxShots: p.max_shots,
      specialCost: p.special_cost,
    },
  ]),
);

function start(frame = liveFrame(), playerId = 101) {
  const sent: LiveAction[] = [];
  const heard: string[] = [];
  const hooks: GameHooks = {
    send: (action) => sent.push(action),
    sound: (kind) => heard.push(kind),
  };
  const game = new DropInGame(
    roundLive(),
    CARDS,
    frame,
    playerId,
    () => DEFAULT_SETTINGS,
    hooks,
    () => 0.5,
  );
  /** Plays `seconds` in 60ths. The simulator's answer never comes unless `answer` is given. */
  const play = (seconds: number, hands: Partial<Hands> = {}, answer?: () => LiveFrame): void => {
    for (let i = 0; i < Math.round(seconds * 60); i++) {
      const before = sent.length;
      game.step(1 / 60, { ...IDLE, ...hands });
      if (answer && sent.length > before) game.receive(answer());
    }
  };
  // The first tick goes at once, with nothing done in it, so the others move from the start.
  game.step(0, IDLE);
  game.receive(frame);
  sent.length = 0;
  const says = (): string[] => game.notes.map((n) => n.text);
  return { game, sent, heard, play, says };
}
const other = (game: DropInGame, id: number) => game.others.find((f) => f.row.id === id)!;

describe('DropInGame', () => {
  it('starts where the player stands and throws for one who is not there', () => {
    const { game } = start();
    expect([game.me.x, game.me.y, game.time]).toEqual([10.5, 10.5, 50]);
    expect(game.others).toHaveLength(3);
    expect(() => start(liveFrame(), 999)).toThrow('not in this Round');
  });

  it('sends the squares walked and waits when the answer is late', () => {
    const { game, sent, play } = start();
    play(2, { x: 1, aim: { x: 40, y: 10.5 } });
    // 9 ft/s until the next tick is due, then it stands still.
    expect(sent).toHaveLength(1);
    expect(game.time).toBeLessThan(51.01);
    game.receive(liveFrame({ tick: 101 }));
    play(0.6, { x: 1 });
    const walked = sent.flatMap((a) => a.path);
    expect(walked.slice(0, 3)).toEqual([
      [10, 11],
      [10, 12],
      [10, 13],
    ]);
  });

  it('sprints faster and sneaks slower and silently', () => {
    const far = (hands: Partial<Hands>): number => {
      const { game, play } = start();
      play(0.4, { x: 1, ...hands });
      return game.me.x - 10.5;
    };
    expect(far({ sprint: true })).toBeGreaterThan(far({}));
    expect(far({ sneak: true })).toBeLessThan(far({}));
    const { heard, play } = start();
    play(2, { x: 1, sneak: true }, () => liveFrame());
    expect(heard).not.toContain('steps');
  });

  it('sees the cone ahead and a little all round, never through a wall', () => {
    const { game, play } = start();
    play(0.02, { aim: { x: 40, y: 10.5 } });
    expect(game.sees(other(game, 201))).toBe(true);
    expect(game.sees(other(game, 102))).toBe(false);
    expect(game.sees({ x: 8.5, y: 10.5 })).toBe(true);
    expect(game.sees(other(game, 202))).toBe(false);
  });

  it('hits the first player in line and sends the Shot with the next tick', () => {
    const { game, sent, play } = start();
    play(0.3, { shoot: true, aim: { x: 20.5, y: 10.5 } });
    expect(game.fired).toBe(1);
    expect(game.shots).toBe(19);
    play(0.3, { aim: { x: 20.5, y: 0 } });
    expect(sent.at(-1)).toBeDefined();
    play(1, {}, () => liveFrame());
    expect(sent.flatMap((a) => a.shots)).toEqual(['t201']);
  });

  it('counts a Shot into a wall as a miss, and none while the pack is off', () => {
    const missed = start();
    missed.play(0.6, { shoot: true, aim: { x: 10.5, y: 0 } });
    expect(missed.sent[0].shots[0]).toBeNull();
    const down = start(liveFrame({ players: [liveRow(101, { reset: 16 })] }));
    down.play(0.4, { shoot: true });
    expect(down.game.fired).toBe(0);
    expect(down.game.safe).toBe(true);
  });

  it('never lets an Ammo run dry, and stops anyone else at 0', () => {
    const players = [liveRow(101, { shots: 0 }), liveRow(202, { shots: 0 })];
    const ammo = start(liveFrame({ players }), 202);
    ammo.play(0.2, { shoot: true });
    expect(ammo.game.fired).toBe(1);
    const commander = start(liveFrame({ players }));
    commander.play(0.2, { shoot: true });
    expect(commander.game.fired).toBe(0);
    expect(commander.says()).toEqual(['No shots']);
  });

  it('resupplies the teammate a Medic shoots at', () => {
    const { game, play, sent } = start(liveFrame(), 102);
    play(0.3, { shoot: true, aim: { x: 10.5, y: 10.5 } });
    play(1, {}, () => liveFrame());
    expect(sent.some((a) => a.resupply === 't101')).toBe(true);
    expect(sent.flatMap((a) => a.shots)).toEqual([]);
    expect(game.me.card.role).toBe('medic');
  });

  it('captures a Base in reach on the third Shot', () => {
    const { play, sent, says } = start(liveFrame({ base: 0 }));
    const aim = { x: 10.5, y: 10.5 };
    const near = liveFrame({ base: 0, players: [liveRow(101, { cell: [10, 25] })] });
    const close = start(near);
    close.play(1.7, { shoot: true, aim: { x: 31, y: 10.5 } }, () => near);
    expect(close.sent.some((a) => a.base)).toBe(true);
    play(0.1, { aim });
    expect(sent.some((a) => a.base)).toBe(false);
    expect(says()).toEqual([]);
  });

  it('locks a missile on the enemy at the cursor', () => {
    const { sent, play } = start();
    play(0.6, { lock: true, aim: { x: 20.5, y: 10.5 } });
    expect(sent[0].lock).toBe('t201');
  });

  it('calls for a resupply only when one can help', () => {
    const { game, says, play, sent } = start();
    game.callResupply();
    expect(says()).toEqual(['Resupply!']);
    play(0.6);
    expect(sent[0].call).toBe(true);
    expect(game.status).toBe('Resupply is on the way');
    const full = start(liveFrame({ players: [liveRow(101, { lives: 30 }), liveRow(102)] }));
    full.game.callResupply();
    expect(full.says()).toEqual(['Already full']);
    const alone = start(liveFrame({ players: [liveRow(101)] }));
    alone.game.callResupply();
    expect(alone.says()).toEqual(['No Medic or Ammo left']);
  });

  it('uses a special once it is paid for', () => {
    const { game, sent, play } = start();
    game.useSpecial();
    play(0.6);
    expect(sent[0].special).toBe(true);
    const poor = start(liveFrame({ players: [liveRow(101, { sp: 4 })] }));
    poor.game.useSpecial();
    expect(poor.says()).toEqual(['Special needs 20, you have 4']);
  });

  it('points an arrow at a Shot it cannot see, and none at one it can', () => {
    const { game, play } = start();
    const shot = (actor: number) => ({
      type: 'miss',
      tick: 101,
      actor,
      target: 101,
      points: 0,
    });
    play(0.6, { aim: { x: 40, y: 10.5 } });
    game.receive(liveFrame({ tick: 101, events: [shot(202)] }));
    play(0.3, { aim: { x: 40, y: 10.5 } });
    expect(game.heard.map((h) => h.kind)).toEqual(['shot']);
    const seen = start();
    seen.play(0.6, { aim: { x: 40, y: 10.5 } });
    seen.game.receive(liveFrame({ tick: 101, events: [shot(201)] }));
    seen.play(0.3, { aim: { x: 40, y: 10.5 } });
    expect(seen.game.heard).toEqual([]);
  });

  it('warns of a lock on the person and an enemy nuke', () => {
    const lock = start(liveFrame({ players: [liveRow(101), liveRow(201, { locking: 't101' })] }));
    expect(lock.game.warning).toContain('Missile lock on you');
    const nuke = start(liveFrame({ players: [liveRow(101), liveRow(201, { nuke: 110 })] }));
    expect(nuke.game.warning).toContain('Enemy nuke in 5s');
  });

  it('marks a ping on what is there', () => {
    const { game, play } = start();
    play(0.02, { aim: { x: 40, y: 10.5 } });
    game.ping({ x: 20.5, y: 10.5 });
    game.ping({ x: 5, y: 30 });
    expect(game.pings.map((p) => p.label)).toEqual(['Enemy Heavy', 'Look here']);
  });

  it('ends when the player is out of lives', () => {
    const { game, play } = start();
    play(0.6);
    game.receive(liveFrame({ tick: 101, players: [liveRow(101, { lives: 0 })] }));
    expect(game.over).toBe(true);
  });
});
