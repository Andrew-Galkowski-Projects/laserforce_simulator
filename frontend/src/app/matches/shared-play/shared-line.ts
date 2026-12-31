// A page's connection to the game server (LIVE-08). It comes back by itself after a break.
import { DOCUMENT, DestroyRef, Injectable, InjectionToken, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, of } from 'rxjs';
import { SharedGamesService } from '../../api/shared-games.service';
import { environment } from '../../../environments/environment';
import { FromServer, SharedGameRow, SharedLobby, SharedWelcome, ToServer } from './shared-protocol';

/** Opens a socket. A spec gives a stand-in. */
export const OPEN_SOCKET = new InjectionToken<(url: string) => WebSocket>('OPEN_SOCKET', {
  providedIn: 'root',
  factory: () => (url) => new WebSocket(url),
});

/** Seconds between two tries to come back, and how many. */
const RETRY_SECONDS = 2;
const RETRIES = 15;
/** `live_server`'s port in the Docker setups. */
const LOCAL_PORT = 8001;
export const UNREACHABLE = 'The game server does not answer. Try again in a minute.';

/**
 * Where the game server answers. A path is on the page's own address, where the front door sends
 * it on; opened on the server's own machine there is no front door, so it is asked directly.
 */
export function liveAddress(
  liveUrl: string,
  { host, hostname, protocol }: Pick<Location, 'host' | 'hostname' | 'protocol'>,
): string {
  if (!liveUrl.startsWith('/')) return liveUrl;
  if (hostname === 'localhost') return `ws://localhost:${LOCAL_PORT}`;
  return `${protocol === 'https:' ? 'wss' : 'ws'}://${host}${liveUrl}`;
}

const keyName = (code: string): string => `lf-shared-${code}`;

/** Provided by the page, so the connection ends with it. */
@Injectable()
export class SharedLine {
  readonly welcome = signal<SharedWelcome | null>(null);
  readonly lobby = signal<SharedLobby | null>(null);
  /** The public games, `null` until they came. */
  readonly games = signal<SharedGameRow[] | null>(null);
  /** The score of a running game, for someone without a player. */
  readonly watch = signal<Extract<FromServer, { t: 'watch' }> | null>(null);
  /** What went wrong last. */
  readonly error = signal<string | null>(null);
  /** The connection broke and is being brought back. */
  readonly lost = signal(false);
  /** Frames and moves, which come too often for a signal. */
  onPlay: (message: Extract<FromServer, { t: 'frame' | 'moves' }>) => void = () => undefined;

  private readonly openSocket = inject(OPEN_SOCKET);
  private readonly window = inject(DOCUMENT).defaultView!;
  private socket: WebSocket | null = null;
  private tries = 0;
  private retry: number | undefined;
  private name = '';
  private pass: string | null = null;
  private readonly shared = inject(SharedGamesService);
  private readonly destroyRef = inject(DestroyRef);

  constructor() {
    this.destroyRef.onDestroy(() => this.close());
  }

  host(ticket: string, name: string): void {
    this.name = name;
    this.error.set(null);
    this.withPass((pass) => this.open({ t: 'host', ticket, name, pass }));
  }

  join(code: string, name: string): void {
    this.name = name;
    this.error.set(null);
    const key = this.window.sessionStorage.getItem(keyName(code));
    this.withPass((pass) => this.open({ t: 'join', code, name, key, pass }));
  }

  /** Whether this browser tab was in the game before, so it needs no name to go back in. */
  knows(code: string): boolean {
    return this.window.sessionStorage.getItem(keyName(code)) !== null;
  }

  /** Asks for the public games. */
  list(): void {
    if (this.socket?.readyState === WebSocket.OPEN) this.send({ t: 'list' });
    else this.open({ t: 'list' });
  }

  send(message: ToServer): void {
    this.error.set(null);
    this.post(message);
  }

  /** `send` for what goes many times a second: it leaves the error on screen. */
  post(message: ToServer): void {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(message));
  }

  close(): void {
    this.window.clearTimeout(this.retry);
    const { socket } = this;
    this.socket = null;
    socket?.close();
  }

  /** Asks once whose results the game's are. With no answer they play all the same, unsaved. */
  private withPass(next: (pass: string | null) => void): void {
    if (this.pass) return next(this.pass);
    this.shared
      .pass()
      .pipe(
        catchError(() => of(null)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((pass) => next((this.pass = pass)));
  }

  private open(first: ToServer): void {
    this.close();
    const socket = this.openSocket(liveAddress(environment.liveUrl, this.window.location));
    this.socket = socket;
    socket.onopen = () => socket.send(JSON.stringify(first));
    socket.onmessage = ({ data }: MessageEvent<string>) => {
      if (socket === this.socket) this.hear(JSON.parse(data) as FromServer);
    };
    socket.onclose = () => {
      if (socket === this.socket) this.broke();
    };
  }

  private hear(message: FromServer): void {
    switch (message.t) {
      case 'welcome':
        this.tries = 0;
        this.lost.set(false);
        this.window.sessionStorage.setItem(keyName(message.code), message.key);
        this.welcome.set(message);
        break;
      case 'lobby':
        this.lobby.set(message);
        break;
      case 'list':
        this.games.set(message.games);
        this.error.set(null);
        break;
      case 'watch':
        this.watch.set(message);
        break;
      case 'error':
        this.error.set(message.message);
        // The game ended while the connection was away.
        if (this.lost()) this.end();
        break;
      case 'ended':
        this.error.set(message.message);
        this.end();
        break;
      default:
        this.onPlay(message);
    }
  }

  private end(): void {
    this.close();
    this.lost.set(false);
    this.welcome.set(null);
    this.lobby.set(null);
  }

  private broke(): void {
    this.socket = null;
    const code = this.welcome()?.code;
    if (!code || ++this.tries > RETRIES) {
      this.end();
      this.error.set(UNREACHABLE);
      return;
    }
    this.lost.set(true);
    this.retry = this.window.setTimeout(() => this.join(code, this.name), RETRY_SECONDS * 1000);
  }
}
