import { Component, computed, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router } from '@angular/router';
import { TournamentTemplate } from '../../../api/tournaments.models';
import { TournamentsService } from '../../../api/tournaments.service';
import { apiMessage } from '../../../shared/api-message';
import { GENERIC_ERROR_MESSAGE } from '../../../shared/form-errors';

/**
 * "Start from a past event": pick a real event (`tournaments/templates/`) and create its Tournament
 * with the same format, Teams and Players, then open it in setup.
 */
@Component({
  selector: 'app-past-event',
  imports: [MatButton, MatFormField, MatLabel, MatOption, MatSelect],
  templateUrl: './past-event.html',
  styleUrl: './past-event.scss',
})
export class PastEvent {
  private readonly tournaments = inject(TournamentsService);
  private readonly router = inject(Router);

  protected readonly templates = signal<TournamentTemplate[]>([]);
  protected readonly key = signal<string | null>(null);
  protected readonly selected = computed(() => this.templates().find((t) => t.key === this.key()));
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);

  constructor() {
    this.tournaments.templates().subscribe({
      next: (templates) => this.templates.set(templates),
      error: (error: unknown) => this.error.set(apiMessage(error, GENERIC_ERROR_MESSAGE)),
    });
  }

  protected create(template: TournamentTemplate): void {
    this.error.set(null);
    this.busy.set(true);
    this.tournaments.createFromTemplate(template.key).subscribe({
      next: (tournament) => void this.router.navigate(['/tournaments', tournament.id]),
      error: (error: unknown) => {
        this.busy.set(false);
        this.error.set(apiMessage(error, GENERIC_ERROR_MESSAGE));
      },
    });
  }
}
