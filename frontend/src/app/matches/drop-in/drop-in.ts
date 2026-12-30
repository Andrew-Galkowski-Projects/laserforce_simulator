import {
  Component,
  DestroyRef,
  DOCUMENT,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatAnchor, MatButton } from '@angular/material/button';
import { MatProgressBar } from '@angular/material/progress-bar';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Observable, forkJoin, map, of } from 'rxjs';
import {
  LiveSetup,
  NewGamePlayer,
  PlaybackPlayer,
  PlaybackSnapshot,
  Side,
} from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { snapshotAt } from '../playback/snapshot-at';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { RecordNotFound } from '../shared/record-not-found';
import { RoleIcon } from '../shared/role-icon-img';
import { loadRecord, loadRouteRecord } from '../shared/route-record';
import { DropInGame, PlayerCard, SPECIAL_NAMES } from './drop-in-game';
import { DropInSettings, keyLabel, loadSettings, saveSettings } from './drop-in-settings';
import { DropInSettingsPanel } from './drop-in-settings-panel';
import { DropInSounds } from './drop-in-sounds';
import { DropInStage } from './drop-in-stage';
import { LiveFrame } from './live-protocol';
import { LiveSimulator } from './live-simulator';

/** Nobody drops in to the last seconds: there is nothing left to play. */
const LAST_SECONDS = 15;

/** What there is to play: a saved Round to drop in to, or a new game. */
interface Playable {
  /** `null` for a new game. */
  roundId: number | null;
  names: Record<Side, string>;
  /** The new game's map. */
  mapName: string;
  live: LiveSetup;
  files: Record<string, string>;
  players: readonly Omit<NewGamePlayer, 'start_lives'>[];
  /** What each player starts a new game with, by id. */
  startLives: ReadonlyMap<number, number>;
  /** What the Playback recorded; empty for a new game. */
  recorded: readonly PlaybackPlayer[];
  ticks: number;
}

/** One of the twelve to choose from, as they stand at the moment. */
interface Slot {
  id: number;
  name: string;
  side: Side;
  role: string;
  lives: number;
  out: boolean;
}

/** How the person's stretch of the Round went. */
interface Result {
  title: string;
  lines: { label: string; value: string }[];
}

/**
 * `/rounds/:id/play?t=<seconds>`: **Drop in** (LIVE-03). Replays the Round in the browser up to
 * the moment, lets the person take one player over, and plays the rest live. Nothing is saved.
 *
 * `/rounds/new-game/play?team_red=&team_blue=&arena_map=` (LIVE-07, the route's `data.newGame`) is
 * the same page for a game played from its first second, another one each time.
 */
@Component({
  selector: 'app-drop-in',
  imports: [
    DropInSettingsPanel,
    DropInStage,
    MatAnchor,
    MatButton,
    MatProgressBar,
    RecordNotFound,
    RoleIcon,
    RouterLink,
  ],
  providers: [LiveSimulator],
  templateUrl: './drop-in.html',
  styleUrl: './drop-in.scss',
})
export class DropIn {
  private readonly rounds = inject(RoundsService);
  private readonly route = inject(ActivatedRoute).snapshot;
  private readonly query = this.route.queryParamMap;
  private readonly document = inject(DOCUMENT);
  private readonly sounds = new DropInSounds();
  protected readonly simulator = inject(LiveSimulator);

  /** A new game's setup, as the address has it; `null` when dropping in to a Round. */
  protected readonly setup = this.route.data['newGame']
    ? {
        team_red: Number(this.query.get('team_red')),
        team_blue: Number(this.query.get('team_blue')),
        arena_map: Number(this.query.get('arena_map')),
      }
    : null;
  protected readonly load = this.setup
    ? loadRecord('new game', of(0), () => this.newGame())
    : loadRouteRecord('Live round', (id) => this.savedRound(id));

