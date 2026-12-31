// Spec-only: jsdom has no `Worker`.
import { FromWorker, ToWorker } from '../live-protocol';

/** Keeps what the page sends and answers when told to. */
export class FakeWorker {
  readonly sent: ToWorker[] = [];
  ended = false;
  onmessage: ((event: MessageEvent<FromWorker>) => void) | null = null;
  onerror: ((event: ErrorEvent) => void) | null = null;
  postMessage(message: ToWorker): void {
    this.sent.push(message);
  }
  terminate(): void {
    this.ended = true;
  }
  say(message: FromWorker): void {
    this.onmessage?.({ data: message } as MessageEvent<FromWorker>);
  }
}
