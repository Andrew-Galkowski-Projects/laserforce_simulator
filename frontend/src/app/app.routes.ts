import { Routes } from '@angular/router';
import { APP_TITLE } from './app-title';
import { authGuard, hostedOnlyGuard, hostedStaffGuard, signedOutGuard } from './auth/auth.guard';

/**
 * `/login`, `/register`, `/signup/complete` and `/play` are the only open routes; everything else is a child of the layout-B `Shell`
 * behind `authGuard`. The Shell and every feature area are lazily loaded, so the initial
 * bundle carries no Material layout code.
 */
export const routes: Routes = [
  {
    path: 'login',
    loadComponent: () => import('./login/login').then((m) => m.Login),
    canActivate: [signedOutGuard],
    title: `Sign in - ${APP_TITLE}`,
  },
  {
    path: 'register',
    loadComponent: () => import('./register/register').then((m) => m.Register),
    canActivate: [signedOutGuard],
    title: `Create an account - ${APP_TITLE}`,
  },
  {
    // UX-03e: account setup after signing in with an identity no Account has linked.
    path: 'signup/complete',
    loadComponent: () => import('./signup/signup-complete').then((m) => m.SignupComplete),
    canActivate: [signedOutGuard],
    title: `Complete account setup - ${APP_TITLE}`,
  },
  {
    // LIVE-09: a guest with a link plays without an Account.
    path: 'play',
    loadChildren: () => import('./matches/matches.routes').then((m) => m.PLAY_ROUTES),
    canActivate: [hostedOnlyGuard],
  },
  {
    path: '',
    loadComponent: () => import('./shell/shell').then((m) => m.Shell),
    canActivate: [authGuard],
    canActivateChild: [authGuard],
    children: [
      {
        path: '',
        pathMatch: 'full',
        loadComponent: () => import('./landing/landing').then((m) => m.Landing),
        title: APP_TITLE,
      },
      {
        path: 'teams',
        loadChildren: () => import('./teams/teams.routes').then((m) => m.TEAMS_ROUTES),
      },
      {
        path: 'matches',
        loadChildren: () => import('./matches/matches.routes').then((m) => m.MATCHES_ROUTES),
      },
      {
        path: 'rounds',
        loadChildren: () => import('./matches/matches.routes').then((m) => m.ROUNDS_ROUTES),
      },
      {
        path: 'tournaments',
        loadChildren: () =>
          import('./tournaments/tournaments.routes').then((m) => m.TOURNAMENTS_ROUTES),
      },
      {
        path: 'leagues',
        loadChildren: () => import('./leagues/leagues.routes').then((m) => m.LEAGUES_ROUTES),
      },
      {
        path: 'players',
        loadChildren: () => import('./players/players.routes').then((m) => m.PLAYERS_ROUTES),
      },
      {
        path: 'help',
        loadChildren: () => import('./help/help.routes').then((m) => m.HELP_ROUTES),
      },
      {
        path: 'account',
        loadComponent: () =>
          import('./account/account-page/account-page').then((m) => m.AccountPage),
        canActivate: [hostedOnlyGuard],
        title: `Account - ${APP_TITLE}`,
      },
      {
        path: 'account/password',
        loadComponent: () =>
          import('./account/password-change/password-change').then((m) => m.PasswordChange),
        canActivate: [hostedOnlyGuard],
        title: `Change password - ${APP_TITLE}`,
      },
      {
        path: 'lobbies',
        loadComponent: () => import('./lobbies/lobby-list').then((m) => m.LobbyList),
        canActivate: [hostedStaffGuard],
        title: `Game lobbies - ${APP_TITLE}`,
      },
      {
        path: 'maps',
        loadChildren: () => import('./maps/maps.routes').then((m) => m.MAPS_ROUTES),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
