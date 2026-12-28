// Matches spec fixtures. Imported only by *.spec.ts files.
import { Match } from '../../api/matches.models';
import {
  GameRound,
  GameRoundListItem,
  ImportedGame,
  ImportedGameRound,
} from '../../api/rounds.models';
import { emptyScoreboard } from './scoreboard-fixtures';

/** A completed friendly Match, Alpha (red) beating Bravo (blue) 7500 - 6600, 1 - 1 in rounds. */
export function matchRow(overrides: Partial<Match> = {}): Match {
  return {
    id: 7,
    round_ids: [21, 22],
    match_type: 'friendly',
    date_played: '2026-10-05T14:30:00Z',
    red_round1_points: 4000,
    blue_round1_points: 3000,
    red_round1_eliminated: false,
    blue_round1_eliminated: false,
    round1_eliminated_at: 1801,
    red_round2_points: 3500,
    blue_round2_points: 3600,
    red_round2_eliminated: false,
    blue_round2_eliminated: false,
    round2_eliminated_at: 1801,
    red_bonus_points: 0,
    blue_bonus_points: 0,
    leg: 1,
    is_completed: true,
    team_red: 3,
    team_blue: 4,
    winner: 3,
    team_red_name: 'Alpha',
    team_blue_name: 'Bravo',
    winner_name: 'Alpha',
    red_total_points: 7500,
    blue_total_points: 6600,
    red_rounds_won: 1,
    blue_rounds_won: 1,
    season: null,
    season_phase: null,
    conference: null,
    manager: 1,
    ...overrides,
  };
}

/** A Single Round (no Match), Alpha (red) beating Bravo (blue) 4200 - 3100. */
export function roundRow(overrides: Partial<GameRoundListItem> = {}): GameRoundListItem {
  return {
    id: 9,
    match: null,
    round_number: 1,
    team_red: 3,
    team_blue: 4,
    date_played: '2026-10-05T14:30:00Z',
    red_points: 4200,
    blue_points: 3100,
    red_team_eliminated: false,
    blue_team_eliminated: false,
    eliminated_at: 1801,
    winner: 3,
    is_completed: true,
    team_red_name: 'Alpha',
    team_blue_name: 'Bravo',
    winner_name: 'Alpha',
    ...overrides,
  };
}

/** IMPORT-07: an Imported game of `rounds` (by default an `fps_sm5` match of two). */
export function importedGame(
  overrides: Partial<ImportedGame> = {},
  rounds: Partial<ImportedGameRound>[] = [
    { id: 21, round_in_game: 1 },
    { id: 22, round_in_game: 2 },
  ],
): ImportedGame {
  return {
    key: 'a'.repeat(32),
    map_name: 'Greybox',
    started_at: '2026-10-05T14:30:00Z',
    rounds: rounds.map((r) => ({
      ...roundRow({ team_red_name: 'Red Team', team_blue_name: 'Blue Team' }),
      round_in_game: null,
      ...r,
    })),
    ...overrides,
  };
}

/** `roundRow` as the detail serializer sends it (player states and scoreboard empty here). */
export function roundDetail(overrides: Partial<GameRound> = {}): GameRound {
  return {
    ...roundRow(overrides),
    player_states: [],
    scoreboard: emptyScoreboard(),
    highlights: [],
    played_in: null,
    ...overrides,
  };
}

/** The `{data, meta}` envelope of one list page. */
export function pageEnvelope<T>(items: T[], page = 1, totalPages = 1, count = items.length) {
  return { data: items, meta: { page, page_size: 20, count, total_pages: totalPages } };
}
