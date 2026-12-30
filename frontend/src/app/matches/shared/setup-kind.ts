/**
 * Which setup the shared form runs, from the route's `data.kind`: `/matches/new` is `'match'`
 * (two Rounds, with a Match type), `/rounds/new` is `'round'` (a Single Round), `/rounds/new-game`
 * is `'play'` (a game the person plays, on a map).
 */
export type SetupKind = 'match' | 'round' | 'play';
