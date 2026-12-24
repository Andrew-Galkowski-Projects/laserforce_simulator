import { Component } from '@angular/core';
import { LinkedAccounts } from '../linked-accounts/linked-accounts';

/** `/account` (UX-03): the signed-in Account's own settings, one card each. */
@Component({
  imports: [LinkedAccounts],
  selector: 'app-account-page',
  styleUrl: './account-page.scss',
  template: `
    <h1>Account</h1>
    <app-linked-accounts />
  `,
})
export class AccountPage {}
