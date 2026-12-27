import { Component } from '@angular/core';
import { PLANNED } from './planned-features';

/** `/help/to-do`: what is planned for the app, grouped, with no dates promised. */
@Component({
  selector: 'app-planned',
  styleUrl: './planned.scss',
  templateUrl: './planned.html',
})
export class Planned {
  protected readonly groups = PLANNED;
}
