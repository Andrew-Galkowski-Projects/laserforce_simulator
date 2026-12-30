import { Component, input, output } from '@angular/core';
import { Side } from '../../api/rounds.models';
import { RoleIcon } from '../shared/role-icon-img';

/** One of the twelve to choose from. */
export interface Slot {
  id: number;
  name: string;
  role: string;
  /** Under the name: lives left, or who has them. */
  note: string;
  disabled: boolean;
}

export interface SlotSide {
  side: Side;
  name: string;
  slots: Slot[];
}

/** The two teams' players as buttons, one of them picked. */
@Component({
  selector: 'app-slot-picker',
  imports: [RoleIcon],
  templateUrl: './slot-picker.html',
  styleUrl: './slot-picker.scss',
})
export class SlotPicker {
  readonly sides = input.required<readonly SlotSide[]>();
  readonly picked = input<number | null>(null);
  readonly pick = output<number>();
}
