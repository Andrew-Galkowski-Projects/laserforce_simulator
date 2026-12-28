import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Route, Router, Routes, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { USER, signIn } from '../api/testing/auth-fixtures';
import { routes } from '../app.routes';
import { authInterceptor } from '../auth/auth.interceptor';
import { GUIDES } from './how-to/guides';
import { PLANNED } from './planned/planned-features';
import { NEW_FEATURES } from './whats-new/new-features';

/** Whether `segments` reach a real screen in `config`, not the `**` redirect. */
async function resolves(config: Routes, segments: string[]): Promise<boolean> {
  for (const route of config.filter((r) => r.path !== '**')) {
    const parts = (route.path ?? '').split('/').filter(Boolean);
    if (!parts.every((p, i) => (p.startsWith(':') ? !!segments[i] : p === segments[i]))) continue;
    const rest = segments.slice(parts.length);
    if (rest.length === 0 && (route.component || route.loadComponent) && !route.children) {
      return true;
    }
    if (await resolves(await childrenOf(route), rest)) return true;
  }
  return false;
}

async function childrenOf(route: Route): Promise<Routes> {
  if (route.children) return route.children;
  return route.loadChildren ? ((await route.loadChildren()) as Routes) : [];
}

describe('Help pages', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;

  async function open(url: string): Promise<void> {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn(USER);
    harness = await RouterTestingHarness.create();
    await harness.navigateByUrl(url);
    await harness.fixture.whenStable();
  }

  beforeEach(() => {
    // jsdom has no `matchMedia`, which the Shell's breakpoints read.
    vi.stubGlobal('matchMedia', (media: string) => ({
      matches: true,
      media,
      addListener: () => undefined,
      removeListener: () => undefined,
    }));
  });

  // The pages are written into the app: they ask the server for nothing.
  afterEach(() => http?.verify());

  const page = (): HTMLElement =>
    (harness.fixture.nativeElement as HTMLElement).querySelector('app-help-page') as HTMLElement;
  const tabs = (): HTMLAnchorElement[] => [
    ...page().querySelectorAll<HTMLAnchorElement>('a[mat-tab-link]'),
  ];

  it.each([
    ['/help/whats-new', "What's new"],
    ['/help/to-do', 'To-do'],
    ['/help/how-to', 'How to'],
  ])('opens %s with its tab current among the three', async (url, label) => {
    await open(url);
    expect(tabs().map((tab) => tab.textContent?.trim())).toEqual(["What's new", 'To-do', 'How to']);
    const current = tabs().filter((tab) => tab.getAttribute('aria-selected') === 'true');
    expect(current.map((tab) => tab.textContent?.trim())).toEqual([label]);
    expect(document.title).toContain(label);
  });

  it('opens What is new at /help, and moves between tabs', async () => {
    await open('/help');
    expect(TestBed.inject(Router).url).toBe('/help/whats-new');
    tabs()[2].click();
    await harness.fixture.whenStable();
    expect(TestBed.inject(Router).url).toBe('/help/how-to');
  });

  it('lists every new feature under its date, newest first', async () => {
    await open('/help/whats-new');
    const dates = [...page().querySelectorAll('time')].map((t) => t.getAttribute('datetime') ?? '');
    expect(dates.length).toBeGreaterThan(1);
    expect(dates).toEqual([...new Set(dates)].sort().reverse());
    const titles = [...page().querySelectorAll('h3')].map((h) => h.textContent?.trim());
    expect(titles).toEqual(NEW_FEATURES.map((f) => f.title));
  });

  it('lists every planned feature under its group', async () => {
    await open('/help/to-do');
    const headings = [...page().querySelectorAll('h2')].map((h) => h.textContent?.trim());
    expect(headings).toEqual(PLANNED.map((g) => g.title));
    expect(page().querySelectorAll('li').length).toBe(PLANNED.flatMap((g) => g.items).length);
  });

  it('shows each guide as a section, the first one open', async () => {
    await open('/help/how-to');
    const sections = [...page().querySelectorAll('details')];
    expect(sections.map((d) => d.querySelector('summary')?.textContent?.trim())).toEqual(
      GUIDES.map((g) => g.title),
    );
    expect(sections.map((d) => d.open)).toEqual(GUIDES.map((_, i) => i === 0));
  });

  it('links only to screens that exist', async () => {
    const paths = [...NEW_FEATURES, ...GUIDES].flatMap((entry) =>
      (entry.links ?? []).map((link) => link.path),
    );
    expect(paths.length).toBeGreaterThan(0);
    for (const path of paths) {
      expect(await resolves(routes, path.split('/').filter(Boolean)), path).toBe(true);
    }
    expect(await resolves(routes, ['teams', 'x', 'y', 'z'])).toBe(false);
  });
});
