import { Component, computed, inject, input, output, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatError, MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { PoolEntry, SubGroupRow, TournamentDetail } from '../../../api/tournaments.models';
import { TournamentsService } from '../../../api/tournaments.service';
import { apiMessage } from '../../../shared/api-message';
import {
  GENERIC_ERROR_MESSAGE,
  applyApiErrors,
  clearServerErrors,
} from '../../../shared/form-errors';
import { groupNoun, groupSize, groupsPerMatch } from '../../sub-groups';

/**
 * The setup part of a Trios / Duos pool: register a trio / duo by hand, draw the Players left over
 * into balanced ones, and split one up. The pool section shows it only while the Tournament is
 * editable; after every write it emits `wrote` with the notice, and the pool section reloads.
 */
@Component({
  selector: 'app-tournament-sub-groups',
  imports: [
    MatButton,
    MatError,
    MatFormField,
    MatHint,
    MatInput,
    MatLabel,
    MatOption,
    MatSelect,
    ReactiveFormsModule,
  ],
  templateUrl: './tournament-sub-groups.html',
  styleUrl: './tournament-sub-groups.scss',
})
export class TournamentSubGroups {
  private readonly tournaments = inject(TournamentsService);
  private readonly fb = inject(NonNullableFormBuilder);

  readonly detail = input.required<TournamentDetail>();
  readonly entries = input.required<PoolEntry[]>();
  /** The notice of a successful write. */
  readonly wrote = output<string>();

  protected readonly noun = computed(() => groupNoun(this.detail().format));
  protected readonly size = computed(() => groupSize(this.detail().format));
  protected readonly fewest = computed(() => groupsPerMatch(this.detail().format));

  /** By name: before play the ranks mean nothing. */
  protected readonly groups = computed(() =>
    [...this.detail().sub_groups].sort((a, b) => a.sub_group.name.localeCompare(b.sub_group.name)),
  );

  /** The Players who may still be put together by hand, by name. */
  protected readonly free = computed(() =>
    this.entries()
      .filter((entry) => entry.sub_group === null)
      .map((entry) => entry.player)
      .sort((a, b) => a.name.localeCompare(b.name)),
  );

  /** `draw_sub_groups`' rule: whole trios / duos, and enough of them for one Match. */
  protected readonly canDraw = computed(() => {
    const registered = this.detail().sub_groups.filter((row) => !row.is_drawn).length;
    const rest = this.detail().pool_size - registered * this.size();
    return rest > 0 && rest % this.size() === 0 && registered + rest / this.size() >= this.fewest();
  });

  protected readonly hasDrawn = computed(() => this.detail().sub_groups.some((r) => r.is_drawn));

  /** `SubGroupForm`: the control names match, so its field errors land on them. */
  protected readonly form = this.fb.group({ player_ids: [[] as number[]], name: [''] });
  protected readonly busy = signal(false);
  protected readonly formErrors = signal<string[]>([]);
  /** A failed draw or split. */
  protected readonly error = signal<string | null>(null);

  protected register(): void {
    const { player_ids, name } = this.form.getRawValue();
    if (this.busy() || player_ids.length === 0) return;
    this.busy.set(true);
    this.formErrors.set([]);
    clearServerErrors(this.form);
    this.tournaments.addSubGroup(this.detail().id, player_ids, name.trim()).subscribe({
      next: () => {
        this.busy.set(false);
        this.form.reset();
        this.wrote.emit(`Added the ${this.noun()}.`);
      },
      error: (error: unknown) => {
        this.busy.set(false);
        this.formErrors.set(applyApiErrors(this.form, error));
      },
    });
  }

  protected draw(): void {
    if (this.busy() || !this.canDraw()) return;
    this.start();
    this.tournaments.draw(this.detail().id).subscribe({
      next: () => this.finish(`Drew the ${this.noun()}s.`),
      error: this.fail,
    });
  }

  /** At once, without a confirm: the Players stay in the pool. */
  protected split(row: SubGroupRow): void {
    if (this.busy()) return;
    this.start();
    this.tournaments.removeSubGroup(this.detail().id, row.sub_group.id).subscribe({
      next: () => this.finish(`Split up ${row.sub_group.name}.`),
      error: this.fail,
    });
  }

  private start(): void {
    this.busy.set(true);
    this.error.set(null);
  }

  private finish(message: string): void {
    this.busy.set(false);
    this.wrote.emit(message);
  }

  private readonly fail = (error: unknown): void => {
    this.busy.set(false);
    this.error.set(apiMessage(error, GENERIC_ERROR_MESSAGE));
  };
}
