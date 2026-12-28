import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';
import { GUIDES } from './guides';

/** `/help/how-to`: how the app and a simulated Round work, one folding section per topic. */
@Component({
  imports: [RouterLink],
  selector: 'app-how-to',
  styleUrl: './how-to.scss',
  templateUrl: './how-to.html',
})
export class HowTo {
  protected readonly guides = GUIDES;
}
