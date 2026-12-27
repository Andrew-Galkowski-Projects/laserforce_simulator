import { Component, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { MatAnchor } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { EMPTY, catchError, switchMap } from 'rxjs';
import { Role } from '../../api/players.models';
import { RoundHeatmap as RoundHeatmapData, Side } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { apiMessage } from '../../shared/api-message';
import { ArenaHeat } from '../shared/arena-heat/arena-heat';
import { RecordNotFound } from '../shared/record-not-found';
import { loadRouteRecord } from '../shared/route-record';
import { HeatmapFilter, filteredOccupancy } from './heatmap-filter';

/** The Role picker's options after "All", in ADR-0043 order. */
const ROLES: readonly { value: Role; label: string }[] = [
  { value: 'commander', label: 'Commander' },
  { value: 'heavy', label: 'Heavy' },
  { value: 'scout', label: 'Scout' },
  { value: 'ammo', label: 'Ammo' },
  { value: 'medic', label: 'Medic' },
];

/** The Team picker's options. */
const TEAMS: readonly { value: Side | null; label: string }[] = [
  { value: null, label: 'Both' },
  { value: 'red', label: 'Red' },
  { value: 'blue', label: 'Blue' },
];

/**
 * `/rounds/:id/heatmap`: the Round's **Movement heatmap** (ANG-06-10). The arena's processed
 * image with a heat overlay (`app-arena-heat`) of the **Cell occupancy** of the players passing
 * the Player / Role / Team pickers. The pickers filter client-side.
 */
@Component({
  selector: 'app-round-heatmap',
  imports: [
    ArenaHeat,
    MatAnchor,
    MatFormField,
    MatLabel,
    MatOption,
    MatSelect,
    RecordNotFound,
    RouterLink,
  ],
  templateUrl: './round-heatmap.html',
  styleUrl: './round-heatmap.scss',
})
export class RoundHeatmap {
  private readonly rounds = inject(RoundsService);

  protected readonly load = loadRouteRecord('Round', (id) => this.rounds.get(id));
  protected readonly roles = ROLES;
  protected readonly teams = TEAMS;

  /** The heatmap payload, once loaded. */
  protected readonly heatmap = signal<RoundHeatmapData | null>(null);
  /** A failed heatmap or map image load, as the server's message. */
  protected readonly error = signal<string | null>(null);
  /** The three pickers; all `null` (everyone) at first. */
  protected readonly filter = signal<HeatmapFilter>({ playerId: null, role: null, team: null });

  /** The summed Cell occupancy of everyone the pickers let through. */
  protected readonly occupancy = computed(() => {
    const data = this.heatmap();
    return data ? filteredOccupancy(data, this.filter()) : {};
  });

  constructor() {
    toObservable(this.load.record)
      .pipe(
        switchMap((round) => {
          this.heatmap.set(null);
          this.error.set(null);
          if (!round) return EMPTY;
          return this.rounds.heatmap(round.id).pipe(
            catchError((error: unknown) => {
              this.error.set(apiMessage(error, 'Could not load the heatmap.'));
              return EMPTY;
            }),
          );
        }),
        takeUntilDestroyed(),
      )
      .subscribe((data) => this.heatmap.set(data));
  }

  /** Changes one picker; the overlay redraws, with no request. */
  protected setFilter(change: Partial<HeatmapFilter>): void {
    this.filter.update((f) => ({ ...f, ...change }));
  }
}
