import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { By, Title } from '@angular/platform-browser';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { signIn } from './api/testing/auth-fixtures';
import { releaseTeamsLoads } from './teams/testing/teams-loads';
import { routes } from './app.routes';
import { authInterceptor } from './auth/auth.interceptor';
import { AccountPage } from './account/account-page/account-page';
import { PasswordChange } from './account/password-change/password-change';
import { releaseAccountLoads } from './account/testing/account-loads';
import { PlayerCareer } from './players/player-career/player-career';
import { PlayerList } from './players/player-list/player-list';
import { RoleBenchmarks } from './players/role-benchmarks/role-benchmarks';
import { releasePlayersLoads } from './players/testing/players-loads';
import { Landing } from './landing/landing';
import { releaseLeaguesLoads } from './leagues/testing/leagues-loads';
import { releaseLoginLoads } from './login/testing/login-loads';
import { Register } from './register/register';
import { SignupComplete } from './signup/signup-complete';
import { releaseSignupLoads } from './signup/testing/signup-loads';
import { Shell } from './shell/shell';
import { MatchDetail } from './matches/match-detail/match-detail';
import { MatchList } from './matches/match-list/match-list';
import { RoundDetail } from './matches/round-detail/round-detail';
import { SetupForm } from './matches/setup-form/setup-form';
import { BatchSimulate } from './matches/batch-simulate/batch-simulate';
import { releaseMatchesLoads } from './matches/testing/matches-loads';
import { MapEditor } from './maps/map-editor/map-editor';
import { MapList } from './maps/map-list/map-list';
import { releaseMapsLoads } from './maps/testing/maps-loads';
import { RosterImport } from './teams/roster-import/roster-import';
import { TeamCreate } from './teams/team-create/team-create';
import { TeamDetail } from './teams/team-detail/team-detail';
import { TeamEdit } from './teams/team-edit/team-edit';
import { TeamGenerate } from './teams/team-generate/team-generate';
import { TeamList } from './teams/team-list/team-list';
import { TeamSlots } from './teams/team-slots/team-slots';
import { TeamHeadToHead } from './teams/team-head-to-head/team-head-to-head';
import { TeamHistory } from './teams/team-history/team-history';
import { PlayerHeadToHead } from './players/player-head-to-head/player-head-to-head';
import { CompareRounds } from './matches/compare-rounds/compare-rounds';
import { MissileLog } from './matches/missile-log/missile-log';
import { RoundHeatmap } from './matches/round-heatmap/round-heatmap';
import { TournamentCreate } from './tournaments/tournament-create/tournament-create';
import { TournamentDetail } from './tournaments/tournament-detail/tournament-detail';
import { TournamentList } from './tournaments/tournament-list/tournament-list';

