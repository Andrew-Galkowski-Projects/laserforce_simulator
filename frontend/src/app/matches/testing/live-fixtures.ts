// Drop in spec fixtures (LIVE-03). Imported only by *.spec.ts files. The four players are
// `PLAYBACK_PLAYERS` from playback-fixtures.ts.
import { NewGame, PlaybackRoutePlayer, RoundLive } from '../../api/rounds.models';
import { LiveFrame, LivePlayerRow } from '../drop-in/live-protocol';
import { playbackMapPlayer } from './playback-fixtures';

/** An open floor, 40 by 40 squares of 1 ft, with a wall down column 30 and a Base in it. */
export function roundLive(overrides: Partial<RoundLive> = {}): RoundLive {
  const zones = Array.from({ length: 40 }, () =>
    Array.from({ length: 40 }, (_, col) => (col === 30 ? 0 : 1)),
  );
  return {
    round_id: 7,
    seed: '9007199254740993',
    red: [],
    blue: [],
    map: { zones, feet_per_square: 1 },
    bases: [{ type: 'blue', x: 31, y: 10.5 }],
    ...overrides,
  };
}

/** Ace (101, red commander), Cleo (102, red medic), Bolt (201, blue heavy), Dax (202, blue ammo). */
export const LIVE_MAP_PLAYERS: PlaybackRoutePlayer[] = [
  playbackMapPlayer(),
  playbackMapPlayer({ id: 102, name: 'Cleo', role: 'medic', max_lives: 20, special_cost: 10 }),
  playbackMapPlayer({
    id: 201,
    name: 'Bolt',
    team: 'blue',
    role: 'heavy',
    max_lives: 20,
    special_cost: null,
  }),
  playbackMapPlayer({ id: 202, name: 'Dax', team: 'blue', role: 'ammo', special_cost: 15 }),
];

/** `LIVE_MAP_PLAYERS` in a game nobody has played, 10 lives each. */
export function newGame(): NewGame {
  const { map, bases } = roundLive();
  return {
    seed: null,
    red: [],
    blue: [],
    map,
    bases,
    team_red_name: 'Comets',
    team_blue_name: 'Vipers',
    arena_map_name: 'Warehouse',
    players: LIVE_MAP_PLAYERS.map((p) => ({ ...p, start_lives: 10 })),
  };
}

export function liveRow(id: number, overrides: Partial<LivePlayerRow> = {}): LivePlayerRow {
  return {
    id,
    tag: `t${id}`,
    cell: [10, 10],
    path: [],
    lives: 10,
    shots: 20,
    shields: 1,
    sp: 0,
    missiles: 0,
    score: 0,
    tags: 0,
    reset: 0,
    rapid: false,
    nuke: null,
    locking: null,
    barred: null,
    ...overrides,
  };
}

/** Ace at (10, 10); Bolt 10 ft to the right, Cleo behind, Dax beyond the wall. */
export function liveFrame(overrides: Partial<LiveFrame> = {}): LiveFrame {
  return {
    tick: 100,
    over: false,
    players: [
      liveRow(101, { missiles: 5, sp: 20 }),
      liveRow(102, { cell: [10, 2] }),
      liveRow(201, { cell: [10, 20] }),
      liveRow(202, { cell: [10, 35] }),
    ],
    base: null,
    mvp: null,
    called: [],
    events: [],
    ...overrides,
  };
}
