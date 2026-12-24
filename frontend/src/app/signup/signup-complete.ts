import { Component, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatError, MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { ApiError } from '../api/api-client';
import { OAuthPending } from '../api/linked-accounts.models';
import { LinkedAccountsService } from '../api/linked-accounts.service';
import { APP_TITLE } from '../app-title';
import { HOME_URL } from '../auth/auth.guard';
import { AuthService } from '../auth/auth.service';
import { oauthErrorMessage, providerName } from '../auth/oauth-messages';
import {
  USERNAME_MAX,
  USERNAME_MIN,
  USERNAME_PATTERN,
  USERNAME_REQUIRED_MESSAGE,
  USERNAME_RULE_MESSAGE,
  USERNAME_VALIDATORS,
  breaksUsernameRule,
} from '../auth/username';
import { apiMessage } from '../shared/api-message';
import { GENERIC_ERROR_MESSAGE, applyApiErrors, clearServerErrors } from '../shared/form-errors';

/** True for the server's 400 `expired`: the `oauth_pending` cookie is missing or too old. */
function isExpired(error: unknown): boolean {
  return error instanceof ApiError && error.errors.some((item) => item.code === 'expired');
}

/**
 * UX-03e (spec #643): account setup after signing in with an identity no Account has linked.
 * It reads the pending sign-up, asks for a Username, an email and an Invite code, and makes the
 * Account (`POST accounts/oauth/complete/`). The 201 sets the refresh cookie, so the app's own
 * start-up refresh signs the new Account in. Open to signed-out visitors only, like `/register`.
 */
@Component({
  imports: [
    ReactiveFormsModule,
    RouterLink,
    MatButton,
    MatError,
    MatFormField,
    MatHint,
    MatInput,
    MatLabel,
  ],
  selector: 'app-signup-complete',
  styleUrl: '../shared/auth-card.scss',
  templateUrl: './signup-complete.html',
})
export class SignupComplete {
  private readonly auth = inject(AuthService);
  private readonly service = inject(LinkedAccountsService);
  private readonly router = inject(Router);

  protected readonly title = APP_TITLE;
  protected readonly expiredMessage = oauthErrorMessage('expired', '');
  protected readonly username = {
    min: USERNAME_MIN,
    max: USERNAME_MAX,
    pattern: USERNAME_PATTERN,
    ruleMessage: USERNAME_RULE_MESSAGE,
    requiredMessage: USERNAME_REQUIRED_MESSAGE,
    breaksRule: breaksUsernameRule,
  };
  protected readonly pending = signal<OAuthPending | null>(null);
  protected readonly expired = signal(false);
  protected readonly loadError = signal<string | null>(null);
  protected readonly errors = signal<string[]>([]);
  protected readonly busy = signal(false);
  protected readonly form = inject(NonNullableFormBuilder).group({
    username: ['', USERNAME_VALIDATORS],
    email: ['', [Validators.required]],
    invite: [
      inject(ActivatedRoute).snapshot.queryParamMap.get('invite') ?? '',
      [Validators.required],
    ],
  });

  constructor() {
    this.service.pending().subscribe({
      next: (pending) => {
        this.pending.set(pending);
        if (pending.email) {
          this.form.controls.email.setValue(pending.email);
        }
      },
      error: (error: unknown) =>
        isExpired(error)
          ? this.expired.set(true)
          : this.loadError.set(apiMessage(error, GENERIC_ERROR_MESSAGE)),
    });
  }

  protected providerName(provider: string): string {
    return providerName(provider);
  }

  protected submit(): void {
    if (this.busy()) {
      return;
    }
    clearServerErrors(this.form);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    this.errors.set([]);
    this.busy.set(true);
    this.service.complete(this.form.getRawValue()).subscribe({
      // The 201 set the refresh cookie: the start-up refresh loads the new Account.
      next: () => void this.auth.restoreSession().then(() => this.router.navigateByUrl(HOME_URL)),
      error: (error: unknown) => {
        this.busy.set(false);
        if (isExpired(error)) {
          this.expired.set(true);
          return;
        }
        this.errors.set(applyApiErrors(this.form, error));
      },
    });
  }
}