describe('app routes', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    releaseTeamsLoads();
    releaseMatchesLoads();
    releaseMapsLoads();
    releasePlayersLoads();
    // The landing page (spec #460) reads the active Leagues.
    releaseLeaguesLoads();
    // The login screen reads the providers (UX-03d).
    releaseLoginLoads();
    // The account setup screen reads the pending sign-up (UX-03e).
    releaseSignupLoads();
    http.verify();
  });

  const routerUrl = (): string => TestBed.inject(Router).url;

  describe('signed out', () => {
    it('sends a deep link to /login with a returnUrl', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/teams/5/edit');
      expect(routerUrl()).toBe('/login?returnUrl=%2Fteams%2F5%2Fedit');
    });

    it('sends the Add and Edit Player deep links to /login with a returnUrl', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/teams/5/players/new');
      expect(routerUrl()).toBe('/login?returnUrl=%2Fteams%2F5%2Fplayers%2Fnew');
      await harness.navigateByUrl('/teams/5/players/9/edit');
      expect(routerUrl()).toBe('/login?returnUrl=%2Fteams%2F5%2Fplayers%2F9%2Fedit');
    });

    // The root is the landing page since spec #460 (it redirected to /teams before).
    it('sends the app root to /login with / as the returnUrl', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/');
      expect(routerUrl()).toBe('/login?returnUrl=%2F');
    });

    it('shows the sign-in page at /login', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/login');
      expect(routerUrl()).toBe('/login');
      expect(TestBed.inject(Title).getTitle()).toBe('Sign in - Laserforce Simulator');
    });

    // UX-03e: account setup is open to a signed-out visitor, like /register.
    it('shows account setup at /signup/complete', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/signup/complete');
      expect(routerUrl()).toBe('/signup/complete');
      expect(harness.fixture.debugElement.query(By.directive(SignupComplete))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(
        'Complete account setup - Laserforce Simulator',
      );
    });
  });

  describe('signed in', () => {
    beforeEach(async () => {
      await signIn();
    });

    // Spec #460: the root renders the landing page, which is also HOME_URL (both were /teams).
    it('renders the landing page at the app root, titled with the app name', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/');
      expect(routerUrl()).toBe('/');
      expect(harness.fixture.debugElement.query(By.directive(Landing))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe('Laserforce Simulator');
    });

    // Spec #460: '**' still redirects to '', now the landing page (it was /teams).
    it('redirects an unknown path to the landing page', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/no-such-page');
      expect(routerUrl()).toBe('/');
    });

    // Spec #460: signedOutGuard sends a signed-in visit to HOME_URL, now / (it was /teams).
    it('sends a visit to /login on to the landing page', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/login?returnUrl=%2Fteams%2F3');
      expect(routerUrl()).toBe('/');
    });

    // UX-03e: account setup is for a signed-out visitor only, like /register.
    it('sends a visit to /signup/complete on to the landing page', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/signup/complete');
      expect(routerUrl()).toBe('/');
    });

    it.each([
      ['/teams', TeamList, 'Teams - Laserforce Simulator'],
      ['/teams/new', TeamCreate, 'Create Team - Laserforce Simulator'],
      ['/teams/3', TeamDetail, 'Team - Laserforce Simulator'],
      ['/teams/3/edit', TeamEdit, 'Edit Team - Laserforce Simulator'],
      ['/teams/3/slots', TeamSlots, 'Assign Slots - Laserforce Simulator'],
    ])('resolves %s to its Teams screen and page title', async (url, screen, title) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });

    it.each([
      ['/teams/generate', TeamGenerate, 'Generate Players'],
      ['/teams/import', RosterImport, 'Import Roster'],
    ])('resolves %s to its bulk screen, not to Team detail', async (url, screen, heading) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(harness.fixture.debugElement.query(By.directive(TeamDetail))).toBeNull();
      expect(harness.routeNativeElement?.querySelector('h1')?.textContent?.trim()).toBe(heading);
      expect(TestBed.inject(Title).getTitle()).toBe(`${heading} - Laserforce Simulator`);
    });
  });

  describe('Players area (ANG-06-8)', () => {
    it.each([
      ['/players', PlayerList, 'Players - Laserforce Simulator'],
      ['/players/benchmarks', RoleBenchmarks, 'Role Benchmarks - Laserforce Simulator'],
      ['/players/5/stats', PlayerCareer, 'Career Stats - Laserforce Simulator'],
    ])('resolves %s to its screen and page title', async (url, screen, title) => {
      await signIn();
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });

    it('sends a signed-out visit to /players to /login with a returnUrl', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/players');
      expect(routerUrl()).toBe('/login?returnUrl=%2Fplayers');
    });
  });

  describe('Accounts screens', () => {
    it('shows the register page to a signed-out visitor, with its title', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/register');
      expect(routerUrl()).toBe('/register');
      expect(harness.fixture.debugElement.query(By.directive(Register))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe('Create an account - Laserforce Simulator');
    });

    // Spec #460: signedOutGuard sends a signed-in visit to HOME_URL, now / (it was /teams).
    it('sends a signed-in visit to /register on to the landing page', async () => {
      await signIn();
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/register');
      expect(routerUrl()).toBe('/');
    });

    it('resolves /account/password inside the shell when signed in, with its title', async () => {
      await signIn();
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/account/password');
      expect(routerUrl()).toBe('/account/password');
      expect(harness.fixture.debugElement.query(By.directive(PasswordChange))).not.toBeNull();
      expect(harness.fixture.debugElement.query(By.directive(Shell))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe('Change password - Laserforce Simulator');
    });

    it('resolves /account inside the shell when signed in, with its title', async () => {
      await signIn();
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/account');
      releaseAccountLoads();
      expect(routerUrl()).toBe('/account');
      expect(harness.fixture.debugElement.query(By.directive(AccountPage))).not.toBeNull();
      expect(harness.fixture.debugElement.query(By.directive(Shell))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe('Account - Laserforce Simulator');
    });

    it('sends a signed-out visit to /account to /login with a returnUrl', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/account');
      expect(routerUrl()).toBe('/login?returnUrl=%2Faccount');
    });

    it('sends a signed-out visit to /account/password to /login with a returnUrl', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/account/password');
      expect(routerUrl()).toBe('/login?returnUrl=%2Faccount%2Fpassword');
    });
  });

  describe('signed in, Matches area', () => {
    beforeEach(async () => {
      await signIn();
    });

    /** The `data` of the deepest activated route (what the routed screen reads). */
    function leafData(): Record<string, unknown> {
      let route = TestBed.inject(Router).routerState.snapshot.root;
      while (route.firstChild) route = route.firstChild;
      return route.data;
    }

    it.each([
      ['/matches', MatchList, 'Match History - Laserforce Simulator'],
      ['/matches/7', MatchDetail, 'Match - Laserforce Simulator'],
      ['/rounds/9', RoundDetail, 'Round - Laserforce Simulator'],
    ])('resolves %s to its screen and page title', async (url, screen, title) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });

    it.each([
      ['/matches/new', 'match', MatchDetail, 'New Match - Laserforce Simulator'],
      ['/rounds/new', 'round', RoundDetail, 'New Single Round - Laserforce Simulator'],
      ['/rounds/new-game', 'play', RoundDetail, 'Play It Yourself - Laserforce Simulator'],
      ['/rounds/host-game', 'host', RoundDetail, 'Host a Game - Laserforce Simulator'],
    ])(
      'resolves %s to the setup form (kind %s), not to a detail page',
      async (url, kind, detail, title) => {
        const harness = await RouterTestingHarness.create();
        await harness.navigateByUrl(url);
        expect(routerUrl()).toBe(url);
        expect(harness.fixture.debugElement.query(By.directive(SetupForm))).not.toBeNull();
        expect(harness.fixture.debugElement.query(By.directive(detail))).toBeNull();
        expect(leafData()['kind']).toBe(kind);
        expect(TestBed.inject(Title).getTitle()).toBe(title);
      },
    );

    it('resolves /matches/batch to Batch Simulate, not to a Match', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/matches/batch');
      expect(routerUrl()).toBe('/matches/batch');
      expect(harness.fixture.debugElement.query(By.directive(BatchSimulate))).not.toBeNull();
      expect(harness.fixture.debugElement.query(By.directive(MatchDetail))).toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe('Batch Simulate - Laserforce Simulator');
    });
  });

  describe('signed in, analytics screens (ANG-06-9)', () => {
    beforeEach(async () => {
      await signIn();
    });

    // These specs check routing only. Drop whatever the four screens (and their pickers) load,
    // so ANG-06-9's screen tickets never edit this file.
    afterEach(() => {
      http.match(() => true);
    });

    it.each([
      ['/teams/head-to-head', TeamHeadToHead, 'Team Head-to-Head - Laserforce Simulator'],
      ['/teams/3/history', TeamHistory, 'Team Match History - Laserforce Simulator'],
      ['/players/head-to-head', PlayerHeadToHead, 'Player Head-to-Head - Laserforce Simulator'],
      ['/rounds/compare', CompareRounds, 'Compare Rounds - Laserforce Simulator'],
    ])('resolves %s to its screen and page title', async (url, screen, title) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });

    it.each([
      ['/teams/head-to-head', TeamDetail],
      ['/players/head-to-head', PlayerCareer],
      ['/rounds/compare', RoundDetail],
    ])('never reads the static segment of %s as an id', async (url, detail) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(harness.fixture.debugElement.query(By.directive(detail))).toBeNull();
    });

    it('keeps the query params on a deep link', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/teams/3/history?scope=freeform&scope=t2&applied=1');
      expect(routerUrl()).toBe('/teams/3/history?scope=freeform&scope=t2&applied=1');
      expect(harness.fixture.debugElement.query(By.directive(TeamHistory))).not.toBeNull();
    });
  });

  describe('signed in, Round extras (ANG-06-10)', () => {
    beforeEach(async () => {
      await signIn();
    });

    // These specs check routing only. Drop whatever the two screens load, so ANG-06-10's
    // screen tickets never edit this file.
    afterEach(() => {
      http.match(() => true);
    });

    it.each([
      ['/rounds/9/missile-log', MissileLog, 'Missile Log - Laserforce Simulator'],
      ['/rounds/9/heatmap', RoundHeatmap, 'Movement Heatmap - Laserforce Simulator'],
    ])('resolves %s to its screen, not Round detail', async (url, screen, title) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(harness.fixture.debugElement.query(By.directive(RoundDetail))).toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });
  });

  describe('signed in, Tournaments area (ANG-06-13a)', () => {
    beforeEach(async () => {
      await signIn();
    });

    // These specs check routing only. Drop whatever the three screens load, so ANG-06-13a's
    // create and detail tickets never edit this file.
    afterEach(() => {
      http.match(() => true);
    });

    it.each([
      ['/tournaments', TournamentList, 'Tournaments - Laserforce Simulator'],
      ['/tournaments/new', TournamentCreate, 'Create Tournament - Laserforce Simulator'],
      ['/tournaments/4', TournamentDetail, 'Tournament - Laserforce Simulator'],
    ])('resolves %s to its screen and page title', async (url, screen, title) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });

    it('never reads /tournaments/new as a Tournament id', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/tournaments/new');
      expect(harness.fixture.debugElement.query(By.directive(TournamentDetail))).toBeNull();
    });
  });

  describe('signed out, Tournaments area', () => {
    it.each(['/tournaments', '/tournaments/new', '/tournaments/4'])(
      'sends %s to /login with a returnUrl',
      async (url) => {
        const harness = await RouterTestingHarness.create();
        await harness.navigateByUrl(url);
        expect(routerUrl()).toBe(`/login?returnUrl=${encodeURIComponent(url)}`);
      },
    );
  });

  describe('signed in, Maps area', () => {
    beforeEach(async () => {
      await signIn();
    });

    it.each([
      ['/maps', MapList, 'Arena Maps - Laserforce Simulator'],
      ['/maps/4/editor', MapEditor, 'Map Editor - Laserforce Simulator'],
    ])('resolves %s to its screen and page title', async (url, screen, title) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(url);
      expect(harness.fixture.debugElement.query(By.directive(screen))).not.toBeNull();
      expect(TestBed.inject(Title).getTitle()).toBe(title);
    });

    it('does not route /maps/4/editor to the list', async () => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/maps/4/editor');
      expect(harness.fixture.debugElement.query(By.directive(MapList))).toBeNull();
    });
  });

  describe('signed out, Maps area', () => {
    it.each(['/maps', '/maps/4/editor'])('sends %s to /login with a returnUrl', async (url) => {
      const harness = await RouterTestingHarness.create();
      await harness.navigateByUrl(url);
      expect(routerUrl()).toBe(`/login?returnUrl=${encodeURIComponent(url)}`);
    });
  });

  describe('signed out, Matches area', () => {
    it.each(['/matches', '/matches/new', '/matches/7', '/rounds/new', '/rounds/9'])(
      'sends %s to /login with a returnUrl',
      async (url) => {
        const harness = await RouterTestingHarness.create();
        await harness.navigateByUrl(url);
        expect(routerUrl()).toBe(`/login?returnUrl=${encodeURIComponent(url)}`);
      },
    );
  });

  describe('signed out, bulk screens', () => {
    it.each(['/teams/generate', '/teams/import'])(
      'sends %s to /login with a returnUrl',
      async (url) => {
        const harness = await RouterTestingHarness.create();
        await harness.navigateByUrl(url);
        expect(routerUrl()).toBe(`/login?returnUrl=${encodeURIComponent(url)}`);
      },
    );
  });
});
