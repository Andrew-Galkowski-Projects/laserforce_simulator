import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MATERIAL_ANIMATIONS } from '@angular/material/core';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../../environments/environment';
import { NAMED_USER, USER, signIn } from '../../api/testing/auth-fixtures';
import { User } from '../../auth/user';
import { LinkedIdentity, OAuthProvider } from '../../api/linked-accounts.models';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';
import { AuthService } from '../../auth/auth.service';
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

describe('Account page: Username', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;

  async function open(user: User = USER): Promise<void> {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn(user);
    harness = await RouterTestingHarness.create();
    const nav = harness.navigateByUrl('/account');
    await harness.fixture.whenStable();
    http.expectOne(PROVIDERS_URL).flush({ data: PROVIDERS, meta: {} });
    http.expectOne(LINKS_URL).flush({ data: [], meta: {} });
    await nav;
    await harness.fixture.whenStable();
  }

  afterEach(() => http.verify());

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const squash = (s: string | null | undefined): string => (s ?? '').replace(/\s+/g, ' ').trim();
  const card = (): HTMLElement | null => page().querySelector('.username-card');
  const field = (): HTMLElement | null => card()?.querySelector('mat-form-field') ?? null;
  // jsdom has no matchMedia, so the header shows the narrow icon: the name's initial.
  const headerButton = (): HTMLElement | null =>
    (harness.fixture.nativeElement as HTMLElement).querySelector(
      'header button[aria-label="Account"]',
    );

  function input(): HTMLInputElement {
    const el = card()?.querySelector<HTMLInputElement>('input[formcontrolname="username"]');
    if (!el) throw new Error('no username input');
    return el;
  }

  async function save(value: string): Promise<void> {
    input().value = value;
    input().dispatchEvent(new Event('input'));
    const button = [...(card()?.querySelectorAll('button') ?? [])].find(
      (b) => squash(b.textContent) === 'Save',
    );
    if (!button) throw new Error('no Save button');
    button.click();
    await harness.fixture.whenStable();
  }

  it('shows a Username card above Linked accounts, holding the current Username', async () => {
    await open(NAMED_USER);
    expect(squash(card()?.querySelector('h2')?.textContent)).toBe('Username');
    const headings = [...page().querySelectorAll('h2')].map((h) => squash(h.textContent));
    expect(headings).toEqual(['Username', 'Linked accounts', 'Password']);
    expect(input().value).toBe('annie_k');
    expect(input().required).toBe(true);
    expect(input().getAttribute('minlength')).toBe('3');
    expect(input().getAttribute('maxlength')).toBe('30');
    expect(input().getAttribute('pattern')).toBe('[A-Za-z0-9_\\-]{3,30}');
  });

  it('starts empty for an Account with no Username', async () => {
    await open();
    expect(input().value).toBe('');
  });

  it('saves with PATCH me and the header shows the new Username', async () => {
    await open();
    await save('New_Name-1');
    const req = http.expectOne(`${BASE}/accounts/me/`);
    expect(req.request.method).toBe('PATCH');
    expect(req.request.body).toEqual({ username: 'New_Name-1' });
    req.flush({ data: { ...USER, username: 'New_Name-1' }, meta: {} });
    await harness.fixture.whenStable();
    expect(squash(card()?.querySelector('[role="status"]')?.textContent)).toBe('Username saved.');
    expect(squash(headerButton()?.textContent)).toBe('N');
    expect(headerButton()?.getAttribute('title')).toBe(USER.email);
  });

  it('shows a taken Username under the field and keeps the header', async () => {
    await open();
    await save('Bob');
    http.expectOne(`${BASE}/accounts/me/`).flush(
      {
        errors: [{ code: 'unique', message: 'That username is taken.', field: 'username' }],
        meta: {},
      },
      { status: 400, statusText: 'Bad Request' },
    );
    await harness.fixture.whenStable();
    expect(squash(field()?.textContent)).toContain('That username is taken.');
    expect(card()?.querySelector('[role="status"]')).toBeNull();
    expect(squash(headerButton()?.textContent)).toBe('A');
  });

  it('refuses a malformed or empty Username without sending', async () => {
    await open();
    for (const bad of ['bo b', 'bo', 'b'.repeat(31)]) {
      await save(bad);
      expect(squash(field()?.textContent)).toContain('Use 3 to 30 letters, digits, _ or -.');
    }
    await save('');
    expect(squash(field()?.textContent)).toContain('Choose a username.');
    http.expectNone(`${BASE}/accounts/me/`);
  });

  it('shows an error that belongs to no field in its alert line (Username)', async () => {
    await open();
    await save('Fine_name');
    http.expectOne(`${BASE}/accounts/me/`).error(new ProgressEvent('error'), { status: 0 });
    await harness.fixture.whenStable();
    expect(squash(card()?.querySelector('[role="alert"]')?.textContent)).toBe(
      'Could not reach the server.',
    );
  });
});

