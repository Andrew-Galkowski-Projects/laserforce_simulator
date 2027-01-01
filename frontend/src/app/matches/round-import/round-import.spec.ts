import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Title } from '@angular/platform-browser';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { environment } from '../../../environments/environment';
import { signIn } from '../../api/testing/auth-fixtures';
import { APP_TITLE } from '../../app-title';
import { routes } from '../../app.routes';
import { authInterceptor } from '../../auth/auth.interceptor';

const LOG_URL = `${environment.apiBaseUrl}/rounds/import/`;
const MATCH_URL = `${environment.apiBaseUrl}/match-files/`;

describe('Import Game Log page', () => {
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
    await harness.navigateByUrl('/rounds/import');
    await harness.fixture.whenStable();
  });

  afterEach(() => http.verify());

  const page = (): HTMLElement => harness.routeNativeElement as HTMLElement;
  const routerUrl = (): string => TestBed.inject(Router).url;
  const submitButton = (): HTMLButtonElement =>
    page().querySelector<HTMLButtonElement>('button[type="submit"]')!;
  const cancel = (): HTMLAnchorElement =>
    page().querySelector<HTMLAnchorElement>('.round-import__actions a')!;
  const fileInput = (): HTMLInputElement =>
    page().querySelector<HTMLInputElement>('input[type="file"]')!;
  const texts = (selector: string): string[] =>
    [...page().querySelectorAll(selector)].map((el) => el.textContent?.trim() ?? '');

  /** Picks a file the way the browser does: a `change` on the hidden input. */
  async function choose(name = 'round1.tdf'): Promise<File> {
    const file = new File(['log'], name);
    Object.defineProperty(fileInput(), 'files', { value: [file], configurable: true });
    fileInput().dispatchEvent(new Event('change'));
    await harness.fixture.whenStable();
    return file;
  }

  async function submit(): Promise<void> {
    submitButton().click();
    await harness.fixture.whenStable();
  }

  async function refuse(message: string, field: string | null = 'tdf_file'): Promise<void> {
    http
      .expectOne(LOG_URL)
      .flush(
        { errors: [{ code: 'invalid', message, field }], meta: {} },
        { status: 400, statusText: 'Bad Request' },
      );
    await harness.fixture.whenStable();
  }

  it('has a title, a file picker and Cancel, and Import waits for a file', () => {
    expect(texts('h1')).toEqual(['Import Game Log']);
    expect(TestBed.inject(Title).getTitle()).toBe(`Import Game Log - ${APP_TITLE}`);
    expect(fileInput().getAttribute('accept')).toBe('.tdf,.gz,.json');
    expect(texts('.round-import__filename')).toEqual(['No file chosen']);
    expect(submitButton().disabled).toBe(true);
    expect(cancel().getAttribute('href')).toBe('/matches');
  });

  it('stays where the person went when they cancel an upload under way', async () => {
    await choose();
    await submit();
    const req = http.expectOne(LOG_URL);
    cancel().click();
    await harness.fixture.whenStable();
    http.match(() => true); // Match History's own loads
    expect(req.cancelled).toBe(true);
    expect(routerUrl()).toBe('/matches');
  });

  it.each([
    ['a new game', 201],
    ['a game already imported', 200],
  ])('uploads the file and opens the Playback of %s', async (_case, status) => {
    const file = await choose('final.tdf');
    expect(texts('.round-import__filename')).toEqual(['final.tdf']);
    await submit();
    expect(submitButton().disabled).toBe(true);
    expect(submitButton().textContent?.trim()).toBe('Importing...');
    const req = http.expectOne(LOG_URL);
    expect(req.request.method).toBe('POST');
    const form = req.request.body as FormData;
    expect([...form.keys()]).toEqual(['tdf_file']);
    expect(form.get('tdf_file')).toBe(file);
    req.flush(
      { data: { round_id: 42, playback_url: 'http://x/rounds/42/playback' }, meta: {} },
      { status, statusText: 'OK' },
    );
    await harness.fixture.whenStable();
    expect(routerUrl()).toBe('/rounds/42/playback');
    http.match(() => true); // the Playback page's own load
  });

  it.each(['match.json.gz', 'MATCH.JSON'])(
    'uploads the match file %s and opens the Playback of its first round',
    async (name) => {
      const file = await choose(name);
      await submit();
      const req = http.expectOne(MATCH_URL);
      expect([...(req.request.body as FormData).entries()]).toEqual([['match_file', file]]);
      req.flush(
        {
          data: {
            rounds: [
              { round_id: 51, playback_url: 'http://x/rounds/51/playback' },
              { round_id: 52, playback_url: 'http://x/rounds/52/playback' },
            ],
          },
          meta: {},
        },
        { status: 201, statusText: 'Created' },
      );
      await harness.fixture.whenStable();
      expect(routerUrl()).toBe('/rounds/51/playback');
      http.match(() => true); // the Playback page's own load
    },
  );

  it('says under the picker why a match file was refused', async () => {
    await choose('match.json.gz');
    await submit();
    http.expectOne(MATCH_URL).flush(
      {
        errors: [{ code: 'invalid', message: 'This match file is damaged.', field: 'match_file' }],
        meta: {},
      },
      { status: 400, statusText: 'Bad Request' },
    );
    await harness.fixture.whenStable();
    expect(texts('.round-import__field mat-error')).toEqual(['This match file is damaged.']);
    expect(texts('.round-import__alert')).toEqual([]);
  });

  it('says under the picker why a file was refused, and lets another one be tried', async () => {
    await choose('notes.tdf');
    await submit();
    await refuse('This is not a Space Marines 5 game.');
    expect(texts('.round-import__field mat-error')).toEqual([
      'This is not a Space Marines 5 game.',
    ]);
    expect(texts('.round-import__alert')).toEqual([]);
    expect(texts('.round-import__filename')).toEqual(['notes.tdf']);
    expect(submitButton().disabled).toBe(false);
    expect(routerUrl()).toBe('/rounds/import');

    await choose('game.tdf');
    expect(texts('mat-error')).toEqual([]);
  });

  it('clears the last refusal while the next upload runs', async () => {
    await choose();
    await submit();
    await refuse('Line 4 is cut short.');
    await submit();
    expect(texts('mat-error')).toEqual([]);
    await refuse('Line 4 is cut short.');
  });

  it('shows a failure that is not about the file above the form', async () => {
    await choose();
    await submit();
    http.expectOne(LOG_URL).error(new ProgressEvent('error'));
    await harness.fixture.whenStable();
    expect(texts('.round-import__alert')).toEqual(['Could not reach the server.']);
    expect(texts('mat-error')).toEqual([]);
    expect(submitButton().disabled).toBe(false);
  });
});
