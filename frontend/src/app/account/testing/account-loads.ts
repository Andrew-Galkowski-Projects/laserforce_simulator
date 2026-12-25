// Account screen spec helpers. Imported only by *.spec.ts files.
import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';
import { LinkedIdentity, OAuthProvider } from '../../api/linked-accounts.models';

export const PROVIDERS: OAuthProvider[] = [
  { id: 'discord', name: 'Discord' },
  { id: 'google', name: 'Google' },
];

export const DISCORD_LINK: LinkedIdentity = {
  provider: 'discord',
  display_name: 'Nelly',
  linked_at: '2026-12-23T10:00:00Z',
};

/**
 * Releases the GETs the Account screen sends when it loads (`oauth/providers/`, `links/`), for
 * specs that only check routing or the shell. Call before `http.verify()`.
 */
export function releaseAccountLoads(): void {
  TestBed.inject(HttpTestingController).match(
    (req) =>
      req.method === 'GET' &&
      (req.url === `${environment.apiBaseUrl}/accounts/oauth/providers/` ||
        req.url === `${environment.apiBaseUrl}/accounts/links/`),
  );
}
