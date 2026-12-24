// Login screen spec helpers. Imported only by *.spec.ts files.
import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { environment } from '../../../environments/environment';

/**
 * Releases the GET the login screen sends when it loads (`accounts/oauth/providers/`, UX-03d),
 * for specs that land on `/login` but test something else (a guard's redirect, sign-out).
 * Call before `http.verify()`.
 */
export function releaseLoginLoads(): void {
  TestBed.inject(HttpTestingController).match(
    (req) =>
      req.method === 'GET' && req.url === `${environment.apiBaseUrl}/accounts/oauth/providers/`,
  );
}
