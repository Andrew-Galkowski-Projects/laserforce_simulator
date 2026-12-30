import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { By, Title } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../../environments/environment';
import { GameRound, RoundHeatmap, RoundPlayback, RoundTimeline } from '../../api/rounds.models';
import { signIn } from '../../api/testing/auth-fixtures';
import { APP_TITLE } from '../../app-title';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';
import { LineChart } from '../../shared/line-chart';
import { spacedText } from '../../shared/testing/spaced-text';
import { ArenaHeat } from '../shared/arena-heat/arena-heat';
import { stubCanvasContext } from '../testing/fake-canvas';
import { roundDetail } from '../testing/match-fixtures';
import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { scoreboardRow, scoreboardSide } from '../testing/scoreboard-fixtures';
import { timeline, timelineEvent } from '../testing/timeline-fixtures';
import { RoundPlayer } from './round-player';

const BASE = environment.apiBaseUrl;

/** Comets (red: Ace) vs Vipers (blue: Bolt). */
function round(ace: Parameters<typeof scoreboardRow>[0] = {}): GameRound {
  return roundDetail({
    id: 9,
    team_red_name: 'Comets',
    team_blue_name: 'Vipers',
    scoreboard: {
      red: scoreboardSide([scoreboardRow({ player_id: 101, name: 'Ace', ...ace })]),
      blue: scoreboardSide([
        scoreboardRow({ player_id: 201, name: 'Bolt', role: 'heavy', team_color: 'blue' }),
      ]),
    },
  });
}

function heatmap(overrides: Partial<RoundHeatmap> = {}): RoundHeatmap {
  return {
    round_id: 9,
    has_map: true,
    arena_map: { id: 7, name: 'Warehouse' },
    zone_size: 40,
    cell_occupancy_json: { '101': { '0,0': 4 }, '201': { '2,1': 9 } },
    player_roster: [
      { id: 101, name: 'Ace', role: 'scout', team_color: 'red' },
      { id: 201, name: 'Bolt', role: 'heavy', team_color: 'blue' },
    ],
    map_notice: null,
    ...overrides,
  };
}

const NO_MAP = heatmap({ has_map: false, arena_map: null, zone_size: null });

const notFound = [
  { errors: [{ code: 'not_found', message: 'Not found.', field: null }], meta: {} },
  { status: 404, statusText: 'Not Found' },
] as const;

