import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Title } from '@angular/platform-browser';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../environments/environment';
import { OAuthPending } from '../api/linked-accounts.models';
import { USER } from '../api/testing/auth-fixtures';
import { routes } from '../app.routes';
import { authInterceptor } from '../auth/auth.interceptor';
import { AuthService } from '../auth/auth.service';
import { releaseLeaguesLoads } from '../leagues/testing/leagues-loads';
import { releaseLoginLoads } from '../login/testing/login-loads';
import { releaseTeamsLoads } from '../teams/testing/teams-loads';
import { DISCORD_PENDING, PENDING_URL } from './testing/signup-loads';

const BASE = environment.apiBaseUrl;
const COMPLETE_URL = `${BASE}/accounts/oauth/complete/`;
const EXPIRED = 'That sign-in took too long or was started in another browser. Try again.';
const EXPIRED_REPLY = {
  errors: [{ code: 'expired', message: EXPIRED, field: null }],
  meta: {},
};

describe('Account setup page', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    harness = await RouterTestingHarness.create();
  });

  afterEach(() => {
    // Signing in lands on the landing page, which reads the Teams and the active Leagues.
    releaseTeamsLoads();
    releaseLeaguesLoads();
    releaseLoginLoads();
    http.verify();
  });

  async function open(
    url = '/signup/complete',
    pending: OAuthPending | 'expired' = DISCORD_PENDING,
  ): Promise<void> {
    const nav = harness.navigateByUrl(url);
    await harness.fixture.whenStable();
    const req = http.expectOne(PENDING_URL);
    expect(req.request.method).toBe('GET');
    if (pending === 'expired') {
      req.flush(EXPIRED_REPLY, { status: 400, statusText: 'Bad Request' });
    } else {
      req.flush({ data: pending, meta: {} });
    }
    await nav;
    await harness.fixture.whenStable();
  }

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const squash = (s: string | null | undefined): string => (s ?? '').replace(/\s+/g, ' ').trim();
  const routerUrl = (): string => TestBed.inject(Router).url;
  const alert = (): string => squash(page().querySelector('[role="alert"]')?.textContent);

  function input(name: string): HTMLInputElement {
    const el = page().querySelector<HTMLInputElement>(`input[formcontrolname="${name}"]`);
    if (!el) throw new Error(`no ${name} input`);
    return el;
  }

  function field(name: string): HTMLElement | null {
    return input(name).closest('mat-form-field');
  }

  const FILLED = { username: 'nelly_k', email: 'nelly@example.com', invite: 'ABC123' };

  async function submit(values: Partial<typeof FILLED> = FILLED): Promise<void> {
    for (const [name, value] of Object.entries(values)) {
      input(name).value = value;
      input(name).dispatchEvent(new Event('input'));
    }
    const button = [...page().querySelectorAll('button')].find(
      (b) => squash(b.textContent) === 'Create account',
    );
    if (!button) throw new Error('no Create account button');
    button.click();
    await harness.fixture.whenStable();
  }

  it('is headed and titled Complete account setup', async () => {
    await open();
    expect(squash(page().querySelector('h1')?.textContent)).toBe('Complete account setup');
    expect(TestBed.inject(Title).getTitle()).toBe('Complete account setup - Laserforce Simulator');
  });

  it('names the provider and the identity', async () => {
    await open();
    expect(squash(page().textContent)).toContain('Signing up with Discord as Nelly.');
  });

  it('asks for Username, Email and Invite code, the email prefilled', async () => {
    await open();
    const order = [...page().querySelectorAll('input')].map((el) =>
      el.getAttribute('formcontrolname'),
    );
    expect(order).toEqual(['username', 'email', 'invite']);
    expect(input('email').value).toBe('nelly@example.com');
    expect(input('invite').value).toBe('');
  });

  it("carries the server's constraints on every control", async () => {
    await open();
    expect(input('username').required).toBe(true);
    expect(input('username').getAttribute('minlength')).toBe('3');
    expect(input('username').getAttribute('maxlength')).toBe('30');
    expect(input('username').getAttribute('pattern')).toBe('[A-Za-z0-9_\\-]{3,30}');
    expect(input('email').required).toBe(true);
    expect(input('email').type).toBe('email');
    expect(input('invite').required).toBe(true);
    expect(squash(field('invite')?.textContent)).toContain(
      'Registration is invite-only. Use the link or code you were sent.',
    );
  });

  it('prefills the invite code from ?invite=', async () => {
    await open('/signup/complete?invite=XYZ789');
    expect(input('invite').value).toBe('XYZ789');
  });

  it('leaves the email empty when the provider gave none (Steam)', async () => {
    await open('/signup/complete', { provider: 'steam', display_name: 'Gabe', email: null });
    expect(squash(page().textContent)).toContain('Signing up with Steam as Gabe.');
    expect(input('email').value).toBe('');
  });

  it('makes the Account, signs it in with the refresh cookie and lands on /', async () => {
    await open();
    await submit();
    const req = http.expectOne(COMPLETE_URL);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual(FILLED);
    req.flush(
      { data: { ...USER, has_password: false }, meta: {} },
      { status: 201, statusText: 'Created' },
    );
    await harness.fixture.whenStable();
    const refresh = http.expectOne(`${BASE}/token/refresh/`);
    expect(refresh.request.method).toBe('POST');
    refresh.flush({ data: { access: 'acc-1' }, meta: {} });
    await harness.fixture.whenStable();
    http.expectOne(`${BASE}/accounts/me/`).flush({ data: USER, meta: {} });
    await harness.fixture.whenStable();
    expect(TestBed.inject(AuthService).currentUser()).toEqual(USER);
    // The navigation starts once restoreSession's promise settles, after the flush above.
    await new Promise((resolve) => setTimeout(resolve));
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/');
    expect(TestBed.inject(AuthService).currentUser()).toEqual(USER);
  });

  it('refuses a malformed or empty form without sending', async () => {
    await open();
    await submit({ username: 'bo b', email: '', invite: '' });
    expect(squash(field('username')?.textContent)).toContain(
      'Use 3 to 30 letters, digits, _ or -.',
    );
    expect(squash(field('email')?.textContent)).toContain('Enter your email.');
    expect(squash(field('invite')?.textContent)).toContain(
      'An invite code is required to register.',
    );
    http.expectNone(COMPLETE_URL);
  });

  it('shows a server field error under its field', async () => {
    await open();
    await submit();
    const message =
      'An Account with this email already exists. Sign in with it and link Discord under Account.';
    http
      .expectOne(COMPLETE_URL)
      .flush(
        { errors: [{ code: 'email_taken', message, field: 'email' }], meta: {} },
        { status: 400, statusText: 'Bad Request' },
      );
    await harness.fixture.whenStable();
    expect(squash(field('email')?.textContent)).toContain(message);
    expect(routerUrl()).toBe('/signup/complete');
  });

  it('shows a 409 linked_elsewhere in the alert line', async () => {
    await open();
    await submit();
    const message = 'That Discord account is already linked to another Account.';
    http
      .expectOne(COMPLETE_URL)
      .flush(
        { errors: [{ code: 'linked_elsewhere', message, field: null }], meta: {} },
        { status: 409, statusText: 'Conflict' },
      );
    await harness.fixture.whenStable();
    expect(alert()).toBe(message);
  });

  it('shows an expired sign-up with a way back to sign in, and no form', async () => {
    await open('/signup/complete', 'expired');
    expect(alert()).toBe(EXPIRED);
    expect(page().querySelector('form')).toBeNull();
    const link = [...page().querySelectorAll('a')].find((a) => a.getAttribute('href') === '/login');
    expect(link).toBeDefined();
  });

  it('turns to the expired state when complete finds the sign-up gone', async () => {
    await open();
    await submit();
    http.expectOne(COMPLETE_URL).flush(EXPIRED_REPLY, { status: 400, statusText: 'Bad Request' });
    await harness.fixture.whenStable();
    expect(alert()).toBe(EXPIRED);
    expect(page().querySelector('form')).toBeNull();
  });
});