  protected readonly settings = signal<DropInSettings>(loadSettings());
  protected readonly showSettings = signal(false);
  protected readonly paused = signal(false);
  protected readonly picked = signal<number | null>(null);
  /** Drop in was pressed and the Round is not at its moment yet. */
  protected readonly waiting = signal(false);
  protected readonly game = signal<DropInGame | null>(null);
  protected readonly result = signal<Result | null>(null);
  /** The replay no longer matches what the Playback recorded. */
  protected readonly drifted = signal(false);

  /** The tick to join at. */
  protected readonly tick = computed(() => {
    if (this.setup) return 0;
    const last = (this.load.record()?.ticks ?? 0) - LAST_SECONDS * TICKS_PER_SECOND;
    const asked = Math.floor((Number(this.query.get('t')) || 0) * TICKS_PER_SECOND);
    return Math.max(0, Math.min(asked, last));
  });
  protected readonly moment = computed(() => tickClock(this.tick()));
  protected readonly seconds = computed(() => this.tick() / TICKS_PER_SECOND);

  protected readonly slots = computed<Slot[]>(() =>
    this.players().map((p) => {
      const lives =
        this.recorded(p.id)?.lives ?? this.load.record()?.startLives.get(p.id) ?? p.max_lives;
      return { id: p.id, name: p.name, side: p.team, role: p.role, lives, out: lives <= 0 };
    }),
  );
  protected readonly sides = computed(() =>
    (['red', 'blue'] as const).map((side) => {
      const name = this.load.record()?.names[side];
      return { side, name, slots: this.slots().filter((s) => s.side === side) };
    }),
  );
  protected readonly pickedSlot = computed(() => this.slots().find((s) => s.id === this.picked()));

  /** What each key does for the picked player. */
  protected readonly help = computed(() => {
    const { keys } = this.settings();
    const role = this.pickedSlot()?.role.toLowerCase() ?? '';
    const key = (name: keyof typeof keys): string => keyLabel(keys[name]);
    const gives = role === 'medic' || role === 'ammo';
    const special = SPECIAL_NAMES[role];
    return [
      { key: [key('up'), key('left'), key('down'), key('right')].join(' '), does: 'Move' },
      { key: 'Mouse', does: 'Aim' },
      {
        key: key('shoot'),
        does: `Hold to shoot${gives ? ', or resupply a teammate you aim at' : ''}`,
      },
      { key: key('sprint'), does: 'Sprint: faster, with a narrower cone' },
      { key: key('sneak'), does: 'Sneak: slow and quiet' },
      { key: key('resupply'), does: 'Call your Medic and Ammo over' },
      ...(special ? [{ key: key('special'), does: `Special: ${special.toLowerCase()}` }] : []),
      ...(role === 'commander' || role === 'heavy'
        ? [{ key: key('lock'), does: 'Hold on an enemy to send a missile' }]
        : []),
      { key: key('ping'), does: 'Ping what you point at' },
      { key: key('pause'), does: 'Pause' },
      { key: 'Touch', does: 'Left thumb moves, right thumb aims and shoots' },
    ];
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => this.sounds.close());
    // The simulator starts at once: it gets ready while the person picks a player.
    effect(() => {
      const record = this.load.record();
      if (!record) return;
      untracked(() => {
        this.leave();
        this.picked.set(this.slots().find((s) => !s.out)?.id ?? null);
        this.simulator.start(record.files, record.live, this.tick());
      });
    });
    effect(() => saveSettings(this.settings()));
    effect(() => this.sounds.hold(this.paused() || this.showSettings()));
    effect(() => {
      if (this.simulator.error()) untracked(() => this.leave());
    });
  }

  /** Takes the picked player over, once the Round is at its moment. */
  protected dropIn(): void {
    const player = this.pickedSlot();
    if (!player || player.out) return;
    this.sounds.unlock();
    this.leave();
    this.waiting.set(true);
    this.simulator.join(
      player.id,
      (frame) => this.joined(frame, player.id),
      (frame) => this.game()?.receive(frame),
    );
  }

