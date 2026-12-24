import { Component, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatError, MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { OAuthProvider } from '../api/linked-accounts.models';
import { LinkedAccountsService } from '../api/linked-accounts.service';
import { APP_TITLE } from '../app-title';
import { HOME_URL } from '../auth/auth.guard';
import { AuthService } from '../auth/auth.service';
import { oauthErrorMessage } from '../auth/oauth-messages';
import { apiMessage } from '../shared/api-message';
import { BROWSER_LOCATION } from '../shared/browser-location';
import { GENERIC_ERROR_MESSAGE } from '../shared/form-errors';

/** The navigation state `/login` reads (`Router.navigateByUrl(url, { state })`). */
export interface LoginNavigationState {
  /** Set by `/register` when the Account was created but signing it in failed. */
  registered?: boolean;
}

export const REGISTERED_STATE: LoginNavigationState = { registered: true };

/**
 * The sign-in page (the only route open to a signed-out visitor). Below the form, one
 * `Sign in with <Name>` button per configured provider (UX-03d, spec #643); a provider callback
 * that fails lands back here with `?error=<code>&provider=<p>`. A successful one lands on `/`
 * with the refresh cookie set, and the start-up refresh (`provideAuthInitializer`) signs in.
 */
@Component({
  imports: [ReactiveFormsModule, RouterLink, MatButton, MatError, MatFormField, MatInput, MatLabel],
  selector: 'app-login',
  styleUrl: '../shared/auth-card.scss',
  templateUrl: './login.html',
})
export class Login {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly linkedAccounts = inject(LinkedAccountsService);
  private readonly location = inject(BROWSER_LOCATION);

  protected readonly title = APP_TITLE;
  protected readonly registered =
    (this.router.currentNavigation()?.extras.state as LoginNavigationState | undefined)
      ?.registered === true;
  protected readonly error = signal<string | null>(null);
  protected readonly busy = signal(false);
  protected readonly providers = signal<OAuthProvider[]>([]);
  protected readonly starting = signal(false);
  protected readonly form = inject(NonNullableFormBuilder).group({
    email: ['', [Validators.required]],
    password: ['', [Validators.required]],
  });

  constructor() {
    const query = this.route.snapshot.queryParamMap;
    const code = query.get('error');
    if (code) {
      this.error.set(oauthErrorMessage(code, query.get('provider') ?? ''));
    }
    // A list that fails to load just shows no buttons: password sign-in still works.
    this.linkedAccounts.providers().subscribe({
      next: (providers) => this.providers.set(providers),
      error: () => this.providers.set([]),
    });
  }

  protected signInWith(provider: OAuthProvider): void {
    if (this.starting()) return;
    this.starting.set(true);
    this.error.set(null);
    this.linkedAccounts.start(provider.id, 'signin').subscribe({
      // The buttons stay disabled: the page is leaving for the provider.
      next: ({ url }) => this.location.assign(url),
      error: (failure: unknown) => {
        this.starting.set(false);
        this.error.set(apiMessage(failure, GENERIC_ERROR_MESSAGE));
      },
    });
  }

  protected submit(): void {
    if (this.busy()) {
      return;
    }
    const { email, password } = this.form.getRawValue();
    this.error.set(null);
    this.busy.set(true);
    this.auth.login(email, password).subscribe({
      next: () => void this.router.navigateByUrl(this.returnUrl()),
      error: () => {
        this.busy.set(false);
        this.error.set('Invalid email or password.');
      },
    });
  }

  /** The `returnUrl` query param when it is an in-app path (`/x`, never `//x` or `/\x`). */
  private returnUrl(): string {
    const url = this.route.snapshot.queryParamMap.get('returnUrl');
    return url && /^\/(?![/\\])/.test(url) ? url : HOME_URL;
  }
}
