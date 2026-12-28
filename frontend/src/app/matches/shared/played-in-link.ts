import { PlayedIn } from '../../api/matches.models';

/** The page of the League or Tournament a Match was played for. */
export function playedInLink(source: PlayedIn): (string | number)[] {
  return [source.kind === 'league' ? '/leagues' : '/tournaments', source.id];
}
