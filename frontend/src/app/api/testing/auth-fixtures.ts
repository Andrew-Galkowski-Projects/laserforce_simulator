// Shared spec fixtures for a signed-in Account. Imported only by *.spec.ts files.
import { TestBed } from '@angular/core/testing';
import { HttpTestingController } from '@angular/common/http/testing';
import { firstValueFrom } from 'rxjs';
import { environment } from '../../../environments/environment';
import { AuthService } from '../../auth/auth.service';
import { User } from '../../auth/user';
import { Player } from '../players.models';
import { PROFILE, STATS } from './player-fixtures';

export const USER: User = {
  id: 1,
  email: 'ann@example.com',
  date_joined: '2026-10-01T09:00:00Z',
  is_staff: false,
  self_insert: null,
  desktop: false,
  desktop_notice: null,
  desktop_version: null,
  // UX-03: an Account from before the Username, so the header falls back to the email.
  username: null,
  has_password: true,
};

/** UX-03: `USER` once it has set a Username. */
export const NAMED_USER: User = { ...USER, username: 'annie_k' };

/**
 * The Desktop App's Local Account (DESK-01): `desktop` hides the Account screens. A local build
 * reports its version as `dev` (DESK-04).
 */
export const DESKTOP_USER: User = {
  ...USER,
  email: 'local@desktop.invalid',
  desktop: true,
  desktop_version: 'dev',
};

/** A Player on Team 3, to link as `USER`'s Self-insert. */
export const SELF_INSERT: Player = {
  id: 9,
  team: 3,
  name: 'Dan',
  preferred_roles: ['medic'],
  ...PROFILE,
  ...STATS,
};

/**
 * Signs `user` in the way the app does (`token/` then `accounts/me/`), answering both requests.
 * Needs `provideHttpClientTesting()` in the TestBed.
 */
export async function signIn(user: User = USER): Promise<void> {
  const http = TestBed.inject(HttpTestingController);
  const result = firstValueFrom(TestBed.inject(AuthService).login(user.email, 'pw'));
  http.expectOne(`${environment.apiBaseUrl}/token/`).flush({ data: { access: 'acc-1' }, meta: {} });
  http.expectOne(`${environment.apiBaseUrl}/accounts/me/`).flush({ data: user, meta: {} });
  await result;
}