describe('Round player page (/rounds/:id/players/:playerId)', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;
  let restoreCanvas: () => void;

  beforeEach(async () => {
    restoreCanvas = stubCanvasContext();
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
    http.verify({ ignoreCancelled: true });
    restoreCanvas();
  });

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const text = (selector: string): string => spacedText(page().querySelector(selector));
  const link = (label: string): string | null | undefined =>
    [...page().querySelectorAll('a')]
      .find((a) => spacedText(a).includes(label))
      ?.getAttribute('href');
  const stats = (): Record<string, string> =>
    Object.fromEntries(
      [...page().querySelectorAll('.rp-stat')].map((el) => [
        spacedText(el.querySelector('dt')),
        spacedText(el.querySelector('dd')),
      ]),
    );
  const rows = (): string[] => [...page().querySelectorAll('.rp-event')].map((r) => spacedText(r));
  const charts = (): LineChart[] =>
    harness.fixture.debugElement
      .queryAll(By.directive(LineChart))
      .map((d) => d.componentInstance as LineChart);
  const arenaHeat = (): ArenaHeat | undefined =>
    harness.fixture.debugElement.query(By.directive(ArenaHeat))?.componentInstance as
      ArenaHeat | undefined;

  /** Navigates and answers the Round, timeline and playback GETs (not the heatmap). */
  async function load(
    playerId: number | string,
    r: GameRound,
    t: RoundTimeline,
    p: RoundPlayback,
  ): Promise<void> {
    await harness.navigateByUrl(`/rounds/9/players/${playerId}`);
    http.expectOne(`${BASE}/rounds/9/`).flush({ data: r, meta: {} });
    http.expectOne(`${BASE}/rounds/9/timeline/`).flush({ data: t, meta: {} });
    http.expectOne(`${BASE}/rounds/9/playback/`).flush({ data: p, meta: {} });
    await harness.fixture.whenStable();
  }

  /** Opens Ace's page with every GET answered; `h` defaults to a map-less Round. */
  async function open({
    r = round(),
    t = timeline(),
    p = roundPlayback(),
    h = NO_MAP,
  }: {
    r?: GameRound;
    t?: RoundTimeline;
    p?: RoundPlayback;
    h?: RoundHeatmap;
  } = {}): Promise<void> {
    await load(101, r, t, p);
    http.expectOne(`${BASE}/rounds/9/heatmap/`).flush({ data: h, meta: {} });
    await harness.fixture.whenStable();
  }

  describe('page head', () => {
    it('names the player, their role, Side and Team, and titles the tab', async () => {
      await open();
      expect(harness.fixture.debugElement.query(By.directive(RoundPlayer))).not.toBeNull();
      expect(text('h1')).toBe('Ace');
      expect(text('.rp-meta')).toContain('SCT');
      expect(text('.rp-meta')).toContain('R Comets');
      expect(text('.rp-meta')).toContain('Survived');
      expect(text('.rp-kicker')).toContain('Comets vs Vipers');
      expect(TestBed.inject(Title).getTitle()).toBe(`Round Player - ${APP_TITLE}`);
    });

    it('says when an eliminated player went out', async () => {
      await open({ r: round({ is_eliminated: true, eliminated_timestamp: '9:12' }) });
      expect(text('.rp-meta')).toContain('Eliminated at 9:12');
    });

    it('links back to the Round and to the career stats', async () => {
      await open();
      expect(link('Back to Round')).toBe('/rounds/9');
      expect(link('Career stats')).toBe('/players/101/stats');
    });
  });

  describe('stat line', () => {
    it("shows the player's own scoreboard row", async () => {
      await open({
        r: round({
          points_scored: 5120,
          mvp: 12.5,
          tags_made: 30,
          times_tagged: 12,
          accuracy: 42,
          final_lives: 3,
          final_shots: 17,
          final_special: 4,
          resupplies_given: 6,
          combo_resupply_count: 2,
          missiles_landed: 1,
          starting_missiles: 5,
          times_missiled: 2,
          specials_used: 3,
          follow_up_shots: 7,
          reaction_shots: 8,
          final_medic_hits: 9,
        }),
      });
      expect(stats()).toEqual({
        Points: '5,120',
        MVP: '12.50',
        Accuracy: '42%',
        'Hit Diff': '2.50',
        'Tags made': '30',
        'Times tagged': '12',
        'Follow-up shots': '7',
        'Reaction shots': '8',
        'Medic hits': '9',
        'Missiles landed': '1/5',
        'Times missiled': '2',
        'Lives left': '3',
        'Shots left': '17',
        'SP left': '4',
        'Specials used': '3',
        'Resupplies given': '6',
        'Combo resupplies': '2',
      });
    });

    it('shows "—" for the Hit Diff of a player never tagged', async () => {
      await open({ r: round({ times_tagged: 0 }) });
      expect(stats()['Hit Diff']).toBe('—');
    });

    it('shows "—" for lives and shots a real log did not record', async () => {
      const unknown = playbackSnapshot({ lives: null, shots: null });
      await open({ p: roundPlayback({ players: [playbackPlayer(101, [unknown])] }) });
      expect(stats()['Lives left']).toBe('—');
      expect(stats()['Shots left']).toBe('—');
      expect(charts().map((c) => c.title())).toEqual(['Points over time', 'SP over time']);
    });
  });

  describe('charts', () => {
    it("draws only this player's line on each of the four charts", async () => {
      await open({
        p: roundPlayback({
          players: [
            playbackPlayer(101, [playbackSnapshot(), playbackSnapshot({ tick: 120, score: 100 })]),
            playbackPlayer(201),
          ],
        }),
      });
      expect(charts().map((c) => c.title())).toEqual([
        'Shots over time',
        'Lives over time',
        'Points over time',
        'SP over time',
      ]);
      for (const c of charts()) expect(c.datasets().map((d) => d.label)).toEqual(['Ace']);
      expect(charts()[2].datasets()[0].points).toEqual([
        { sec: 0, value: 0 },
        { sec: 60, value: 100 },
      ]);
    });

    it("marks this player's eliminations and specials, naming only other players", async () => {
      await open({
        t: timeline({
          events: [
            timelineEvent({ tick: 100, event_type: 'elimination' }),
            timelineEvent({
              tick: 200,
              event_type: 'elimination',
              actor_id: 202,
              target_id: 102,
              target_name: 'Cleo',
            }),
            timelineEvent({ tick: 300, event_type: 'special', target_id: null }),
            timelineEvent({
              tick: 400,
              event_type: 'elimination',
              actor_id: 201,
              target_id: 101,
              target_name: 'Ace',
            }),
          ],
        }),
      });
      expect(
        charts()[0]
          .overlays()
          .map((o) => o.label),
      ).toEqual(['Bolt', '', 'Out']);
    });
  });

  describe('events', () => {
    const events = [
      timelineEvent({
        tick: 0,
        event_type: 'movement',
        description: 'Ace moved',
        points: 0,
        target_id: null,
      }),
      timelineEvent({ tick: 120 }),
      timelineEvent({
        tick: 130,
        description: 'Bolt tagged Ace',
        actor_id: 201,
        actor_name: 'Bolt',
        actor_side: 'blue',
        target_id: 101,
        target_name: 'Ace',
        target_side: 'red',
      }),
      timelineEvent({ tick: 140, actor_id: 202, target_id: 102, description: 'Dax tagged Cleo' }),
    ];

    it("lists the player's own events, with points only for what they scored", async () => {
      await open({ t: timeline({ events }) });
      expect(rows()).toEqual([
        '01:00 Tag Ace tagged Bolt B Bolt +100',
        '01:05 Tag Bolt tagged Ace B Bolt',
      ]);
    });

    it('links the other player to their own page for this Round', async () => {
      await open({ t: timeline({ events }) });
      expect(page().querySelector('.rp-event a')?.getAttribute('href')).toBe(
        '/rounds/9/players/201',
      );
    });

    it('hides movement until it is asked for', async () => {
      await open({ t: timeline({ events }) });
      page().querySelector<HTMLInputElement>('.rp-events mat-checkbox input')?.click();
      await harness.fixture.whenStable();
      expect(rows()[0]).toBe('00:00 Movement Ace moved');
    });

    it('says so when the Round holds no events for the player', async () => {
      await open({ t: timeline({ events: [] }) });
      expect(rows()).toEqual([]);
      expect(text('.rp-events')).toContain('No events for this player');
    });
  });

  describe('movement', () => {
    it("paints only this player's Cell occupancy over the arena", async () => {
      await open({ h: heatmap() });
      http.expectOne(`${BASE}/maps/7/processed-image/`).error(new ProgressEvent('offline'));
      expect(arenaHeat()?.occupancy()).toEqual({ '0,0': 4 });
      expect(arenaHeat()?.zoneSize()).toBe(40);
      await harness.fixture.whenStable();
      expect(text('.rp-movement [role="alert"]')).not.toBe('');
      expect(text('h1')).toBe('Ace');
    });

    it('says why there is no map', async () => {
      await open({ h: { ...NO_MAP, map_notice: 'No map: "Greybox" is not loaded.' } });
      expect(text('.rp-movement')).toContain('No map: "Greybox" is not loaded.');
      expect(arenaHeat()).toBeUndefined();
    });

    it('keeps the rest of the page when the heatmap fails to load', async () => {
      await load(101, round(), timeline(), roundPlayback());
      http
        .expectOne(`${BASE}/rounds/9/heatmap/`)
        .flush(
          { errors: [{ code: 'server_error', message: 'Boom.', field: null }], meta: {} },
          { status: 500, statusText: 'Server Error' },
        );
      await harness.fixture.whenStable();
      expect(text('.rp-movement [role="alert"]')).toBe('Boom.');
      expect(rows()).toHaveLength(1);
    });
  });

  describe('Export PDF (HX-03)', () => {
    const REPORT = `${BASE}/rounds/9/players/101/report/`;
    const button = (): HTMLButtonElement =>
      page().querySelector<HTMLButtonElement>('.rp-actions button')!;

    it("saves the player's PDF, busy meanwhile", async () => {
      const downloads: string[] = [];
      vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
        this: HTMLAnchorElement,
      ) {
        downloads.push(this.download);
      });
      vi.stubGlobal(
        'URL',
        Object.assign(class extends URL {}, {
          createObjectURL: () => 'blob:player-report',
          revokeObjectURL: () => undefined,
        }),
      );
      await open();
      button().click();
      await harness.fixture.whenStable();
      expect(spacedText(button())).toBe('Generating...');
      expect(button().disabled).toBe(true);
      http.expectOne(REPORT).flush(new Blob(['%PDF-1.4']), {
        headers: { 'Content-Disposition': 'attachment; filename="round-9-ace.pdf"' },
      });
      await harness.fixture.whenStable();
      expect(downloads).toEqual(['round-9-ace.pdf']);
      expect(spacedText(button())).toBe('Export PDF');
      expect(button().disabled).toBe(false);
    });

    it('says so when it fails, and can be tried again', async () => {
      await open();
      button().click();
      await harness.fixture.whenStable();
      http.expectOne(REPORT).flush(new Blob([]), { status: 500, statusText: 'Server Error' });
      await harness.fixture.whenStable();
      expect(text('[role="alert"]')).toContain('Could not generate the PDF.');
      expect(button().disabled).toBe(false);
    });
  });

  it('follows the link to another player of the same Round', async () => {
    await open();
    await load(201, round(), timeline(), roundPlayback());
    http.expectOne(`${BASE}/rounds/9/heatmap/`).flush({ data: NO_MAP, meta: {} });
    await harness.fixture.whenStable();
    expect(text('h1')).toBe('Bolt');
    expect(text('.rp-meta')).toContain('B Vipers');
    expect(
      charts()[0]
        .datasets()
        .map((d) => d.label),
    ).toEqual(['Bolt']);
  });

  it.each(['999', 'abc'])(
    'shows Player not found for a player not on the Round (%s)',
    async (id) => {
      await load(id, round(), timeline(), roundPlayback());
      http.expectNone(`${BASE}/rounds/9/heatmap/`);
      expect(text('h1')).toBe('Player not found');
      expect(link('Back to Round')).toBe('/rounds/9');
    },
  );

  it('shows Round not found on a 404 (a missing or another Account’s Round)', async () => {
    await harness.navigateByUrl('/rounds/9/players/101');
    http.expectOne(`${BASE}/rounds/9/`).flush(...notFound);
    await harness.fixture.whenStable();
    expect(text('h1')).toBe('Round not found');
  });
});
