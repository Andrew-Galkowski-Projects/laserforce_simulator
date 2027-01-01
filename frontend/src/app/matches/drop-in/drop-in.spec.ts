import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../../environments/environment';
import { signIn } from '../../api/testing/auth-fixtures';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';
import { stubCanvasContext } from '../testing/fake-canvas';
import { LIVE_MAP_PLAYERS, liveFrame, liveRow, newGame, roundLive } from '../testing/live-fixtures';
import { roundDetail } from '../testing/match-fixtures';
import {
  PLAYBACK_PLAYERS,
  playbackMap,
  playbackPlayer,
  playbackSnapshot,
  roundPlayback,
} from '../testing/playback-fixtures';
import { scoreboardRow, scoreboardSide } from '../testing/scoreboard-fixtures';
import { DropInStage } from './drop-in-stage';
import { LiveFrame } from './live-protocol';
import { LIVE_WORKER } from './live-simulator';
import { FakeWorker } from './testing/fake-worker';

const BASE = environment.apiBaseUrl;
/** A frame that agrees with `PLAYBACK_PLAYERS`. */
const SAME = [liveRow(101, { lives: 15 }), liveRow(102, { lives: 20 }), liveRow(201), liveRow(202)];

describe('Drop in (/rounds/:id/play)', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;
  let worker: FakeWorker;
  let restoreCanvas: () => void;

  beforeEach(() => {
    localStorage.clear();
    restoreCanvas = stubCanvasContext();
  });
  afterEach(() => {
    http.verify({ ignoreCancelled: true });
    restoreCanvas();
  });

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const text = (el: Element | null | undefined): string =>
    el?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
  const button = (label: string): HTMLButtonElement =>
    [...page().querySelectorAll('button')].find((b) => text(b).includes(label))!;
  async function click(label: string): Promise<void> {
    button(label).click();
    await harness.fixture.whenStable();
  }

  /** Opens `url` signed in, with a stand-in for the simulator. */
  async function visit(url: string): Promise<void> {
    worker = new FakeWorker();
    TestBed.configureTestingModule({
      providers: [
        provideRouter(routes),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: LIVE_WORKER, useValue: () => worker as unknown as Worker },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    await signIn();
    harness = await RouterTestingHarness.create();
    await harness.navigateByUrl(url);
  }

  /** Opens a new game (LIVE-07); `failure` is the reason it is refused. */
  async function openNewGame(failure = ''): Promise<void> {
    await visit('/rounds/new-game/play?team_red=3&team_blue=4&arena_map=12');
    const engine = http.expectOne(`${BASE}/rounds/live-engine/`);
    const game = http.expectOne((r) => r.url === `${BASE}/rounds/new-game/`);
    expect(game.request.params.toString()).toBe('team_red=3&team_blue=4&arena_map=12');
    engine.flush({ data: { files: { 'a.py': '' } }, meta: {} });
    if (failure) {
      game.flush(
        { errors: [{ code: 'invalid', message: failure, field: null }], meta: {} },
        { status: 400, statusText: 'Bad' },
      );
    } else game.flush({ data: newGame(), meta: {} });
    await harness.fixture.whenStable();
  }

  /** Opens the page; `players` are the Playback's, and `failure` the reason `live/` refuses. */
  async function open(query = '?t=60', players = PLAYBACK_PLAYERS, failure = ''): Promise<void> {
    await visit(`/rounds/9/play${query}`);
    http.expectOne(`${BASE}/rounds/9/`).flush({
      data: roundDetail({
        id: 9,
        team_red_name: 'Comets',
        team_blue_name: 'Vipers',
        winner_name: 'Vipers',
        scoreboard: {
          red: scoreboardSide([
            scoreboardRow({ points_scored: 4100, mvp: 9.5, tags_made: 30 }),
            scoreboardRow({ player_id: 102, points_scored: 900 }),
          ]),
          blue: scoreboardSide([
            scoreboardRow({ player_id: 201, team_color: 'blue', points_scored: 6000 }),
          ]),
        },
      }),
    });
    const map = playbackMap({ players: LIVE_MAP_PLAYERS });
    http
      .expectOne(`${BASE}/rounds/9/playback/`)
      .flush({ data: roundPlayback({ players, map }), meta: {} });
    http
      .expectOne(`${BASE}/rounds/live-engine/`)
      .flush({ data: { files: { 'a.py': '' } }, meta: {} });
    const live = http.expectOne(`${BASE}/rounds/9/live/`);
    if (failure) {
      live.flush(
        { errors: [{ code: 'invalid', message: failure, field: null }], meta: {} },
        { status: 400, statusText: 'Bad' },
      );
    } else live.flush({ data: roundLive(), meta: {} });
    await harness.fixture.whenStable();
  }

  /** Answers the last join. */
  async function join(frame: Partial<LiveFrame> = {}): Promise<void> {
    worker.say({ type: 'ready' });
    const { game } = worker.sent.at(-1) as { game: number };
    worker.say({ type: 'joined', frame: liveFrame({ tick: 120, players: SAME, ...frame }), game });
    await harness.fixture.whenStable();
  }

  it('gets the simulator ready for the moment while the person picks', async () => {
    await open();
    expect(worker.sent[0]).toMatchObject({ type: 'load', tick: 120 });
    expect(text(page().querySelector('.dr-kicker'))).toBe('Drop in at 1:00');
    expect(page().querySelectorAll('.dr-slot')).toHaveLength(4);
    await click('Cleo');
    expect(button('Drop in as')).toBeDefined();
    expect(text(button('Drop in as'))).toBe('Drop in as Cleo');
    expect(text(page().querySelector('.dr-keys'))).toContain('or resupply a teammate');
  });

  it('never starts in the last seconds of the Round', async () => {
    await open('?t=9999');
    expect(worker.sent[0]).toMatchObject({ tick: 1770 });
  });

  it('does not offer a player who is already out', async () => {
    const out = playbackPlayer(101, [playbackSnapshot({ lives: 0, eliminated: true })]);
    await open('?t=60', [out, ...PLAYBACK_PLAYERS.slice(1)]);
    expect(button('Ace').disabled).toBe(true);
    expect(text(button('Ace'))).toContain('out');
    expect(button('Drop in as')).toBeDefined();
    expect(text(button('Drop in as'))).not.toContain('Ace');
  });

  it('waits for the Round, then plays; Leave goes back to the picker', async () => {
    await open();
    await click('Drop in as Ace');
    expect(text(page())).toContain('You drop in when this is done');
    await join();
    expect(page().querySelector('app-drop-in-stage')).not.toBeNull();
    expect(text(page())).not.toContain('The simulator has changed');
    await click('Leave');
    expect(page().querySelector('app-drop-in-stage')).toBeNull();
    expect(page().querySelectorAll('.dr-slot')).toHaveLength(4);
  });

  it('says so when the Round no longer replays as its Playback shows it', async () => {
    await open();
    await click('Drop in as Ace');
    await join({ players: [liveRow(101, { lives: 3 }), ...SAME.slice(1)] });
    expect(text(page().querySelector('.dr-note'))).toContain('The simulator has changed');
  });

  it('sums up what the person did when it ends, and plays again', async () => {
    await open();
    await click('Drop in as Ace');
    await join();
    const stage = harness.routeDebugElement!.query(By.directive(DropInStage));
    const game = (stage.componentInstance as DropInStage).game();
    game.receive(
      liveFrame({
        tick: 121,
        players: [liveRow(101, { lives: 0, score: 300, tags: 3 })],
        mvp: 2.5,
      }),
    );
    (stage.componentInstance as DropInStage).finished.emit();
    await harness.fixture.whenStable();
    const card = text(page().querySelector('.dr-card'));
    expect(card).toContain('You are out');
    expect(card).toContain('Your score300');
    expect(text(page().querySelector('.dr-card dl'))).not.toContain('MVP');
    const rows = [...page().querySelectorAll('.dr-card tr')].map((tr) =>
      [...tr.children].map((cell) => text(cell)),
    );
    expect(rows).toEqual([
      ['', 'Yours, at 1:00', 'Saved'],
      ['Score', '300', '4,100'],
      ['MVP', '2.50', '9.50'],
      ['Tags', '3', '30'],
      ['Out at', '1:00', 'Survived'],
      ['Comets', '300', '5,000'],
      ['Vipers', '0', '6,000'],
    ]);
    expect(card).toContain('Vipers won the saved Round.');
    await click('Play again');
    expect(worker.sent.at(-1)).toMatchObject({ type: 'join', playerId: 101 });
  });

  it('keeps a changed setting', async () => {
    await open();
    await click('Settings');
    const fog = [...page().querySelectorAll<HTMLInputElement>('input[type=checkbox]')].at(-1)!;
    fog.click();
    await harness.fixture.whenStable();
    expect(JSON.parse(localStorage.getItem('lf-drop-in')!)).toMatchObject({ fog: false });
  });

  it('binds the next key pressed', async () => {
    await open();
    await click('Settings');
    page().querySelector<HTMLButtonElement>('[aria-label="Ping: change key"]')!.click();
    await harness.fixture.whenStable();
    expect(text(page())).toContain('Press a key');
    window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyG' }));
    await harness.fixture.whenStable();
    expect(text(page().querySelector('[aria-label="Ping: change key"]'))).toBe('G');
  });

  it('shows why a Round cannot be played', async () => {
    await open('', PLAYBACK_PLAYERS, 'Only a simulated Round can be played.');
    expect(text(page().querySelector('[role="alert"]'))).toContain('Only a simulated Round');
  });

  it('says the Live round stopped when the simulator fails', async () => {
    await open();
    worker.say({ type: 'error', message: 'WebAssembly is not available' });
    await harness.fixture.whenStable();
    expect(text(page().querySelector('[role="alert"]'))).toContain('The Live round stopped');
    expect(button('Drop in as Ace').disabled).toBe(true);
  });

  it('offers the twelve of a new game with the lives they start on', async () => {
    await openNewGame();
    expect(worker.sent[0]).toMatchObject({ type: 'load', tick: 0, round: { seed: null } });
    expect(text(page().querySelector('.dr-kicker'))).toBe('New game on Warehouse');
    expect(text(page().querySelector('h1'))).toBe('Comets vs Vipers');
    expect(text(button('Ace'))).toContain('10 lives');
    expect(text(page())).not.toContain('Playback');
    const change = [...page().querySelectorAll('a')].find((a) => text(a) === 'Change teams or map');
    expect(change?.getAttribute('href')).toBe(
      '/rounds/new-game?team_red=3&team_blue=4&arena_map=12',
    );
  });

  it('plays a new game, sums up both teams, and plays another', async () => {
    await openNewGame();
    await click('Play as Ace');
    await join({ tick: 0 });
    expect(page().querySelector('.dr-note')).toBeNull();
    const stage = harness.routeDebugElement!.query(By.directive(DropInStage));
    const game = (stage.componentInstance as DropInStage).game();
    game.receive(
      liveFrame({
        tick: 1,
        players: [liveRow(101, { score: 300 }), ...SAME.slice(1)],
        over: true,
        mvp: 3,
      }),
    );
    (stage.componentInstance as DropInStage).finished.emit();
    await harness.fixture.whenStable();
    const card = text(page().querySelector('.dr-card'));
    expect(card).toContain('MVP3.00');
    expect(card).toContain('Comets (red)300');
    expect(card).toContain('Vipers (blue)0');
    expect(card).not.toContain('dropped in');
    expect(card).not.toContain('Saved');
    await click('Play again');
    expect(worker.sent.at(-1)).toMatchObject({ type: 'join', playerId: 101 });
  });

  it('says why a new game cannot be played, with the way back', async () => {
    await openNewGame('A team cannot play against itself!');
    const alert = page().querySelector('[role="alert"]');
    expect(text(alert)).toContain('A team cannot play against itself!');
    expect(alert?.querySelector('a')?.getAttribute('href')).toBe('/rounds/new-game');
  });
});
