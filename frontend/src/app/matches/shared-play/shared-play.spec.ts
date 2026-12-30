import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { Location } from '@angular/common';
import { DESKTOP_USER, signIn } from '../../api/testing/auth-fixtures';
import { releaseLeaguesLoads } from '../../leagues/testing/leagues-loads';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';
import { environment } from '../../../environments/environment';
import { liveFrame, newGame } from '../testing/live-fixtures';
import { OPEN_SOCKET, UNREACHABLE, liveAddress } from './shared-line';
import { FromServer, SharedLobby, SharedMember, ToServer } from './shared-protocol';

/** The browser's end of a connection; the spec plays the server. */
class FakeSocket {
  readyState: number = WebSocket.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  readonly sent: ToServer[] = [];

  constructor(readonly url: string) {}

  send(data: string): void {
    this.sent.push(JSON.parse(data) as ToServer);
  }
  close(): void {
    this.readyState = WebSocket.CLOSED;
    this.onclose?.();
  }
  answer(): void {
    this.readyState = WebSocket.OPEN;
    this.onopen?.();
  }
  say(...messages: FromServer[]): void {
    for (const message of messages) this.onmessage?.({ data: JSON.stringify(message) });
  }
}

const SLOTS = { red_commander: 101, red_medic: 102, blue_heavy: 201, blue_ammo: 202 };
const ANN: SharedMember = { id: 1, name: 'Ann', slot: null };
const BOB: SharedMember = { id: 2, name: 'Bob', slot: null };

function lobby(overrides: Partial<SharedLobby> = {}): FromServer {
  const base: SharedLobby = {
    state: 'lobby',
    public: true,
    host: 1,
    members: [ANN, BOB],
    slots: SLOTS,
  };
  return { t: 'lobby', ...base, ...overrides };
}

const welcome = (member: number): FromServer => ({
  t: 'welcome',
  code: 'ABCDEF',
  member,
  key: 'secret',
  setup: newGame(),
});

describe('liveAddress', () => {
  it.each([
    ['ws://localhost:8010', 'http:', 'localhost:8000', 'ws://localhost:8010'],
    ['/live/', 'https:', 'sim.example', 'wss://sim.example/live/'],
    ['/live/', 'http:', '10.0.0.5:8000', 'ws://10.0.0.5:8000/live/'],
    ['/live/', 'http:', 'localhost:8000', 'ws://localhost:8001'],
  ])('%s on %s//%s is %s', (liveUrl, protocol, host, address) => {
    const hostname = host.split(':')[0];
    expect(liveAddress(liveUrl, { protocol, host, hostname })).toBe(address);
  });
});

