// The page's side of the simulator's worker (LIVE-03): starts it, and drops answers to a game the
// person already left.
import { DOCUMENT, DestroyRef, Injectable, InjectionToken, inject, signal } from '@angular/core';
import { RoundLive } from '../../api/rounds.models';
import { FromWorker, LiveAction, LiveFrame, ToWorker } from './live-protocol';

/** Starts the worker. A spec gives a stand-in: jsdom has no `Worker`. */
export const LIVE_WORKER = new InjectionToken<() => Worker>('LIVE_WORKER', {
  providedIn: 'root',
  factory: () => () => new Worker(new URL('./live.worker', import.meta.url), { type: 'module' }),
});

/** Provided by the page that plays, so the worker ends with it. */
@Injectable()
export class LiveSimulator {
  /** 0 to 1 until the Round is at its moment. */
  readonly progress = signal(0);
  readonly ready = signal(false);
  /** Why the simulator stopped, `null` while it has not. */
  readonly error = signal<string | null>(null);

  private readonly startWorker = inject(LIVE_WORKER);
  private readonly document = inject(DOCUMENT);
  private worker: Worker | null = null;
  /** Numbers each game; an answer with an older number is dropped. */
  private game = 0;
  private wanted: number | null = null;
  private onJoined: (frame: LiveFrame) => void = () => undefined;
  private onFrame: (frame: LiveFrame) => void = () => undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => this.stop());
  }

  /** Loads the simulator and plays the Round up to `tick`. */
  start(files: Record<string, string>, round: RoundLive, tick: number): void {
    this.stop();
    this.progress.set(0);
    this.error.set(null);
    this.worker = this.startWorker();
    this.worker.onmessage = ({ data }: MessageEvent<FromWorker>) => this.hear(data);
    this.worker.onerror = (event) => this.error.set(event.message || 'It did not start.');
    const runtimeUrl = new URL('pyodide/', this.document.baseURI).href;
    this.send({ type: 'load', files, round, tick, runtimeUrl });
  }

  /** Takes over a player at the moment, at once or when the Round gets there. */
  join(
    playerId: number,
    onJoined: (frame: LiveFrame) => void,
    onFrame: (frame: LiveFrame) => void,
  ): void {
    this.game++;
    this.onJoined = onJoined;
    this.onFrame = onFrame;
    this.wanted = playerId;
    this.sendWanted();
  }

  /** Plays half a second. */
  step(action: LiveAction): void {
    this.send({ type: 'step', action, game: this.game });
  }

  leave(): void {
    this.game++;
    this.wanted = null;
  }

  private stop(): void {
    this.leave();
    this.ready.set(false);
    this.worker?.terminate();
    this.worker = null;
  }

  private hear(message: FromWorker): void {
    if (message.type === 'progress') this.progress.set(message.part);
    else if (message.type === 'error') this.error.set(message.message);
    else if (message.type === 'ready') {
      this.progress.set(1);
      this.ready.set(true);
      this.sendWanted();
    } else if (message.game === this.game) {
      if (message.type === 'joined') this.onJoined(message.frame);
      else this.onFrame(message.frame);
    }
  }

  private sendWanted(): void {
    if (!this.ready() || this.wanted === null) return;
    this.send({ type: 'join', playerId: this.wanted, game: this.game });
    this.wanted = null;
  }

  private send(message: ToWorker): void {
    this.worker?.postMessage(message);
  }
}
