import { Routes } from '@angular/router';
import { APP_TITLE } from '../app-title';
import { hostedOnlyGuard } from '../auth/auth.guard';
import { BatchSimulate } from './batch-simulate/batch-simulate';
import { CompareRounds } from './compare-rounds/compare-rounds';
import { DropIn } from './drop-in/drop-in';
import { MatchDetail } from './match-detail/match-detail';
import { MatchList } from './match-list/match-list';
import { MissileLog } from './missile-log/missile-log';
import { Playback } from './playback/playback';
import { RoundDetail } from './round-detail/round-detail';
import { RoundEvents } from './round-events/round-events';
import { RoundHeatmap } from './round-heatmap/round-heatmap';
import { RoundImport } from './round-import/round-import';
import { RoundMomentum } from './round-momentum/round-momentum';
import { RoundPlayer } from './round-player/round-player';
import { SetupForm } from './setup-form/setup-form';
import { SetupKind } from './shared/setup-kind';
import { SharedGames } from './shared-play/shared-games';
import { SharedResults } from './shared-play/shared-results';
import { SharedPlay } from './shared-play/shared-play';

/**
 * The Matches area, lazily loaded under `/matches` by `app.routes.ts`. `new` and `batch` (Batch
 * Simulate) come before `:id` so neither is read as a Match id.
 */
export const MATCHES_ROUTES: Routes = [
  { path: '', component: MatchList, title: `Match History - ${APP_TITLE}` },
  {
    path: 'new',
    component: SetupForm,
    data: { kind: 'match' satisfies SetupKind },
    title: `New Match - ${APP_TITLE}`,
  },
  { path: 'batch', component: BatchSimulate, title: `Batch Simulate - ${APP_TITLE}` },
  { path: ':id', component: MatchDetail, title: `Match - ${APP_TITLE}` },
];

/**
 * Single Rounds, lazily loaded under `/rounds` from this same module (one chunk for the area).
 * There is no `/rounds` list: Single Rounds are a section of Match History. `host-game` (set up a shared game), `new-game` (pick what to
 * play yourself) and `new-game/play` (play it: Drop in with no Round behind it), `import` (Import
 * Game Log), `compare` (Compare Rounds), `:id/events` (the Event log), `:id/playback` (Playback),
 * `:id/play` (Drop in: play a slot of the Round live), `:id/momentum` (who had the upper hand), `:id/missile-log` (the Missile log), `:id/heatmap` (the Movement heatmap) and
 * `:id/players/:playerId` (one player in the Round) come before `:id`.
 */
export const ROUNDS_ROUTES: Routes = [
  {
    path: 'new',
    component: SetupForm,
    data: { kind: 'round' satisfies SetupKind },
    title: `New Single Round - ${APP_TITLE}`,
  },
  {
    path: 'new-game',
    component: SetupForm,
    data: { kind: 'play' satisfies SetupKind },
    title: `Play It Yourself - ${APP_TITLE}`,
  },
  {
    path: 'host-game',
    component: SetupForm,
    canActivate: [hostedOnlyGuard],
    data: { kind: 'host' satisfies SetupKind },
    title: `Host a Game - ${APP_TITLE}`,
  },
  {
    path: 'new-game/play',
    component: DropIn,
    data: { newGame: true },
    title: `New Game - ${APP_TITLE}`,
  },
  { path: 'import', component: RoundImport, title: `Import Game Log - ${APP_TITLE}` },
  { path: 'compare', component: CompareRounds, title: `Compare Rounds - ${APP_TITLE}` },
  { path: ':id/events', component: RoundEvents, title: `Event Log - ${APP_TITLE}` },
  { path: ':id/playback', component: Playback, title: `Playback - ${APP_TITLE}` },
  { path: ':id/play', component: DropIn, title: `Drop In - ${APP_TITLE}` },
  { path: ':id/momentum', component: RoundMomentum, title: `Momentum - ${APP_TITLE}` },
  { path: ':id/missile-log', component: MissileLog, title: `Missile Log - ${APP_TITLE}` },
  { path: ':id/heatmap', component: RoundHeatmap, title: `Movement Heatmap - ${APP_TITLE}` },
  {
    path: ':id/players/:playerId',
    component: RoundPlayer,
    title: `Round Player - ${APP_TITLE}`,
  },
  { path: ':id', component: RoundDetail, title: `Round - ${APP_TITLE}` },
];

/** Shared games (LIVE-08, LIVE-09) under `/play`, open to guests and outside the Shell. */
export const PLAY_ROUTES: Routes = [
  { path: '', component: SharedGames, title: `Play with Others - ${APP_TITLE}` },
  { path: 'results', component: SharedResults, title: `Your Results - ${APP_TITLE}` },
  { path: ':code', component: SharedPlay, title: `Shared Game - ${APP_TITLE}` },
];
