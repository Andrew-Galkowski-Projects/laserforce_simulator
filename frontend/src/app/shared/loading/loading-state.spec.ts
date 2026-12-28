import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { LoadingState, loadingInterceptor } from './loading-state';

describe('LoadingState', () => {
  let http: HttpClient;
  let server: HttpTestingController;
  let state: LoadingState;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([loadingInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpClient);
    server = TestBed.inject(HttpTestingController);
    state = TestBed.inject(LoadingState);
  });

  it('is loading until the last of several reads has answered', () => {
    http.get('/a').subscribe();
    http.get('/b').subscribe();
    expect(state.loading()).toBe(true);
    server.expectOne('/a').flush({});
    expect(state.loading()).toBe(true);
    server.expectOne('/b').flush({});
    expect(state.loading()).toBe(false);
  });

  it('stops when a read fails or is cancelled', () => {
    http.get('/a').subscribe({ error: () => undefined });
    server.expectOne('/a').flush(null, { status: 500, statusText: 'Server Error' });
    expect(state.loading()).toBe(false);

    const read = http.get('/b').subscribe();
    expect(state.loading()).toBe(true);
    read.unsubscribe();
    expect(state.loading()).toBe(false);
  });

  it('ignores writes, whose buttons show their own state', () => {
    http.post('/a', {}).subscribe();
    expect(state.loading()).toBe(false);
    server.expectOne('/a').flush({});
  });
});
