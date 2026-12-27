import { Component, Signal, computed, inject } from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { RoundPlayback, RoundTimeline, ScoreboardRow } from '../../api/rounds.models';
import { roleLabel } from '../shared/role-label';
import { sideTag } from '../shared/side-tag';
import { HitCounts, hitBreakdown } from './hit-breakdown';

/** A Round's log as the breakdowns read it. */
export interface RoundLog {
  timeline: RoundTimeline;
  playback: RoundPlayback;
}

/** The dialog opens at once; the log it counts from arrives through the signals. */
export interface HitDialogData {
  row: ScoreboardRow;
  log: Signal<RoundLog | null>;
  error: Signal<string | null>;
}

const COLUMNS: readonly { key: keyof HitCounts; label: string }[] = [
  { key: 'hit', label: 'Hit' },
  { key: 'hitBy', label: 'Hit by' },
  { key: 'missiles', label: 'Msl' },
  { key: 'missiledBy', label: 'Msl by' },
];

/** The hits and missiles between one player and everyone else in the Round (HX-05). */
@Component({
  selector: 'app-hit-dialog',
  imports: [MatButton, MatDialogActions, MatDialogClose, MatDialogContent, MatDialogTitle],
  template: `
    <h2 mat-dialog-title>{{ data.row.name }}: hit breakdown</h2>
    <mat-dialog-content>
      @if (data.error(); as message) {
        <p role="alert">{{ message }}</p>
      } @else if (groups(); as groups) {
        <p class="bd-note">Numbers in parentheses are resets: hits on a player who was down.</p>
        <table class="bd-table">
          <thead>
            <tr>
              <th scope="col">Player</th>
              @for (col of columns; track col.key) {
                <th scope="col" class="num">{{ col.label }}<span class="bd-resets"></span></th>
              }
            </tr>
          </thead>
          @for (g of groups; track g.title) {
            <tbody [attr.data-lf-side]="g.side">
              <tr class="bd-group">
                <th scope="rowgroup" [attr.colspan]="columns.length + 1">
                  {{ g.title }} ({{ sideTag(g.side) }})
                </th>
              </tr>
              @for (r of g.group.rows; track r.id) {
                <tr>
                  <th scope="row">
                    <span class="bd-role">{{ roleLabel(r.role) }}</span
                    >&ngsp;{{ r.name }}
                  </th>
                  @for (col of columns; track col.key) {
                    @let count = r[col.key];
                    <td class="num">
                      {{ count.hits }}
                      <span class="bd-resets">{{
                        count.resets ? '(' + count.resets + ')' : ''
                      }}</span>
                    </td>
                  }
                </tr>
              }
              <tr class="bd-total">
                <th scope="row">Total</th>
                @for (col of columns; track col.key) {
                  @let count = g.group.total[col.key];
                  <td class="num">
                    {{ count.hits }}
                    <span class="bd-resets">{{
                      count.resets ? '(' + count.resets + ')' : ''
                    }}</span>
                  </td>
                }
              </tr>
            </tbody>
          }
        </table>
      } @else {
        <p role="status">Loading the hits…</p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
  styleUrl: './breakdown-table.scss',
})
export class HitDialog {
  protected readonly data = inject<HitDialogData>(MAT_DIALOG_DATA);
  protected readonly columns = COLUMNS;
  protected readonly roleLabel = roleLabel;
  protected readonly sideTag = sideTag;

  protected readonly groups = computed(() => {
    const log = this.data.log();
    if (!log) return null;
    const own = this.data.row.team_color;
    const { opponents, teammates } = hitBreakdown(
      log.timeline,
      log.playback,
      this.data.row.player_id,
    );
    return [
      { title: 'Opponents', side: own === 'red' ? 'blue' : 'red', group: opponents } as const,
      { title: 'Teammates', side: own, group: teammates } as const,
    ];
  });
}
