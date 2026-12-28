import { Component, input } from '@angular/core';
import { MatTabLink, MatTabNav, MatTabNavPanel } from '@angular/material/tabs';
import { RouterLink, RouterLinkActive } from '@angular/router';

/** Every view of one Round, in tab order; `path` is what follows `/rounds/:id`. */
export const ROUND_TABS: readonly { label: string; path: readonly string[] }[] = [
  { label: 'Scoreboard', path: [] },
  { label: 'Event log', path: ['events'] },
  { label: 'Playback', path: ['playback'] },
  { label: 'Charts', path: ['charts'] },
  { label: 'Momentum', path: ['momentum'] },
  { label: 'Missile log', path: ['missile-log'] },
  { label: 'Heatmap', path: ['heatmap'] },
];

/** The tab strip under the heading of every view of a Round, so each is one click from the rest. */
@Component({
  selector: 'app-round-tabs',
  imports: [MatTabLink, MatTabNav, MatTabNavPanel, RouterLink, RouterLinkActive],
  styles: `
    :host {
      display: block;
      min-width: 0;
    }
  `,
  template: `
    <nav mat-tab-nav-bar aria-label="Round views" mat-stretch-tabs="false" [tabPanel]="panel">
      @for (tab of tabs; track tab.label) {
        <a
          mat-tab-link
          [routerLink]="['/rounds', roundId(), ...tab.path]"
          routerLinkActive
          #current="routerLinkActive"
          [routerLinkActiveOptions]="active"
          [active]="current.isActive"
          >{{ tab.label }}</a
        >
      }
    </nav>
    <mat-tab-nav-panel #panel />
  `,
})
export class RoundTabs {
  readonly roundId = input.required<number>();
  protected readonly tabs = ROUND_TABS;
  /** The whole path must match; a query such as Playback's `?t=` does not matter. */
  protected readonly active = {
    paths: 'exact',
    queryParams: 'ignored',
    matrixParams: 'ignored',
    fragment: 'ignored',
  } as const;
}
