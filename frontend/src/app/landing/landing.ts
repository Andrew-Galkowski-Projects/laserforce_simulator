import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { APP_TITLE } from '../app-title';
import { listAll } from '../api/list-all';
import { LEAGUE_STATE_LABELS, League } from '../api/leagues.models';
import { LeaguesService } from '../api/leagues.service';
import { AuthService } from '../auth/auth.service';
import { apiMessage } from '../shared/api-message';
import { GENERIC_ERROR_MESSAGE } from '../shared/form-errors';

interface Start {
  title: string;
  text: string;
  path: string;
  /** Needs the game server, which the Desktop App has not got. */
  hostedOnly?: boolean;
}

/** What there is to do, each opening its own form. */
const STARTS: readonly Start[] = [
  {
    title: 'Play a Match',
    text: 'Pick two teams and simulate two Rounds.',
    path: '/matches/new',
  },
  {
    title: 'Play it yourself',
    text: 'Take one player in a new game and play it live.',
    path: '/rounds/new-game',
  },
  {
    title: 'Play with others',
    text: 'Join a public game, or host one and send the link.',
    path: '/play',
    hostedOnly: true,
  },
  {
    title: 'Start a League',
    text: 'Run a team over many Seasons against the CPU.',
    path: '/leagues/new',
  },
  {
    title: 'Run a Tournament',
    text: 'A bracket or round robin, or a real past event.',
    path: '/tournaments/new',
  },
  {
    title: 'Batch Simulate',
    text: 'Play the same game up to 500 times to see who usually wins.',
    path: '/matches/batch',
  },
  {
    title: 'Import a real game',
    text: 'Watch a .tdf log from an arena in Playback.',
    path: '/rounds/import',
  },
  {
    title: 'Make teams',
    text: 'Generate full teams in one go, or build your own.',
    path: '/teams',
  },
];

/**
 * `/`: a Continue card per active League (every page, newest first; hidden when there is none),
 * then a card per thing to start. A failed load shows the error and Retry above the start cards.
 */
@Component({
  imports: [MatButton, RouterLink],
  selector: 'app-landing',
  styleUrl: './landing.scss',
  templateUrl: './landing.html',
})
export class Landing {
  private readonly leagues = inject(LeaguesService);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly title = APP_TITLE;
  protected readonly inProgress = signal<League[]>([]);
  protected readonly starts = inject(AuthService).currentUser()?.desktop
    ? STARTS.filter((start) => !start.hostedOnly)
    : STARTS;
  /** The Leagues have loaded, or failed to. */
  protected readonly settled = signal(false);
  protected readonly loadError = signal<string | null>(null);

  constructor() {
    this.load();
  }

  protected load(): void {
    this.loadError.set(null);
    listAll((page) => this.leagues.list({ ...page, state: 'active' }))
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (leagues) => {
          this.inProgress.set(leagues);
          this.settled.set(true);
        },
        error: (error: unknown) => {
          this.inProgress.set([]);
          this.settled.set(true);
          this.loadError.set(apiMessage(error, GENERIC_ERROR_MESSAGE));
        },
      });
  }

  protected stateLabel(league: League): string {
    return LEAGUE_STATE_LABELS[league.state];
  }
}