describe('Account page: Password', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;
  const NO_PASSWORD: User = { ...USER, has_password: false };
  const SET_URL = `${BASE}/accounts/me/password/set/`;
  const NEW = 'Brand-New-Passw0rd-2';

  async function open(user: User = USER): Promise<void> {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn(user);
    harness = await RouterTestingHarness.create();
    const nav = harness.navigateByUrl('/account');
    await harness.fixture.whenStable();
    http.expectOne(PROVIDERS_URL).flush({ data: PROVIDERS, meta: {} });
    http.expectOne(LINKS_URL).flush({ data: [], meta: {} });
    await nav;
    await harness.fixture.whenStable();
  }

  afterEach(() => http.verify());

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const squash = (s: string | null | undefined): string => (s ?? '').replace(/\s+/g, ' ').trim();
  const card = (): HTMLElement | null => page().querySelector('.password-card');

  function input(name: string): HTMLInputElement {
    const el = card()?.querySelector<HTMLInputElement>(`input[formcontrolname="${name}"]`);
    if (!el) throw new Error(`no ${name} input`);
    return el;
  }

  async function setPassword(first: string, second: string): Promise<void> {
    for (const [name, value] of [
      ['new_password1', first],
      ['new_password2', second],
    ]) {
      input(name).value = value;
      input(name).dispatchEvent(new Event('input'));
    }
    const button = [...(card()?.querySelectorAll('button') ?? [])].find(
      (b) => squash(b.textContent) === 'Set password',
    );
    if (!button) throw new Error('no Set password button');
    button.click();
    await harness.fixture.whenStable();
  }

  const changeLink = (): HTMLAnchorElement | undefined =>
    [...(card()?.querySelectorAll('a') ?? [])].find(
      (a) => squash(a.textContent) === 'Change password',
    );

  it('links to Change password for an Account with a password', async () => {
    await open();
    expect(squash(card()?.querySelector('h2')?.textContent)).toBe('Password');
    expect(changeLink()?.getAttribute('href')).toBe('/account/password');
    expect(card()?.querySelector('form')).toBeNull();
  });

  it('offers Set a password, new and confirm, for an Account with none', async () => {
    await open(NO_PASSWORD);
    expect(changeLink()).toBeUndefined();
    expect(squash(card()?.textContent)).toContain('Set a password');
    for (const name of ['new_password1', 'new_password2']) {
      expect(input(name).type).toBe('password');
      expect(input(name).required).toBe(true);
      expect(input(name).getAttribute('autocomplete')).toBe('new-password');
    }
    const labels = [...(card()?.querySelectorAll('mat-label') ?? [])].map((l) =>
      squash(l.textContent),
    );
    expect(labels).toEqual(['New password', 'Confirm new password']);
  });

  it('sets the password, then shows Change password in the card', async () => {
    await open(NO_PASSWORD);
    await setPassword(NEW, NEW);
    const req = http.expectOne(SET_URL);
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ new_password1: NEW, new_password2: NEW });
    req.flush(null, { status: 204, statusText: 'No Content' });
    await harness.fixture.whenStable();
    expect(TestBed.inject(AuthService).currentUser()?.has_password).toBe(true);
    expect(squash(card()?.querySelector('[role="status"]')?.textContent)).toBe('Password set.');
    expect(changeLink()?.getAttribute('href')).toBe('/account/password');
    expect(card()?.querySelector('form')).toBeNull();
  });

  it('shows a server field error under its field and keeps has_password false', async () => {
    await open(NO_PASSWORD);
    await setPassword(NEW, 'Other-Passw0rd-3');
    const message = 'The two password fields didn’t match.';
    http
      .expectOne(SET_URL)
      .flush(
        { errors: [{ code: 'password_mismatch', message, field: 'new_password2' }], meta: {} },
        { status: 400, statusText: 'Bad Request' },
      );
    await harness.fixture.whenStable();
    expect(squash(input('new_password2').closest('mat-form-field')?.textContent)).toContain(
      message,
    );
    expect(TestBed.inject(AuthService).currentUser()?.has_password).toBe(false);
  });

  it('shows a 409 has_password in its alert line', async () => {
    await open(NO_PASSWORD);
    await setPassword(NEW, NEW);
    const message = 'This Account already has a password. Use Change password.';
    http
      .expectOne(SET_URL)
      .flush(
        { errors: [{ code: 'has_password', message, field: null }], meta: {} },
        { status: 409, statusText: 'Conflict' },
      );
    await harness.fixture.whenStable();
    expect(squash(card()?.querySelector('[role="alert"]')?.textContent)).toBe(message);
  });

  it('sends nothing while a field is empty', async () => {
    await open(NO_PASSWORD);
    await setPassword(NEW, '');
    expect(squash(input('new_password2').closest('mat-form-field')?.textContent)).toContain(
      'Enter the new password again.',
    );
    http.expectNone(SET_URL);
  });
});