describe('Shared games (LIVE-08, LIVE-09)', () => {
  let sockets: FakeSocket[];
  let harness: RouterTestingHarness;

  const page = (): HTMLElement => harness.routeNativeElement!;
  const text = (el: Element | null | undefined): string =>
    (el?.textContent ?? '').replace(/\s+/g, ' ').trim();
  const button = (label: string): HTMLButtonElement =>
    [...page().querySelectorAll('button')].find((b) => text(b).startsWith(label))!;
  const socket = (): FakeSocket => sockets.at(-1)!;
  const settle = (): Promise<unknown> => harness.fixture.whenStable();

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    sockets = [];
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        {
          provide: OPEN_SOCKET,
          useValue: (url: string) => {
            const made = new FakeSocket(url);
            sockets.push(made);
            return made as unknown as WebSocket;
          },
        },
      ],
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    TestBed.inject(HttpTestingController).verify();
  });

  async function visit(url: string, state?: unknown): Promise<void> {
    harness = await RouterTestingHarness.create();
    if (state) {
      await TestBed.inject(Router).navigateByUrl(url, { state: state as Record<string, unknown> });
      harness.detectChanges();
    } else await harness.navigateByUrl(url);
    await settle();
  }

  async function giveName(name: string): Promise<void> {
    const input = page().querySelector<HTMLInputElement>('input[name=name]')!;
    input.value = name;
    input.dispatchEvent(new Event('input'));
    await settle();
    page().querySelector<HTMLButtonElement>('button[type=submit]')!.click();
    socket().answer();
  }

  /** Bob, a guest, joins Ann's game. */
  async function joinAsBob(...then: FromServer[]): Promise<void> {
    await visit('/play/abcdef');
    await giveName('Bob');
    socket().say(welcome(2), lobby(), ...then);
    await settle();
  }

  describe('the list (/play)', () => {
    it('shows the public games to a guest, with no way to host', async () => {
      await visit('/play');
      expect(socket().url).toBe(environment.liveUrl);
      socket().answer();
      expect(socket().sent).toEqual([{ t: 'list' }]);
      socket().say({
        t: 'list',
        games: [
          {
            code: 'ABCDEF',
            state: 'playing',
            host: 'Ann',
            people: 1,
            team_red_name: 'Comets',
            team_blue_name: 'Vipers',
            arena_map_name: 'Warehouse',
          },
        ],
      });
      await settle();
      expect(text(page().querySelector('.sh-games'))).toBe(
        'Comets vs Vipers Warehouse, hosted by Ann, 1 person, playing now Drop in',
      );
      expect(page().querySelector('.sh-games a')?.getAttribute('href')).toBe('/play/ABCDEF');
      expect(page().querySelector('a[href="/rounds/host-game"]')).toBeNull();
    });

    it('offers hosting to an Account and says when there is no game', async () => {
      await signIn();
      await visit('/play');
      socket().answer();
      socket().say({ t: 'list', games: [] });
      await settle();
      expect(page().querySelector('a[href="/rounds/host-game"]')).not.toBeNull();
      expect(text(page().querySelector('.sh-games'))).toBe('No public games right now. Host one.');
    });

    it('is not there in the Desktop App', async () => {
      await signIn(DESKTOP_USER);
      harness = await RouterTestingHarness.create();
      await harness.navigateByUrl('/play');
      expect(TestBed.inject(Router).url).toBe('/');
      expect(sockets).toHaveLength(0);
      releaseLeaguesLoads();
      TestBed.inject(HttpTestingController).expectOne((r) =>
        r.url.endsWith('/accounts/desktop-update/'),
      );
    });

    it('opens the game of a pasted link', async () => {
      await visit('/play');
      const input = page().querySelector<HTMLInputElement>('input[name=code]')!;
      input.value = ' https://sim.example/play/abcdef ';
      input.dispatchEvent(new Event('input'));
      await settle();
      button('Join').click();
      await settle();
      expect(TestBed.inject(Router).url).toBe('/play/ABCDEF');
    });

    it('says when the game server is away', async () => {
      await visit('/play');
      socket().close();
      await settle();
      expect(text(page().querySelector('[role=alert]'))).toBe(UNREACHABLE);
    });
  });

  describe('the lobby (/play/:code)', () => {
    it('lets a guest in with a name, and remembers the key for the way back', async () => {
      await joinAsBob();
      expect(socket().sent).toEqual([{ t: 'join', code: 'ABCDEF', name: 'Bob', key: null }]);
      expect(sessionStorage.getItem('lf-shared-ABCDEF')).toBe('secret');
      expect(text(page().querySelector('.sh-invite code'))).toContain('/play/ABCDEF');
      expect(text(page())).toContain('Waiting for Ann to start the game.');
      expect(button('Start the game')).toBeUndefined();
    });

    it('goes straight back in after a reload', async () => {
      sessionStorage.setItem('lf-shared-ABCDEF', 'secret');
      localStorage.setItem('lf-play-name', 'Bob');
      await visit('/play/ABCDEF');
      socket().answer();
      expect(socket().sent).toEqual([{ t: 'join', code: 'ABCDEF', name: 'Bob', key: 'secret' }]);
    });

    it('hosts the game of the ticket and takes on its address', async () => {
      await signIn();
      await visit('/play/new', { ticket: 'signed' });
      await giveName('Ann');
      expect(socket().sent).toEqual([{ t: 'host', ticket: 'signed', name: 'Ann' }]);
      socket().say(welcome(1), lobby({ members: [ANN] }));
      await settle();
      expect(TestBed.inject(Location).path()).toBe('/play/ABCDEF');
      expect(button('Start the game').disabled).toBe(true);
      socket().say(lobby({ members: [{ ...ANN, slot: 'red_commander' }] }));
      await settle();
      button('Start the game').click();
      expect(socket().sent.at(-1)).toEqual({ t: 'start' });
    });

    it('sends someone without a ticket to the setup form', async () => {
      await visit('/play/new');
      expect(sockets).toHaveLength(0);
      expect(page().querySelector('main a[href="/rounds/host-game"]')).not.toBeNull();
    });

    it('shows who has which player, and picks or gives back your own', async () => {
      await joinAsBob(lobby({ members: [{ ...ANN, slot: 'red_commander' }, BOB] }));
      const slots = [...page().querySelectorAll<HTMLButtonElement>('.dr-slot')];
      expect(slots.map((s) => [text(s.querySelector('small')), s.disabled])).toEqual([
        ['Ann', true],
        ['Simulator', false],
        ['Simulator', false],
        ['Simulator', false],
      ]);
      slots[2].click();
      expect(socket().sent.at(-1)).toEqual({ t: 'pick', slot: 'blue_heavy' });
      socket().say(lobby({ members: [ANN, { ...BOB, slot: 'blue_heavy' }] }));
      await settle();
      expect(text(page().querySelector('.sh-watching'))).toBe('No player yet: Ann');
      page().querySelectorAll<HTMLButtonElement>('.dr-slot')[2].click();
      expect(socket().sent.at(-1)).toEqual({ t: 'pick', slot: null });
    });

    it('says why something was refused', async () => {
      await joinAsBob({ t: 'error', message: 'Ann has that player.' });
      expect(text(page().querySelector('[role=alert]'))).toBe('Ann has that player.');
      expect(page().querySelector('.sh-invite')).not.toBeNull();
    });
  });

  describe('playing', () => {
    const playing = lobby({ state: 'playing', members: [ANN, { ...BOB, slot: 'red_commander' }] });

    it('opens the arena with the first frame, and closes it when the player is given back', async () => {
      await joinAsBob(playing, { t: 'frame', frame: liveFrame(), ack: 0 });
      expect(page().querySelector('app-drop-in-stage')).not.toBeNull();
      socket().say(lobby({ state: 'playing' }), {
        t: 'watch',
        tick: 101,
        over: false,
        score: { red: 1200, blue: 300 },
      });
      await settle();
      expect(page().querySelector('app-drop-in-stage')).toBeNull();
      expect(text(page())).toContain('The game is on: red 1,200, blue 300.');
    });

    it('comes back by itself after the connection broke', async () => {
      await joinAsBob(playing);
      vi.useFakeTimers();
      socket().close();
      harness.detectChanges();
      expect(text(page().querySelector('[role=status]'))).toContain('The connection broke.');
      vi.advanceTimersByTime(2000);
      expect(sockets).toHaveLength(2);
      socket().answer();
      expect(socket().sent).toEqual([{ t: 'join', code: 'ABCDEF', name: 'Bob', key: 'secret' }]);
      socket().say(welcome(2), playing);
      harness.detectChanges();
      expect(text(page())).not.toContain('The connection broke.');
    });

    it('gives up when the game ended while the connection was away', async () => {
      await joinAsBob(playing);
      vi.useFakeTimers();
      socket().close();
      vi.advanceTimersByTime(2000);
      socket().answer();
      socket().say({ t: 'error', message: 'There is no game with that code.' });
      harness.detectChanges();
      expect(text(page().querySelector('[role=alert]'))).toBe('There is no game with that code.');
      expect(page().querySelector('.sh-invite')).toBeNull();
      vi.advanceTimersByTime(60_000);
      expect(sockets).toHaveLength(2);
    });

    it('lets the host open the lobby again after the game', async () => {
      await joinAsBob(lobby({ state: 'over', host: 2 }));
      button('Play another game').click();
      expect(socket().sent.at(-1)).toEqual({ t: 'again' });
    });
  });
});
