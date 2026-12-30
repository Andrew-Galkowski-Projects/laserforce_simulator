import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { Router, RouterLink } from '@angular/router';
import { APP_TITLE } from '../../app-title';
import { AuthService } from '../../auth/auth.service';
import { SharedLine } from './shared-line';

/** Seconds between two looks at the list. */
const REFRESH_SECONDS = 5;

/** Who fits in one game: a person a player. */
const MAX_PEOPLE = 12;

/** `/play` (LIVE-09): the public games, a box for a code, and the way to host one. */
@Component({
  selector: 'app-shared-games',
  imports: [FormsModule, MatAnchor, MatButton, MatFormField, MatInput, MatLabel, RouterLink],
  providers: [SharedLine],
  templateUrl: './shared-games.html',
  styleUrls: ['../drop-in/drop-in.scss', './shared.scss'],
})
export class SharedGames {
  protected readonly line = inject(SharedLine);
  private readonly router = inject(Router);

  protected readonly title = APP_TITLE;
  protected readonly signedIn = inject(AuthService).isSignedIn();
  protected readonly code = signal('');
  /** The game to put someone in: not full, one still in its lobby first, then the most people. */
  protected readonly best = computed(() => {
    const open = (this.line.games() ?? []).filter((g) => g.people < MAX_PEOPLE);
    return open.find((g) => g.state === 'lobby') ?? open[0] ?? null;
  });

  constructor() {
    this.line.list();
    const timer = setInterval(() => this.line.list(), REFRESH_SECONDS * 1000);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  /** LIVE-10: into a game, or into hosting the first one. */
  protected findGame(): void {
    const game = this.best();
    void this.router.navigate(game ? ['/play', game.code] : ['/rounds/host-game']);
  }

  protected join(): void {
    // A pasted link works too.
    const code = this.code().trim().split('/').at(-1);
    if (code) void this.router.navigate(['/play', code.toUpperCase()]);
  }
}
