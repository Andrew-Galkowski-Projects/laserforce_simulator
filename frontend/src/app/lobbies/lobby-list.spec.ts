import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MATERIAL_ANIMATIONS } from '@angular/material/core';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../environments/environment';
import { HostedLobby } from '../api/lobbies.service';
import { DESKTOP_USER, USER, signIn } from '../api/testing/auth-fixtures';
import { routes } from '../app.routes';
import { authInterceptor } from '../auth/auth.interceptor';
import { User } from '../auth/user';

const MANAGE = `${environment.apiBaseUrl}/lobbies/manage/`;
const STAFF: User = { ...USER, is_staff: true };
const LOBBY: HostedLobby = {
  id: 'abc-1',
  name: "Zed's lobby",
  kind: 'listen',
  hosted_by: 'Zed',
  map: 'sacramento',
  players: 3,
  max_players: 12,
  lobby_mode: 'pick',
  phase: 'waiting',
  build: 'v0.4.0',
  protocol: 7,
};

describe('Game lobbies', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;

  async function open(user: User = STAFF): Promise<void> {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: MATERIAL_ANIMATIONS, useValue: { animationsDisabled: true } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn(user);
    harness = await RouterTestingHarness.create();
    await harness.navigateByUrl('/lobbies');
  }

  async function answer(lobbies: HostedLobby[]): Promise<void> {
    http.expectOne(MANAGE).flush({ data: { lobbies, address_mismatches: 4 }, meta: {} });
    await harness.fixture.whenStable();
  }

  async function press(label: string, root: ParentNode): Promise<void> {
    const button = [...root.querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === label,
    );
    expect(button, label).toBeDefined();
    button?.click();
    await harness.fixture.whenStable();
  }

  afterEach(() => {
    http.verify();
    document.querySelector('.cdk-overlay-container')?.remove();
  });

  const page = (): HTMLElement => harness.fixture.nativeElement as HTMLElement;
  const text = (): string => (page().textContent ?? '').replace(/\s+/g, ' ');
  const dialog = (): HTMLElement => document.querySelector('mat-dialog-container') as HTMLElement;

  it('shows each lobby with its host', async () => {
    await open();
    const server = { ...LOBBY, id: 'd', name: 'Big server', kind: 'dedicated', hosted_by: '' };
    await answer([LOBBY, server as HostedLobby]);
    expect(text()).toContain("Zed's lobby");
    expect(text()).toContain('Hosted by Zed');
    expect(text()).toContain('3 of 12 players, map sacramento, game version v0.4.0');
    expect(text()).toContain('Dedicated server');
    expect(text()).toContain('since the list last restarted: 4.');
  });

  it('says when nobody is hosting', async () => {
    await open();
    await answer([]);
    expect(text()).toContain('Nobody is hosting a game right now.');
  });

  it.each([
    ['Remove', false],
    ['Remove and block', true],
  ])('%s asks first, then takes the lobby down', async (label, block) => {
    await open();
    await answer([LOBBY]);
    await press(label, page());
    http.expectNone((req) => req.method === 'POST');
    await press(label, dialog());
    const sent = http.expectOne(`${environment.apiBaseUrl}/lobbies/abc-1/take-down/`);
    expect(sent.request.body).toEqual({ block });
    sent.flush({ data: { id: 'abc-1' }, meta: {} });
    await harness.fixture.whenStable();
    await answer([]);
    expect(text()).toContain("Removed “Zed's lobby”");
    expect(text()).toContain('Nobody is hosting');
  });

  it('shows why the list could not be read', async () => {
    await open();
    http.expectOne(MANAGE).flush(
      {
        errors: [{ code: 'not_found', message: 'This address does not hold it.', field: null }],
        meta: {},
      },
      { status: 404, statusText: 'Not Found' },
    );
    await harness.fixture.whenStable();
    expect(page().querySelector('[role=alert]')?.textContent).toContain('does not hold it');
  });

  it.each([
    ['a player', USER],
    ['the Desktop App', { ...DESKTOP_USER, is_staff: true }],
  ])('sends %s home', async (_who, user) => {
    await open(user);
    expect(TestBed.inject(Router).url).toBe('/');
    http.expectNone(MANAGE);
    http.match(() => true); // What the landing page loads.
  });
});
