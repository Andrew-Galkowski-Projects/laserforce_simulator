import { DatePipe, TitleCasePipe } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { MatAnchor } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { SharedGameResult, SharedGamesService } from '../../api/shared-games.service';
import { APP_TITLE } from '../../app-title';
import { AuthService } from '../../auth/auth.service';
import { apiMessage } from '../../shared/api-message';
import { GENERIC_ERROR_MESSAGE } from '../../shared/form-errors';

/** `/play/results` (LIVE-09): what this Account, or this browser's guest, did in Shared games. */
@Component({
  selector: 'app-shared-results',
  imports: [DatePipe, MatAnchor, RouterLink, TitleCasePipe],
  templateUrl: './shared-results.html',
  styleUrls: ['../drop-in/drop-in.scss', './shared.scss'],
})
export class SharedResults {
  protected readonly title = APP_TITLE;
  protected readonly signedIn = inject(AuthService).isSignedIn();
  /** `null` until they came. */
  protected readonly results = signal<SharedGameResult[] | null>(null);
  protected readonly error = signal<string | null>(null);

  constructor() {
    inject(SharedGamesService)
      .results()
      .subscribe({
        next: (results) => this.results.set(results),
        error: (error: unknown) => this.error.set(apiMessage(error, GENERIC_ERROR_MESSAGE)),
      });
  }

  protected outcome(r: SharedGameResult): string {
    if (!r.finished) return 'Not played to the end';
    if (r.red_points === r.blue_points) return 'Tie';
    return (r.side === 'red') === r.red_points > r.blue_points ? 'Won' : 'Lost';
  }

  /** Tags of all Shots, in percent; none fired is a dash. */
  protected accuracy(r: SharedGameResult): string {
    const shots = r.tags + r.shots_missed;
    return shots ? `${Math.round((100 * r.tags) / shots)}%` : '-';
  }

  protected time(r: SharedGameResult): string {
    return `${Math.floor(r.seconds / 60)}:${String(r.seconds % 60).padStart(2, '0')}`;
  }

  protected points(value: number): string {
    return value.toLocaleString('en-US');
  }
}
