import { ApplicationInitStatus } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { environment } from '../../environments/environment';
import { USER } from '../api/testing/auth-fixtures';
import { provideAuthInitializer } from './auth.initializer';
import { authInterceptor } from './auth.interceptor';
import { AuthService } from './auth.service';

const BASE = environment.apiBaseUrl;

/**
 * The app's start-up refresh. A provider sign-in (UX-03d) and the Launch code both land on `/`
 * with only the httpOnly refresh cookie set: this refresh is what signs the person in.
 */
describe('provideAuthInitializer', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        provideAuthInitializer(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('signs in on load when the refresh cookie is good', async () => {
    const done = TestBed.inject(ApplicationInitStatus).donePromise;
    const refresh = http.expectOne(`${BASE}/token/refresh/`);
    expect(refresh.request.method).toBe('POST');
    // The cookie is httpOnly: the browser sends it only on a credentialed request.
    expect(refresh.request.withCredentials).toBe(true);
    refresh.flush({ data: { access: 'acc-r' }, meta: {} });
    await Promise.resolve();
    http.expectOne(`${BASE}/accounts/me/`).flush({ data: USER, meta: {} });
    await done;
    expect(TestBed.inject(AuthService).currentUser()).toEqual(USER);
  });

  it('starts signed out when there is no refresh cookie', async () => {
    const done = TestBed.inject(ApplicationInitStatus).donePromise;
    http
      .expectOne(`${BASE}/token/refresh/`)
      .flush(
        { errors: [{ code: 'not_authenticated', message: 'No cookie.', field: null }], meta: {} },
        { status: 401, statusText: 'Unauthorized' },
      );
    await done;
    expect(TestBed.inject(AuthService).isSignedIn()).toBe(false);
  });
});
