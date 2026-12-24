import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MATERIAL_ANIMATIONS } from '@angular/material/core';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../../environments/environment';
import { signIn } from '../../api/testing/auth-fixtures';
import { LinkedIdentity, OAuthProvider } from '../../api/linked-accounts.models';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';
import { BROWSER_LOCATION } from '../../shared/browser-location';
import { DISCORD_LINK, PROVIDERS } from '../testing/account-loads';

const BASE = environment.apiBaseUrl;
const PROVIDERS_URL = `${BASE}/accounts/oauth/providers/`;
const LINKS_URL = `${BASE}/accounts/links/`;

describe('Account page: Linked accounts', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;
  let assigned: string[];

  async function open(
    url = '/account',
    providers: OAuthProvider[] = PROVIDERS,
    links: LinkedIdentity[] = [DISCORD_LINK],
  ): Promise<void> {
    assigned = [];
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: BROWSER_LOCATION, useValue: { assign: (to: string) => assigned.push(to) } },
        // jsdom fires no animationend, so a dialog would never finish closing.
        { provide: MATERIAL_ANIMATIONS, useValue: { animationsDisabled: true } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn();
    harness = await RouterTestingHarness.create();
    const nav = harness.navigateByUrl(url);
    await harness.fixture.whenStable();
    http.expectOne(PROVIDERS_URL).flush({ data: providers, meta: {} });
    http.expectOne(LINKS_URL).flush({ data: links, meta: {} });
    await nav;
    await harness.fixture.whenStable();
  }

  afterEach(() => {
    document.querySelector('.cdk-overlay-container')?.remove();
    http.verify();
  });

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const squash = (s: string | null | undefined): string => (s ?? '').replace(/\s+/g, ' ').trim();
  const card = (): HTMLElement | null => page().querySelector('.linked-accounts');
  const rows = (): string[] =>
    [...page().querySelectorAll('.linked-accounts__row')].map((row) =>
      squash(row.querySelector('.linked-accounts__state')?.textContent),
    );
  const dialog = (): HTMLElement | null => document.querySelector('mat-dialog-container');

  function rowButton(provider: string, label: string): HTMLButtonElement {
    const row = page().querySelector(`.linked-accounts__row[data-provider="${provider}"]`);
    const button = [...(row?.querySelectorAll('button') ?? [])].find(
      (b) => squash(b.textContent) === label,
    );
    if (!button) throw new Error(`no ${label} button for ${provider}`);
    return button;
  }

  function dialogButton(label: string): HTMLButtonElement {
    const button = [...(dialog()?.querySelectorAll('button') ?? [])].find(
      (b) => squash(b.textContent) === label,
    );
    if (!button) throw new Error(`no ${label} button in the dialog`);
    return button;
  }

  async function click(button: HTMLButtonElement): Promise<void> {
    button.click();
    await harness.fixture.whenStable();
  }

  const alert = (): string => squash(page().querySelector('[role="alert"]')?.textContent);
  const status = (): string => squash(page().querySelector('[role="status"]')?.textContent);

  it('is headed Account', async () => {
    await open();
    expect(squash(page().querySelector('h1')?.textContent)).toBe('Account');
  });

  it('shows each configured provider with its state as text', async () => {
    await open();
    expect(squash(card()?.querySelector('h2')?.textContent)).toBe('Linked accounts');
    expect(rows()).toEqual(['Discord · Nelly', 'Google · Not linked']);
    expect(rowButton('discord', 'Unlink')).toBeDefined();
    expect(rowButton('google', 'Link')).toBeDefined();
  });

  it('hides the card when no provider is configured', async () => {
    await open('/account', [], []);
    expect(card()).toBeNull();
    expect(squash(page().querySelector('h1')?.textContent)).toBe('Account');
  });

  it('lists only configured providers, even with a link to another one', async () => {
    await open('/account', [PROVIDERS[1]], [DISCORD_LINK]);
    expect(rows()).toEqual(['Google · Not linked']);
  });

  it('starts a link and sends the browser to the provider', async () => {
    await open();
    await click(rowButton('google', 'Link'));
    const req = http.expectOne(`${BASE}/accounts/oauth/google/start/`);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ purpose: 'link' });
    req.flush({ data: { url: 'https://accounts.google.com/o/oauth2/v2/auth?x=1' }, meta: {} });
    await harness.fixture.whenStable();
    expect(assigned).toEqual(['https://accounts.google.com/o/oauth2/v2/auth?x=1']);
  });

  it('shows the server message when a link cannot start', async () => {
    await open();
    await click(rowButton('google', 'Link'));
    http
      .expectOne(`${BASE}/accounts/oauth/google/start/`)
      .flush(
        { errors: [{ code: 'not_found', message: 'Not found.', field: null }], meta: {} },
        { status: 404, statusText: 'Not Found' },
      );
    await harness.fixture.whenStable();
    expect(alert()).toBe('Not found.');
    expect(assigned).toEqual([]);
  });

  it('asks before unlinking, and sends nothing on Cancel', async () => {
    await open();
    await click(rowButton('discord', 'Unlink'));
    expect(squash(dialog()?.textContent)).toContain(
      'Unlink Discord? You will no longer be able to sign in with it.',
    );
    await click(dialogButton('Cancel'));
    expect(dialog()).toBeNull();
    http.expectNone(`${BASE}/accounts/links/discord/`);
    expect(rows()).toEqual(['Discord · Nelly', 'Google · Not linked']);
  });

  it('unlinks on confirm and shows the row as not linked', async () => {
    await open();
    await click(rowButton('discord', 'Unlink'));
    await click(dialogButton('Unlink'));
    const req = http.expectOne(`${BASE}/accounts/links/discord/`);
    expect(req.request.method).toBe('DELETE');
    req.flush(null, { status: 204, statusText: 'No Content' });
    await harness.fixture.whenStable();
    expect(rows()).toEqual(['Discord · Not linked', 'Google · Not linked']);
    expect(rowButton('discord', 'Link')).toBeDefined();
  });

  it('shows a refused unlink and keeps the row', async () => {
    await open();
    await click(rowButton('discord', 'Unlink'));
    await click(dialogButton('Unlink'));
    const message = 'Set a password or link another account before unlinking Discord.';
    http
      .expectOne(`${BASE}/accounts/links/discord/`)
      .flush(
        { errors: [{ code: 'last_sign_in_method', message, field: null }], meta: {} },
        { status: 409, statusText: 'Conflict' },
      );
    await harness.fixture.whenStable();
    expect(alert()).toBe(message);
    expect(rows()).toEqual(['Discord · Nelly', 'Google · Not linked']);
  });

  it('says a provider was linked', async () => {
    await open('/account?linked=discord');
    expect(status()).toBe('Discord linked.');
    expect(alert()).toBe('');
  });

  it.each([
    ['cancelled', 'Discord sign-in was cancelled.'],
    ['expired', 'That sign-in took too long or was started in another browser. Try again.'],
    ['provider', 'Could not reach Discord. Try again.'],
    ['linked_elsewhere', 'That Discord account is already linked to another Account.'],
    ['already_linked', 'This Account already has a Discord account linked. Unlink it first.'],
  ])('shows the %s error from the callback', async (code, message) => {
    await open(`/account?error=${code}&provider=discord`);
    expect(alert()).toBe(message);
    expect(status()).toBe('');
  });

  it('names the provider of the error, not the first one', async () => {
    await open('/account?error=provider&provider=google');
    expect(alert()).toBe('Could not reach Google. Try again.');
  });

  it('shows a load failure in place of the rows', async () => {
    assigned = [];
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn();
    harness = await RouterTestingHarness.create();
    const nav = harness.navigateByUrl('/account');
    await harness.fixture.whenStable();
    http.expectOne(PROVIDERS_URL).error(new ProgressEvent('error'), { status: 0 });
    http.match(LINKS_URL);
    await nav;
    await harness.fixture.whenStable();
    expect(alert()).toBe('Could not reach the server.');
    expect(rows()).toEqual([]);
  });
});
