// Tournament detail fixtures. Imported only by *.spec.ts files.
import { SubGroupRow, TournamentDetail } from '../../api/tournaments.models';

/**
 * A `build_tournament_detail` payload: a sandbox preset single-elimination Tournament in setup
 * with two participants, shaped as `GET tournaments/{id}/` sends it.
 */
export function tournamentDetail(overrides: Partial<TournamentDetail> = {}): TournamentDetail {
  return {
    id: 5,
    name: 'Autumn Cup',
    format: 'single_elimination',
    format_label: 'Single elimination',
    state: 'setup',
    team_assembly: 'preset',
    role_assignment_mode: 'random',
    champion: null,
    champion_sub_group: null,
    embedded: false,
    season: null,
    final_series_length: 1,
    semifinal_series_length: 1,
    quarterfinal_series_length: 1,
    earlier_series_length: 1,
    wb_advancers: 0,
    lb_advancers: 0,
    swiss_rounds: 0,
    group_matches: 12,
    rr_legs: 2,
    split_pool: '',
    manager: 1,
    created_at: '2026-10-27T09:05:00Z',
    participants: [
      { team: { id: 11, name: 'Red Raiders' }, seed: 1 },
      { team: { id: 12, name: 'Blue Bolts' }, seed: 2 },
    ],
    pool_size: 0,
    is_drawn: false,
    stage: 'setup',
    brackets: [],
    rr_standings: [],
    swiss_standings: [],
    cut_labels: {},
    rr_crosstable: [],
    sub_groups: [],
    can_play: false,
    ...overrides,
  };
}

/** A `_sub_group_payload` row: an unplayed, drawn trio of two named Players unless overridden. */
export function subGroupRow(
  id: number,
  name: string,
  overrides: Partial<SubGroupRow> = {},
): SubGroupRow {
  return {
    sub_group: { id, name },
    is_drawn: true,
    rank: 1,
    matches_played: 0,
    wins: 0,
    losses: 0,
    match_points: 0,
    round_wins: 0,
    total_score: 0,
    average_mvp: null,
    players: [],
    ...overrides,
  };
}
