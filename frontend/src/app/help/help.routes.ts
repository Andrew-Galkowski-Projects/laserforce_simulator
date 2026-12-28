import { Routes } from '@angular/router';
import { APP_TITLE } from '../app-title';
import { HelpPage } from './help-page';
import { HowTo } from './how-to/how-to';
import { Planned } from './planned/planned';
import { WhatsNew } from './whats-new/whats-new';

/** `/help`: the What's new, To-do and How to tabs. Their text ships with the app, no API. */
export const HELP_ROUTES: Routes = [
  {
    path: '',
    component: HelpPage,
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'whats-new' },
      { path: 'whats-new', component: WhatsNew, title: `What's new - ${APP_TITLE}` },
      { path: 'to-do', component: Planned, title: `To-do - ${APP_TITLE}` },
      { path: 'how-to', component: HowTo, title: `How to - ${APP_TITLE}` },
    ],
  },
];
