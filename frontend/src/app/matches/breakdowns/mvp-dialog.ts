import { DecimalPipe } from '@angular/common';
import { Component, inject } from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MvpComponent, ScoreboardRow } from '../../api/rounds.models';

/** The components in display order: what was earned, then what was lost. */
const COMPONENTS: readonly { key: MvpComponent; label: string }[] = [
  { key: 'accuracy', label: 'Accuracy' },
  { key: 'score_bonus', label: 'Score bonus' },
  { key: 'medic_hits', label: 'Medic hits' },
  { key: 'three_hit_tags', label: 'Commander and Heavy hits' },
  { key: 'missiles_landed', label: 'Missiles landed' },
  { key: 'nukes_detonated', label: 'Nukes detonated' },
  { key: 'ammo_boosts', label: 'Ammo boosts' },
  { key: 'life_boosts', label: 'Life boosts' },
  { key: 'enemy_nukes_cancelled', label: 'Enemy nukes cancelled' },
  { key: 'survival_bonus', label: 'Survival bonus' },
  { key: 'elimination_bonus', label: 'Elimination bonus' },
  { key: 'own_nukes_cancelled', label: 'Own nukes cancelled' },
  { key: 'ally_nukes_cancelled', label: 'Ally nukes cancelled' },
  { key: 'own_medic_hits', label: 'Own medic hits' },
  { key: 'times_missiled', label: 'Times missiled' },
  { key: 'eliminated', label: 'Eliminated' },
];

/** What a player's **MVP score** is made of (HX-05), one line per component that counted. */
@Component({
  selector: 'app-mvp-dialog',
  imports: [
    DecimalPipe,
    MatButton,
    MatDialogActions,
    MatDialogClose,
    MatDialogContent,
    MatDialogTitle,
  ],
  template: `
    <h2 mat-dialog-title>{{ row.name }}: MVP breakdown</h2>
    <mat-dialog-content>
      <table class="bd-table">
        <thead>
          <tr>
            <th scope="col">Component</th>
            <th scope="col" class="num">Points</th>
          </tr>
        </thead>
        <tbody>
          @for (part of parts; track part.key) {
            <tr>
              <th scope="row">{{ part.label }}</th>
              <td class="num" [class.is-loss]="part.points < 0">
                {{ part.points | number: '1.2-2' }}
              </td>
            </tr>
          }
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Total</th>
            <td class="num">{{ row.mvp | number: '1.2-2' }}</td>
          </tr>
        </tfoot>
      </table>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
  styleUrl: './breakdown-table.scss',
})
export class MvpDialog {
  protected readonly row = inject<ScoreboardRow>(MAT_DIALOG_DATA);
  protected readonly parts = COMPONENTS.flatMap(({ key, label }) => {
    const points = this.row.mvp_components[key];
    return points === undefined ? [] : [{ key, label, points }];
  });
}
