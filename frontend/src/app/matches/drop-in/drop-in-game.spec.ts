import { LIVE_MAP_PLAYERS, liveFrame, liveRow, roundLive } from '../testing/live-fixtures';
import { DropInGame, GameHooks, Hands, PlayerCard } from './drop-in-game';
import { DEFAULT_SETTINGS } from './drop-in-settings';
import { LiveAction, LiveEvent, LiveFrame, LivePlayerRow } from './live-protocol';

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
      maxMissiles: p.max_missiles,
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
    expect(nuke.game.warning).toBe('Enemy nuke incoming, tag their Commander');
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

  describe('what a Shot shows at once', () => {
    const aim = { x: 20.5, y: 10.5 };
    const bolt = (row: Partial<LivePlayerRow>) =>
      liveFrame({ players: [liveRow(101), liveRow(201, { cell: [10, 20], ...row })] });
    const tag = (target = 201): LiveEvent => ({
      type: 'tag',
      tick: 100,
      actor: 101,
      target,
      points: 100,
    });

    it('marks a down at the click, before the simulator answers', () => {
      const { game, heard, says, play } = start();
      play(0.05, { shoot: true, aim });
      expect(heard).toEqual(['aim', 'shot', 'tag']);
      expect(says()).toEqual(['Down +100']);
      expect(game.mark?.kind).toBe('tag');
      expect(other(game, 201).flash?.kind).toBe('tag');
      expect(game.canTag(other(game, 201))).toBe(false);
    });

    it('says it once: the answer adds no second word', () => {
      const { game, says, play } = start();
      play(0.5, { shoot: true, aim });
      play(0.05, { aim });
      game.receive({ ...bolt({ reset: 16 }), tick: 101, events: [tag()] });
      play(0.05, { aim });
      expect(says()).toEqual(['Down +100']);
      expect(game.downs).toBe(1);
    });

    it('counts shields down hit by hit', () => {
      const { game, heard, says, play } = start(bolt({ shields: 3 }));
      play(0.05, { shoot: true, aim });
      expect(says()).toEqual(['Shields hit, 1 left']);
      expect(heard).toContain('shield');
      expect(game.shieldsOf(other(game, 201))).toBe(1);
    });

    it('says when the last life goes', () => {
      const { says, play } = start(bolt({ lives: 1 }));
      play(0.05, { shoot: true, aim });
      expect(says()).toEqual(['Eliminated +100']);
    });

    it('takes the word back when the simulator says no tag landed', () => {
      const { game, says, play } = start();
      play(0.52, { shoot: true, aim });
      game.receive({ ...bolt({ reset: 16 }), tick: 101 });
      expect(says()).toEqual(['Someone else got them first']);
      const both = start();
      both.play(0.52, { shoot: true, aim });
      const me = liveRow(101, { reset: 16 });
      both.game.receive(liveFrame({ tick: 101, players: [me, liveRow(201)] }));
      expect(both.says()).toEqual(['They tagged you first']);
    });

    it('tells why a Shot at a downed player does nothing, and spends it on nobody', () => {
      const safe = start(bolt({ reset: 12 }));
      safe.play(0.55, { shoot: true, aim });
      expect(safe.says()).toEqual(['Still down']);
      expect(safe.heard).toContain('blocked');
      expect(safe.sent[0].shots[0]).toBeNull();
      const barred = start(bolt({ reset: 4, barred: 'last' }));
      barred.play(0.05, { shoot: true, aim });
      expect(barred.says()).toEqual(['You tagged them last']);
    });

    it('says so when the person followed them, down or just up again', () => {
      for (const reset of [12, 4, 0]) {
        const { game, says, play, sent } = start(bolt({ reset, barred: 'chased' }));
        play(0.55, { shoot: true, aim });
        expect(game.canTag(game.standing.find((f) => f.row.id === 201)!)).toBe(false);
        expect(says()).toEqual(['You followed them']);
        expect(sent[0].shots[0]).toBeNull();
      }
    });

    it('may tag the last one again as soon as it hit someone else', () => {
      const { game } = start(bolt({ reset: 4, barred: 'last' }));
      const last = game.standing.find((f) => f.row.id === 201)!;
      expect(game.canTag(last)).toBe(false);
      game['claims'].push({ target: game.me, down: true, sent: null });
      expect(game.canTag(last)).toBe(true);
    });

    it('blames a Tag that did not land on the chase', () => {
      const { game, says, play } = start();
      play(0.52, { shoot: true, aim });
      game.receive(
        liveFrame({ tick: 101, players: [liveRow(101), liveRow(201, { barred: 'chased' })] }),
      );
      expect(says()).toEqual(['You followed them']);
    });

    it('tags a downed player again once the rules allow it', () => {
      const { says, play } = start(bolt({ reset: 4 }));
      play(0.05, { shoot: true, aim });
      expect(says()).toEqual(['Down +100']);
    });

    it('passes a downed enemy and tags the one behind', () => {
      const players = [
        liveRow(101),
        liveRow(201, { cell: [10, 20], reset: 14 }),
        liveRow(202, { cell: [10, 26] }),
      ];
      const { sent, play } = start(liveFrame({ players }));
      play(0.55, { shoot: true, aim });
      expect(sent[0].shots[0]).toBe('t202');
    });

    it('forgives a near miss, more so far away, and a cursor that just left them', () => {
      const near = start();
      near.play(0.05, { shoot: true, aim: { x: 20.5, y: 11.6 } });
      expect(near.says()).toEqual(['Down +100']);
      const wide = start();
      wide.play(0.05, { shoot: true, aim: { x: 20.5, y: 13.5 } });
      expect(wide.says()).toEqual([]);
      const late = start();
      late.play(0.1, { aim });
      late.play(0.02, { shoot: true, aim: { x: 20.5, y: 12.6 } });
      expect(late.says()).toEqual(['Down +100']);
    });

    it('keeps a click made while the last Shot reloads', () => {
      const { game, play } = start();
      const away = { aim: { x: 10.5, y: 0 } };
      play(0.02, { shoot: true, ...away });
      play(0.2, away);
      play(0.02, { shoot: true, ...away });
      expect(game.fired).toBe(1);
      play(0.4, away, () => liveFrame());
      expect(game.fired).toBe(2);
    });

    it('beeps while the aim is on someone it can tag, and not on a downed one', () => {
      const { heard, play } = start();
      play(0.45, { aim });
      expect(heard).toEqual(['aim']);
      const down = start(bolt({ reset: 12 }));
      down.play(0.45, { aim });
      expect(down.heard).toEqual([]);
      expect(down.game.aimed?.row.id).toBe(201);
    });
  });

  it('names who put the person down, and says when they are up', () => {
    const { game, heard, play } = start();
    play(0.52);
    const event = { type: 'tag', tick: 100, actor: 201, target: 101, points: 100 };
    game.receive(
      liveFrame({
        tick: 101,
        players: [liveRow(101, { reset: 1 }), liveRow(201)],
        events: [event],
      }),
    );
    play(0.02);
    expect(game.downedBy).toBe('Tagged by Bolt');
    expect(heard).toEqual(expect.arrayContaining(['hurt', 'down']));
    expect(game.downShare(game.me)).toBeGreaterThan(0.9);
    play(0.47);
    expect(heard).not.toContain('up');
    play(0.1, {}, () => liveFrame());
    expect(heard).toContain('up');
    expect(game.downedBy).toBeNull();
    expect(game.me.flash?.kind).toBe('up');
  });

  it('sounds a nuke from its fuse to its blast', () => {
    const { game, heard, play } = start();
    const [me, cleo] = [liveRow(101, { lives: 10 }), liveRow(102, { cell: [10, 2] })];
    play(0.52);
    game.receive(liveFrame({ tick: 101, players: [me, cleo, liveRow(201, { nuke: 103 })] }));
    expect(heard).toContain('fuse');
    play(0.52);
    expect(game.fuse).toBeGreaterThan(0.4);
    game.receive(liveFrame({ tick: 102, players: [me, cleo, liveRow(201, { nuke: 103 })] }));
    play(0.52);
    const blast = { type: 'special', tick: 103, actor: 201, target: null, points: 500 };
    const players = [liveRow(101, { lives: 7, reset: 16 }), cleo, liveRow(201)];
    game.receive(liveFrame({ tick: 103, players, events: [blast] }));
    play(0.02);
    expect(heard).toContain('nuke');
    expect(game.blast).toMatchObject({ side: 'blue', lost: 3 });
    expect(game.fuse).toBeNull();
    expect(game.downedBy).toBe("Bolt's nuke");
  });

  it('says who resupplied the person: a Resupply puts a pack down too', () => {
    const { game, play } = start();
    play(0.52);
    const event = { type: 'resupply_lives', tick: 100, actor: 102, target: 101, points: 0 };
    const players = [liveRow(101, { reset: 16 }), liveRow(102, { cell: [10, 2] })];
    game.receive(liveFrame({ tick: 101, players, events: [{ ...event, amount: 4 }] }));
    play(0.02);
    expect(game.downedBy).toBe('Resupplied by Cleo');
  });

  it('ends the fuse when a nuke is cancelled', () => {
    const { game, heard, play, says } = start();
    play(0.52);
    const event = { type: 'nuke_cancelled', tick: 101, actor: 201, target: null, points: 0 };
    game.receive(liveFrame({ tick: 101, events: [event] }));
    play(0.02);
    expect(heard).toContain('cancel');
    expect(says()).toEqual(['Enemy nuke cancelled']);
    expect(game.blast).toBeNull();
  });
});

