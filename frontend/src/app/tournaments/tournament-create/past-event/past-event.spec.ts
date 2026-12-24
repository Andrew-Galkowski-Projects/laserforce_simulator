import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture } from '@angular/core/testing';
import { TestbedHarnessEnvironment } from '@angular/cdk/testing/testbed';
import { MatSelectHarness } from '@angular/material/select/testing';
import { Router, provideRouter } from '@angular/router';
import { environment } from '../../../../environments/environment';
import { TournamentTemplate } from '../../../api/tournaments.models';
import { tournamentDetail } from '../../testing/detail-fixtures';
import { PastEvent } from './past-event';

const BASE = `${environment.apiBaseUrl}/tournaments`;

const TEMPLATES: TournamentTemplate[] = [
  {
    key: 'internationals_2026',
    name: 'Internationals 2026',
    year: 2026,
    host: 'Syracuse',
    description: '2 teams: single round robin, no finals.',
    team_names: ['Team Olympus', 'HYBRIS'],
  },
  {
    key: 'nationals_2012',
    name: 'Nationals 2012',
    year: 2012,
    host: 'Carmichael',
    description: '2 teams: triple round robin, no finals.',
    team_names: ['Syracuse', 'Detroit'],
  },
];

describe('PastEvent', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<PastEvent>;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(PastEvent);
  });

  afterEach(() => http.verify());

  const el = (): HTMLElement => fixture.nativeElement as HTMLElement;
  const text = (node: Element | null): string =>
    node?.textContent?.replace(/\s+/g, ' ').trim() ?? '';

  async function pick(name: string): Promise<void> {
    http.expectOne(`${BASE}/templates/`).flush({ data: TEMPLATES, meta: {} });
    await fixture.whenStable();
    const select = await TestbedHarnessEnvironment.loader(fixture).getHarness(MatSelectHarness);
    await select.open();
    const names = await Promise.all((await select.getOptions()).map((o) => o.getText()));
    expect(names).toEqual(['Internationals 2026', 'Nationals 2012']);
    await select.clickOptions({ text: name });
    await fixture.whenStable();
  }

  it('describes the picked event: host, format and Teams', async () => {
    await pick('Nationals 2012');
    expect(text(el().querySelector('.past-event__format'))).toBe(
      'Carmichael. 2 teams: triple round robin, no finals.',
    );
    expect(text(el().querySelector('.past-event__teams'))).toBe('Syracuse, Detroit');
    expect(text(el().querySelector('button'))).toBe('Create Nationals 2012');
  });

  it('creates the event and opens it', async () => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);
    await pick('Internationals 2026');
    el().querySelector('button')?.click();
    await fixture.whenStable();
    expect(el().querySelector('button')?.disabled).toBe(true);
    const req = http.expectOne(`${BASE}/from-template/`);
    expect(req.request.body).toEqual({ template: 'internationals_2026' });
    req.flush({ data: tournamentDetail({ id: 9 }), meta: {} }, { status: 201, statusText: 'OK' });
    expect(navigate).toHaveBeenCalledWith(['/tournaments', 9]);
  });

  it('shows a refused create and lets the user try again', async () => {
    await pick('Internationals 2026');
    el().querySelector('button')?.click();
    http
      .expectOne(`${BASE}/from-template/`)
      .flush(
        { errors: [{ code: 'server_error', message: 'No luck.', field: null }], meta: {} },
        { status: 500, statusText: 'Server Error' },
      );
    await fixture.whenStable();
    expect(text(el().querySelector('[role="alert"]'))).toBe('No luck.');
    expect(el().querySelector('button')?.disabled).toBe(false);
  });

  it('shows a failed load in the alert, with nothing to create', async () => {
    http
      .expectOne(`${BASE}/templates/`)
      .flush(
        { errors: [{ code: 'server_error', message: 'Events are down.', field: null }], meta: {} },
        { status: 500, statusText: 'Server Error' },
      );
    await fixture.whenStable();
    expect(text(el().querySelector('[role="alert"]'))).toBe('Events are down.');
    expect(el().querySelector('button')).toBeNull();
  });
});
