import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiClient } from './api-client';
import { LinkedIdentity, OAuthProvider, OAuthPurpose, OAuthStart } from './linked-accounts.models';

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

  links(): Observable<LinkedIdentity[]> {
    return this.api.get<LinkedIdentity[]>('accounts/links/');
  }

  /** 204; a 409 `last_sign_in_method` carries the message to show. */
  unlink(provider: string): Observable<void> {
    return this.api.delete(`accounts/links/${provider}/`);
  }
}