  protected leave(): void {
    this.sounds.stopFuse();
    this.simulator.leave();
    this.waiting.set(false);
    this.paused.set(false);
    this.showSettings.set(false);
    this.game.set(null);
    this.result.set(null);
  }

  protected closeSettings(): void {
    this.showSettings.set(false);
    this.document.querySelector<HTMLElement>('app-drop-in-stage canvas')?.focus();
  }

  protected ended(): void {
    const game = this.game();
    if (!game) return;
    const { row } = game.me;
    const { start } = game;
    this.result.set({
      title: row.lives <= 0 ? 'You are out' : 'The Round is over',
      lines: [
        { label: 'Your score', value: (row.score - start.score).toLocaleString('en-US') },
        { label: 'Tags', value: String(row.tags - start.tags) },
        { label: 'Shots fired', value: String(game.fired) },
        { label: 'Players downed', value: String(game.downs) },
        { label: 'You played', value: tickClock((game.time - this.seconds()) * TICKS_PER_SECOND) },
        ...(this.setup
          ? this.sides().map(({ side, name }) => ({
              label: `${name} (${side})`,
              value: game.score[side].toLocaleString('en-US'),
            }))
          : []),
      ],
    });
  }

  private savedRound(id: number): Observable<Playable> {
    return forkJoin({
      round: this.rounds.get(id),
      playback: this.rounds.playback(id),
      live: this.rounds.live(id),
      engine: this.rounds.liveEngine(),
    }).pipe(
      map(({ round, playback, live, engine }) => ({
        roundId: round.id,
        names: { red: round.team_red_name, blue: round.team_blue_name },
        mapName: '',
        live,
        files: engine.files,
        players: playback.map?.players ?? [],
        startLives: new Map(),
        recorded: playback.players,
        ticks: playback.duration_ticks,
      })),
    );
  }

  private newGame(): Observable<Playable> {
    return forkJoin({
      game: this.rounds.newGame(this.setup!),
      engine: this.rounds.liveEngine(),
    }).pipe(
      map(({ game, engine }) => ({
        roundId: null,
        names: { red: game.team_red_name, blue: game.team_blue_name },
        mapName: game.arena_map_name,
        live: game,
        files: engine.files,
        players: game.players,
        startLives: new Map(game.players.map((p) => [p.id, p.start_lives])),
        recorded: [],
        ticks: 0,
      })),
    );
  }

  private joined(frame: LiveFrame, playerId: number): void {
    const live = this.load.record()?.live;
    if (!live) return;
    this.waiting.set(false);
    this.drifted.set(
      frame.players.some((p) => {
        const then = this.recorded(p.id);
        return then !== null && (then.score !== p.score || (then.lives ?? p.lives) !== p.lives);
      }),
    );
    this.game.set(
      new DropInGame(live, this.cards(), frame, playerId, this.settings, {
        send: (action) => this.simulator.step(action),
        sound: (kind, loudness, pan, seconds) => {
          if (this.settings().audio) this.sounds.play(kind, loudness, pan, seconds);
        },
      }),
    );
  }

  /** What the Playback recorded of a player just before the moment. */
  private recorded(playerId: number): PlaybackSnapshot | null {
    const player = this.load.record()?.recorded.find((p) => p.id === playerId);
    return player ? snapshotAt(player.snapshots, Math.max(0, this.tick() - 1)) : null;
  }

  private players(): Playable['players'] {
    return this.load.record()?.players ?? [];
  }

  private cards(): Map<number, PlayerCard> {
    return new Map(
      this.players().map((p) => [
        p.id,
        {
          id: p.id,
          name: p.name,
          side: p.team,
          role: p.role.toLowerCase(),
          maxLives: p.max_lives,
          maxShots: p.max_shots,
          maxMissiles: p.max_missiles,
          specialCost: p.special_cost,
        },
      ]),
    );
  }
}
