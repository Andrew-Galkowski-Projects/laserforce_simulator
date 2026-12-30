/**
 * Which setup the shared form runs, from the route's `data.kind`: `/matches/new` is `'match'`
 * (two Rounds, with a Match type), `/rounds/new` is `'round'` (a Single Round), `/rounds/new-game`
 * is `'play'` (a game the person plays, on a map), `/rounds/host-game` is
 * `'host'` (one they play with others).
 */
export type SetupKind = 'match' | 'round' | 'play' | 'host';
