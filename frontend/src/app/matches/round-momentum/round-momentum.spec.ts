import { TestBed } from '@angular/core/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../../environments/environment';
import { GameRound } from '../../api/rounds.models';
import { signIn } from '../../api/testing/auth-fixtures';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';
import { LineChart } from '../../shared/line-chart';
import { stubCanvasContext } from '../testing/fake-canvas';
import { roundDetail } from '../testing/match-fixtures';
import { playbackPlayer, playbackSnapshot, roundPlayback } from '../testing/playback-fixtures';
import { scoreboardSide } from '../testing/scoreboard-fixtures';
import { timeline, timelineEvent } from '../testing/timeline-fixtures';

const BASE = environment.apiBaseUrl;

describe('Momentum (/rounds/:id/momentum)', () => {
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
  const charts = (): LineChart[] =>
    harness.fixture.debugElement
      .queryAll(By.directive(LineChart))
      .map((d) => d.componentInstance as LineChart);

  /** Ace (red) scores 500 at 1:00; Bolt (blue) goes out at 2:00. */
  async function open(overrides: Partial<GameRound> = {}): Promise<void> {
    await harness.navigateByUrl('/rounds/9/momentum');
    http.expectOne(`${BASE}/rounds/9/`).flush({ data: roundDetail({ id: 9, ...overrides }) });
    http.expectOne(`${BASE}/rounds/9/timeline/`).flush({
      data: timeline({ events: [timelineEvent({ tick: 240, event_type: 'elimination' })] }),
    });
    http.expectOne(`${BASE}/rounds/9/playback/`).flush({
      data: roundPlayback({
        players: [
          playbackPlayer(101, [playbackSnapshot(), playbackSnapshot({ tick: 120, score: 500 })]),
          playbackPlayer(201),
        ],
      }),
    });
    await harness.fixture.whenStable();
  }

  it('charts the momentum, with who went out, over both teams’ scores', async () => {
    await open();
    const [lead, scores] = charts();
    expect(lead.datasets()[0].points.find((p) => p.sec === 60)?.value).toBe(500);
    expect(lead.overlays().map((o) => [o.sec, o.label])).toEqual([[120, '✕ Bolt']]);
    expect(scores.datasets().map((d) => d.label)).toEqual(['Alpha (R)', 'Bravo (B)']);
    expect(scores.datasets()[0].points.at(-1)).toEqual({ sec: 60, value: 500 });
    expect(page().textContent).not.toContain('elimination bonus');
  });

  it('ends with the team elimination and says the bonus is left out', async () => {
    await open({
      eliminated_at: 400,
      scoreboard: { red: scoreboardSide([], { elim_bonus: 10000 }), blue: scoreboardSide() },
    });
    expect(charts().map((c) => c.maxSec())).toEqual([200, 200]);
    expect(page().textContent).toContain('The elimination bonus is not included');
  });

  it('shows "Round not found" on a 404', async () => {
    await harness.navigateByUrl('/rounds/9/momentum');
    http
      .expectOne(`${BASE}/rounds/9/`)
      .flush(
        { errors: [{ code: 'not_found', message: 'Not found.', field: null }] },
        { status: 404, statusText: 'Not Found' },
      );
    await harness.fixture.whenStable();
    expect(page().querySelector('h1')?.textContent).toBe('Round not found');
  });
});
