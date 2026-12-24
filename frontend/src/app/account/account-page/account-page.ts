import { Component } from '@angular/core';
import { LinkedAccounts } from '../linked-accounts/linked-accounts';
import { UsernameCard } from '../username-card/username-card';

/** `/account` (UX-03): the signed-in Account's own settings, one card each. */
@Component({
  imports: [LinkedAccounts, UsernameCard],
  selector: 'app-account-page',
  styleUrl: './account-page.scss',
  template: `
    <h1>Account</h1>
    <app-username-card />
    <app-linked-accounts />
  `,
})
export class AccountPage {}
