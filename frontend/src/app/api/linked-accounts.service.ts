import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { User } from '../auth/user';
import { ApiClient } from './api-client';
import {
  LinkedIdentity,
  OAuthPending,
  OAuthProvider,
  OAuthPurpose,
  OAuthStart,
  ProviderSignupInput,
} from './linked-accounts.models';

/** UX-03 (ADR-0052): the providers, starting a round trip, and the Account's own links. */
@Injectable({ providedIn: 'root' })
export class LinkedAccountsService {
  private readonly api = inject(ApiClient);

  /** The configured providers, in the server's order; `[]` in the Desktop App. */
  providers(): Observable<OAuthProvider[]> {
    return this.api.get<OAuthProvider[]>('accounts/oauth/providers/');
  }

  /** Starts a round trip; the reply's `url` is where the browser goes next. */
  start(provider: string, purpose: OAuthPurpose): Observable<OAuthStart> {
    return this.api.post<OAuthStart>(`accounts/oauth/${provider}/start/`, { purpose });
  }

  /** UX-03e: the pending sign-up; a 400 `expired` when there is none. */
  pending(): Observable<OAuthPending> {
    return this.api.get<OAuthPending>('accounts/oauth/pending/');
  }

  /**
   * UX-03e: makes the Account from the pending sign-up. The 201 sets the refresh cookie, so the
   * caller signs in with `AuthService.restoreSession()`.
   */
  complete(body: ProviderSignupInput): Observable<User> {
    return this.api.post<User>('accounts/oauth/complete/', body);
  }

  links(): Observable<LinkedIdentity[]> {
    return this.api.get<LinkedIdentity[]>('accounts/links/');
  }

  /** 204; a 409 `last_sign_in_method` carries the message to show. */
  unlink(provider: string): Observable<void> {
    return this.api.delete(`accounts/links/${provider}/`);
  }
}
