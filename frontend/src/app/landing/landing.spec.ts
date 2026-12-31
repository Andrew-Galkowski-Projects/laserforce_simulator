import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import {
  HttpTestingController,
  TestRequest,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { Title } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { By } from '@angular/platform-browser';
import { environment } from '../../environments/environment';
import { League } from '../api/leagues.models';
import { DESKTOP_USER, signIn } from '../api/testing/auth-fixtures';
import { routes } from '../app.routes';
import { authInterceptor } from '../auth/auth.interceptor';
import { league, pageEnvelope } from '../leagues/testing/league-fixtures';
import { spacedText } from '../shared/testing/spaced-text';
import { Landing } from './landing';

const BASE = environment.apiBaseUrl;

describe('Landing (/, spec #460)', () => {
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
    await signIn();
    harness = await RouterTestingHarness.create();
  });

  afterEach(() => {
    http.verify();
  });

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const text = spacedText;

  function activeRequest(pageNo = 1): TestRequest {
    return http.expectOne(
      (req) =>
        req.method === 'GET' &&
        req.url === `${BASE}/leagues/` &&
        req.params.get('state') === 'active' &&
        req.params.get('page') === String(pageNo),
    );
  }

  async function open(active: League[]): Promise<void> {
    await harness.navigateByUrl('/');
    activeRequest().flush(pageEnvelope(active, { page_size: 100 }));
    await harness.fixture.whenStable();
  }

  const startCards = (): HTMLElement[] => [
    ...page().querySelectorAll<HTMLElement>('#start .landing__card'),
  ];
  const inProgress = (): HTMLElement | null => page().querySelector('#in-progress-leagues');
  const leagueCards = (): HTMLElement[] => [
    ...(inProgress()?.querySelectorAll<HTMLElement>('.landing__league') ?? []),
  ];
  const errorBox = (): HTMLElement | null => page().querySelector('[role="alert"]');

  it('renders Landing at / with the app name as its heading and tab title', async () => {
    await open([]);
    expect(harness.fixture.debugElement.query(By.directive(Landing))).not.toBeNull();
    expect(text(page().querySelector('h1'))).toBe('Laserforce Simulator');
    expect(TestBed.inject(Title).getTitle()).toBe('Laserforce Simulator');
  });

  it('links a card to each thing there is to start', async () => {
    await open([]);
    expect(startCards().map((c) => [text(c.querySelector('h3')), c.getAttribute('href')])).toEqual([
      ['Play a Match', '/matches/new'],
      ['Play it yourself', '/rounds/new-game'],
      ['Play with others', '/play'],
      ['Start a League', '/leagues/new'],
      ['Run a Tournament', '/tournaments/new'],
      ['Batch Simulate', '/matches/batch'],
      ['Import a real game', '/rounds/import'],
      ['Make teams', '/teams'],
    ]);
  });

  it('leaves out Play with others in the Desktop App, which has no game server', async () => {
    await signIn(DESKTOP_USER);
    await open([]);
    expect(startCards().map((c) => c.getAttribute('href'))).not.toContain('/play');
    http.expectOne((r) => r.url.endsWith('/accounts/desktop-update/'));
  });

  it('puts the Leagues to continue above the start cards, which wait for them', async () => {
    await harness.navigateByUrl('/');
    expect(startCards()).toEqual([]);
    activeRequest().flush(pageEnvelope([league({ id: 5 })], { page_size: 100 }));
    await harness.fixture.whenStable();
    expect([...page().querySelectorAll('h2')].map((h) => text(h))).toEqual([
      'Continue',
      'Start something',
    ]);
  });

  it('reads every active League, 100 a page, following total_pages', async () => {
    await harness.navigateByUrl('/');
    const first = activeRequest(1);
    expect(first.request.params.get('page_size')).toBe('100');
    first.flush(
      pageEnvelope([league({ id: 9, name: 'Nine' })], { page_size: 100, total_pages: 2 }),
    );
    activeRequest(2).flush(
      pageEnvelope([league({ id: 4, name: 'Four' })], { page: 2, page_size: 100, total_pages: 2 }),
    );
    await harness.fixture.whenStable();
    expect(leagueCards().map((c) => text(c.querySelector('.landing__card-title')))).toEqual([
      'Nine',
      'Four',
    ]);
  });

  it('shows one Continue card per active League, linking to its dashboard', async () => {
    await open([
      league({ id: 7, name: 'Metro League', active_season: { id: 11, name: 'Season 2' } }),
      league({ id: 3, name: 'Old Town', active_season: null }),
    ]);
    expect(text(inProgress()?.querySelector('h2'))).toBe('Continue');
    const [metro, old] = leagueCards();
    expect(metro.tagName).toBe('A');
    expect(metro.getAttribute('href')).toBe('/leagues/7');
    expect(text(metro)).toBe('Metro League Season: Season 2 Active');
    expect(old.getAttribute('href')).toBe('/leagues/3');
    expect(text(old)).toBe('Old Town No active season Active');
    expect(metro.querySelector('.league-state')?.getAttribute('data-state')).toBe('active');
  });

  it('hides the Continue section when there is no active League', async () => {
    await open([]);
    expect(inProgress()).toBeNull();
    expect(page().textContent).not.toContain('Continue');
    expect(errorBox()).toBeNull();
  });

  it('shows the load error with Retry, keeps the start cards, and Retry clears the error', async () => {
    await harness.navigateByUrl('/');
    activeRequest().flush(
      { errors: [{ code: 'server_error', message: 'Boom.', field: null }], meta: {} },
      { status: 500, statusText: 'Server Error' },
    );
    await harness.fixture.whenStable();
    expect(text(errorBox())).toBe('Boom. Retry');
    expect(inProgress()).toBeNull();
    expect(startCards()).toHaveLength(8);

    errorBox()?.querySelector('button')?.click();
    await harness.fixture.whenStable();
    expect(errorBox()).toBeNull();
    activeRequest().flush(pageEnvelope([league({ id: 5, name: 'Back' })], { page_size: 100 }));
    await harness.fixture.whenStable();
    expect(leagueCards().map((c) => c.getAttribute('href'))).toEqual(['/leagues/5']);
  });
});
