import { Component } from '@angular/core';
import { LinkedAccounts } from '../linked-accounts/linked-accounts';
import { PasswordCard } from '../password-card/password-card';
import { UsernameCard } from '../username-card/username-card';

/** `/account` (UX-03): the signed-in Account's own settings, one card each. */
@Component({
  imports: [LinkedAccounts, PasswordCard, UsernameCard],
  selector: 'app-account-page',
  styleUrl: './account-page.scss',
  template: `
    <h1>Account</h1>
    <app-username-card />
    <app-linked-accounts />
    <app-password-card />
  `,
})
export class AccountPage {}