describe('DropInGame shared with other people (LIVE-08)', () => {
  function shared(frame = liveFrame()) {
    const sent: { action: LiveAction; number: number }[] = [];
    const spots: number[][] = [];
    const heard: string[] = [];
    const game = new DropInGame(roundLive(), CARDS, frame, 101, () => DEFAULT_SETTINGS, {
      send: (action, number) => sent.push({ action, number }),
      at: (...spot) => spots.push(spot),
      sound: (kind) => heard.push(kind),
    });
    const play = (seconds: number, hands: Partial<Hands> = {}): void => {
      for (let i = 0; i < Math.round(seconds * 60); i++) game.step(1 / 60, { ...IDLE, ...hands });
    };
    return { game, sent, spots, heard, play };
  }
  /** Bolt (201) is out of sight. */
  const without = (overrides: Partial<LiveFrame> = {}): LiveFrame =>
    liveFrame({
      players: liveFrame().players.map((p) => (p.id === 201 ? { ...p, cell: null } : p)),
      ...overrides,
    });

  it('plays on without an answer and says where the person is ten times a second', () => {
    const { game, sent, spots, play } = shared();
    play(2, { x: 1, aim: { x: 40, y: 10.5 } });
    expect(game.time).toBeCloseTo(52);
    expect(spots.length).toBeGreaterThan(15);
    expect(sent.flatMap((s) => s.action.path).length).toBeGreaterThan(15);
    expect(sent.map((s) => s.number)).toEqual(sent.map((_, i) => i + 1));
  });

  it('sends nothing but the spot while the person does nothing', () => {
    const { sent, spots, play } = shared();
    play(1);
    expect([sent.length, spots.length > 5]).toEqual([0, true]);
  });

  it('waits for the answer to the message a tag went in', () => {
    const { game, sent, play } = shared();
    play(0.2, { shoot: true, aim: { x: 20.5, y: 10.5 } });
    const { number } = sent.find((s) => s.action.shots.length)!;
    const bolt = other(game, 201);
    game.receive(liveFrame({ tick: 101 }), number - 1);
    expect(game.shieldsOf(bolt) < bolt.row.shields || game.isDown(bolt)).toBe(true);
    expect(game.notes.map((n) => n.text)).not.toContain('Someone else got them first');
    game.receive(liveFrame({ tick: 102 }), number);
    expect(game.notes.map((n) => n.text)).toContain('Someone else got them first');
  });

  it('neither draws nor tags someone the server keeps hidden, until they come into sight', () => {
    const { game, sent, play } = shared(without());
    const bolt = other(game, 201);
    play(0.3, { shoot: true, aim: { x: 20.5, y: 10.5 } });
    expect(game.sees(bolt)).toBe(false);
    expect(sent.flatMap((s) => s.action.shots)).toEqual([null]);
    game.receive(liveFrame({ tick: 101 }), 9);
    expect([bolt.hidden, bolt.x, game.sees(bolt)]).toEqual([false, 20.5, true]);
    game.receive(without({ tick: 102 }), 9);
    expect(game.sees(bolt)).toBe(false);
  });

  it('points at what the server says was heard', () => {
    const { game, heard } = shared(without());
    game.receive(without({ tick: 101, heard: [{ type: 'steps', cell: [10, 20] }] }), 0);
    expect(game.heard).toMatchObject([{ kind: 'steps', x: 20.5, y: 10.5 }]);
    expect(heard).toContain('steps');
  });

  it('draws another person at the spots they send', () => {
    const { game, play } = shared();
    const bolt = other(game, 201);
    game.place([[201, 22, 12, 1]]);
    play(0.5);
    expect(bolt.x).toBeCloseTo(22, 1);
    expect(bolt.y).toBeCloseTo(12, 1);
  });

  it("takes the server's word for the clock and for a spot far off", () => {
    const { game, play } = shared();
    play(1, { x: 1 });
    const near = game.me.x;
    game.receive(liveFrame({ tick: 102 }), 9);
    expect(game.me.x).toBe(near);
    game.me.x = 28;
    game.receive(liveFrame({ tick: 140 }), 9);
    expect([game.me.x, game.time]).toEqual([10.5, 70]);
  });
});
