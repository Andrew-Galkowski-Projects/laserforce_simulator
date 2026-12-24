// Account setup spec helpers. Imported only by *.spec.ts files.
import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { OAuthPending } from '../../api/linked-accounts.models';

export const PENDING_URL = `${environment.apiBaseUrl}/accounts/oauth/pending/`;

export const DISCORD_PENDING: OAuthPending = {
  provider: 'discord',
  display_name: 'Nelly',
  email: 'nelly@example.com',
};

/**
 * Releases the GET the account setup screen sends when it loads (`accounts/oauth/pending/`,
 * UX-03e), for specs that land on `/signup/complete` but test something else (a route's title).
 * Call before `http.verify()`.
 */
export function releaseSignupLoads(): void {
  TestBed.inject(HttpTestingController).match(
    (req) => req.method === 'GET' && req.url === PENDING_URL,
  );
}
