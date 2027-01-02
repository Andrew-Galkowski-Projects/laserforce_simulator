// What the page and the simulator's worker say to each other (LIVE-03). The frame and the action
// are `LiveRound.frame()` and `LiveRound.step()` in `matches/live_round.py`.
import { LiveSetup } from '../../api/rounds.models';

/** `[row, col]`. */
export type Square = [number, number];

/** One player after a tick. */
export interface LivePlayerRow {
  id: number;
  tag: string;
  /** `null` in a shared game when the person cannot see them. */
  cell: Square | null;
  /** The squares walked in the tick, the last one standing. */
  path: Square[];
  lives: number;
  shots: number;
  shields: number;
  sp: number;
  missiles: number;
  score: number;
  tags: number;
  /** Ticks until a downed player is back; 0 when Active. */
  reset: number;
  rapid: boolean;
  /** The tick their nuke goes off; `null` without one. */
  nuke: number | null;
  /** The `tag` of the player they hold a missile lock on. */
  locking: string | null;
  /** A rule keeps the person's Shot from tagging them: the Same-target or the Follow rule. */
  barred: 'last' | 'chased' | null;
}

/** One thing that happened in the tick. */
export interface LiveEvent {
  type: string;
  tick: number;
  actor: number;
  target: number | null;
  points: number;
  amount?: number;
  reason?: string;
  base_type?: string;
}

/** The state after a tick. */
export interface LiveFrame {
  tick: number;
  over: boolean;
  players: LivePlayerRow[];
  /** The Base in reach of the person's player, if any. */
  base: number | null;
  /** The person's MVP score for the whole Round; `null` until they are out or it is over. */
  mvp: number | null;
  /** The roles on their way with a Resupply. */
  called: string[];
  events: LiveEvent[];
  /** A shared game only: what was heard and not seen, and roughly where. */
  heard?: { type: string; cell: Square }[];
}

/** Another person between two ticks of a shared game: id, x, y and the way they face. */
export type LiveSpot = [number, number, number, number];

/** What the person did in half a second. */
export interface LiveAction {
  path: Square[];
  /** One entry a Shot: the `tag` it hit, or `null`. */
  shots: (string | null)[];
  resupply?: string;
  lock?: string | null;
  base?: boolean;
  special?: boolean;
  call?: boolean;
}

/** `game` numbers each drop-in, so an answer to one the person left is ignored. */
export type ToWorker =
  | {
      type: 'load';
      files: Record<string, string>;
      round: LiveSetup;
      tick: number;
      runtimeUrl: string;
    }
  | { type: 'join'; playerId: number; game: number }
  | { type: 'step'; action: LiveAction; game: number };

export type FromWorker =
  | { type: 'progress'; part: number }
  | { type: 'ready' }
  | { type: 'joined'; frame: LiveFrame; game: number }
  | { type: 'frame'; frame: LiveFrame; game: number }
  | { type: 'error'; message: string };
