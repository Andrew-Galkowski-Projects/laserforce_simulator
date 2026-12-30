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
import { forkJoin } from 'rxjs';
import { PlaybackMapPlayer, PlaybackSnapshot, Side } from '../../api/rounds.models';
import { RoundsService } from '../../api/rounds.service';
import { snapshotAt } from '../playback/snapshot-at';
import { TICKS_PER_SECOND, tickClock } from '../shared/clock';
import { RecordNotFound } from '../shared/record-not-found';
import { RoleIcon } from '../shared/role-icon-img';
import { loadRouteRecord } from '../shared/route-record';
import { DropInGame, PlayerCard, SPECIAL_NAMES } from './drop-in-game';
import { DropInSettings, keyLabel, loadSettings, saveSettings } from './drop-in-settings';
import { DropInSettingsPanel } from './drop-in-settings-panel';
import { DropInSounds } from './drop-in-sounds';
import { DropInStage } from './drop-in-stage';
import { LiveFrame } from './live-protocol';
import { LiveSimulator } from './live-simulator';

/** Nobody drops in to the last seconds: there is nothing left to play. */
const LAST_SECONDS = 15;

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
  private readonly query = inject(ActivatedRoute).snapshot.queryParamMap;
  private readonly document = inject(DOCUMENT);
  private readonly sounds = new DropInSounds();
  protected readonly simulator = inject(LiveSimulator);

  protected readonly load = loadRouteRecord('Live round', (id) =>
    forkJoin({
      round: this.rounds.get(id),
      playback: this.rounds.playback(id),
      live: this.rounds.live(id),
      engine: this.rounds.liveEngine(),
    }),
  );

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
    const last =
      (this.load.record()?.playback.duration_ticks ?? 0) - LAST_SECONDS * TICKS_PER_SECOND;
    const asked = Math.floor((Number(this.query.get('t')) || 0) * TICKS_PER_SECOND);
    return Math.max(0, Math.min(asked, last));
  });
  protected readonly moment = computed(() => tickClock(this.tick()));
  protected readonly seconds = computed(() => this.tick() / TICKS_PER_SECOND);

  protected readonly slots = computed<Slot[]>(() =>
    this.mapPlayers().map((p) => {
      const lives = this.recorded(p.id)?.lives ?? p.max_lives;
      return { id: p.id, name: p.name, side: p.team, role: p.role, lives, out: lives <= 0 };
    }),
  );
  protected readonly sides = computed(() =>
    (['red', 'blue'] as const).map((side) => {
      const round = this.load.record()?.round;
      const name = side === 'red' ? round?.team_red_name : round?.team_blue_name;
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
        this.simulator.start(record.engine.files, record.live, this.tick());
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
      ],
    });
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
    const player = this.load.record()?.playback.players.find((p) => p.id === playerId);
    return player ? snapshotAt(player.snapshots, Math.max(0, this.tick() - 1)) : null;
  }

  private mapPlayers(): readonly PlaybackMapPlayer[] {
    return this.load.record()?.playback.map?.players ?? [];
  }

  private cards(): Map<number, PlayerCard> {
    return new Map(
      this.mapPlayers().map((p) => [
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
