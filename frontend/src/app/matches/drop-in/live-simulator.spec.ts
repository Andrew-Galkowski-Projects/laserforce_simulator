import { TestBed } from '@angular/core/testing';
import { liveFrame, roundLive } from '../testing/live-fixtures';
import { LiveFrame } from './live-protocol';
import { LIVE_WORKER, LiveSimulator } from './live-simulator';
import { FakeWorker } from './testing/fake-worker';

describe('LiveSimulator', () => {
  let worker: FakeWorker;
  let simulator: LiveSimulator;

  beforeEach(() => {
    worker = new FakeWorker();
    TestBed.configureTestingModule({
      providers: [
        LiveSimulator,
        { provide: LIVE_WORKER, useValue: () => worker as unknown as Worker },
      ],
    });
    simulator = TestBed.inject(LiveSimulator);
    simulator.start({ 'a.py': '' }, roundLive(), 40);
  });

  it('loads the Round, with the Python runtime beside the app', () => {
    const [load] = worker.sent;
    expect(load).toMatchObject({ type: 'load', tick: 40 });
    expect((load as { runtimeUrl: string }).runtimeUrl).toMatch(/^http.*\/pyodide\/$/);
    worker.say({ type: 'progress', part: 0.6 });
    expect(simulator.progress()).toBe(0.6);
  });

  it('joins once the Round is at its moment', () => {
    simulator.join(101, vi.fn(), vi.fn());
    expect(worker.sent).toHaveLength(1);
    worker.say({ type: 'ready' });
    expect(worker.sent.at(-1)).toMatchObject({ type: 'join', playerId: 101 });
  });

  it('ignores answers to a game the person left', () => {
    worker.say({ type: 'ready' });
    const first = vi.fn<(frame: LiveFrame) => void>();
    simulator.join(101, first, vi.fn());
    const old = (worker.sent.at(-1) as { game: number }).game;
    simulator.leave();
    const second = vi.fn<(frame: LiveFrame) => void>();
    simulator.join(102, second, vi.fn());
    worker.say({ type: 'joined', frame: liveFrame(), game: old });
    expect(first).not.toHaveBeenCalled();
    expect(second).not.toHaveBeenCalled();
    worker.say({ type: 'joined', frame: liveFrame(), game: old + 2 });
    expect(second).toHaveBeenCalledOnce();
  });

  it('says why it stopped, and ends with the page', () => {
    worker.say({ type: 'error', message: 'No memory' });
    expect(simulator.error()).toBe('No memory');
    TestBed.resetTestingModule();
    expect(worker.ended).toBe(true);
  });
});
