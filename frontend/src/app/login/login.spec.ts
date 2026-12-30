import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../environments/environment';
import { USER } from '../api/testing/auth-fixtures';
import { releaseLeaguesLoads } from '../leagues/testing/leagues-loads';
import { releaseTeamsLoads } from '../teams/testing/teams-loads';
import { routes } from '../app.routes';
import { authInterceptor } from '../auth/auth.interceptor';
import { OAuthProvider } from '../api/linked-accounts.models';
import { BROWSER_LOCATION } from '../shared/browser-location';
import { releaseLoginLoads } from './testing/login-loads';

const BASE = environment.apiBaseUrl;
const PROVIDERS_URL = `${BASE}/accounts/oauth/providers/`;
const PROVIDERS: OAuthProvider[] = [
  { id: 'discord', name: 'Discord' },
  { id: 'steam', name: 'Steam' },
];
const INVALID = {
  errors: [
    {
      code: 'no_active_account',
      message: 'No active account found with the given credentials',
      field: null,
    },
  ],
  meta: {},
};

describe('Login page', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;
  let assigned: string[];

  beforeEach(async () => {
    assigned = [];
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: BROWSER_LOCATION, useValue: { assign: (to: string) => assigned.push(to) } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    harness = await RouterTestingHarness.create();
  });

  afterEach(() => {
    // The provider list (UX-03d), for tests that never answer it.
    releaseLoginLoads();
    releaseTeamsLoads();
    // The landing page (HOME_URL, spec #460) reads the active Leagues.
    releaseLeaguesLoads();
    http.verify();
  });

  const routerUrl = (): string => TestBed.inject(Router).url;
  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;

  function input(name: string): HTMLInputElement {
    const el = page().querySelector<HTMLInputElement>(`input[formcontrolname="${name}"]`);
    if (!el) throw new Error(`no ${name} input`);
    return el;
  }

  async function submit(email: string, password: string): Promise<void> {
    input('email').value = email;
    input('email').dispatchEvent(new Event('input'));
    input('password').value = password;
    input('password').dispatchEvent(new Event('input'));
    const button = [...page().querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === 'Sign in',
    );
    if (!button) throw new Error('no Sign in button');
    button.click();
    await harness.fixture.whenStable();
  }

  async function answerSignIn(): Promise<void> {
    const token = http.expectOne(`${BASE}/token/`);
    token.flush({ data: { access: 'acc-1' }, meta: {} });
    http.expectOne(`${BASE}/accounts/me/`).flush({ data: USER, meta: {} });
    await harness.fixture.whenStable();
  }

  it('has an Email and a Password field and a Sign in button', async () => {
    await harness.navigateByUrl('/login');
    expect(page().textContent).toContain('Email');
    expect(page().textContent).toContain('Password');
    expect(input('password').type).toBe('password');
  });

  it('sends the email and password to token/', async () => {
    await harness.navigateByUrl('/login');
    await submit('ann@example.com', 'Secret-123');
    const req = http.expectOne(`${BASE}/token/`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ email: 'ann@example.com', password: 'Secret-123' });
    req.flush({ data: { access: 'acc-1' }, meta: {} });
    http.expectOne(`${BASE}/accounts/me/`).flush({ data: USER, meta: {} });
    await harness.fixture.whenStable();
  });

  // HOME_URL is the landing page since spec #460 (it was /teams).
  it('lands on / after signing in when there is no returnUrl', async () => {
    await harness.navigateByUrl('/login');
    await submit('ann@example.com', 'Secret-123');
    await answerSignIn();
    expect(routerUrl()).toBe('/');
  });

  it('returns to the returnUrl after signing in', async () => {
    await harness.navigateByUrl('/login?returnUrl=%2Fteams%2F3%2Fslots');
    await submit('ann@example.com', 'Secret-123');
    await answerSignIn();
    expect(routerUrl()).toBe('/teams/3/slots');
  });

  // Each would resolve to a real screen (/teams/new) if it were used as-is. The fallback is
  // HOME_URL, the landing page since spec #460 (it was /teams).
  it.each(['https://evil.example.com/teams/new', '//teams/new', '/\\teams/new', 'teams/new'])(
    'ignores a returnUrl that is not an in-app path (%s) and lands on /',
    async (returnUrl) => {
      await harness.navigateByUrl(`/login?returnUrl=${encodeURIComponent(returnUrl)}`);
      await submit('ann@example.com', 'Secret-123');
      await answerSignIn();
      expect(routerUrl()).toBe('/');
    },
  );

  it('shows "Invalid email or password." when the sign-in fails, and stays on /login', async () => {
    await harness.navigateByUrl('/login?returnUrl=%2Fteams');
    await submit('ann@example.com', 'wrong');
    http.expectOne(`${BASE}/token/`).flush(INVALID, { status: 401, statusText: 'Unauthorized' });
    await harness.fixture.whenStable();
    expect(page().textContent).toContain('Invalid email or password.');
    expect(routerUrl()).toBe('/login?returnUrl=%2Fteams');
  });

  it('links to the register page', async () => {
    await harness.navigateByUrl('/login');
    const link = [...page().querySelectorAll('a')].find(
      (a) => a.textContent?.trim() === 'Create an account',
    );
    expect(link?.getAttribute('href')).toBe('/register');
  });

  it('lets someone without an account go to the shared games', async () => {
    await harness.navigateByUrl('/login');
    const link = [...page().querySelectorAll('a')].find(
      (a) => a.textContent?.trim() === 'Join a game without an account',
    );
    expect(link?.getAttribute('href')).toBe('/play');
  });

  it('shows no "Account created" notice on a plain visit', async () => {
    await harness.navigateByUrl('/login');
    expect(page().textContent).not.toContain('Account created');
  });

  describe('Sign in with a provider (UX-03d)', () => {
    async function openWith(providers: OAuthProvider[], url = '/login'): Promise<void> {
      await harness.navigateByUrl(url);
      http.expectOne(PROVIDERS_URL).flush({ data: providers, meta: {} });
      await harness.fixture.whenStable();
    }

    const providerButtons = (): HTMLButtonElement[] =>
      [...page().querySelectorAll<HTMLButtonElement>('button')].filter((b) =>
        b.textContent?.trim().startsWith('Sign in with '),
      );
    const divider = (): Element | null => page().querySelector('.auth-card__divider');
    const alert = (): string | undefined =>
      page().querySelector('[role="alert"]')?.textContent?.trim();

    it('shows one Sign in with <Name> button per provider, below a divider', async () => {
      await openWith(PROVIDERS);
      expect(providerButtons().map((b) => b.textContent?.trim())).toEqual([
        'Sign in with Discord',
        'Sign in with Steam',
      ]);
      expect(divider()).not.toBeNull();
      // Below the form, not inside it.
      expect(page().querySelector('form')?.contains(providerButtons()[0])).toBe(false);
    });

    it('shows no buttons and no divider when no provider is configured', async () => {
      await openWith([]);
      expect(providerButtons()).toEqual([]);
      expect(divider()).toBeNull();
    });

    it('shows no buttons and no error when the provider list fails to load', async () => {
      await harness.navigateByUrl('/login');
      http
        .expectOne(PROVIDERS_URL)
        .flush({ errors: [], meta: {} }, { status: 500, statusText: 'Server Error' });
      await harness.fixture.whenStable();
      expect(providerButtons()).toEqual([]);
      expect(divider()).toBeNull();
      expect(alert()).toBeUndefined();
    });

    it('starts a sign-in and leaves for the provider', async () => {
      await openWith(PROVIDERS);
      providerButtons()[1].click();
      const start = http.expectOne(`${BASE}/accounts/oauth/steam/start/`);
      expect(start.request.method).toBe('POST');
      expect(start.request.body).toEqual({ purpose: 'signin' });
      start.flush({ data: { url: 'https://steamcommunity.com/openid/login?x=1' }, meta: {} });
      await harness.fixture.whenStable();
      expect(assigned).toEqual(['https://steamcommunity.com/openid/login?x=1']);
    });

    it('disables the provider buttons while a start is in flight', async () => {
      await openWith(PROVIDERS);
      providerButtons()[0].click();
      await harness.fixture.whenStable();
      expect(providerButtons().map((b) => b.disabled)).toEqual([true, true]);
      providerButtons()[1].click();
      http.expectOne(`${BASE}/accounts/oauth/discord/start/`);
      http.expectNone(`${BASE}/accounts/oauth/steam/start/`);
    });

    it('shows an error and re-enables the buttons when the start fails', async () => {
      await openWith(PROVIDERS);
      providerButtons()[0].click();
      http
        .expectOne(`${BASE}/accounts/oauth/discord/start/`)
        .flush(
          { errors: [{ code: 'not_found', message: 'Not found.', field: null }], meta: {} },
          { status: 404, statusText: 'Not Found' },
        );
      await harness.fixture.whenStable();
      expect(alert()).toBe('Not found.');
      expect(providerButtons().map((b) => b.disabled)).toEqual([false, false]);
      expect(assigned).toEqual([]);
    });

    it.each([
      ['inactive', 'discord', 'No active account found with the given credentials'],
      [
        'expired',
        'google',
        'That sign-in took too long or was started in another browser. Try again.',
      ],
      ['cancelled', 'steam', 'Steam sign-in was cancelled.'],
    ])('shows ?error=%s&provider=%s in the alert slot', async (code, provider, message) => {
      await openWith(PROVIDERS, `/login?error=${code}&provider=${provider}`);
      expect(alert()).toBe(message);
    });

    it('a password sign-in attempt clears the callback error', async () => {
      await openWith(PROVIDERS, '/login?error=cancelled&provider=steam');
      await submit('ann@example.com', 'wrong');
      expect(alert()).toBeUndefined();
      http.expectOne(`${BASE}/token/`).flush(INVALID, { status: 401, statusText: 'Unauthorized' });
      await harness.fixture.whenStable();
      expect(alert()).toBe('Invalid email or password.');
    });
  });

  it('shows the same message when the server cannot be reached', async () => {
    await harness.navigateByUrl('/login');
    await submit('ann@example.com', 'Secret-123');
    http.expectOne(`${BASE}/token/`).error(new ProgressEvent('error'), { status: 0 });
    await harness.fixture.whenStable();
    expect(page().textContent).toContain('Invalid email or password.');
  });
});
