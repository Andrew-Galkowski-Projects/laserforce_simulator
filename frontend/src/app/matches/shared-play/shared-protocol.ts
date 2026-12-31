// What the page and the game server say to each other (LIVE-08): `matches/live_server/server.py`,
// docs/agents/matches/shared-games.md.
import { NewGame } from '../../api/rounds.models';
import { LiveAction, LiveFrame, LiveSpot } from '../drop-in/live-protocol';

export interface SharedMember {
  id: number;
  name: string;
  /** The `tag_id` of the player they have, `null` for someone who watches. */
  slot: string | null;
}

export interface SharedLobby {
  state: 'lobby' | 'playing' | 'over';
  public: boolean;
  /** The member who can start the game. */
  host: number | null;
  members: SharedMember[];
  /** Each player's id, by `tag_id`. */
  slots: Record<string, number>;
}

/** One public game in the list. */
export interface SharedGameRow {
  code: string;
  state: 'lobby' | 'playing';
  host: string;
  people: number;
  team_red_name: string;
  team_blue_name: string;
  arena_map_name: string;
}

export interface SharedWelcome {
  code: string;
  member: number;
  /** Brings this member back after a lost connection. */
  key: string;
  setup: NewGame;
}

export type ToServer =
  | { t: 'host'; ticket: string; name: string; pass: string | null }
  | { t: 'join'; code: string; name: string; key: string | null; pass: string | null }
  | { t: 'list' }
  | { t: 'pick'; slot: string | null }
  | { t: 'start' }
  | { t: 'again' }
  | { t: 'act'; n: number; action: LiveAction }
  | { t: 'at'; x: number; y: number; h: number };

export type FromServer =
  | ({ t: 'welcome' } & SharedWelcome)
  | ({ t: 'lobby' } & SharedLobby)
  | { t: 'list'; games: SharedGameRow[] }
  | { t: 'frame'; frame: LiveFrame; ack: number }
  | { t: 'watch'; tick: number; over: boolean; score: { red: number; blue: number } }
  | { t: 'moves'; players: LiveSpot[] }
  /** Something the person asked for cannot be done. */
  | { t: 'error'; message: string }
  /** The game is over for this page. */
  | { t: 'ended'; message: string };
