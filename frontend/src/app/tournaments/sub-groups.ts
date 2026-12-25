import { TournamentFormat } from '../api/tournaments.models';

/** `GROUP_SIZES`: Players per trio / duo; 0 for a format played by Teams. */
export function groupSize(format: TournamentFormat): number {
  return format === 'trios' ? 3 : format === 'duos' ? 2 : 0;
}

/** What one Sub-group of the format is called. */
export function groupNoun(format: TournamentFormat): 'trio' | 'duo' {
  return format === 'trios' ? 'trio' : 'duo';
}

/** Trios / duos in one Match (`groups_per_match`): the smallest field. */
export function groupsPerMatch(format: TournamentFormat): number {
  return 12 / groupSize(format);
}
