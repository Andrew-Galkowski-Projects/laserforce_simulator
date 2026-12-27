import { Component } from '@angular/core';
import { MatTabLink, MatTabNav, MatTabNavPanel } from '@angular/material/tabs';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { HELP_TABS } from './help-tabs';

/** The frame of the three Help pages: the heading and the tab strip above the open page. */
@Component({
  imports: [MatTabLink, MatTabNav, MatTabNavPanel, RouterLink, RouterLinkActive, RouterOutlet],
  selector: 'app-help-page',
  styles: `
    :host {
      display: block;
      max-width: 60rem;
      color: var(--lf-text);
    }

    h1 {
      margin: 0 0 1rem;
      font-family: var(--lf-font-heading);
    }

    mat-tab-nav-panel {
      display: block;
      padding-top: 1.5rem;
    }
  `,
  template: `
    <h1>Help</h1>
    <nav mat-tab-nav-bar aria-label="Help pages" mat-stretch-tabs="false" [tabPanel]="panel">
      @for (tab of tabs; track tab.path) {
        <a
          mat-tab-link
          [routerLink]="tab.path"
          routerLinkActive
          #current="routerLinkActive"
          [active]="current.isActive"
          >{{ tab.label }}</a
        >
      }
    </nav>
    <mat-tab-nav-panel #panel><router-outlet /></mat-tab-nav-panel>
  `,
})
export class HelpPage {
  protected readonly tabs = HELP_TABS;
}
