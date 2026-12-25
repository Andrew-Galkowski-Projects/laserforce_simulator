import { DecimalPipe } from '@angular/common';
import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { SubGroupRow } from '../../../api/tournaments.models';

/**
 * The Trios / Duos table, best first, then every Player by average MVP. A trio's Score and MVP
 * count its own Players only; its wins and Match points are the side's.
 */
@Component({
  selector: 'app-sub-group-standings',
  imports: [DecimalPipe, RouterLink],
  templateUrl: './sub-group-standings.html',
  styleUrl: './sub-group-standings.scss',
})
export class SubGroupStandings {
  readonly rows = input.required<SubGroupRow[]>();
  readonly noun = input.required<'trio' | 'duo'>();

  protected readonly heading = computed(() => (this.noun() === 'trio' ? 'Trio' : 'Duo'));

  protected readonly players = computed(() =>
    this.rows()
      .flatMap((row) => row.players.map((member) => ({ ...member, group: row.sub_group })))
      .filter((member) => member.rounds_played > 0)
      .sort((a, b) => (b.average_mvp ?? 0) - (a.average_mvp ?? 0)),
  );
}
