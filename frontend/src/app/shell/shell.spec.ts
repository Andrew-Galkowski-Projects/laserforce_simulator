import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { config } from 'rxjs';
import { environment } from '../../environments/environment';
import { DESKTOP_USER, NAMED_USER, SELF_INSERT, USER, signIn } from '../api/testing/auth-fixtures';
import { User } from '../auth/user';
import { releaseAccountLoads } from '../account/testing/account-loads';
import { releaseLeaguesLoads } from '../leagues/testing/leagues-loads';
import { releaseLoginLoads } from '../login/testing/login-loads';
import { releaseMatchesLoads } from '../matches/testing/matches-loads';
import { releaseMapsLoads } from '../maps/testing/maps-loads';
import { releasePlayersLoads } from '../players/testing/players-loads';
import { releaseTeamsLoads } from '../teams/testing/teams-loads';
import { releaseTournamentsLoads } from '../tournaments/testing/tournaments-loads';
import { routes } from '../app.routes';
import { LoadingState } from '../shared/loading/loading-state';
import { authInterceptor } from '../auth/auth.interceptor';

const BASE = environment.apiBaseUrl;

/** jsdom has no `matchMedia`; this one reports a viewport `width` px wide. */
function viewport(width: number): void {
  const matches = (query: string): boolean => {
    const min = /min-width:\s*(\d+)px/.exec(query);
    const max = /max-width:\s*([\d.]+)px/.exec(query);
    return (!min || width >= Number(min[1])) && (!max || width <= Number(max[1]));
  };
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => ({
      matches: matches(query),
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}

describe('App shell (layout B)', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;

  async function open(url: string, width = 1280, user: User = USER): Promise<void> {
    viewport(width);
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
    await harness.navigateByUrl(url);
  }

  afterEach(() => {
    releaseTeamsLoads();
    releasePlayersLoads();
    releaseMatchesLoads();
    releaseMapsLoads();
    releaseTournamentsLoads();
    releaseLeaguesLoads();
    // Sign out lands on the login screen, which reads the providers (UX-03d).
    releaseLoginLoads();
    http.verify();
    delete (window as Partial<Window>).matchMedia;
  });

  const shell = (): HTMLElement => harness.fixture.nativeElement as HTMLElement;
  const header = (): HTMLElement | null => shell().querySelector('header');
  const sidenav = (): HTMLElement | null => shell().querySelector('mat-sidenav');
  const routerUrl = (): string => TestBed.inject(Router).url;

  function button(label: string): HTMLButtonElement | undefined {
    return [...shell().querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === label || b.getAttribute('aria-label') === label,
    );
  }

  it('shows the app title and the signed-in email in the header', async () => {
    await open('/teams');
    expect(header()?.textContent).toContain('Laserforce Simulator');
    expect(header()?.textContent).toContain('ann@example.com');
  });

  it('does not use the Material 2 `color` input on the header toolbar', async () => {
    // Under the Material 3 `mat.theme()` mixin `color="primary"` is a no-op; the colours come
    // from `mat.toolbar-overrides` in shell.scss instead.
    await open('/teams');
    const toolbar = header()?.querySelector('mat-toolbar');
    expect(toolbar).toBeTruthy();
    expect(toolbar?.hasAttribute('color')).toBe(false);
  });

  /** The open account menu's items (Material renders them in the overlay, outside the shell). */
  function menuItems(): HTMLElement[] {
    return [...document.querySelectorAll<HTMLElement>('.mat-mdc-menu-panel [mat-menu-item]')];
  }

  function menuItem(label: string): HTMLElement | undefined {
    return menuItems().find((item) => item.textContent?.trim() === label);
  }

  async function openAccountMenu(): Promise<void> {
    button('Account')?.click();
    await harness.fixture.whenStable();
  }

  const LINKED: User = { ...USER, self_insert: SELF_INSERT };

  it('puts the email on a labelled account-menu button, with the full email as its title', async () => {
    await open('/teams');
    const account = button('Account');
    expect(account?.textContent).toContain('ann@example.com');
    expect(account?.getAttribute('title')).toBe('ann@example.com');
  });

  it('turns the account button into an icon below 600px', async () => {
    await open('/teams', 599);
    expect(button('Account')).toBeDefined();
    expect(header()?.textContent).not.toContain('ann@example.com');
  });

  it("shows the Username in place of the email, keeping the email as the button's title", async () => {
    await open('/teams', 1280, NAMED_USER);
    const account = button('Account');
    expect(account?.textContent?.trim()).toBe('annie_k');
    expect(header()?.textContent).not.toContain('ann@example.com');
    expect(account?.getAttribute('title')).toBe('ann@example.com');
  });

  it("takes the icon's initial from the Username below 600px", async () => {
    await open('/teams', 599, { ...NAMED_USER, username: 'zed' });
    const account = button('Account');
    expect(account?.textContent?.trim()).toBe('Z');
    expect(account?.getAttribute('title')).toBe('ann@example.com');
  });

  it("takes the icon's initial from the email when there is no Username", async () => {
    await open('/teams', 599);
    expect(button('Account')?.textContent?.trim()).toBe('A');
  });

  it('offers Account, Change password and Sign out, but no Self-insert items when none is linked', async () => {
    await open('/teams');
    await openAccountMenu();
    expect(menuItems().map((item) => item.textContent?.trim())).toEqual([
      'Account',
      'Change password',
      'Sign out',
    ]);
  });

  // UX-03e: an Account made through a provider has no password to change yet.
  it('hides Change password for an Account with no password', async () => {
    await open('/teams', 1280, { ...USER, has_password: false });
    await openAccountMenu();
    expect(menuItems().map((item) => item.textContent?.trim())).toEqual(['Account', 'Sign out']);
  });

  it('offers Game lobbies to staff', async () => {
    await open('/teams', 1280, { ...USER, is_staff: true });
    await openAccountMenu();
    expect(menuItem('Game lobbies')?.getAttribute('href')).toBe('/lobbies');
  });

  it('offers My player and Unlink Self-insert first when a Self-insert is linked', async () => {
    await open('/teams', 1280, LINKED);
    await openAccountMenu();
    expect(menuItems().map((item) => item.textContent?.trim())).toEqual([
      'My player',
      'Unlink Self-insert',
      'Account',
      'Change password',
      'Sign out',
    ]);
    // ANG-06-8 changed the target on purpose: My player now opens the Player's own detail page
    // (`/teams/:team/players/:id`), which ANG-06-8a added; it used to land on the Team.
    expect(menuItem('My player')?.getAttribute('href')).toBe('/teams/3/players/9');
  });

  it('opens player detail from My player', async () => {
    await open('/teams', 1280, LINKED);
    await openAccountMenu();
    menuItem('My player')?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/teams/3/players/9');
  });

  it('opens the Account screen from the menu', async () => {
    await open('/teams');
    await openAccountMenu();
    menuItem('Account')?.click();
    await harness.fixture.whenStable();
    releaseAccountLoads();
    expect(routerUrl()).toBe('/account');
  });

  it('opens Change password from the menu', async () => {
    await open('/teams');
    await openAccountMenu();
    menuItem('Change password')?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/account/password');
  });

  it('unlinks the Self-insert from the menu and says so', async () => {
    await open('/teams', 1280, LINKED);
    await openAccountMenu();
    menuItem('Unlink Self-insert')?.click();
    const req = http.expectOne(`${BASE}/accounts/me/self-insert/`);
    expect(req.request.method).toBe('DELETE');
    req.flush(null, { status: 204, statusText: 'No Content' });
    await harness.fixture.whenStable();
    expect(document.body.textContent).toContain('Self-insert unlinked.');
    await openAccountMenu();
    expect(menuItem('My player')).toBeUndefined();
  });

  it('keeps the Self-insert and shows the generic message when unlinking fails', async () => {
    await open('/teams', 1280, LINKED);
    await openAccountMenu();
    menuItem('Unlink Self-insert')?.click();
    http
      .expectOne(`${BASE}/accounts/me/self-insert/`)
      .error(new ProgressEvent('error'), { status: 0 });
    await harness.fixture.whenStable();
    expect(document.body.textContent).toContain('Something went wrong. Please try again.');
    await openAccountMenu();
    expect(menuItem('My player')).toBeDefined();
  });

  it('signs out through token/logout/ and lands on /login', async () => {
    await open('/teams');
    // Sign out sits in the account menu (ANG-06 item 7), no longer on the toolbar itself.
    await openAccountMenu();
    menuItem('Sign out')?.click();
    const req = http.expectOne(`${BASE}/token/logout/`);
    expect(req.request.method).toBe('POST');
    req.flush(null, { status: 204, statusText: 'No Content' });
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/login');
    expect(shell().textContent).not.toContain('ann@example.com');
  });

  // DESK-01 (spec #486): the Desktop App has one Local Account and no password.
  describe('in the Desktop App', () => {
    const DESKTOP_LINKED: User = { ...DESKTOP_USER, self_insert: SELF_INSERT };
    const NOTICE =
      'Your saved data could not be upgraded (RuntimeError). It was moved to ' +
      'db.sqlite3.20261101-120000.bak and a fresh database was started.';
    const notice = (): HTMLElement | null => shell().querySelector('.shell__notice');
    const UPDATE_URL = `${BASE}/accounts/desktop-update/`;
    const RELEASE_URL = 'https://github.com/o/r/releases/tag/v0.2.0';
    const updateNotice = (): HTMLElement | undefined =>
      [...shell().querySelectorAll<HTMLElement>('.shell__notice')].find((el) =>
        el.textContent?.includes('is available.'),
      );

    /** Answers the Shell's one `accounts/desktop-update/` GET with `update`. */
    async function answerUpdate(update: { version: string; url: string } | null): Promise<void> {
      http.expectOne(UPDATE_URL).flush({ data: update, meta: {} });
      await harness.fixture.whenStable();
    }

    it('shows the Update notice with a Download link when a newer build exists', async () => {
      await open('/teams', 1280, DESKTOP_USER);
      await answerUpdate({ version: 'v0.2.0', url: RELEASE_URL });
      const banner = updateNotice();
      expect(banner?.getAttribute('role')).toBe('status');
      expect(banner?.querySelector('.shell__notice-text')?.textContent?.trim()).toBe(
        'Laserforce Simulator v0.2.0 is available.',
      );
      const link = [...(banner?.querySelectorAll('a') ?? [])].find(
        (a) => a.textContent?.trim() === 'Download',
      );
      expect(link?.getAttribute('href')).toBe(RELEASE_URL);
      expect(link?.getAttribute('target')).toBe('_blank');
      expect(link?.getAttribute('rel')).toBe('noopener');
    });

    it('shows no Update notice when there is no newer build', async () => {
      await open('/teams', 1280, DESKTOP_USER);
      await answerUpdate(null);
      expect(updateNotice()).toBeUndefined();
      expect(notice()).toBeNull();
    });

    it('shows nothing, no banner and no error, when the update check fails', async () => {
      const unhandled = vi.fn();
      config.onUnhandledError = unhandled;
      try {
        await open('/teams', 1280, DESKTOP_USER);
        http
          .expectOne(UPDATE_URL)
          .flush(null, { status: 500, statusText: 'Internal Server Error' });
        await harness.fixture.whenStable();
        // rxjs reports an unhandled error on a later macrotask.
        await new Promise((resolve) => setTimeout(resolve));
      } finally {
        config.onUnhandledError = null;
      }
      expect(unhandled).not.toHaveBeenCalled();
      expect(notice()).toBeNull();
      expect(document.body.textContent).not.toContain('Something went wrong');
      expect(document.body.textContent).not.toContain('500');
    });

    it('puts the version first in the Help menu, disabled, above the other items', async () => {
      await open('/teams', 1280, DESKTOP_USER);
      await answerUpdate(null);
      button('Help')?.click();
      await harness.fixture.whenStable();
      const [first, ...rest] = menuItems();
      expect(first.textContent?.trim()).toBe('Laserforce Simulator dev');
      expect(first.tagName).toBe('BUTTON');
      expect(first.hasAttribute('disabled')).toBe(true);
      expect(rest.map((item) => item.textContent?.replace(/\s*Soon$/, '').trim())).toEqual([
        "What's new",
        'To-do',
        'How to',
        'Custom Rosters',
        'Debugging',
        'LOL GM Forums',
        'Zen GM Forums',
      ]);
    });

    it('asks for an update once per Shell, not again on the next page', async () => {
      await open('/teams', 1280, DESKTOP_USER);
      await answerUpdate({ version: 'v0.2.0', url: RELEASE_URL });
      await harness.navigateByUrl('/players');
      releasePlayersLoads();
      http.expectNone(UPDATE_URL);
      expect(updateNotice()).toBeDefined();
    });

    it('hides the Update notice on Dismiss and keeps the reset notice', async () => {
      await open('/teams', 1280, { ...DESKTOP_USER, desktop_notice: NOTICE });
      await answerUpdate({ version: 'v0.2.0', url: RELEASE_URL });
      // Both show, the Update notice under the reset notice.
      const banners = [...shell().querySelectorAll<HTMLElement>('.shell__notice')];
      expect(banners.map((el) => el === updateNotice())).toEqual([false, true]);
      expect(banners[0].textContent).toContain(NOTICE);
      const dismiss = [...(updateNotice()?.querySelectorAll('button') ?? [])].find(
        (b) => b.textContent?.trim() === 'Dismiss',
      );
      dismiss?.click();
      await harness.fixture.whenStable();
      expect(updateNotice()).toBeUndefined();
      expect(notice()?.textContent).toContain(NOTICE);
    });

    it('keeps the Update notice when the reset notice is dismissed', async () => {
      await open('/teams', 1280, { ...DESKTOP_USER, desktop_notice: NOTICE });
      await answerUpdate({ version: 'v0.2.0', url: RELEASE_URL });
      button('Dismiss')?.click();
      await harness.fixture.whenStable();
      expect(shell().textContent).not.toContain(NOTICE);
      expect(updateNotice()).toBeDefined();
    });

    it('offers only the Self-insert items, never Change password or Sign out', async () => {
      await open('/teams', 1280, DESKTOP_LINKED);
      await answerUpdate(null);
      await openAccountMenu();
      expect(menuItems().map((item) => item.textContent?.trim())).toEqual([
        'My player',
        'Unlink Self-insert',
      ]);
    });

    it('shows no Account button while no Self-insert is linked (its menu would be empty)', async () => {
      await open('/teams', 1280, DESKTOP_USER);
      await answerUpdate(null);
      expect(button('Account')).toBeUndefined();
      expect(header()?.textContent).not.toContain('local@desktop.invalid');
    });

    it('sends /account/password to the landing page', async () => {
      await open('/account/password', 1280, DESKTOP_USER);
      releaseLeaguesLoads();
      await answerUpdate(null);
      expect(routerUrl()).toBe('/');
      expect(shell().textContent).not.toContain('Change password');
    });

    it('sends /account to the landing page, asking for no linked accounts', async () => {
      await open('/account', 1280, DESKTOP_USER);
      releaseLeaguesLoads();
      await answerUpdate(null);
      expect(routerUrl()).toBe('/');
      http.expectNone(`${BASE}/accounts/oauth/providers/`);
      http.expectNone(`${BASE}/accounts/links/`);
    });

    it('shows the reset notice above the page until it is dismissed', async () => {
      await open('/teams', 1280, { ...DESKTOP_USER, desktop_notice: NOTICE });
      await answerUpdate(null);
      expect(notice()?.getAttribute('role')).toBe('status');
      expect(notice()?.textContent).toContain(NOTICE);
      button('Dismiss')?.click();
      await harness.fixture.whenStable();
      expect(notice()).toBeNull();
    });

    it('shows no notice when there is none', async () => {
      await open('/teams', 1280, DESKTOP_USER);
      await answerUpdate(null);
      expect(notice()).toBeNull();
    });
  });

  // DESK-04: Hosted has no update route, so the Shell never asks.
  it('never asks a Hosted deploy for a Desktop update', async () => {
    await open('/teams');
    http.expectNone(`${BASE}/accounts/desktop-update/`);
    expect(shell().querySelector('.shell__notice')).toBeNull();
  });

  it('keeps /account/password for a Hosted Account', async () => {
    await open('/account/password');
    expect(routerUrl()).toBe('/account/password');
    expect(shell().querySelector('app-password-change')).not.toBeNull();
  });

  // ANG-06-14: Leagues comes first, before Teams (the spec, F3).
  it('has a Leagues entry right before Teams that opens /leagues', async () => {
    await open('/teams');
    const links = [...(sidenav()?.querySelectorAll('a') ?? [])];
    const labels = links.map((a) => a.textContent?.trim());
    expect(labels.indexOf('Leagues')).toBeGreaterThanOrEqual(0);
    expect(labels.indexOf('Leagues')).toBe(labels.indexOf('Teams') - 1);
    const link = links.find((a) => a.textContent?.trim() === 'Leagues');
    expect(link?.getAttribute('href')).toBe('/leagues');
    link?.click();
    await harness.fixture.whenStable();
    releaseLeaguesLoads();
    expect(routerUrl()).toBe('/leagues');
  });

  it('has a Teams entry in the sidebar that opens /teams', async () => {
    await open('/teams/3');
    const link = [...(sidenav()?.querySelectorAll('a') ?? [])].find(
      (a) => a.textContent?.trim() === 'Teams',
    );
    expect(link).toBeDefined();
    link?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/teams');
  });

  it('has a Players entry right after Teams that opens /players', async () => {
    await open('/teams');
    const links = [...(sidenav()?.querySelectorAll('a') ?? [])];
    const labels = links.map((a) => a.textContent?.trim());
    expect(labels.indexOf('Players')).toBe(labels.indexOf('Teams') + 1);
    links.find((a) => a.textContent?.trim() === 'Players')?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/players');
  });

  // ANG-06-8 put Players between Teams and Matches on purpose; the order stays one entry per area.
  it('has a Matches entry right after Players that opens /matches', async () => {
    await open('/teams');
    const links = [...(sidenav()?.querySelectorAll('a') ?? [])];
    const labels = links.map((a) => a.textContent?.trim());
    expect(labels.indexOf('Matches')).toBe(labels.indexOf('Players') + 1);
    links.find((a) => a.textContent?.trim() === 'Matches')?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/matches');
  });

  it('has a Tournaments entry right after Matches that opens /tournaments', async () => {
    await open('/teams');
    const links = [...(sidenav()?.querySelectorAll('a') ?? [])];
    const labels = links.map((a) => a.textContent?.trim());
    expect(labels.indexOf('Tournaments')).toBe(labels.indexOf('Matches') + 1);
    const link = links.find((a) => a.textContent?.trim() === 'Tournaments');
    expect(link?.getAttribute('href')).toBe('/tournaments');
    link?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/tournaments');
  });

  // ANG-06-13a put Tournaments between Matches and Maps on purpose (the spec: "after Matches").
  it('has a Maps entry right after Tournaments that opens /maps', async () => {
    await open('/teams');
    const links = [...(sidenav()?.querySelectorAll('a') ?? [])];
    const labels = links.map((a) => a.textContent?.trim());
    expect(labels.indexOf('Maps')).toBe(labels.indexOf('Tournaments') + 1);
    links.find((a) => a.textContent?.trim() === 'Maps')?.click();
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/maps');
  });

  // ANG-06-19 (spec #454): the Play menu sits between the spacer and Account, on League URLs only.
  it('shows the Play menu between the spacer and Account on a League URL', async () => {
    await open('/leagues/1');
    const toolbar = header()?.querySelector('mat-toolbar');
    const order = [...(toolbar?.children ?? [])].map((el) =>
      el.classList.contains('shell__spacer')
        ? 'spacer'
        : el.tagName === 'APP-PLAY-MENU'
          ? 'play'
          : el.getAttribute('aria-label') === 'Account'
            ? 'account'
            : null,
    );
    expect(order.filter((name) => name !== null)).toEqual(['spacer', 'play', 'account']);
    http.expectOne(`${BASE}/leagues/1/play-controls/`);
    expect(button('Play')).toBeDefined();
  });

  // Spec #460: the title goes home; Tools then Help sit after Play, before Account.
  it('links the header title to the landing page', async () => {
    await open('/teams');
    const title = header()?.querySelector('.shell__title');
    expect(title?.tagName).toBe('A');
    expect(title?.getAttribute('href')).toBe('/');
    expect(title?.textContent?.trim()).toBe('Laserforce Simulator');
  });

  it('puts Tools then Help after the Play menu and before Account, on every URL', async () => {
    await open('/leagues/1');
    const toolbar = header()?.querySelector('mat-toolbar');
    const order = [...(toolbar?.children ?? [])].map((el) =>
      el.tagName === 'APP-PLAY-MENU'
        ? 'play'
        : el.getAttribute('aria-label') === 'Account'
          ? 'account'
          : el.textContent?.trim() === 'Tools' || el.textContent?.trim() === 'Help'
            ? el.textContent.trim()
            : null,
    );
    expect(order.filter((name) => name !== null)).toEqual(['play', 'Tools', 'Help', 'account']);
    http.expectOne(`${BASE}/leagues/1/play-controls/`);
  });

  it.each([
    ['Tools', ['Achievements', 'Screenshot', 'Enable Debug Mode', 'Reset DB']],
    ['Help', ['Custom Rosters', 'Debugging', 'LOL GM Forums', 'Zen GM Forums']],
  ])('lists the %s Soon items in order, each disabled, never a link', async (menu, labels) => {
    await open('/teams');
    button(menu)?.click();
    await harness.fixture.whenStable();
    const items = menuItems().filter((item) => item.querySelector('app-soon-badge'));
    expect(items.map((item) => item.textContent?.replace(/\s*Soon$/, '').trim())).toEqual(labels);
    expect(items.every((item) => item.tagName === 'BUTTON' && item.hasAttribute('disabled'))).toBe(
      true,
    );
    expect(items.every((item) => item.querySelector('app-soon-badge .soon__badge'))).toBe(true);
  });

  it('links the three Help pages first in the Help menu', async () => {
    await open('/teams');
    button('Help')?.click();
    await harness.fixture.whenStable();
    const links = menuItems().slice(0, 3);
    expect(links.map((item) => [item.textContent?.trim(), item.getAttribute('href')])).toEqual([
      ["What's new", '/help/whats-new'],
      ['To-do', '/help/to-do'],
      ['How to', '/help/how-to'],
    ]);
  });

  it('links the Help pages from the sidebar, last', async () => {
    await open('/help/to-do');
    const links = [...(sidenav()?.querySelectorAll('a') ?? [])];
    expect(links.at(-1)?.getAttribute('href')).toBe('/help');
    expect(links.at(-1)?.classList).toContain('shell__link--active');
  });

  it.each([
    ['/teams/new', 'Teams'],
    ['/rounds/import', 'Matches'],
    ['/', null],
  ])('marks the open area in the sidebar on %s (%s)', async (url, label) => {
    await open(url);
    const current = [...(sidenav()?.querySelectorAll('[aria-current="page"]') ?? [])];
    expect(current.map((a) => a.textContent?.trim())).toEqual(label ? [label] : []);
  });

  it('leaves Tools and Help out of a narrow header, with Help still in the drawer', async () => {
    await open('/teams', 390);
    expect(button('Tools')).toBeUndefined();
    expect(button('Help')).toBeUndefined();
    expect(sidenav()?.querySelector('a[href="/help"]')).toBeTruthy();
  });

  it('shows a loading bar while a page is being read', async () => {
    await open('/account/password');
    const bar = () => header()?.querySelector('mat-progress-bar') ?? null;
    expect(bar()).toBeNull();
    TestBed.inject(LoadingState).started();
    await harness.fixture.whenStable();
    expect(bar()?.getAttribute('aria-label')).toBe('Loading');
    TestBed.inject(LoadingState).ended();
    await harness.fixture.whenStable();
    expect(bar()).toBeNull();
  });

  it('shows no Play menu off League URLs', async () => {
    await open('/teams');
    expect(button('Play')).toBeUndefined();
  });

  it('keeps the sidebar open beside the page at 768px and wider, with no menu toggle', async () => {
    await open('/teams', 768);
    expect(sidenav()?.classList).toContain('mat-drawer-side');
    expect(sidenav()?.classList).toContain('mat-drawer-opened');
    expect(button('Toggle navigation')).toBeUndefined();
  });

  it('turns the sidebar into a closed drawer below 768px, opened by the header toggle', async () => {
    await open('/teams', 767);
    expect(sidenav()?.classList).toContain('mat-drawer-over');
    expect(sidenav()?.classList).not.toContain('mat-drawer-opened');
    button('Toggle navigation')?.click();
    await harness.fixture.whenStable();
    expect(sidenav()?.classList).toContain('mat-drawer-opened');
  });
});
